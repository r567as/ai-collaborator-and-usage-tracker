"""Remaining Antigravity usage, from its own command: agy usage --json (version 1.5.22 or newer).

    python adapters/quota_agy.py [path to agy]

No login file is opened and no model is called."""
import json
from pathlib import Path
import subprocess
import sys
import tempfile

NAMES = {"5h": "5 hours", "weekly": "7 days"}


def windows(result):
    rows = []
    for group in (((result.get("command") or {}).get("data") or {}).get("groups")) or []:
        title = str(group.get("name") or "").strip()
        title = title[:-7] if title.lower().endswith(" models") else title
        for row in group.get("buckets") or []:
            left, at = row.get("remaining_fraction"), row.get("reset_time")
            if type(left) in (int, float):
                name = NAMES.get(row.get("window")) or str(row.get("window") or row.get("name"))
                rows.append(dict(name=f"{title}: {name}" if title else name, left_percent=round(max(0, min(1, left)) * 100, 1),
                                 resets_at=at.replace("Z", "+00:00") if at else None))
    return rows


def plan(result):
    """The name of the plan, if this version reports one."""
    data = (result.get("command") or {}).get("data") or {}
    names = ("planType", "plan_type", "subscriptionType", "subscription_type", "tier", "plan")
    return next((x[k] for x in (data, *(data.get("groups") or [])) for k in names if isinstance(x.get(k), str)), None)


def main():
    sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
    from core import config
    found = config.program(sys.argv[1] if len(sys.argv) > 1 else "agy")
    if not found:
        sys.exit("Antigravity was not found")
    with tempfile.TemporaryDirectory(prefix="ai-hub-quota-", ignore_cleanup_errors=True) as folder:
        try:
            done = subprocess.run([found, "usage", "--json"], cwd=folder, stdin=subprocess.DEVNULL, capture_output=True, timeout=30,
                                  creationflags=getattr(subprocess, "CREATE_NO_WINDOW", 0))
        except subprocess.TimeoutExpired:
            sys.exit("Antigravity didn't answer")
    try:
        result = json.loads(done.stdout)
        rows = windows(result)
    except (ValueError, AttributeError, TypeError):
        sys.exit("Antigravity can't report usage. It needs version 1.5.22 or newer")
    if not rows:
        sys.exit("Antigravity reported no usage. " + str(result.get("error") or "An API key login has none")[:200])
    print(json.dumps(dict(windows=rows, plan=plan(result))))


if __name__ == "__main__":
    main()
