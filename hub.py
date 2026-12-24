"""AI Collaborator and Usage Tracker: one local page for the AI assistants you already use.

python hub.py                    start the hub and open its window. Ctrl+C closes it
python hub.py start --app        the same, but closing the window closes the hub
python hub.py doctor             see what is installed. Sends nothing
python hub.py options <program>  show a program's own help, for example: options codex exec
python hub.py status             see what is connected and what is still missing
python hub.py check --codex <id> preview the optional Codex tool route for an API. Add --yes for a paid test
python hub.py check --yes [id]   send one short test message to each assistant that isn't connected yet (or to one)
python hub.py check --yes --edit <id>   test changing a file in a throwaway folder
python hub.py models [id]        ask the assistants which models and efforts they offer. Sends nothing to a model
python hub.py quota [id]         read remaining usage once
python hub.py notify-test <name> send a test notice
python hub.py ask <id> "task"    give a task to an assistant through the running hub. Use - to read a private or long task from standard input
python hub.py memory             show the memory that goes with every task. Add "text" to replace it, or - to read the text from standard input
python hub.py popup on           turn on pop-ups on this computer. off turns them off, test shows one
python hub.py browser            see whether the shared browser can be used. on and off turn it on and off, open lets the user sign in
python hub.py stop               close the running hub
"""
import argparse
import json
import os
from pathlib import Path
import subprocess
import sys
import threading
import time
import urllib.error
import urllib.request
import uuid
import webbrowser

if sys.version_info < (3, 10):
    sys.exit("AI Collaborator needs Python 3.10 or newer")

from core import access, browsing, check, codex_route, config, lock, models, notify, popup, quota, runner, window, words

KNOWN = {"claude": "Claude Code", "codex": "Codex CLI", "agy": "Antigravity CLI", "gemini": "Gemini CLI", "copilot": "GitHub Copilot CLI",
         "opencode": "OpenCode", "aider": "Aider", "goose": "Goose", "ollama": "Ollama (local models)", "lms": "LM Studio (local models)"}


def show(data):
    print(json.dumps(data, indent=2, ensure_ascii=False))


def status():
    members, problems = config.members()
    saved, rows, lists = check.passed(), [], models.saved()
    for m in members:
        _, now = codex_route.resolve(m, saved, lists)
        rows.append(dict(id=m["id"], name=m["name"], kind=m["kind"], connected=now["connected"], can_edit=now["can_edit"],
                         error=now["error"], quota=m.get("quota") or "not asked yet"))
        if now.get("changed"):
            rows[-1]["locked_because"] = "its connection settings changed after the last test"
        if "route" in now:
            rows[-1]["route"] = now["route"]
        if m.get("key_env"):
            rows[-1]["key"] = f"{m['key_env']}: {config.key_place(m['key_env'])}"
    todo = []
    if not members and not problems:
        todo.append("Create local/members.json. See AGENTS.md")
    todo += [f"Help the user add the key for {r['id']} to local/.env. {r['key']}" for r in rows if r.get("key", "set").endswith(("not set", "empty in local/.env"))]
    for row in rows:
        if not row["connected"]:
            route = row.get("route", {})
            option = "--codex " if route.get("active") and route.get("direct") else ""
            todo.append(f"Run: python hub.py check {option}--yes {row['id']}")
    todo += [f"Ask the user if they want to see the remaining usage of {r['id']}. See docs/QUOTA.md" for r in rows if r["quota"] == "not asked yet"]
    return dict(unlocked=any(r["connected"] for r in rows), members=rows, problems=problems, still_to_do=todo)


def call(path, data=None):
    found = access.find()
    if not found:
        sys.exit("The hub isn't running. Start it with: python hub.py")
    request = urllib.request.Request(found[0] + path, None if data is None else json.dumps(data).encode(),
                                     {"X-AI-Hub": found[1], "Content-Type": "application/json"})
    try:
        with access.opener().open(request, timeout=60) as reply:
            return json.loads(reply.read())
    except urllib.error.HTTPError as exc:
        with exc:
            problem = json.loads(exc.read())
        message = problem.get("error", f"HTTP {exc.code}")
        challenge = problem.get("folderCheck", {}).get("challenge")
        if challenge and sys.stdin.isatty() and data and not data.get("folder_approval"):
            print(message, file=sys.stderr)
            if input("Continue just this once? Permissions stay unchanged and usage may be billed. [y/N] ").strip().lower() in ("y", "yes"):
                return call(path, dict(data, folder_approval=challenge))
            sys.exit("Cancelled")
        sys.exit(message)
    except OSError:
        sys.exit("The hub stopped answering")


def options(args):
    """Show a program's own help, so its options can be checked without typing its full path."""
    exe = config.program(args.id) if args.id in KNOWN else None
    if not exe:
        sys.exit("Not found. Run: python hub.py doctor")
    if any(not x.isalpha() for x in args.sub):
        sys.exit("Only the names of subcommands can follow")
    try:
        done = subprocess.run([exe, *args.sub, "--help"], stdin=subprocess.DEVNULL, capture_output=True, timeout=30)
    except (OSError, subprocess.SubprocessError) as exc:
        sys.exit(f"{args.id} --help didn't work: {exc}")
    print((done.stdout or done.stderr).decode("utf8", "replace"))


def ask(args):
    if os.environ.get("AI_HUB_TASK"):
        sys.exit("You are already working on a hub task. Finish it yourself instead of starting another one")
    if args.steps is not None and (not args.reviewer or not 1 <= args.steps <= 100):
        sys.exit("--steps needs --reviewer and a number from 1 to 100")
    text = sys.stdin.buffer.read().decode("utf-8-sig") if args.task == "-" else args.task
    task = call("/api/tasks", dict(request_id=uuid.uuid4().hex, text=text, members=[args.id] + ([args.reviewer] if args.reviewer else []),
                                   mode="review" if args.reviewer else "solo", folder=args.folder or "", edit=args.edit,
                                   models={args.id: args.model} if args.model else {}, efforts={args.id: args.effort} if args.effort else {},
                                   **(dict(milestones=True, rounds=args.steps) if args.steps else {})))["id"]
    print("Task", task, file=sys.stderr)
    told = False
    while (row := call("/api/tasks/" + task))["status"] == "running":
        if row.get("pending") and not told:
            told = True
            print("The assistant has a question. The user answers it on the page", file=sys.stderr)
        time.sleep(1)
    answers = [m for m in row["messages"] if m["role"] == "answer" and m["status"] == "done"]
    if answers:
        print(answers[-1]["text"])
    if row["status"] != "done":
        report = [m["text"] for m in row["messages"] if m["role"] == "review" and m["status"] == "done"] if row.get("outcome") else []
        sys.exit("\n\n".join([row["note"] or row["status"], *report[-1:]]))


def memory(args):
    """Show or replace what the user wants in every task. It works before the first assistant is connected, too."""
    if args.text is not None and os.environ.get("AI_HUB_TASK"):
        sys.exit("Only the user changes the memory. Tell them what you would add")
    text = sys.stdin.buffer.read().decode("utf-8-sig") if args.text == "-" else args.text
    if text is not None:
        text = "\n".join(text.splitlines())  # A pipe on Windows adds its own line ends.
    from core import engine, notes
    if access.find():
        now = call("/api/memory")
        if text is not None:
            now = call("/api/memory", dict(value=dict(on=now["value"]["on"], text=text), after=now["id"]))
        value = now["value"]
    else:
        from core.store import Store
        db = Store()
        try:
            old = db.note(engine.ALL, "memory")
            value = notes.load(old, "memory")
            if text is not None:
                try:
                    body = notes.check("memory", dict(on=value["on"], text=text))
                except ValueError as exc:
                    sys.exit(str(exc))
                if not db.add_note(engine.ALL, "memory", "user", body, after=old["id"] if old else 0):
                    sys.exit("The memory changed in the meantime. Look at it again first")
                value = json.loads(body)
        finally:
            db.close()
    show(dict(sent_with_every_task=value["on"], text=value["text"], limit=notes.LIMITS["memory"]))


def shared_browser(args):
    if args.do_what:
        if os.environ.get("AI_HUB_TASK"):
            sys.exit("Only the user decides about the shared browser")
        from core import engine
        try:
            if access.find():
                call("/api/browser", dict(action=args.do_what))
            else:
                with lock.FileLock("hub.lock"):  # A hub that is starting, closing or busy may be using the browser.
                    browsing.change(dict(action=args.do_what))
        except lock.Busy:
            sys.exit("The hub is running but didn't answer. Wait a moment, then try again")
        except (engine.Refused, runner.RunError) as exc:
            sys.exit(str(exc))
    node = config.program("node")
    try:
        found = subprocess.run([node, "--version"], stdin=subprocess.DEVNULL, capture_output=True, text=True, timeout=15).stdout.strip() if node else ""
    except (OSError, subprocess.SubprocessError):
        found = ""
    show(dict(on=config.settings()["browser"], missing=browsing.missing(), node=found or "not found", needs_node="20 or newer",
              install=f'npm install --prefix "{browsing.profile().parent}" --ignore-scripts --no-audit --no-fund @playwright/mcp@{browsing.VERSION}'))


def show_page(address, ticket):
    """True if the hub has its own window, False if it opened in the normal browser."""
    page = access.doorway(f"{address}/#open={ticket}")
    if window.open_window(page):
        return True
    webbrowser.open(page)
    return False


def open_server(port, only=False):
    """The hub on this port, or on one of the next ones if another program has it. only: the user named the port."""
    from core.server import PortTaken, Server
    for number in range(port, port + 1 if only else min(port + 20, 65536)):
        try:
            return Server(number)
        except PortTaken as exc:
            error = exc
            if number == port and access.find():  # It is this hub that has the port.
                break
    raise error


def start(args):
    from core.server import PortTaken
    if args.port is not None and not 1024 <= args.port <= 65535:
        sys.exit("--port must be 1024 to 65535")
    port = args.port or config.settings()["port"]
    try:
        server = open_server(port, bool(args.port))
        address = f"http://127.0.0.1:{server.server_port}"
    except (OSError, lock.Busy) as exc:
        found = access.find()
        if not found:
            window.message(words.say("busy") if isinstance(exc, lock.Busy) else words.say("port", port) if isinstance(exc, PortTaken) else str(exc))
            sys.exit(1)
        address = found[0]
        if not args.no_browser:
            show_page(address, call("/api/ticket", {})["ticket"])
        print(f"AI Collaborator is already running at {address}")
        return
    threading.Thread(target=server.hub.tracker.loop, daemon=True).start()
    print(f"AI Collaborator is running at {address}\n" + ("" if server.hub.engine.ready() else "It is locked until an assistant passes the check. See AGENTS.md\n")
          + ("Close the window to close it" if args.app else "Press Ctrl+C to close it"), flush=True)
    server.hub.show = lambda: show_page(address, server.access.ticket())
    shown = False if args.no_browser else server.hub.show()
    if args.app:
        if shown:
            threading.Thread(target=follow, args=(server,), daemon=True).start()
        else:
            threading.Thread(target=window.message, args=(words.say("browser", address),), daemon=True).start()
    try:
        server.serve_forever()
    except KeyboardInterrupt:
        print("Closing")
    finally:
        server.close()


def follow(server):
    """The window is closed, so the hub closes too. A task that is still running is finished first."""
    while True:
        window.wait_until_closed()
        while server.hub.engine.busy() or notify.busy() or popup.fresh():  # Each notice has a time limit of its own.
            time.sleep(0.5)
        if not window.is_open() and not server.hub.engine.busy() and not notify.busy():  # It may have been opened again, or a new task has started.
            break
    server.shutdown()


def main():
    for stream in (sys.stdout, sys.stderr):
        if stream:
            stream.reconfigure(encoding="utf-8", errors="replace")
    parser = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    sub = parser.add_subparsers(dest="do")
    for name in ("start", "doctor", "options", "key", "status", "check", "models", "quota", "popup", "browser", "notify-test", "ask", "memory", "stop"):
        p = sub.add_parser(name)
        if name == "start":
            p.add_argument("--port", type=int)
            p.add_argument("--no-browser", action="store_true")
            p.add_argument("--app", action="store_true", help="close the hub when its window is closed")
        elif name == "check":
            p.add_argument("id", nargs="?")
            p.add_argument("--codex", action="store_true", help="verify the optional Codex tool route for one Responses API member")
            p.add_argument("--yes", action="store_true", help="the user agreed to send test messages")
            p.add_argument("--edit", action="store_true")
        elif name in ("quota", "models"):
            p.add_argument("id", nargs="?")
        elif name == "options":
            p.add_argument("id")
            p.add_argument("sub", nargs="*")
        elif name == "key":
            p.add_argument("names", nargs="+", metavar="NAME", help="the name of a variable, never the key itself")
        elif name == "notify-test":
            p.add_argument("name")
        elif name == "popup":
            p.add_argument("do_what", choices=("on", "off", "test"), help="pop-ups on this computer. The kinds of notices are on the page")
        elif name == "browser":
            p.add_argument("do_what", nargs="?", choices=("on", "off", "open"), help="the user decides about it, and signs in without help")
        elif name == "memory":
            p.add_argument("text", nargs="?", help="the new text, or - to read it from standard input. It replaces the old one, which stays on the page as an older version")
        elif name == "ask":
            p.add_argument("id")
            p.add_argument("task")
            p.add_argument("--reviewer")
            p.add_argument("--folder")
            p.add_argument("--model")
            p.add_argument("--effort")
            p.add_argument("--steps", type=int, metavar="ROUNDS", help="with --reviewer: work step by step, at most this many rounds")
            p.add_argument("--edit", action="store_true")
    args = parser.parse_args(sys.argv[1:] or ["start"])
    if args.do == "start":
        return start(args)
    if args.do == "doctor":
        found = {k: dict(name=KNOWN[k], path=config.program(k), use_as_command=k) for k in KNOWN}
        return show(dict(python=sys.version.split()[0], found={k: v for k, v in found.items() if v["path"]},
                         not_found=[k for k, v in found.items() if not v["path"]], private_folder=str(config.LOCAL)))
    if args.do == "options":
        return options(args)
    if args.do == "key":
        if any(config.SECRET.search(x) or not config.ENV_NAME.fullmatch(x) for x in args.names):
            sys.exit("Give the name of a variable, such as EXAMPLE_API_KEY, never the key itself")
        for name in args.names:
            print(f"{name}: {config.key_place(name)}")
        return
    if args.do == "status":
        return show(status())
    if args.do == "ask":
        return ask(args)
    if args.do == "memory":
        return memory(args)
    if args.do == "stop":
        call("/api/shutdown", {})
        return print("The hub is closing")
    if args.do == "popup":
        try:
            error = popup.test(False) if args.do_what == "test" else popup.change(dict(on=args.do_what == "on"))
        except config.ConfigError as exc:
            error = str(exc)
        return sys.exit(error) if error else print("Sent. Ask the user whether they saw it. If not, see \"If a pop-up doesn't appear\" in AGENTS.md" if args.do_what == "test" else f"Pop-ups are {args.do_what}")
    if args.do == "browser":
        return shared_browser(args)
    if args.do == "notify-test":
        try:
            row = notify.one(args.name)
        except config.ConfigError as exc:
            sys.exit(str(exc))
        error = notify.send(row, dict(event="test", title="AI Collaborator", text=words.say("test"), url="")) if row else "No such channel"
        return sys.exit(error) if error else print("Sent. Ask the user whether it arrived")
    members, problems = config.members()
    for problem in problems:
        print("Problem:", problem, file=sys.stderr)
    chosen = [m for m in members if not args.id or m["id"] == args.id]
    if not chosen:
        sys.exit("No such assistant in local/members.json")
    if args.do == "models":
        saved = check.passed()  # Without a name, only connections that passed the check are asked.
        chosen = [m for m in chosen if args.id or models.tool(m) and check.state(m, saved)["connected"]]
        found = models.refresh_all(chosen)
        for m in chosen:
            if found[m["id"]].get("error"):
                print(f"{m['id']}: {found[m['id']]['error']}", file=sys.stderr)
        show({m["id"]: {k or "(its own default)": v["efforts"] for k, v in models.choices(m).items()} for m in chosen})
        sys.exit(1 if any(x.get("error") for x in found.values()) else 0)
    if args.do == "quota":
        from core.store import Store
        db = Store()
        try:
            paused = db.disabled()
        finally:
            db.close()
        for m in chosen:
            if m["id"] in paused:
                print(m["id"] + ": disabled")
                continue
            if "command" in (m.get("quota") or {}):
                try:
                    rows, as_of = quota.read(m)
                    show(dict(id=m["id"], rows=rows, as_of=as_of))
                except runner.RunError as exc:
                    problems.append(m["id"])
                    print(f"{m['id']}: {exc}", file=sys.stderr)
            else:
                state = m.get("quota") or {}
                print(f"{m['id']}: {'the user does not want this read' if 'skip' in state else state.get('unsupported', 'not set up. See docs/QUOTA.md')}")
        sys.exit(1 if problems else 0)
    if args.codex:
        if not args.id or chosen[0]["kind"] != "api":
            sys.exit("Name one API member for --codex")
        if not check.state(chosen[0])["connected"]:
            sys.exit(f"Check the direct API first with python hub.py check --yes {args.id}")
        chosen = [codex_route.build(chosen[0])]
        if not args.yes:
            print(f"{args.id} via Codex CLI, model {chosen[0]['models'][0]}. It needs a Responses API with tool calling.")
            print("Nothing was sent. With the user's yes, add --yes for the paid check. Pick the route on the page under Models and usage > Defaults.")
            return
    if args.edit and not args.id:
        sys.exit("Name one assistant, for example: python hub.py check --yes --edit codex")
    if not args.id:  # A connection that works needs no second test, which would use the plan again.
        saved = check.passed()
        working = [m for m in chosen if check.state(m, saved)["connected"]]
        if working:
            print("Already connected: " + ", ".join(m["id"] for m in working) + ". To test one again, add its id")
        chosen = [m for m in chosen if m not in working]
        if not chosen:
            return
    if not args.yes:
        sys.exit("This sends one short message to: " + ", ".join(m["name"] for m in chosen)
                 + ". It uses their plan or costs a little on a paid API. Ask the user, then add --yes")
    failed = False
    for m in chosen:
        passed, message = check.check(m, args.edit)
        failed |= not passed
        print(f"{'PASS' if passed else 'FAIL'}  {m['name']}: {message}")
    if args.codex and not failed:
        print("The user can now pick Coding API under Models and usage > Defaults. The standard API stays available.")
    print("The hub is unlocked. Start it with: python hub.py" if status()["unlocked"] else "The hub is still locked")
    sys.exit(1 if failed else 0)


if __name__ == "__main__":
    try:
        main()
    except config.ConfigError as problem:
        sys.exit(str(problem))
