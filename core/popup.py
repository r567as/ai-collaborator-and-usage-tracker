"""Pop-ups from the computer's own notification system. Nothing leaves the computer and nothing has to be installed.

Windows gets them from a small helper, core/toast.py, which also reports a click. macOS and Linux use the command that
comes with the system, where a click does nothing. The settings are in local/settings.json, apart from the chat apps in notify.json."""
import itertools
import json
import os
import re
from pathlib import Path
import shutil
import subprocess
import sys
import threading
import time

from . import config, words

WATCHED = 10  # Seconds. The page asks for news at least every 4 seconds while it is in front.
HELPER = Path(__file__).with_name("toast.py")
ICON = config.ROOT / "web" / "icon.png"
SLOW = 20  # Seconds until a helper that says nothing is ended. Its first pop-up on a slow computer takes a while.
STAY = 120  # Seconds a hub without a window waits for a click on its last pop-up before it closes
KEEP = 100  # Older pop-ups can no longer be clicked. toast.py keeps fewer.
last = dict(error=None, shown=None)
looks, looking_lock = {}, threading.Lock()
clicked = lambda key, raised: None  # The hub puts its own function here.


def looking(page, number, now):
    """A page says whether the user has it in front. Its reports are numbered, because an older one may arrive later."""
    with looking_lock:
        for old in [p for p, (_, at) in looks.items() if time.monotonic() - at > 3600]:
            del looks[old]
        if number > looks.get(page, (0, 0))[0]:
            looks[page] = (number, time.monotonic() if now else time.monotonic() - WATCHED)


def watched():
    with looking_lock:
        return any(time.monotonic() - at < WATCHED for _, at in looks.values())


def problem():
    """Why pop-ups can't work on this computer, or None."""
    if os.name == "nt":
        return None if sys.getwindowsversion().major >= 10 else "Pop-ups need Windows 10 or newer"
    if shutil.which("osascript" if sys.platform == "darwin" else "notify-send"):
        return None
    return "Pop-ups need the program osascript" if sys.platform == "darwin" else "Pop-ups need the program notify-send"


class Helper:
    """Keeps core/toast.py running, so that a click on an older pop-up still works. It ends together with the hub."""
    def __init__(self):
        self.lock, self.process, self.waiting, self.numbers = threading.Lock(), None, {}, itertools.count(1)

    def start(self):
        self.process = subprocess.Popen([sys.executable, "-I", "-B", str(HELPER)], stdin=subprocess.PIPE,
                                        stdout=subprocess.PIPE, stderr=subprocess.DEVNULL, env=config.child_environment([]),
                                        creationflags=getattr(subprocess, "CREATE_NO_WINDOW", 0))
        threading.Thread(target=self.listen, args=(self.process,), daemon=True).start()

    def listen(self, process):
        try:
            for line in process.stdout:
                row = json.loads(line)
                with self.lock:
                    known = self.waiting.get(row["id"])
                if known and row.get("clicked"):
                    try:
                        clicked(known["key"], row["raised"])
                    except Exception:  # One click that fails must not end the others.
                        pass
                elif known:
                    known["error"] = row.get("error")
                    known["told"].set()
        except (ValueError, KeyError, OSError):
            pass
        finally:
            process.kill()  # Without a reader it is of no use. The next pop-up starts a new one.
            process.wait()
            with self.lock:
                if self.process is process:
                    self.process = None  # Nobody writes to it from here on.
                for row in self.waiting.values():
                    if row["process"] is process:  # A new one may already be running.
                        row["told"].set()
            for pipe in (process.stdin, process.stdout):
                try:
                    pipe.close()
                except OSError:
                    pass

    def show(self, key, title, text):
        row = dict(key=key, error="The pop-up did not appear", told=threading.Event(), process=None)
        with self.lock:
            number = next(self.numbers)
            self.waiting[number] = row
            for old in list(self.waiting)[:-KEEP]:
                del self.waiting[old]
            line = dict(id=number, title=title[:200], text=text[:200], image=ICON.as_uri(), profile=str(config.LOCAL / "window"))
            for again in (True, False):
                if not self.process or self.process.poll() is not None:
                    self.start()
                process = row["process"] = self.process
                try:
                    process.stdin.write(json.dumps(line).encode() + b"\n")
                    process.stdin.flush()
                    break
                except (OSError, ValueError):  # It ended a moment ago and never saw this one.
                    process.kill()
                    self.process = None
                    if not again:
                        raise
        if not row["told"].wait(SLOW):
            process.kill()  # It hangs. This also frees anyone who waits to write to it.
            with self.lock:
                if self.process is process:
                    self.process = None
        return row["error"]

    def close(self):
        with self.lock:
            process, self.process = self.process, None
        if process:
            process.kill()


helper = Helper()


def script(title, text):
    """AppleScript for macOS. It goes through standard input, because other accounts can see the arguments of a program."""
    quoted = ['"' + " ".join(x.split()).replace("\\", "\\\\").replace('"', '\\"') + '"' for x in (title, text)]
    return f"display notification {quoted[1]} with title {quoted[0]}"


def show(key, title, text):
    """Show one pop-up. Returns what went wrong, or None."""
    error = problem()
    title, text = (re.sub(r"[\x00-\x1f\x7f\ud800-\udfff\ufffe\uffff]+", " ", x) for x in (title, text))  # Windows refuses the whole pop-up otherwise.
    try:
        if not error and os.name == "nt":
            error = helper.show(key, title, text)
        elif not error:
            mac = sys.platform == "darwin"
            args = ["osascript", "-"] if mac else ["notify-send", "-a", "AI Collaborator", "-i", str(ICON), "--", title, text]
            done = subprocess.run(args, input=script(title, text).encode() if mac else b"", capture_output=True, env=config.child_environment([]), timeout=10)
            if done.returncode:  # The page translates the first line and shows the rest as it is.
                why = config.redact((done.stderr or done.stdout).decode("utf8", "replace")).strip()[:200]
                error = "The pop-up did not appear" + (f"\n{why}" if why else "")
    except (OSError, ValueError, subprocess.SubprocessError):
        error = "The pop-up did not appear"
    last.update(error=error, shown=last["shown"] if error else time.monotonic())
    return error


def fresh():
    """Whether the user may still be about to click the last pop-up."""
    return os.name == "nt" and last["shown"] is not None and time.monotonic() - last["shown"] < STAY


def second_line(event=None, clickable=True):
    """Only Windows reports a click."""
    return words.say("look_usage" if event == "quota_low" else "look") if clickable and os.name == "nt" else "AI Collaborator"


def titles():
    """notify-send only takes its text as an argument, where other accounts on the computer can read it."""
    return os.name == "nt" or sys.platform == "darwin"


def system():
    return "windows" if os.name == "nt" else "mac" if sys.platform == "darwin" else "linux"


def test(clickable=True):
    return show("connections", words.say("test"), second_line(clickable=clickable))


def offer(notice, title=None):
    """What show() needs for this notice, or None if the user wants no pop-up for it.
    There is none about a task while they look at the hub. Low usage is always shown."""
    try:
        setting = config.settings()
    except config.ConfigError:
        return None
    event = notice["event"]
    if not setting["popup"] or event not in setting["popup_events"] or event != "quota_low" and watched():
        return None
    text = title if title and setting["popup_title"] and titles() else second_line(event)
    return notice["url"].rpartition("#")[2], notice["text"], text


def change(data):
    config.picked(data)
    if data.get("on") and problem():
        raise config.ConfigError(problem())
    names = {"on": "popup", "title": "popup_title"}
    config.save_settings(lambda now: {**{names[k]: data[k] for k in names if k in data},
                                      **({"popup_events": config.merged(now["popup_events"], data["events"])} if "events" in data else {})})


def view():
    setting = config.settings()
    return dict(on=setting["popup"], events=setting["popup_events"], title=setting["popup_title"], titles=titles(), problem=problem(), error=last["error"], system=system())
