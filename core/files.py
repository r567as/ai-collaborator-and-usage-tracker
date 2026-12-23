"""Private task folders, staged uploads and immutable copies of results."""
import contextlib
import os
from pathlib import Path
import re
import shutil
import stat
import tempfile
import time
import uuid
from urllib.parse import unquote
import zipfile

from . import config, copies, runner

MAX = 200 * 1024 ** 2  # For uploads and pictures. Results are kept whatever their size, as long as the disk has room.
SPARE = 2 * 1024 ** 3  # What stays free on the disk
RASTER = {".png": b"\x89PNG\r\n\x1a\n", ".jpg": b"\xff\xd8\xff", ".jpeg": b"\xff\xd8\xff", ".gif": b"GIF8", ".webp": b"RIFF"}
TEXT = set("txt md csv tsv json jsonl py js ts jsx tsx css xml log yaml yml toml ini sql sh rs c cpp h java go rb srt vtt".split())


class Invalid(runner.RunError):
    pass


def safe(name, single=False):
    if not isinstance(name, str) or (single and "/" in name) or re.search(r'[<>:"\\|?*\x00-\x1f]', name):
        return False
    return all(p and len(p) <= 240 and not p.endswith((" ", ".")) and not copies.DEVICES.fullmatch(p.split(".")[0].rstrip())
               and not copies.private(p) and p.split(".")[0].upper() not in ("CONIN$","CONOUT$","CLOCK$") and p.lower() not in copies.SKIP for p in name.split("/"))


def directory(*parts):
    root = config.LOCAL
    for p in parts:
        if not safe(p, True):
            raise Invalid("Unsafe file name")
        root /= p
        root.mkdir(exist_ok=True)
        if copies.linked(root) or not root.is_dir():
            raise Invalid("Unsafe file name")
    return root


def clear(store):
    """Remove the folders of tasks that were deleted for good. What is still in use is tried again later."""
    for row in store.rows("select path from leftovers"):
        place, base = config.LOCAL / row["path"], config.LOCAL / row["path"].split("/")[0]
        if not re.fullmatch(r"files/[0-9a-f]{32}|tasks/[0-9a-f]{12}", row["path"]) or base.exists() and copies.linked(base):
            continue
        if os.path.lexists(place):
            if copies.linked(place):
                continue
            for folder, dirs, names in os.walk(place):
                dirs[:] = [d for d in dirs if not copies.linked(Path(folder) / d)]
                for name in names:  # Git marks its files as read-only, and Windows then refuses to delete them.
                    path = Path(folder) / name
                    with contextlib.suppress(OSError):
                        if not copies.linked(path) and path.stat().st_nlink == 1:
                            path.chmod(stat.S_IWRITE | stat.S_IREAD)
            shutil.rmtree(place, ignore_errors=True)
        if not os.path.lexists(place):
            store.write("delete from leftovers where path=?", row["path"])


def workspace(task, scope="main"):
    return directory("tasks", task, "work", scope)


def regular(path):
    return path.is_file() and not copies.linked(path) and path.stat().st_nlink == 1


def picture(path):
    kind = path.suffix.lower()
    if kind not in RASTER:
        return False
    with path.open("rb") as stream:
        head = stream.read(12)
    return head.startswith(RASTER[kind]) and (kind != ".webp" or head[8:] == b"WEBP")


def location(row):
    name = row["name"]
    if not safe(name) or row["kind"] == "deleted":
        raise Invalid("File unavailable")
    path = directory("files", row["id"]) / name.split("/")[-1]
    if not regular(path):
        raise Invalid("File unavailable")
    return path


def record(store, name, kind, stream=None, size=0, task="", message=0, most=MAX):
    if not safe(name, kind == "attachment") or size < 0 or most and size > most:
        raise Invalid("Unsafe file name" if size <= MAX else "File exceeds 200 MB")
    token = uuid.uuid4().hex
    row = dict(id=token, task=task, message=message, name=name, kind=kind, size=size, image=False)
    if stream is not None:
        place = directory("files", token)
        path = place / name.split("/")[-1]
        try:
            with path.open("xb") as out:
                left = size
                while left:
                    chunk = stream.read(min(left, 256 * 1024))
                    if not chunk:
                        raise Invalid("Upload interrupted")
                    out.write(chunk)
                    left -= len(chunk)
            row["image"] = picture(path)
        except BaseException:
            path.unlink(missing_ok=True)
            place.rmdir()
            raise
    store.write("insert into assets values(?,?,?,?,?,?,?,?)", *row.values(), time.time())
    return row


def attach(store, ids, task=None, message=None):
    if not isinstance(ids, list) or len(ids) > 6 or not all(isinstance(i, str) for i in ids) or len(set(ids)) != len(ids):
        raise Invalid("Choose up to six files")
    for token in ids:
        rows = store.rows("select * from assets where id=? and task=''", token)
        if not rows:
            raise Invalid("File unavailable")
        location(rows[0])
    if task:
        for token in ids:
            store.db.execute("update assets set task=?,message=? where id=? and task=''", (task, message, token))


def discard(store, token):
    with store.lock:
        found = store.rows("select * from assets where id=? and task=''", token)
        if not found:
            raise Invalid("File unavailable")
        path = location(found[0])
        path.unlink()
        store.write("delete from assets where id=?", token)
        path.parent.rmdir()


def materials(store, key, cli, allowed=None, stage=None):
    lines, left = [], 100000
    for row in store.rows("select * from task_assets where task=? and kind='attachment' order by message desc,at", key):
        if allowed is not None and row["message"] not in allowed:
            continue
        name = row["name"]
        try:
            path = location(row)
            if cli:
                if stage is not None:
                    # Separate same-named uploads without ever granting access to the archive.
                    target = Path(stage) / str(len(lines) + 1)
                    target.mkdir()
                    path = shutil.copyfile(path, target / path.name)
                value = str(path)
            elif path.suffix[1:].lower() not in TEXT:
                value = "[Not sent: unsupported format]"
            elif not left:
                value = "[Not sent: 100,000 character limit]"
            else:
                with path.open(encoding="utf-8-sig") as f:
                    text = f.read(left + 1)
                value = text[:left] + ("\n[Truncated at the attachment limit]" if len(text) > left else "")
                left = max(0, left - len(text))
        except (OSError, UnicodeError, Invalid):
            value = "[Not sent: unreadable or missing]"
        lines.append(name + ": " + value)
    return "\n".join(lines)


def inventory(root):
    root = Path(root)
    found = {}
    if copies.linked(root):
        raise Invalid("Unsafe file name")
    for folder, dirs, names in os.walk(root):
        here = Path(folder)
        dirs[:] = [d for d in dirs if safe(d, True) and not copies.linked(here / d)]
        for name in names:
            path = here / name
            try:
                if safe(name, True) and regular(path):
                    s = path.stat()
                    found[path.relative_to(root).as_posix()] = (s.st_size, s.st_mtime_ns, s.st_ino)
            except OSError:
                continue
    return found


def collect(store, key, message, root, before):
    root = Path(root)
    now = inventory(root)
    for name in sorted(before.keys() | now.keys()):
        if before.get(name) == now.get(name):
            continue
        if name not in now:
            record(store, name, "deleted", task=key, message=message)
            continue
        size = now[name][0]
        try:
            path = copies.target(root, name)
            if shutil.disk_usage(config.LOCAL).free - size < SPARE:
                raise OSError("No room")
            if regular(path):
                with path.open("rb") as source:
                    record(store, name, "edited" if name in before else "added", source, size, key, message, None)
        except (OSError, Invalid, runner.RunError):  # No room, another program still has the file, or it became a link. The answer must not be lost over it.
            record(store, name, "oversize", task=key, message=message)


GENERATORS = {"codex": ".codex/generated_images", "agy": ".gemini/antigravity-cli/brain"}
SESSION = re.compile(r"[0-9a-fA-F]{8}(?:-[0-9a-fA-F]{4}){3}-[0-9a-fA-F]{12}")
IMAGE_LINK = re.compile(r"!?\[[^\]\r\n]*\]\s*\(\s*<?([^\r\n<>]+?\.(?:png|jpe?g|webp|gif))>?\s*\)", re.I)


def image_root(tool, session):
    if tool not in GENERATORS or not isinstance(session, str) or not SESSION.fullmatch(session):
        return None
    root = Path.home()
    for part in [*GENERATORS[tool].split("/"), session]:
        root /= part
        if not root.is_dir() or copies.linked(root):
            return None
    return root


def snapshot_image(store, key, message, root, path, start, end=None):
    """No external path reaches the download endpoint. It serves a private copy by id."""
    name = path.relative_to(root).as_posix()
    if not safe(name) or not regular(path):
        return
    stat = path.stat()
    if stat.st_size > MAX or stat.st_mtime < start:
        return
    if end is not None:
        # Older tasks have no CLI envelope. Both timestamps must match the reply on Windows.
        if stat.st_mtime > end or not start <= getattr(stat,"st_birthtime",stat.st_mtime) <= end:
            return
    if not picture(path):
        return
    with store.lock:
        if store.rows("select id from task_assets where task=? and message=? and name=? and image=1", key, message, name):
            return
        with path.open("rb") as stream:
            record(store, name, "added", stream, stat.st_size, key, message)


def generated(store, key, message, tool, session, start):
    """Prefer the session id from the client's event stream."""
    root = image_root(tool, session)
    if root is None:
        return
    for folder, dirs, names in os.walk(root):
        here = Path(folder)
        dirs[:] = [d for d in dirs if not d.startswith(".") and safe(d,True) and not copies.linked(here/d)]
        for name in names:
            if Path(name).suffix.lower() in RASTER:
                try:
                    snapshot_image(store, key, message, root, here/name, start)
                except (OSError, Invalid):
                    continue


def recover_images(store, key, messages):
    """Recover only linked rasters created by this member during this reply."""
    tools = None
    saved = None
    for m in messages:
        text = m.get("text") or ""
        if (m["who"] == "user" or m["status"] != "done" or not m["started"] or not m["ended"]
                or not ("generated_images" in text or "antigravity-cli" in text)):
            continue
        if saved is None:
            saved = {(r["message"], r["name"].casefold()) for r in rows(store,key) if r["image"]}
        targets = set(IMAGE_LINK.findall(text))
        if not targets or all((m["id"], unquote(x).replace("\\","/").split("/")[-1].casefold()) in saved for x in targets):
            continue
        if tools is None:
            from . import models
            tools = {member["id"]:models.tool(member) for member in config.members()[0]}
        tool = tools.get(m["who"])
        if tool not in GENERATORS:
            continue
        base = Path.home()/GENERATORS[tool]
        for target in sorted(targets):
            value = unquote(target).replace("\\","/")
            if value.lower().startswith("file:///"):
                value = value[7:]
                if os.name == "nt":
                    value = value[1:]
            if value.startswith("//") or "\x00" in value or ".." in value.split("/"):
                continue
            try:
                # Lexical comparison only. Do not stat, resolve or open a path from the reply.
                parts = Path(value).relative_to(base).parts
                if len(parts) < 2 or not safe("/".join(parts[1:])) or any(p.startswith(".") for p in parts[1:]):
                    continue
                marker = (m["id"], "/".join(parts[1:]).casefold())
                if marker in saved:
                    continue
                reported = (m.get("info") or {}).get("imageSession")
                if reported and parts[0].lower() != reported.lower():
                    continue
                root = image_root(tool,parts[0])
                if root is None:
                    continue
                path = copies.target(root,"/".join(parts[1:]))
                snapshot_image(store,key,m["id"],root,path,m["started"],m["ended"])
            except (OSError, ValueError, runner.RunError):
                continue


def rows(store, task):
    return store.rows("select * from task_assets where task=? order by at", task)


@contextlib.contextmanager
def download(store, key, token, message=None):
    found = rows(store, key)
    if token == "zip":
        entries = [r for r in found if r["kind"] not in ("deleted", "oversize") and (not message or str(r["message"]) == message)]
        if not entries:
            raise Invalid("File unavailable")
        with tempfile.TemporaryFile(dir=config.LOCAL) as out:
            with zipfile.ZipFile(out, "w") as z:
                for r in entries:
                    z.write(location(r), f"{r['message']}/{r['id'][:8]}/{r['name']}")
            out.seek(0)
            yield out
    else:
        row = next((r for r in found if r["id"] == token), None)
        if not row or row["kind"] == "oversize":
            raise Invalid("File unavailable")
        with location(row).open("rb") as f:
            yield f


def clone(store, old, new, source, target, scope="main"):
    snapshots = [r for r in rows(store,old) if r["message"]==source]
    latest = {r["name"]:r["id"] for r in snapshots}
    for row in snapshots:
        if row["kind"] in ("deleted", "oversize") or latest[row["name"]]!=row["id"] and row["kind"]!="attachment":
            continue
        with location(row).open("rb") as f:
            fresh = record(store, row["name"], row["kind"], f, row["size"], new, target, None)
        if row["kind"] != "attachment":
            dest = copies.target(workspace(new, scope), row["name"])
            dest.parent.mkdir(parents=True, exist_ok=True)
            with dest.open("xb") as out, location(fresh).open("rb") as f:
                shutil.copyfileobj(f, out)
