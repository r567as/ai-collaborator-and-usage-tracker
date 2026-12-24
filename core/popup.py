"""Pop-ups from the computer's own notification system. Nothing leaves the computer and nothing has to be installed.

Windows gets them from a small helper, core/toast.py, which also reports a click. macOS and Linux use the command that
comes with the system, where a click does nothing. The settings are in local/settings.json, apart from the chat apps in notify.json."""
import itertools
import json
import os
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
MAC = ["-e", "on run argv", "-e", "display notification (item 2 of argv) with title (item 1 of argv)", "-e", "end run"]
last = dict(error=None)
looked = float("-inf")
clicked = lambda key, raised: None  # The hub puts its own function here.


def looking(now):
    """The page says whether the user has it in front."""
    global looked
    looked = time.monotonic() if now else float("-inf")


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
        for line in process.stdout:
            row = json.loads(line)
            if row.get("clicked"):
                clicked(self.waiting.get(row["id"], {}).get("key", ""), row["raised"])
            elif row["id"] in self.waiting:
                self.waiting[row["id"]]["error"] = row.get("error")
                self.waiting[row["id"]]["told"].set()

    def show(self, key, title, text):
        number, row = next(self.numbers), dict(key=key, error="The pop-up did not appear", told=threading.Event())
        line = dict(id=number, title=title, text=text, image=ICON.as_uri(), profile=str(config.LOCAL / "window"))
        with self.lock:
            self.waiting[number] = row
            if not self.process or self.process.poll() is not None:
                self.start()
            self.process.stdin.write(json.dumps(line).encode() + b"\n")
            self.process.stdin.flush()
        row["told"].wait(10)
        return row["error"]


helper = Helper()


def show(key, title, text):
    """Show one pop-up. Returns what went wrong, or None."""
    error = problem()
    try:
        if not error and os.name == "nt":
            error = helper.show(key, title, text)
        elif not error:
            args = ["osascript", *MAC, title, text] if sys.platform == "darwin" else ["notify-send", "-a", "AI Collaborator", "-i", str(ICON), "--", title, text]
            done = subprocess.run(args, stdin=subprocess.DEVNULL, capture_output=True, env=config.child_environment([]), timeout=10)
            error = "The pop-up did not appear" if done.returncode else None
    except (OSError, subprocess.SubprocessError):
        error = "The pop-up did not appear"
    last["error"] = error
    return error


def test():
    return show("connections", words.say("test"), words.say("look"))


def offer(notice, title=None):
    """The pop-up for a notice, if the user wants one. None while they look at the hub, except when usage runs low.
    Returns the thread that shows it."""
    try:
        setting = config.settings()
    except config.ConfigError:
        return None
    event = notice["event"]
    if not setting["popup"] or event not in setting["popup_events"] or event != "quota_low" and time.monotonic() - looked < WATCHED:
        return None
    text = title if title and setting["popup_title"] else words.say("look_usage" if event == "quota_low" else "look")
    thread = threading.Thread(target=show, args=(notice["url"].rpartition("#")[2], notice["text"], text), daemon=True)
    thread.start()
    return thread


def change(data):
    names = {"on": "popup", "events": "popup_events", "title": "popup_title"}
    if data.get("on") and problem():
        raise config.ConfigError(problem())
    config.save_settings({names[k]: v for k, v in data.items()})


def view():
    setting = config.settings()
    return dict(on=setting["popup"], events=setting["popup_events"], title=setting["popup_title"], problem=problem(), error=last["error"])
