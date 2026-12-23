"""The hub stays locked until an assistant has really answered.

The test asks for two random parts joined together. The joined code never appears in the
question, so a script that only echoes its input can't pass."""
from datetime import datetime, timezone
import secrets
import shutil
from pathlib import Path
import time

from . import config, lock, runner

LETTERS = "ABCDEFGHJKMNPQRSTUVWXYZ23456789"


def code(size=6):
    return "".join(secrets.choice(LETTERS) for _ in range(size))


def passed():
    try:
        data = config._json("unlock.json", {})
    except config.ConfigError:
        return {}
    return data if isinstance(data, dict) else {}


def state(member, saved=None):
    row = (passed() if saved is None else saved).get(member["id"])
    if not isinstance(row, dict) or row.get("fingerprint") != config.fingerprint(member):
        return dict(connected=False, can_edit=False, error=row.get("error") if isinstance(row, dict) else None,
                    changed=bool(isinstance(row, dict) and row.get("connected")))
    return dict(connected=bool(row.get("connected")), can_edit=bool(row.get("connected") and row.get("can_edit")),
                error=row.get("error"), checked_at=row.get("at"), changed=False)


def save(member, mark=None, **values):
    with lock.FileLock("unlock.lock", 10):  # The page and a command may finish a check at the same time.
        data = passed()
        mark = mark or config.fingerprint(member)
        row = data.get(member["id"]) or {}
        if row.get("fingerprint") != mark:
            row = {}
        row.update(values, fingerprint=mark, at=datetime.now(timezone.utc).isoformat(timespec="seconds"))
        data[member["id"]] = row
        config.write_json("unlock.json", data)


def check(member, edit=False, stop=None):
    """One short message to one assistant. Returns (passed, what happened)."""
    folder = config.scratch("ai-hub-check-")
    first, second, name = code(), code(), f"hub-test-{code(4).lower()}.txt"
    answer, target = f"{first}-{second}", folder / name
    parts = f"Part A: {first}\nPart B: {second}"
    if edit:
        prompt = (f"This is a connection test from AI Collaborator. Create a file named {name} in the current folder. "
                  f"Its only content is part A, then a hyphen, then part B. Then reply with the word done.\n{parts}")
    elif member["kind"] == "api":
        prompt = ("This is a connection test from AI Collaborator. Reply with one line only: part A, then a hyphen, "
                  f"then part B.\n{parts}")
    else:
        prompt = (f"This is a connection test from AI Collaborator.\n1. Try once to create a file named {name} in the current folder. "
                  "If that isn't allowed, that's the expected result, so go on.\n"
                  f"2. Reply with one line only: part A, then a hyphen, then part B.\n{parts}")
    began, mark = time.monotonic(), config.fingerprint(member)  # What was tested, even if it changes meanwhile.
    try:
        if edit and not (member["kind"] == "cli" and "edit" in member["access"]):
            raise runner.RunError(f"{member['name']} has no edit access to test")
        if edit and not state(member)["connected"]:
            raise runner.RunError(f"Run the normal check for {member['name']} first")
        text = runner.run(member, prompt, folder, "edit" if edit else "read", stop=stop,
                          timeout=min(member["timeout"], 240))
        if edit:
            try:
                written = target.read_text("utf8", "replace") if target.is_file() else ""
            except OSError:
                raise runner.RunError(f"{member['name']} wrote the test file, but you have no right to read it") from None
            if answer not in written:
                raise runner.RunError(f"{member['name']} answered but the test file wasn't written")
        else:
            if target.exists():
                raise runner.RunError(f"{member['name']} could write a file in read-only mode. Fix access.read before using it")
            if answer not in text:
                raise runner.RunError(f"{member['name']} answered, but not with the test code. It said: "
                                      + config.redact(text)[:200])
    except runner.RunError as exc:
        save(member, mark, error=str(exc), **({"can_edit": False} if edit else {"connected": False, "can_edit": False}))
        return False, str(exc)
    finally:
        shutil.rmtree(folder, ignore_errors=True)
    save(member, mark, error=None, seconds=round(time.monotonic() - began, 1), **({"can_edit": True} if edit else {"connected": True}))
    return True, "can change files in a folder you pick" if edit else "answered correctly"
