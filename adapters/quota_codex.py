"""Remaining Codex usage, from Codex's own app-server (method account/rateLimits/read).

    python adapters/quota_codex.py [path to codex]

It starts the user's own Codex program and asks it. No login file is opened and no model is called."""
from datetime import datetime, timezone
import json
import os
from pathlib import Path
import subprocess
import sys
import tempfile
import threading

NAMES = {300: "5 hours", 1440: "1 day", 10080: "7 days", 43200: "30 days"}


def ask(exe):
    with tempfile.TemporaryDirectory(prefix="ai-hub-quota-", ignore_cleanup_errors=True) as folder:
        proc = subprocess.Popen([exe, "app-server"], cwd=folder, stdin=subprocess.PIPE, stdout=subprocess.PIPE,
                                stderr=subprocess.DEVNULL, text=True, encoding="utf8", errors="replace",
                                creationflags=getattr(subprocess, "CREATE_NO_WINDOW", 0))
        timer = threading.Timer(25, proc.kill)
        timer.start()
        try:
            for step in (dict(id=1, method="initialize", params=dict(clientInfo=dict(name="ai_hub", title="AI Collaborator", version="1.0"))),
                         dict(method="initialized"), dict(id=2, method="account/rateLimits/read")):
                print(json.dumps(step), file=proc.stdin, flush=True)
                if "id" not in step:
                    continue
                for line in proc.stdout:
                    try:
                        reply = json.loads(line)
                    except ValueError:  # A warning before the first answer
                        continue
                    if reply.get("id") == step["id"] and "method" not in reply:
                        break
                else:
                    sys.exit("Codex closed without answering")
                if "error" in reply:
                    sys.exit("Codex can't report usage: " + str(reply["error"].get("message", ""))[:200])
            return reply["result"]
        finally:
            timer.cancel()
            proc.stdin.close()
            try:
                proc.wait(3)
            except subprocess.TimeoutExpired:
                proc.kill()
                proc.wait()


def plan(result):
    return (result.get("rateLimits") or {}).get("planType")


def windows(result):
    limits = result.get("rateLimits") or {}
    rows = []
    for key in ("primary", "secondary"):
        row = limits.get(key)
        if isinstance(row, dict) and type(row.get("usedPercent")) in (int, float):
            minutes, at = row.get("windowDurationMins"), row.get("resetsAt")
            rows.append(dict(name=NAMES.get(minutes) or (f"{minutes} minutes" if minutes else key),
                             left_percent=max(0, min(100, 100 - row["usedPercent"])),
                             resets_at=datetime.fromtimestamp(at, timezone.utc).isoformat() if at else None))
    return rows


if __name__ == "__main__":
    sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
    from core import config
    found = config.program(sys.argv[1] if len(sys.argv) > 1 else "codex")
    if not found:
        sys.exit("Codex was not found")
    result = ask(os.path.realpath(found))
    rows = windows(result)
    if not rows:
        sys.exit("Codex reported no usage windows. An API key login has none")
    print(json.dumps(dict(windows=rows, plan=plan(result), complete=True)))
