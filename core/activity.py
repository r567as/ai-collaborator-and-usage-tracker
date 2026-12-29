"""Per-call progress. The CLI protocol stays separate from the text of the answer."""
from collections import deque
from difflib import SequenceMatcher
import hashlib
import json
from pathlib import Path
import queue
import re
import time

from . import browsing, config, models, runner

WAIT = 600  # Seconds the hub waits for an answer before it pauses the task
SHOWN = 12000  # Characters of the text in progress that the page gets. The whole answer replaces it at the end.
LINE = 64 * 1024 * 1024  # No event is longer than this.
HINT, REPEATS = 5, 10  # The page says so after 5 repeats. After 10 the step stops and the user decides.
WAITING = re.compile(r"\b(start-)?sleep\b|\bwait|\bwatch\b|\bpoll|\bmonitor|BashOutput|TaskOutput", re.I)
TIMING = re.compile(r"\d+\.\d+ ?(ms|s|sec|seconds)\b")  # A test run that fails the same way still takes a different time.


Paused = runner.Paused


class Stuck(Paused):
    """An assistant did the same thing again and again."""


MARK = re.compile(r"(</?(?:handoff|facts|ask|more|end|shot|topic)-)([0-9a-z]{8,32})(?=\s*/?>)")


def mend(text, code):
    """Some models copy the code of this call with a wrong character. Another code is random, so one that is almost the same can only be this one."""
    if not code or len(code) < 12:
        return text
    return MARK.sub(lambda m: m[1] + code if m[2] != code and SequenceMatcher(None, m[2], code, False).ratio() >= .85 else m[0], text)


def unmarked(text):
    """A question at the end of an answer that came as JSON without its marks. It can't become a card, so at least people can read it."""
    found = re.search(r"(?:^|\n)```(?:json)?[ \t]*\n([^`]+)\n```\s*$", text)
    try:
        rows = json.loads(found[1]) if found else None
    except (ValueError, RecursionError):
        return text
    if not isinstance(rows, list) or not rows or not all(isinstance(q, dict) and set(q) == {"question", "options"} and isinstance(q["question"], str)
                                                         and isinstance(q["options"], list) and all(isinstance(x, str) for x in q["options"]) for q in rows):
        return text
    return "\n\n".join([text[:found.start()].rstrip(), *("\n".join([q["question"], *(("",) if q["options"] else ()), *("- " + x for x in q["options"])]) for q in rows)]).strip()


def questions(text, token, permission=False, browser=False):
    """The questions at the end of an answer. permission: whether this step may ask for leave to change files.
    browser: None if it may ask for the shared browser, True if it has it."""
    found = re.search(rf"(?:^|\n)<ask-{token}>(.*?)</ask-{token}>\s*$", text, re.S)
    if not found:
        return None
    try:
        data = json.loads(found[1])
        if data == []:
            return []  # Some assistants send the block although they have nothing to ask.
        if not isinstance(data, list) or not 1 <= len(data) <= 8:
            raise ValueError
        result = []
        for q in data:
            label, options = q["question"], q.get("options", [])
            if not isinstance(label, str) or not label.strip() or len(label) > 2000 or not isinstance(options, list) or len(options) > 12:
                raise ValueError
            if not all(isinstance(v, str) and 0 < len(v) <= 500 for v in options):
                raise ValueError
            (label + "".join(options)).encode("utf8")  # JSON can contain unpaired surrogates.
            result.append(dict(question=label, options=options))
            if permission and q.get("permission") == "edit":
                return [dict(question=label, options=[], permission="edit")]  # Decided on its own, with the hub's own buttons.
            if browser is None and q.get("asks") == "browser":
                return [dict(question=label, options=[], asks="browser")]
            if browser and (address := browsing.login_url(q.get("login_url"))):
                result[-1]["login_url"] = address
        return result
    except (KeyError, ValueError, TypeError, RecursionError):
        return None


HOW_TO_ASK = ("Use the block below with exactly one item, "
              '{"question":"what you want to change or run, where and why, in one or two sentences","permission":"edit"}. '
              "The user allows or refuses it with a button, and you go on from there. ")
ASK_EDIT = ("This step is read-only. If the task needs files to be created or changed, or commands that read-only mode blocks, ask for permission first instead of handing in text. "
            "Do that right away, before the rest of the work. " + HOW_TO_ASK)
ASK_REVIEW = ("This step is read-only, and that is enough for most reviews. Ask for permission only if you can't judge the work without a command or a file that read-only mode blocks. "
              + HOW_TO_ASK)
NO_EDIT = "This step stays read-only, and an answer can't change that. So don't ask for permission to change files. Put the full result in your reply, and say what you couldn't do. "


def instruction(token, permission=None):
    """permission: True or "review" if this step may ask for leave to change files, False if it stays read-only, None if it has leave already."""
    return ("\nIf you need input, leave your work in a state that can be picked up later. Summarize progress, findings and next steps. "
            "Only this text returns with the answer. After ten minutes without one the task pauses. "
            "End with the block below on a new line in the user's language. Copy both marks exactly and don't put it in a code fence. Offer options or [] for free text. Users can always type a reply. Leave the block out if you have no question. "
            "Outside your grant, state the action, target and impact and ask for approval or refusal. "
            + {True: ASK_EDIT, "review": ASK_REVIEW, False: NO_EDIT, None: ""}[permission] +
            "Answers do not expand file access. Do not perform an unauthorized action. "
            f'\n<ask-{token}>[{{"question":"...","options":[]}}]</ask-{token}>')


def repeated(rows, times):
    """How often the end of rows says the same thing: one action again and again, or a round of two to four. 0 if it doesn't."""
    for size in range(1, 5):
        count = times if size == 1 else times * 3 // 5
        tail = list(rows)[-size * count:]
        if len(tail) == size * count and None not in tail and tail == tail[:size] * count:
            return count
    return 0


def visible(text, code, writing=False):
    """Text in progress without the marks for the hub. writing: its last word may still be half a key or half a mark, so it is held back."""
    if writing:
        text = re.sub(r"(?<![!-~])[!-~]+$", "", text)
    if code:
        text = mend(text, code)
        text = re.split(rf"<(?:handoff|facts|ask|more|end|shot|topic)-{code}\b", text)[0]
    return config.redact(text).strip()


def token_totals(reports):
    """Each report is the last usage snapshot of one invocation, including calls before questions."""
    if not reports:
        return {}
    # Only add fields with the same meaning and full coverage. A missing count isn't a zero.
    totals = {key: sum(row[key] for row in reports) for key in reports[0]
              if all(key in row for row in reports)}
    if "total_tokens" not in totals:
        known = [row["total_tokens"] for row in reports if "total_tokens" in row]
        if known:
            totals["reported_tokens"] = sum(known)
    return totals


class Watch:
    def __init__(self, limit=REPEATS):
        self.state, self.last, self.loop = "working", time.time(), False
        self.limit, self.stuck, self.open = limit, None, {}
        self.actions, self.texts, self.line, self.same = deque(maxlen=limit * 4), deque(maxlen=limit * 4), "", 0
        self.tool = self.session = self.model = ""
        self.tokens = {}
        self.sources = []
        self.waited = 0
        self.pace, self.said = None, ""
        self.code = ""  # The random part of this call's marks
        self.reset()

    def reset(self, line=None, tool=""):
        """Before each start of the program. line: the open line to it, if it has one. tool: whose events it prints."""
        self.line_open, self.stream_of, self.answer, self.failure = line, line.tool if line else tool, "", None
        self.outbox, self.buffer, self.too_long = queue.Queue(), bytearray(), False
        self.draft, self.part, self.shown = ((), ""), None, (None, "")  # draft: finished pieces of text, and the one being written
        self.last = time.time()

    @property
    def streams(self):
        """Whether the program reports what it is doing."""
        return bool(self.stream_of)

    @property
    def over(self):
        return bool(self.line_open and self.line_open.over)

    def send(self, message):
        self.outbox.put(json.dumps(message, ensure_ascii=False).encode("utf8", "replace") + b"\n")

    def tell(self, text):
        """Add a message while the program works. False if it can't be reached."""
        message = self.line_open.say(text) if self.line_open else None
        if message:
            self.send(message)
        return bool(message)

    def snapshot(self):
        return dict(state=self.state, loop=self.loop, idle=self.state != "waiting" and time.time()-self.last >= 300,
                    tool=self.tool, text=self.preview())

    def write(self, part, text):
        """The next few words, while they are written. part tells one piece of text from the next."""
        if not isinstance(text, str) or not text:
            return
        if part != self.part:
            self.settle(self.draft[1])
            self.part = part
        self.state, self.last = "working", time.time()
        self.draft = self.draft[0], self.draft[1] + text

    def settle(self, text):
        """A finished piece of text. It replaces what came in word by word."""
        done, text = self.draft[0], visible(text, self.code)
        if text and done[-1:] != (text,):
            done = (*done, text)
            while len(done) > 1 and sum(map(len, done)) > SHOWN * 2:
                done = done[1:]
        self.draft, self.part = (done, ""), None  # In one go, because the page may ask at any moment.

    def preview(self):
        """What the assistant has written so far, or the end of it."""
        done, writing = draft = self.draft
        if self.shown[0] != draft:
            text = "\n\n".join(filter(None, [*done, visible(writing, self.code, True)]))
            if len(text) > SHOWN:
                start = text.find("\n", len(text) - SHOWN) + 1 or len(text) - SHOWN
                inside = len(re.findall(r"^\s*```", text[:start], re.M)) % 2  # The cut must not turn code into text.
                text = "…\n\n" + "```\n" * inside + text[start:]
            self.shown = draft, text
            return text
        return self.shown[1]

    def left(self):
        """The last thing it said, with a sentence it was still writing."""
        return "\n\n".join(filter(None, [visible(self.said, self.code), visible(self.draft[1], self.code, True)]))

    def note(self, rows, row, what):
        rows.append(row)
        self.loop = any(repeated(r, HINT) for r in (self.actions, self.texts))
        if times := repeated(rows, self.limit):
            self.stuck = dict(what=config.redact(what)[:120], times=times)

    def begin(self, name):
        self.state, self.last, self.tool = "tool", time.time(), config.redact(name)[:64]

    def end(self, name, given, result):
        """A finished action. Only the same request with the same result counts as a repeat, and waiting for something never does."""
        self.begin(name)
        self.texts.append(None)  # A short remark before each action may well repeat. The actions show whether there is progress.
        asked = json.dumps(given, sort_keys=True, ensure_ascii=False) if given else ""
        if not asked or WAITING.search(name + " " + asked):
            return self.note(self.actions, None, name)
        fields = given if isinstance(given, dict) else {"command": given}
        found = next(((k, v) for k in ("command", "CommandLine", "file_path", "path", "query") if isinstance(v := fields.get(k), str)), ("", ""))
        what = " ".join(found[1].split()) if found[0].lower().startswith("command") else " · ".join(filter(None, (name, found[1])))
        result = TIMING.sub("", json.dumps(result, sort_keys=True, ensure_ascii=False))
        self.note(self.actions, hashlib.sha256("\0".join((name, asked, result)).encode("utf8", "replace")).digest(), what)

    def say(self, text, own=True):
        """own: not from a helper that the assistant started. Its text isn't part of the answer."""
        self.state, self.last = "working", time.time()
        if own:
            self.said = text
            self.settle(text)
        if key := re.sub(r"[\W_]+", "", text.lower())[:600]:
            self.note(self.texts, key, " ".join(text.split()))

    def print(self, line):
        """Plain output. A table or a list may well repeat a line, so it takes far more of them."""
        self.state, self.last = "working", time.time()
        key = re.sub(r"[\W_]+", "", line.lower())[:600]
        if not key:
            return
        self.same = self.same + 1 if key == self.line else 1
        self.line, self.loop = key, self.same >= self.limit
        if self.same >= self.limit * 5 and len(key) > 11:
            self.stuck = dict(what=config.redact(" ".join(line.split()))[:120], times=self.same)

    def usage(self, event):
        if not isinstance(event, dict):
            return
        model = event.get("model")
        if isinstance(model, str) and model:
            self.model = model[:120]
        u = event.get("usage") or {}
        if not isinstance(u, dict):
            return
        vals = {k:v for k,v in u.items() if isinstance(k,str) and k.endswith("tokens") and type(v) is int and v >= 0}
        for part in ("input_tokens_details", "prompt_tokens_details"):  # Where OpenAI's APIs put the cached part of the input
            cached = u[part].get("cached_tokens") if isinstance(u.get(part), dict) else None
            if type(cached) is int and cached >= 0:
                vals.setdefault("cached_input_tokens", cached)
        if vals:
            if vals.get("cache_read_tokens") and vals.get("total_tokens") == vals.get("input_tokens", 0) + vals.get("output_tokens", 0):
                vals["total_tokens"] += vals["cache_read_tokens"]  # Antigravity counts them apart. The other totals include them.
            if "total_tokens" not in vals:
                if "input_tokens" in vals and "output_tokens" in vals:
                    vals["total_tokens"] = sum(vals.get(k,0) for k in ("input_tokens","output_tokens",
                                                                      "cache_creation_input_tokens","cache_read_input_tokens","cache_read_tokens"))
                elif "prompt_tokens" in vals and "completion_tokens" in vals:
                    vals["total_tokens"] = vals["prompt_tokens"] + vals["completion_tokens"]
            self.tokens = vals

    def feed(self, chunk):
        """Bytes from the program. A character may be cut in two between them, so only whole lines are read."""
        self.last = time.time()
        self.buffer += chunk
        if b"\n" not in chunk:
            self.too_long = self.too_long or len(self.buffer) > LINE
            return
        *rows, rest = self.buffer.split(b"\n")
        self.buffer = bytearray(rest)
        for row in rows:
            self.read(row.decode("utf8", "replace"))

    def close(self):
        """The program has ended, maybe without a line break."""
        rest, self.buffer = bytes(self.buffer).decode("utf8", "replace"), bytearray()
        if rest.strip():
            self.read(rest)

    def read(self, line):
        try:
            e = json.loads(line)
        except (ValueError, RecursionError):
            return self.print(line)
        if not isinstance(e, dict):
            return
        events = [e]
        if self.line_open:
            over = self.over
            events, messages = self.line_open.event(e)
            for message in messages:
                self.send(message)
            if self.over and not over:
                self.outbox.put(None)  # Nothing more to say. The program ends when its input closes.
        for e in events:
            self.event(e)
            if self.stream_of:
                self.take(self.stream_of, e)

    def take(self, tool, e):
        """Keep what the answer is made of. The rest of a long stream isn't stored."""
        self.usage(e)
        if tool == "codex":
            if e.get("type") == "thread.started":
                self.session = e.get("thread_id")
                self.model = str(e.get("model") or self.model)[:120]
            item = e.get("item") or {}
            if e.get("type") == "item.completed" and isinstance(item, dict) and item.get("type") == "agent_message":
                self.answer = item.get("text")
        elif tool == "claude":
            if isinstance(e.get("message"), dict) and e["message"].get("model"):
                self.model = str(e["message"]["model"])[:120]
            if e.get("type") == "result":
                self.failure = str(e.get("result") or e.get("subtype")) if e.get("is_error") else None
                self.answer = e.get("result")
                used = e.get("modelUsage") or {}
                if isinstance(used, dict) and len(used) == 1:
                    self.model = next(iter(used))
        elif (e.get("event") or e.get("type")) == "result":
            result = e.get("result") or {}
            if not isinstance(result, dict):
                return
            self.failure = None if result.get("status") == "SUCCESS" else str(result.get("error"))
            self.answer = result.get("response")
            self.session = result.get("conversation_id") or result.get("session_id") or result.get("id")
            self.usage(result)

    def result(self):
        failure = self.failure or self.line_open and self.line_open.error
        if failure:
            raise runner.RunError(config.redact(failure)[:500])
        return self.answer.strip() if isinstance(self.answer, str) else ""

    def event(self, e):
        kind, item, step, message = e.get("type") or e.get("event"), e.get("item"), e.get("step_update"), e.get("message")
        if kind == "text.delta":  # Codex, word by word
            self.write(e.get("key"), e.get("text"))
        elif kind == "stream_event":  # Claude Code, word by word. A helper it started has a parent, and its text isn't the answer.
            piece = e.get("event") if isinstance(e.get("event"), dict) else {}
            if piece.get("type") == "content_block_delta" and isinstance(piece.get("delta"), dict) and not e.get("parent_tool_use_id"):
                self.write(piece.get("index"), piece["delta"].get("text"))
        elif isinstance(item, dict):  # Codex
            what = str(item.get("type") or "")
            if what == "agent_message":
                if item.get("text"):
                    self.say(str(item["text"]))
            elif what in ("command_execution", "mcp_tool_call", "file_change", "web_search"):
                name = str(item.get("tool") or what)
                if kind == "item.completed":  # A file change doesn't say what changed, so it is never taken for a repeat.
                    self.end(name, item.get("command") or item.get("arguments") or item.get("query"),
                             [item.get(k) for k in ("aggregated_output", "exit_code", "result", "error")])
                else:
                    self.begin(name)
        elif kind == "step_update" and isinstance(step, dict):  # Antigravity
            if step.get("step_type") == "tool":
                info = step.get("tool_info") if isinstance(step.get("tool_info"), dict) else {}
                name = str(step.get("tool_name") or info.get("name") or "tool")
                if step.get("state") == "DONE":
                    self.end(name, info.get("parameters"), [info.get("output"), info.get("error")])
                else:
                    self.begin(name)
            else:
                self.state = "working"
                if step.get("step_type") == "agent_response" and (step.get("state") != "DONE" or step.get("text_delta") != self.draft[1]):
                    self.write(step.get("step_index"), step.get("text_delta"))
        elif isinstance(message, dict) and isinstance(message.get("content"), list):  # Claude Code
            for block in message["content"]:
                if not isinstance(block, dict):
                    continue
                if block.get("type") == "tool_use":
                    name = str(block.get("name") or "tool")
                    self.open[block.get("id")] = name, block.get("input")
                    self.begin(name)
                elif block.get("type") == "tool_result" and block.get("tool_use_id") in self.open:
                    self.end(*self.open.pop(block["tool_use_id"]), block.get("content"))
                    self.state = "working"
                elif block.get("type") == "text" and kind == "assistant":
                    self.say(str(block.get("text") or ""), not e.get("parent_tool_use_id"))
        elif kind in ("tool_call", "tool_use"):
            self.begin(str(e.get("name") or "tool"))


def stream(member, args, stdin):
    """Only change the standard invocations. A custom output contract is authoritative."""
    if not member.get("_watch") or member["output"] != "text" or not stdin:
        return "", args, stdin
    tool = models.tool(member)
    if tool == "codex" and args[1:2] == ["exec"] and not set(args).intersection({"--json", "--jsonl", "-o", "--output-last-message"}):
        return tool, [*args[:2], "--json", *args[2:]], stdin
    if tool == "claude" and "-p" in args and "--output-format" in args:
        n = args.index("--output-format")+1
        if args[n:n+1] == ["text"]:
            return tool, [*args[:n],"stream-json","--verbose",*args[n+1:]], stdin
    if tool == "agy" and len(args) > 1 and Path(args[1]) == config.ROOT / "adapters" / "ask_agy.py":
        executable = config.program("agy")
        if executable:
            body = json.dumps(dict(event="user", message=dict(content=stdin.decode()))) + "\n"
            return tool, [executable, *args[2:], "--input-format", "stream-json", "--output-format", "stream-json"], body.encode()
    return "", args, stdin


def unpack(watch, tool, text):
    """The answer in a whole stream at once."""
    watch.reset(tool=tool)
    for line in text.splitlines():
        try:
            e = json.loads(line)
        except (ValueError, RecursionError):
            continue
        if isinstance(e, dict):
            watch.take(tool, e)
    return watch.result()
