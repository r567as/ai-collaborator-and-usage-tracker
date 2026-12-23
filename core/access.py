"""Who may use the hub: its own window and commands run by the same user.

Every start makes a new random key. The key is written to local/run.json, which other accounts can't read
when local/ is in the user's own folder. The window gets it in exchange for a code that works once."""
import hashlib
import hmac
import html
import json
import os
import secrets
import threading
import time
import urllib.request

from . import config

FILE, DOOR = "run.json", "open.html"
TICKET_SECONDS = 120


def proof(key, port, challenge):
    return hmac.new(key.encode(), f"{port}:{challenge}".encode(), hashlib.sha256).hexdigest()


class Access:
    def __init__(self, port):
        self.port, self.key = port, secrets.token_urlsafe(32)
        self.lock, self.tickets = threading.Lock(), {}
        config.write_json(FILE, dict(port=port, key=self.key, pid=os.getpid()))

    def allowed(self, key):
        return hmac.compare_digest((key or "").encode("utf8", "replace"), self.key.encode())

    def ticket(self):
        now, code = time.monotonic(), secrets.token_urlsafe(24)
        with self.lock:
            self.tickets = {k: end for k, end in self.tickets.items() if end > now}
            self.tickets[code] = now + TICKET_SECONDS
        return code

    def redeem(self, code):
        """The key for a code that hasn't been used yet, or None."""
        with self.lock:
            end = self.tickets.pop(code, 0) if isinstance(code, str) else 0
        if end:
            (config.LOCAL / DOOR).unlink(missing_ok=True)
        return self.key if end > time.monotonic() else None

    def forget(self):
        try:
            if json.loads((config.LOCAL / FILE).read_text("utf8")).get("key") == self.key:
                (config.LOCAL / FILE).unlink()
        except (OSError, ValueError, AttributeError):
            pass


def doorway(page):
    """On macOS and Linux other accounts can see the arguments of a program, so the browser gets a private file that leads to the page."""
    if os.name == "nt":
        return page
    config.private_folder()
    path = config.LOCAL / DOOR
    path.unlink(missing_ok=True)
    with os.fdopen(os.open(path, os.O_WRONLY | os.O_CREAT | os.O_EXCL, 0o600), "w", encoding="utf8") as file:
        file.write(f'<!doctype html><meta charset="utf-8"><title>AI Collaborator</title><meta http-equiv="refresh" content="0;url={html.escape(page)}">')
    return path.as_uri()


def opener():
    return urllib.request.build_opener(urllib.request.ProxyHandler({}))


def find():
    """(address, key) of the running hub, or None. The hub proves that it knows the key before anything is sent to it."""
    try:
        run = json.loads((config.LOCAL / FILE).read_text("utf8"))
        port, key, challenge = int(run["port"]), str(run["key"]), secrets.token_hex(16)
        address = f"http://127.0.0.1:{port}"
        with opener().open(f"{address}/api/health?challenge={challenge}", timeout=5) as reply:
            answer = str(json.loads(reply.read(10000))["proof"])
        return (address, key) if hmac.compare_digest(answer.encode(), proof(key, port, challenge).encode()) else None
    except (OSError, ValueError, KeyError, TypeError, AttributeError):
        return None
