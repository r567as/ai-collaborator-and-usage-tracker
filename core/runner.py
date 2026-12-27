"""Runs one assistant once: a program on this computer, or an API the user configured."""
import http.client
import json
import re
import socket
import ssl
import threading
import time
import urllib.error
from urllib.parse import urlsplit
import urllib.request

from . import config, processes, web_access

ANSI = re.compile(r"\x1b\[[0-?]*[ -/]*[@-~]|\x1b\][^\x07\x1b]*(?:\x07|\x1b\\)")
OUTPUT_LIMIT = 4 * 1024 * 1024
LINGER = 120  # Seconds a program may take to end after its answer
# What the user gave to Codex stays with Codex when it only runs an API of another provider: its memory of the user, connectors such as mail,
# hooks and control of the computer. The connectors alone can add 400,000 characters to every request. Set with -c, because a Codex that
# doesn't know a name ignores it there. The name of the plugin takes no quotes.
CODEX_ONLY = [f"features.{x}=false" for x in ("memories", "apps", "hooks", "computer_use", "browser_use", "browser_use_external")]
CODEX_ONLY.append("plugins.unified-computer-use@openai-bundled.enabled=false")
ARGUMENT_LIMIT = 24000  # Windows refuses a command line over about 32,000 characters.


class RunError(Exception):
    """Safe to show to the person using the hub."""


class Stopped(RunError):
    pass


class Paused(Exception):
    """The step stops here, and the user decides how it goes on."""


class NotReady(RunError):
    """Something in the connection has to change first, so trying again is no use."""


def execute(args, cwd, env, stdin=None, timeout=60, stop=None, limit=OUTPUT_LIMIT, done=None, watch=None):
    """Run a program without a shell. Returns (exit code, stdout, stderr).
    With done, its input stays open and it is ended as soon as a line with these bytes came out.
    With watch, pace.py decides how long it may take, and the hub may add messages while it works."""
    env = {"PYTHONIOENCODING": "utf-8", **env}  # Python scripts on Windows would otherwise answer in an old encoding.
    try:
        group = processes.Group(args, cwd=cwd, env=env, stdout=processes.PIPE, stderr=processes.PIPE,
                                stdin=processes.PIPE if stdin is not None or watch and watch.line_open else processes.DEVNULL)
    except OSError as exc:
        raise NotReady(f"The program could not start: {exc.strerror or exc}") from None
    proc = group.proc
    kept, too_big, refused = {"out": bytearray(), "err": bytearray()}, threading.Event(), threading.Event()

    def read(pipe, name):
        with pipe:
            while chunk := pipe.read1(65536):
                kept[name] += chunk
                if watch and name == "out":
                    try:
                        watch.feed(chunk)
                    except live.Unsupported:
                        refused.set()
                        return
                elif watch:
                    watch.last = time.time()  # Progress on the error output is a sign of life too.
                if name == "err" or watch and watch.streams:  # The answer is taken from the stream as it comes.
                    del kept[name][:-20000]
                elif len(kept[name]) > limit:
                    too_big.set()
                    return

    def talk():
        try:
            with proc.stdin:
                while (part := watch.outbox.get()) is not None:
                    proc.stdin.write(part)
                    proc.stdin.flush()
        except (OSError, ValueError):
            pass

    def feed():
        try:
            if done:
                proc.stdin.write(stdin)
                proc.stdin.flush()
                return
            with proc.stdin:
                proc.stdin.write(stdin)
        except (OSError, ValueError):
            pass  # The program ended without reading everything. Its exit code tells the story.

    jobs = [threading.Thread(target=read, args=(proc.stdout, "out"), daemon=True),
            threading.Thread(target=read, args=(proc.stderr, "err"), daemon=True)]
    line = watch.line_open if watch else None
    if line:
        for message in line.first():
            watch.send(message)
        jobs.append(threading.Thread(target=talk, daemon=True))
    elif stdin is not None:
        jobs.append(threading.Thread(target=feed, daemon=True))
    for job in jobs:
        job.start()
    begin, over, cut = time.monotonic(), None, False
    try:
        while proc.poll() is None:
            if stop is not None and stop.is_set():
                raise Stopped("Stopped")
            if too_big.is_set() or watch and watch.too_long:
                raise RunError("The answer was too long")
            if refused.is_set() or line and not line.started and time.monotonic() - begin > live.START:
                raise live.Unsupported
            if watch and watch.over:
                over = over or time.monotonic()
                if time.time() - watch.last > LINGER or time.monotonic() - over > pace.GRACE:
                    cut = True  # The answer is there, and the program only forgot to end.
                    break
            if watch and watch.stuck:
                from . import activity
                raise activity.Stuck()
            if watch and watch.pace:
                if not watch.over:
                    watch.pace.tick(watch)
            elif time.monotonic() - begin > timeout:
                raise RunError(f"No answer after {timeout} seconds")
            if done and done in kept["out"].replace(b" ", b"") and kept["out"].endswith(b"\n"):
                break
            time.sleep(.05)
        group.end()  # Whatever it left running would keep writing into the answer.
        for job in jobs[:2]:
            job.join(3)
        if too_big.is_set():
            raise RunError("The answer was too long")
        if watch:
            watch.close()
        if line and not line.started:
            raise live.Unsupported
    finally:
        group.end()
        if line:
            watch.outbox.put(None)
        if done:
            try:
                proc.stdin.close()
            except OSError:
                pass
    return 0 if cut or line and line.over else proc.returncode, bytes(kept["out"]), bytes(kept["err"])


def clean(data):
    return ANSI.sub("", data.decode("utf8", "replace")).replace("\r\n", "\n").strip()


def arguments(member, prompt, folder, access, model, effort=""):
    """Fill in the command. Returns (args, stdin)."""
    if access == "edit" and "edit" not in member["access"]:
        raise NotReady(f"{member['name']} isn't set up to change files")
    model = pick(member, model, effort)
    args = []
    for part in config.expand(member["command"]):
        if part == "{access}":
            args += config.expand(member["access"].get(access, []))
        elif part == "{model}":
            args += models.arguments(member, model, effort)
        else:
            args.append(part)
    if member.get("_api") and args[1:2] == ["exec"]:  # Not part of the saved command, so connections that passed their check stay valid.
        args[2:2] = [x for setting in CODEX_ONLY for x in ("-c", setting)]
    # Task runs have a watch. The connection check must use the saved command unchanged.
    if member.get("_watch"):
        tool = models.tool(member)
        args = web_access.command(tool, args, access)
        if tool == "claude" and member.get("_attachment_dir") and ("-p" in args or "--print" in args):
            args[1:1] = ["--add-dir", member["_attachment_dir"]]
        if member.get("_shared_browser"):
            args = browsing.connect(member, args, member["_shared_browser"])
    exe = config.program(args[0])
    if not exe:
        raise NotReady(f"{member['name']}: the program {args[0]} was not found")
    placed = any(mark in x for x in args for mark in ("{prompt}", "{folder}"))
    if placed and exe.lower().endswith((".cmd", ".bat")):
        # cmd.exe would read special characters in the text as commands.
        raise NotReady(f"{member['name']}: a .cmd program must get the task through standard input, not an argument")
    in_args = "{prompt}" in args
    if in_args and len(prompt) > ARGUMENT_LIMIT:
        raise NotReady(f"The task and its history are too long for {member['name']}, which takes them as an argument")
    # Fill the prompt last and only as a whole argument, so its text is never expanded again.
    args = [prompt if x == "{prompt}" else x.replace("{folder}", str(folder)) for x in args]
    return [exe, *args[1:]], None if in_args else prompt.encode("utf8")


def pick(member, model, effort):
    model = model or next(iter(member["models"]), "")
    if not models.valid(member, model, effort):
        raise NotReady(f"{member['name']} has no model called {model}" + (f" with the effort {effort}" if effort else ""))
    return model


def environment(member):
    removed = set(map(config.env_name, member["env_remove"]))
    env = {k: v for k, v in config.child_environment(member["env_keep"]).items() if k not in removed}
    # Only the task and its child tools inherit this. Leave the hub window and login helpers alone.
    # A profile of its own for each browser, so several assistants can use one at the same time.
    for name in ("PLAYWRIGHT_MCP_HEADLESS", "PLAYWRIGHT_MCP_ISOLATED") if member.get("_watch") else ():
        if name not in removed:
            env.setdefault(name, "true")
    return dict(env, **{config.env_name(k): v for k, v in member["env"].items()}, AI_HUB_TASK="1")


def run_cli(member, prompt, folder, access="read", model="", stop=None, timeout=None, effort=""):
    if member.get("_read_probe") and access == "read":
        # Only for the optional Codex API check. The random challenge must be read with a tool.
        try:
            (folder / "hub-check.txt").write_text(prompt, encoding="utf8")
        except OSError:
            raise RunError("Could not prepare the temporary tool check") from None
        prompt = ("This is a connection test. Use your file tools to read hub-check.txt in the current "
                  "folder. Follow the test steps there and reply with the requested code.")
    args, stdin = arguments(member, prompt, folder, access, model, effort)
    from . import activity
    watch, protocol, ended = member.get("_watch"), "", None
    if watch and watch.pace:
        line, opened = live.open_line(member, args, prompt) if stdin is not None else (None, args)
        if line:
            watch.reset(line)
            try:
                protocol, ended = line.tool, execute(opened, folder, environment(member), None, stop=stop, watch=watch)
            except live.Unsupported:  # An older version. The normal command still works, and no model has been asked yet.
                watch.reset()
    if ended is None:
        if watch and watch.pace:
            args, stdin = arguments(member, prompt + watch.pace.note(), folder, access, model, effort)
        protocol, args, stdin = activity.stream(member, args, stdin)
        if watch:
            watch.reset(tool=protocol)
        ended = execute(args, folder, environment(member), stdin, timeout or member["timeout"], stop, watch=watch)
    code, out, err = ended
    if protocol and watch.failure:
        watch.result()  # The program's own words say more than its exit code.
    if code:
        detail = config.redact(clean(err or out))[-600:]
        raise RunError(f"{member['name']} stopped with exit code {code}" + (f"\n{detail}" if detail else ""))
    text = clean(out)
    if protocol:
        text = watch.result()
    if member["output"] == "json":
        try:
            value = json.loads(text)
            if watch:
                watch.usage(value)
            for key in member["answer_path"].split("."):
                value = value[int(key)] if isinstance(value, list) else value[key]
        except (ValueError, KeyError, IndexError, TypeError, RecursionError):
            raise RunError(f"{member['name']}: no {member['answer_path']} in its JSON answer") from None
        text = value.strip() if isinstance(value, str) else ""
    if not text:
        raise RunError(f"{member['name']} returned an empty answer")
    return text


class NoRedirect(urllib.request.HTTPRedirectHandler):
    """A redirect could carry the key to another site."""
    def redirect_request(self, *args):
        return None


def no_proxy(address):
    """A model on this computer is reached directly, even if the system uses a proxy."""
    return [urllib.request.ProxyHandler({})] if urlsplit(address).hostname in ("localhost", "127.0.0.1", "::1") else []


class Line:
    """The connection of one API call, so it can be closed from outside."""
    def __init__(self):
        self.lock, self.sock, self.closed = threading.Lock(), None, False

    def handlers(self):
        line = self

        def watched(kind):
            class Connection(kind):
                def connect(self):
                    super().connect()
                    with line.lock:
                        line.sock = self.sock
                        if line.closed:
                            self.sock.close()
                            raise OSError("closed")
            return Connection

        class Plain(urllib.request.HTTPHandler):
            def http_open(self, request):
                return self.do_open(watched(http.client.HTTPConnection), request)

        class Secure(urllib.request.HTTPSHandler):
            def https_open(self, request):
                return self.do_open(watched(http.client.HTTPSConnection), request, context=ssl.create_default_context())
        return Plain, Secure

    def close(self):
        with self.lock:
            self.closed = True
            if self.sock:
                try:
                    self.sock.shutdown(socket.SHUT_RDWR)
                except OSError:
                    pass
                self.sock.close()


def call_api(member, prompt, model, timeout, line, effort=""):
    key = config.secret(member["key_env"]) if member.get("key_env") else ""
    if member.get("key_env") and not key:
        raise NotReady(f"{member['name']}: {member['key_env']} isn't set")
    headers = {"Content-Type": "application/json", "User-Agent": "ai-hub"}
    body = {"model": model, "messages": [{"role": "user", "content": prompt}]}
    if member["style"] == "anthropic-messages":
        path = "/messages"
        headers.update({"anthropic-version": "2023-06-01", **({"x-api-key": key} if key else {})})
        body["max_tokens"] = member["max_tokens"]
        body.update({"output_config": {"effort": effort}} if effort else {})
    else:
        path = "/chat/completions"
        headers.update({"Authorization": f"Bearer {key}"} if key else {})
        body.update({"reasoning_effort": effort} if effort else {})
    options = web_access.api_options(member, model) if member.get("_watch") else {}
    address = member["base_url"].rstrip("/") + path
    try:
        opener = urllib.request.build_opener(NoRedirect, *line.handlers(), *no_proxy(address))
        while True:
            request = urllib.request.Request(address, json.dumps({**body, **options}).encode(), headers, method="POST")
            try:
                with opener.open(request, timeout=timeout) as reply:
                    data = json.loads(reply.read(OUTPUT_LIMIT))
                break
            except urllib.error.HTTPError as exc:
                with exc:
                    detail = config.redact(exc.read(2000).decode("utf8", "replace"), key).strip()
                if not line.closed and web_access.unsupported(exc.code, detail, options):
                    options = {}  # Same member, original request. Never retry a timeout or generation failure.
                    continue
                kind = NotReady if exc.code in (401, 402, 403, 404) else RunError  # A wrong key or model name and an empty account won't change by themselves.
                raise kind(f"{member['name']} answered with HTTP {exc.code}" + (f"\n{detail[:400]}" if detail else "")) from None
        if member.get("_watch"):
            member["_watch"].usage(data)
        if member["style"] == "anthropic-messages":
            message = data
            text = "".join(x.get("text", "") for x in data["content"] if x.get("type") == "text")
        else:
            message = data["choices"][0]["message"]
            text = message["content"]
        if member.get("_watch"):
            member["_watch"].sources = web_access.sources(message)
    except (OSError, ValueError, RecursionError) as exc:
        reason = getattr(exc, "reason", None) or type(exc).__name__
        raise RunError(f"{member['name']} could not be reached: {config.redact(str(reason), key)}") from None
    except (KeyError, IndexError, TypeError, AttributeError):
        raise RunError(f"{member['name']} sent an answer in an unexpected format") from None
    if not isinstance(text, str) or not text.strip():
        raise RunError(f"{member['name']} returned an empty answer")
    return text.strip()


def run_api(member, prompt, model="", stop=None, timeout=None, effort=""):
    model = pick(member, model, effort)
    own = getattr(member.get("_watch"), "pace", None)
    # One request shows nothing until its answer is there, so the limit for a silent program applies.
    box, done, line, limit = {}, threading.Event(), Line(), timeout or (max(pace.QUIET, member["timeout"]) if own else member["timeout"])

    def work():
        try:
            box["text"] = call_api(member, prompt, model, limit, line, effort)
        except RunError as exc:
            box["error"] = exc
        except Exception as exc:  # Without this the waiting task would never end.
            box["error"] = RunError(f"{member['name']} failed: {type(exc).__name__}")
        done.set()

    threading.Thread(target=work, daemon=True).start()
    end = time.monotonic() + limit
    while not done.wait(.1):
        if own:
            own.clock.tick()
        if time.monotonic() > end:  # The provider's own timeout starts again with every byte.
            line.close()
            raise RunError(f"No answer after {limit} seconds. The provider may still finish and bill this request")
        if stop is not None and stop.is_set():
            line.close()
            raise Stopped("Stopped")  # The provider may still finish and bill this request.
    if "error" in box:
        raise box["error"]
    return box["text"]


def run(member, prompt, folder, access="read", model="", stop=None, timeout=None, effort=""):
    if member["kind"] == "api":
        if access == "edit":
            raise RunError(f"{member['name']} is an API and can't change files")
        return run_api(member, prompt, model, stop, timeout, effort)
    return run_cli(member, prompt, folder, access, model, stop, timeout, effort)


from . import browsing, live, models, pace  # noqa: E402  They use execute() and RunError from this file.
