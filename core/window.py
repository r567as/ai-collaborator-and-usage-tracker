"""The hub's own window: Edge, Chrome or another Chromium browser in app mode, without tabs or an address bar.

It uses a separate browser profile in local/window, so the hub can tell when its window is closed
and your own browser stays as it is. Nothing is installed."""
import os
from pathlib import Path
import shutil
import subprocess
import sys
import time

from . import config, copies


def browser():
    """A Chromium browser on this computer, or None."""
    if os.name == "nt":
        roots = [os.environ.get(k) for k in ("ProgramFiles(x86)", "ProgramFiles", "LOCALAPPDATA")]
        places = [Path(root, part) for part in (r"Microsoft\Edge\Application\msedge.exe", r"Google\Chrome\Application\chrome.exe",
                                                r"BraveSoftware\Brave-Browser\Application\brave.exe") for root in roots if root]
    elif sys.platform == "darwin":
        places = [Path(f"/Applications/{name}.app/Contents/MacOS/{name}") for name in ("Google Chrome", "Microsoft Edge", "Chromium", "Brave Browser")]
    else:
        places = [Path(found) for name in ("google-chrome", "chromium", "chromium-browser", "microsoft-edge", "brave-browser") if (found := shutil.which(name))]
    return next((str(p) for p in places if p.is_file()), None)


def forget_history(profile):
    """The browser's own history holds the titles of tasks, also of those deleted for good. The hub never needs it."""
    for name in ("History", "History-journal", "Top Sites", "Top Sites-journal", "Visited Links", "Sessions"):
        path = profile / "Default" / name
        for file in path.iterdir() if path.is_dir() and not copies.linked(path) else [path]:
            try:
                file.unlink()
            except OSError:
                pass  # It isn't there, or the browser still uses it.


def open_window(address):
    """Open the hub in its own window. False if there is no suitable browser."""
    exe = browser()
    if not exe:
        return False
    profile = config.LOCAL / "window"
    profile.mkdir(parents=True, exist_ok=True)
    if not is_open():
        forget_history(profile)
    args = [exe, f"--app={address}", f"--user-data-dir={profile}", "--window-size=1360,900", "--no-first-run", "--no-default-browser-check",
            "--disable-sync", "--disable-background-mode", "--disable-extensions", "--disable-features=msEdgeStartupBoost"]
    try:
        subprocess.Popen(args, stdin=subprocess.DEVNULL, stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
        return True
    except OSError:
        return False


def is_open(folder=None):
    """The browser keeps a lock in its profile as long as a window is open. The process it was started with may end earlier."""
    folder = folder or config.LOCAL / "window"
    if os.name == "nt":
        return (folder / "lockfile").exists()
    try:
        os.kill(int(os.readlink(folder / "SingletonLock").rpartition("-")[2]), 0)  # A crashed browser leaves its lock behind.
        return True
    except PermissionError:
        return True
    except (OSError, ValueError):
        return False


def wait_until_closed():
    end = time.monotonic() + 30
    while not is_open() and time.monotonic() < end:
        time.sleep(0.2)
    gone = 0
    while gone < 3:  # Three looks in a row, because the lock is absent for a moment while the browser restarts itself.
        time.sleep(1)
        gone = 0 if is_open() else gone + 1


def message(text):
    """Without a console there is nowhere to print, so show a small system message."""
    if sys.stderr:
        print(text, file=sys.stderr)
    elif os.name == "nt":
        import ctypes
        ctypes.windll.user32.MessageBoxW(None, text, "AI Collaborator", 0x40)
