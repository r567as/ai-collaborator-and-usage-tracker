"""Check directory access before registering the turn or calling any assistant."""
from contextlib import contextmanager, nullcontext
from contextvars import ContextVar
import hmac
import json
import os
import secrets
from pathlib import Path

from . import copies, models, web_access


# Acknowledgements belong to one submission. They are not permissions on the task or folder.
_current = ContextVar("folder_review", default=None)
_secret = secrets.token_bytes(32)


@contextmanager
def submission(request_id, signature, approval):
    token = _current.set((request_id, signature, approval))
    try:
        yield
    finally:
        _current.reset(token)


def review(plan, problems):
    """Recheck the folder and return (accepted, challenge). No remembered bypass."""
    current = _current.get()
    if not current:
        return False, None
    request_id, signature, approval = current
    try:
        identity = copies.same(plan["folder"])
    except OSError:
        return False, None
    scope = [request_id, signature, identity, plan, problems]
    challenge = hmac.digest(_secret, json.dumps(scope, sort_keys=True).encode(), "sha256").hex()
    accepted = isinstance(approval, str) and approval.isascii() and hmac.compare_digest(approval, challenge)
    return accepted, challenge


def seat(slot):
    """Whose leave a step uses. It counts for everything this assistant does in the same role, in a workflow only for the one step."""
    who, role, n = slot.split("~")[0].split(":")
    return f"{who}:{role}:{n}" if role == "step" else f"{who}:{role}"


def apart(plan, role):
    """Whether several do this kind of step at the same time. Then each one changes files in a place of its own."""
    return role == "answer" and plan["mode"] in ("compare", "parallel") and not plan.get("action")


def edits(plan):
    """Whether anybody may change files in this turn: the ones the user picked, or someone who asked and got leave (grants)."""
    return bool(plan.get("edit") or plan.get("grants"))


def participants(plan):
    """Map actual roles to the access they need. Ignore unused and dropped seats."""
    roles = {}
    def add(who, write=False):
        if who:
            roles[who] = roles.get(who, False) or write

    if plan.get("action") == "existing":
        for who in plan["targets"]:
            add(who)
        add(plan["author"], plan["edit"])
    elif plan["mode"] == "custom":
        for step in plan["steps"]:
            add(step["who"], step["edit"])
    else:
        for i, who in enumerate(plan["members"]):
            if who in plan.get("dropped", []) or i and plan.get("draft_only") and not plan.get("milestones"):
                continue
            add(who, plan["edit"] and (i > 0 if plan["mode"] == "parallel" else i == 0))
        add(plan.get("summary"))
    for slot, who in plan.get("replacements", {}).items():
        original, role, _ = slot.split(":")
        add(who, roles.get(original, False) and role not in ("review","preflight"))
    for grant in plan.get("grants", []):
        original, role = grant.split(":")[:2]
        if not apart(plan, role):  # A copy lies in local/, so the project itself is only read.
            for who in [w for slot, w in plan.get("replacements", {}).items() if seat(slot) == grant] or [original]:
                add(who, True)
    return roles


def windows_account(member, write):
    if models.tool(member) != "codex":
        return None
    mode = "edit" if write else "read"
    args = [x for arg in member["command"] for x in (member["access"].get(mode, []) if arg == "{access}" else [arg])]
    if "exec" not in args or any("danger-full-access" in x or "external-sandbox" in x or "bypass-approvals-and-sandbox" in x for x in args):
        return None
    args = web_access.command("codex", args, mode)
    online = write and any("network_access=true" in x.replace(" ", "").lower() for x in args)
    return "CodexSandboxOnline" if online else "CodexSandboxOffline"


def directories(root, write, accounts):
    """Read directory entries and security descriptors. Never create a probe file or follow links."""
    if os.name == "nt":
        from . import win_access
        access = win_access.sandbox(accounts)
        writable = win_access.writable
    else:
        access = nullcontext(None)
        writable = lambda path: os.access(path, os.W_OK | os.X_OK)
    problems = []

    def issue(path, reason, account="", inheritance=""):
        problems.append(dict(path=str(path.relative_to(root)), reason=reason, account=account, inheritance=inheritance))

    try:
        with access as inspect:
            pending = [root]
            while pending:
                path = pending.pop()
                try:
                    if copies.linked(path):
                        if path == root:
                            issue(path, "checkUnknown")
                        continue
                    with os.scandir(path) as entries:
                        for entry in entries:
                            if entry.is_dir(follow_symlinks=False):
                                pending.append(Path(entry.path))
                except FileNotFoundError:
                    if path == root:
                        issue(path, "checkUnknown")
                    continue
                except OSError:
                    issue(path, "checkRead")
                    continue
                try:
                    if write and not writable(path):
                        issue(path, "checkWrite")
                    if inspect:
                        rights, inheritance = inspect(path)
                        for name, mask in rights.items():
                            if not mask & 1:  # FILE_LIST_DIRECTORY
                                issue(path, "checkRead", name, inheritance)
                            elif accounts[name] and mask & 6 != 6:  # FILE_ADD_FILE and FILE_ADD_SUBDIRECTORY
                                issue(path, "checkWrite", name, inheritance)
                except OSError:
                    issue(path, "checkUnknown")
    except OSError:
        issue(root, "checkUnknown", ", ".join(accounts))
    return sorted(problems, key=lambda row: row["path"].casefold())


def check(plan, members):
    if not plan.get("folder"):
        return []
    local = [(members[who], write) for who,write in participants(plan).items()
             if who in members and members[who]["kind"] == "cli"]
    if not local:
        return []
    accounts = {}
    if os.name == "nt":
        for member, write in local:
            account = windows_account(member, write)
            if account:
                accounts[account] = accounts.get(account, False) or write
    return directories(Path(plan["folder"]), any(write for _, write in local), accounts)
