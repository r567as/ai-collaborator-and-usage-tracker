"""Remaining Claude plan usage, from the data Claude Code gives its status line.

1. The user sets this file as their status line command in Claude Code (docs/QUOTA.md):
       python "<hub>/adapters/quota_claude.py" --statusline
   Claude Code passes it JSON after each answer. Only the two usage numbers and reset times are kept.
2. The hub reads the saved numbers with:
       python adapters/quota_claude.py

The numbers are as old as the last answer in an interactive Claude Code session. No login file is opened."""
from datetime import datetime, timezone
import json
import os
from pathlib import Path
import sys
import time

LOCAL = Path(os.environ.get("AI_HUB_LOCAL") or Path(__file__).resolve().parent.parent / "local")
SAVED = LOCAL / "claude-usage.json"
NAMES = {"five_hour": "5 hours", "seven_day": "7 days"}


def iso(seconds):
    return datetime.fromtimestamp(seconds, timezone.utc).isoformat(timespec="seconds")


def windows(limits, now):
    rows = []
    for key, name in NAMES.items():
        row = (limits or {}).get(key) or {}
        used, resets = row.get("used_percentage"), row.get("resets_at")
        if type(used) in (int, float):
            over = bool(resets and resets <= now)  # The window has reset since this was saved.
            rows.append(dict(name=name, left_percent=100 if over else round(max(0, min(100, 100 - used)), 1),
                             resets_at=iso(resets) if resets and not over else None))
    return rows


def statusline():
    data = json.loads(sys.stdin.buffer.read().decode("utf8", "replace"))  # Not in the code page of Windows
    now = datetime.now(timezone.utc).timestamp()
    limits = {k: {x: v.get(x) for x in ("used_percentage", "resets_at")} for k, v in (data.get("rate_limits") or {}).items()
              if k in NAMES and isinstance(v, dict)}
    if limits:  # Absent before the first answer. Keep the older numbers then.
        LOCAL.mkdir(parents=True, exist_ok=True)
        if os.name != "nt":
            LOCAL.chmod(0o700)
        temp = SAVED.with_suffix(f".{os.getpid()}.tmp")
        temp.write_text(json.dumps(dict(at=now, limits=limits)), "utf8")
        try:
            for wait in (.02, .1, .3, 0):  # Another session may be reading or writing it on Windows.
                try:
                    os.replace(temp, SAVED)
                    break
                except PermissionError:
                    time.sleep(wait)
        finally:
            temp.unlink(missing_ok=True)
    print(" | ".join([(data.get("model") or {}).get("display_name") or "Claude"]
                     + [f"{r['name']}: {r['left_percent']:g}% left" for r in windows(limits, now)]))


def read():
    try:
        saved = json.loads(SAVED.read_text("utf8"))
    except (OSError, ValueError):
        sys.exit("No numbers yet. Send one message in an interactive Claude Code session first")
    now = datetime.now(timezone.utc).timestamp()
    # A window that has reset since then is full again from that moment, so the reading counts from there.
    resets = [x["resets_at"] for x in saved["limits"].values() if x.get("resets_at") and saved["at"] < x["resets_at"] <= now]
    print(json.dumps(dict(windows=windows(saved["limits"], now), as_of=iso(max([saved["at"], *resets])))))


if __name__ == "__main__":
    statusline() if "--statusline" in sys.argv else read()
