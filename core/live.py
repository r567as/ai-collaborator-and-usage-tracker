"""Keeps the line to a program open while it works, so the hub can add a message without interrupting it.

Claude Code reads such a message between two tool calls (--input-format stream-json). Codex takes it through turn/steer of
its app-server. Other programs find it in a file, see note() in pace.py. If a program doesn't offer this, the normal command runs."""
import json

from . import models

START = 60  # Seconds for the program to accept the task


class Unsupported(Exception):
    """The line didn't open, and nothing was sent to a model."""


def open_line(member, args, prompt):
    """(line, args) for the standard commands of Claude Code and Codex, or (None, args). A command the user changed stays as it is."""
    if member["output"] != "text" or member.get("_api"):  # The route for APIs was tested with its own command.
        return None, args
    tool = models.tool(member)
    if tool == "claude" and "-p" in args and "--input-format" not in args and "--output-format" in args:
        n = args.index("--output-format") + 1
        if args[n:n + 1] == ["text"]:
            return Claude(prompt), [*args[:n], "stream-json", "--verbose", "--include-partial-messages", "--input-format", "stream-json", *args[n + 1:]]
    if tool == "codex" and args[1:2] == ["exec"] and (found := codex_options(args[2:])):
        config, thread = found
        return Codex(prompt, thread), [args[0], "app-server", *config]
    return None, args


def codex_options(args):
    """The options of codex exec as a new thread. None if one of them isn't known here."""
    config, thread, rest = [], dict(approvalPolicy="never", ephemeral=False), list(args)
    if not rest or rest.pop() != "-":
        return None
    while rest:
        name, _, value = rest.pop(0).partition("=")
        if name == "--skip-git-repo-check":
            continue
        if name == "--ephemeral":
            thread["ephemeral"] = True
        elif name == "--approve-for-me":
            thread.update(sandbox="workspace-write", approvalPolicy="on-request", approvalsReviewer="auto_review")
        elif name in ("-c", "--config", "-s", "--sandbox", "-m", "--model", "--effort"):
            if not value:
                if not rest:
                    return None
                value = rest.pop(0)
            if name in ("-c", "--config"):
                config += ["-c", value]
            elif name == "--effort":  # The app server takes it as a setting only.
                config += ["-c", f"model_reasoning_effort={json.dumps(value)}"]
            else:
                thread["sandbox" if name in ("-s", "--sandbox") else "model"] = value
        else:
            return None
    # Without a sandbox in the command, the user's own Codex settings decide. Codex exec does the same.
    return config, thread


class Claude:
    tool = "claude"

    def __init__(self, prompt):
        self.prompt, self.started, self.over, self.error = prompt, False, False, None

    def message(self, text):
        return dict(type="user", message=dict(role="user", content=text))

    def first(self):
        return [self.message(self.prompt)]

    def event(self, e):
        """Read one event. Returns (events for the page, messages to send)."""
        self.started = True
        self.over = self.over or e.get("type") == "result"
        return [e], []

    def say(self, text):
        return None if self.over else self.message(text)


class Codex:
    tool = "codex"
    KINDS = dict(agentMessage="agent_message", commandExecution="command_execution", mcpToolCall="mcp_tool_call", fileChange="file_change", webSearch="web_search")

    def __init__(self, prompt, thread):
        self.prompt, self.options = prompt, thread
        self.started, self.over, self.error, self.thread, self.turn, self.count = False, False, None, None, None, 3

    def first(self):
        return [dict(id=1, method="initialize", params=dict(clientInfo=dict(name="ai_hub", title="AI Collaborator", version="1.0")))]

    def input(self, text):
        return [dict(type="text", text=text)]

    def event(self, e):
        kind, data = e.get("method"), e.get("params") if isinstance(e.get("params"), dict) else {}
        if "id" in e and kind:  # Codex asks for something. Nobody is there to allow more than the sandbox does.
            if kind.endswith("requestApproval") and "permissions" not in kind:
                return [], [dict(id=e["id"], result=dict(decision="decline"))]
            if kind in ("execCommandApproval", "applyPatchApproval"):
                return [], [dict(id=e["id"], result=dict(decision="denied"))]
            return [], [dict(id=e["id"], error=dict(code=-32601, message="Not available here"))]
        if "id" in e:
            return self.reply(e)
        if self.thread and data.get("threadId", self.thread) != self.thread:
            return [], []  # A helper that Codex started itself
        item = data.get("item")
        if kind in ("item/started", "item/completed") and isinstance(item, dict):
            row = {k: item[k] for k in ("text", "command", "tool", "arguments", "query", "result", "error") if k in item}
            row.update(type=self.KINDS.get(item.get("type"), ""), aggregated_output=item.get("aggregatedOutput"), exit_code=item.get("exitCode"))
            return [dict(type=kind.replace("/", "."), item=row)], []
        if kind == "item/agentMessage/delta":
            return [dict(type="text.delta", key=data.get("itemId"), text=data.get("delta"))], []
        if kind == "turn/started":
            self.started, self.turn = True, (data.get("turn") or {}).get("id") or self.turn
        elif kind == "thread/tokenUsage/updated":
            total = (data.get("tokenUsage") or {}).get("total") or {}
            names = dict(inputTokens="input_tokens", cachedInputTokens="cached_input_tokens", outputTokens="output_tokens", totalTokens="total_tokens")
            return [dict(usage={new: total[old] for old, new in names.items() if old in total})], []
        elif kind == "turn/completed":
            turn = data.get("turn") or {}
            if turn.get("status") != "completed":
                self.error = str((turn.get("error") or {}).get("message") or "Codex stopped before it was done")
            self.over = True
        return [], []

    def reply(self, e):
        number, data = e["id"], e.get("result")
        if "error" in e or not isinstance(data, dict):
            if number in (1, 2, 3) and not self.started:
                raise Unsupported
            return [], []  # The turn had just ended, so the message came too late.
        if number == 1:
            return [], [dict(method="initialized"), dict(id=2, method="thread/start", params=self.options)]
        if number == 2:
            # The program already runs in the right folder. Naming it here could make Codex trust the folder for good.
            self.thread = (data.get("thread") or {}).get("id")
            if not self.thread:
                raise Unsupported
            return [dict(type="thread.started", thread_id=self.thread, model=data.get("model"))], [
                dict(id=3, method="turn/start", params=dict(threadId=self.thread, input=self.input(self.prompt)))]
        if number == 3:
            self.started, self.turn = True, (data.get("turn") or {}).get("id") or self.turn
        return [], []

    def say(self, text):
        if self.over or not self.turn:
            return None
        self.count += 1
        return dict(id=self.count, method="turn/steer", params=dict(threadId=self.thread, expectedTurnId=self.turn, input=self.input(text)))
