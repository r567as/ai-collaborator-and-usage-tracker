"""Parallel work: everyone changes a copy of the project. Nothing reaches the project until the user puts it there."""
import base64
import difflib
import hashlib
import os
from pathlib import Path
import re
import shutil
import stat
import sys
import tempfile
import time
import uuid

from . import config, runner

SKIP = {".git", ".hg", ".svn", "node_modules", "__pycache__", ".venv", "venv", ".tox", ".mypy_cache", ".pytest_cache", ".ruff_cache", ".gradle", ".next", ".nuxt"}
MAX_FILES, MAX_BYTES, MAX_FILE = 20000, 400 * 1024 * 1024, 30 * 1024 * 1024
MAX_CHANGES, MAX_CHANGED = 1000, 40 * 1024 * 1024
DIFF = 60000
ANY_CASE = os.name == "nt" or sys.platform == "darwin"  # FILE.txt and file.txt are one file there.
DEVICES = re.compile(r"(con|prn|aux|nul|com[0-9¹²³]|lpt[0-9¹²³])(\..*)?", re.I)


def linked(path):
    """A link or junction could lead out of the folder."""
    info = os.lstat(path)
    return stat.S_ISLNK(info.st_mode) or getattr(info, "st_reparse_tag", 0) in (0xA0000003, 0xA000000C)


def private(name):
    """Files with keys stay out of the copies. Examples of them are fine."""
    return re.fullmatch(r"\.env(\..+)?", name.lower()) is not None and not name.lower().endswith((".example", ".sample", ".template"))


def odd(name):
    """Names that Windows reads as another file, such as ".env." for ".env", or as a device."""
    return os.name == "nt" and (name != name.rstrip(". ") or ":" in name or DEVICES.fullmatch(name) is not None)


def same(path):
    """Which folder or file this is, whatever its name."""
    info = os.stat(path)
    return [info.st_dev, info.st_ino]


def digest(data):
    return hashlib.sha256(data).hexdigest()


def walk(root):
    """(relative name, path) of every file that belongs to the work, and the names that were left out."""
    if linked(root):
        raise OSError("The folder was replaced by a link")
    files, left, keys = [], set(), set()
    for folder, names, plain in os.walk(root):
        here = Path(folder)
        for name in list(names):
            if name.lower() in SKIP or odd(name) or linked(here / name):
                names.remove(name)
                left.add(name)
        for name in plain:
            path = here / name
            if name.lower() in SKIP or odd(name) or linked(path) or not path.is_file():  # .git can be a file that points to the real one.
                left.add(name)
                continue
            info = path.stat()
            if private(name):
                keys.add((info.st_dev, info.st_ino))
            if private(name) or info.st_size > MAX_FILE or info.st_nlink>1:
                left.add(name)
                continue
            files.append((path.relative_to(root).as_posix(), path, (info.st_dev, info.st_ino)))
    left |= {path.name for _, path, mark in files if mark in keys}  # A second name for a file with keys
    return [(name, path) for name, path, mark in files if mark not in keys], sorted(left)


PREFIX = "ai-hub-copies-"


def tidy():
    """Remove copies that were left behind when the hub or the computer stopped in the middle of parallel work."""
    for path in Path(tempfile.gettempdir()).glob(PREFIX + "*"):
        try:
            if not linked(path) and path.is_dir() and path.stat().st_mtime < time.time() - 2 * 86400:
                shutil.rmtree(path, ignore_errors=True)
        except OSError:
            pass


class Work:
    review = None

    def __init__(self, project, people, base=None):
        self.project, self.base = Path(project), base or config.scratch(PREFIX)
        try:
            self.root = same(self.project)
            files, self.left = walk(self.project)
            if len(files) > MAX_FILES or sum(p.stat().st_size for _, p in files) > MAX_BYTES:
                raise runner.RunError("This folder is too big to copy for parallel work. Pick a smaller one inside it")
            self.before = {}
            for name, path in files:
                data = path.read_bytes()
                self.before[name] = digest(data)
                for who in ("0-start", *people):  # An id can't begin with a digit.
                    self.put(self.base / who, name, data)
            self.people = {who: self.base / who for who in people}
            for place in (self.base / "0-start", *self.people.values()):
                place.mkdir(exist_ok=True)
        except OSError as exc:
            self.close()
            raise runner.RunError(f"The folder could not be copied: {exc.strerror or type(exc).__name__}") from None
        except BaseException:
            self.close()
            raise

    @staticmethod
    def put(root, name, data):
        path = root / name
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_bytes(data)

    @classmethod
    def again(cls, project, base, plan, people):
        """The copies of a turn that was paused, with the work done so far."""
        work = cls.__new__(cls)
        work.project, work.base, work.root = Path(project), base, plan["root"]
        work.before, work.left = plan["baseline"], plan["excluded"]
        work.people = {who: base / who for who in people}
        places = [base / "0-start", *work.people.values()]
        if any(not p.is_dir() or linked(p) for p in places) or {name: digest(path.read_bytes()) for name, path in walk(places[0])[0]} != work.before:
            raise runner.RunError("The project folder isn't there any more")
        return work

    def add(self, who):
        """One more copy, made from the same state of the project as the others."""
        place, temp = self.base / who, self.base / ("0-new-" + who)
        if who in self.people:
            return
        try:
            if not place.is_dir():
                shutil.rmtree(temp, ignore_errors=True)
                shutil.copytree(self.base / "0-start", temp)
                config.patiently(lambda: os.replace(temp, place))
        except (OSError, shutil.Error) as exc:
            raise runner.RunError(f"The folder could not be copied: {getattr(exc, 'strerror', None) or type(exc).__name__}") from None
        self.people[who] = place

    def close(self):
        shutil.rmtree(self.base, ignore_errors=True)

    def discard_review(self):
        if self.review is not None:
            shutil.rmtree(self.review, ignore_errors=True)
            self.review = None

    def changes(self, stamp, failed=()):
        """Every changed file with everyone's version of it. failed: who didn't finish."""
        rows, size = {}, 0
        known = {name.casefold(): name for name in self.before} if ANY_CASE else {}
        for who, place in self.people.items():
            now = dict(walk(place)[0])
            if ANY_CASE:
                now = {known.setdefault(name.casefold(), name): path for name, path in now.items()}
            for name in sorted(self.before.keys() | now.keys()):
                data = now[name].read_bytes() if name in now else None
                if data is not None and digest(data) == self.before.get(name):
                    continue
                size += len(data or b"")
                row = rows.setdefault(name, dict(name=name, was=self.before.get(name), before=None, versions={}))
                if row["was"] and row["before"] is None:
                    row["before"] = base64.b64encode((self.base / "0-start" / name).read_bytes()).decode()
                row["versions"][who] = None if data is None else base64.b64encode(data).decode()
                if len(rows) > MAX_CHANGES or size > MAX_CHANGED:
                    raise runner.RunError("Too many files changed to show them. Check that nobody built or downloaded into the project")
        fold = str.casefold if ANY_CASE else str
        for row in rows.values():  # One makes a file where another needs a folder.
            for other in rows.values():
                if fold(other["name"]).startswith(fold(row["name"]) + "/") and any(a != b and x is not None and y is not None for a, x in row["versions"].items() for b, y in other["versions"].items()):
                    row["clash"] = other["clash"] = True
        return dict(folder=str(self.project), baseline=self.before, root=self.root, files=list(rows.values()), used={}, left=self.left, approved=False, stamp=stamp, failed=list(failed))

    def together(self, pack=None):
        """A folder for the reviewer: the project with all changes that don't collide, and the versions that do."""
        place = self.base / f"0-review-{uuid.uuid4().hex[:8]}"
        shutil.copytree(self.base / "0-start", place)
        self.review = place
        rows = pack["files"] if pack else ()
        for row in rows:  # Deleted files first, because a new file may need the name of an old folder.
            if not collide(row) and None in row["versions"].values():
                path = place / row["name"]
                path.unlink(missing_ok=True)
                for folder in path.parents:
                    if folder == place or any(folder.iterdir()):
                        break
                    folder.rmdir()
        for row in rows:
            versions = row["versions"]
            if collide(row):
                for who, data in versions.items():
                    if data is not None:
                        self.put(place / ".versions" / who, row["name"], base64.b64decode(data))
            else:
                data = next(iter(versions.values()))
                if data is not None:
                    self.put(place, row["name"], base64.b64decode(data))
        return place


def collide(row):
    return not row.get("merged") and (row.get("clash", False) or len(set(row["versions"].values())) > 1)


ENDINGS = "\\ Line endings, the final newline or the encoding mark changed"


def words(data):
    """The lines of a text file and how it is written, or None if it isn't text."""
    if data is None:
        return [], None
    raw = base64.b64decode(data)
    if b"\0" in raw:
        return None
    try:
        text = raw.decode("utf-8-sig")
    except UnicodeDecodeError:
        return None
    return re.split(r"\r\n|\r|\n", text.removesuffix("\n").removesuffix("\r")) if text else [], (
        raw.startswith(b"\xef\xbb\xbf"), text.endswith(("\n", "\r")), sorted(set(re.findall(r"\r\n|\r|\n", text))))


def diff(row, who):
    old, new = words(row["before"]), words(row["versions"][who])
    if old is None or new is None:
        return None
    lines = list(difflib.unified_diff(old[0], new[0], lineterm="", n=3))[2:]  # Without the two header lines
    if old[1] and new[1] and old[1] != new[1]:
        lines.append(ENDINGS)
    text = "\n".join(lines)
    return text[:DIFF] + ("\n…" if len(text) > DIFF else "")


def view(pack):
    """For the page and for a reviewer that can't open files."""
    return dict(several=bool(pack.get("several")), report=pack.get("report"),required=pack.get("required"), folder=pack["folder"], approved=pack["approved"], left=pack["left"], files=[
        dict(name=row["name"], conflicts=row.get("conflicts",[]), used=pack["used"].get(row["name"]), collide=collide(row), unseen=row.get("unseen", False),
             rejected=row.get("rejected", False), kept=row.get("kept", False),
             versions=[dict(who=who, failed=who in pack.get("failed", ()), kind="deleted" if data is None else "added" if row["was"] is None else "edited", diff=diff(row, who))
                       for who, data in row["versions"].items()]) for row in pack["files"]])


def waiting(pack):
    """How many files the user hasn't decided on. The hub never deletes files in the project, so a deletion isn't one of them."""
    return sum(x["name"] not in pack["used"] and not x.get("rejected") and any(v is not None for v in x["versions"].values()) for x in pack["files"])


def summary(pack):
    return dict(files=len(pack["files"]), used=len(pack["used"]), waiting=waiting(pack), rejected=sum(bool(x.get("rejected")) for x in pack["files"]), collide=sum(map(collide, pack["files"])), approved=pack["approved"])


def target(root, name):
    """The file in the project, if the way there has no links and stays inside."""
    path = Path(root)
    if name.startswith("/") or ":" in name or "\\" in name or any(x in ("", ".", "..") or x.lower() in SKIP or odd(x) for x in name.split("/")):
        raise runner.RunError(f"{name} can't be put into the project")
    parts = name.split("/")
    for i, part in enumerate(parts):
        path = path / part
        if os.path.lexists(path) and (linked(path) or i < len(parts) - 1 and not path.is_dir() or path.is_file() and path.stat().st_nlink>1):
            raise runner.RunError(f"{name} can't be put into the project")
    return path


def current(path, name):
    try:
        return digest(path.read_bytes()) if path.exists() else None
    except OSError:
        raise runner.RunError(f"{name} can't be read right now") from None


def replace(temp, path):
    """Put a finished file in place. On Windows the old file's rights and extra streams stay."""
    if os.name != "nt" or not path.exists():
        return os.replace(temp, path)
    import ctypes
    kernel = ctypes.WinDLL("kernel32", use_last_error=True)
    if not kernel.ReplaceFileW(ctypes.c_wchar_p(str(path)), ctypes.c_wchar_p(str(temp)), None, 0, None, None):
        raise ctypes.WinError(ctypes.get_last_error())


def use(pack, picks):
    """Write the picked versions into the project. Checks everything first, so a problem found then leaves the project as it was."""
    root, rows, jobs = Path(pack["folder"]), {r["name"]: r for r in pack["files"]}, []
    if not isinstance(picks, dict) or not picks or any(k not in rows or v not in rows[k]["versions"] for k, v in picks.items()):
        raise runner.RunError("Pick the files to put into the project")
    if not root.is_dir() or linked(root) or root.resolve() != root or pack.get("root", same(root)) != same(root):
        raise runner.RunError("The project folder isn't there any more")
    for name, who in picks.items():
        row, path = rows[name], target(root, name)
        if row["versions"][who] is None:
            raise runner.RunError(f"The hub doesn't delete files. Remove {name} yourself")
        if name in pack["used"]:
            raise runner.RunError(f"{name} is already in the project")
        if any(other != name and (other + "/").startswith(name + "/") for other in picks):
            raise runner.RunError(f"{name} can't be put into the project")
        now, data = current(path, name), base64.b64decode(row["versions"][who])
        if now not in (row["was"], digest(data)):
            raise runner.RunError(f"{name} changed in the project since the work began. Nothing was written")
        jobs.append((name, who, data))
    for name, who, data in jobs:
        path = target(root, name)
        temp = path.with_name(f".{uuid.uuid4().hex}.tmp")
        try:
            path.parent.mkdir(parents=True, exist_ok=True)
            temp.write_bytes(data)
            if path.exists():
                shutil.copymode(path, temp)
            now = current(path, name)  # Again, as close as possible to writing: the user may have saved it just now.
            if now not in (rows[name]["was"], digest(data)):
                raise runner.RunError(f"{name} was just changed in the project, so it was left alone. {len(pack['used'])} files are in the project")
            if now != digest(data):  # Otherwise it is there already, from a try that couldn't be recorded.
                config.patiently(lambda: replace(temp, path))
        except OSError as exc:
            raise runner.RunError(f"{name} could not be written: {exc.strerror or type(exc).__name__}. {len(pack['used'])} files are in the project") from None
        finally:
            if temp.exists():
                temp.chmod(stat.S_IRUSR | stat.S_IWUSR)  # It took over the rights of a read-only file.
                temp.unlink()
        pack["used"][name] = who
        rows[name].pop("rejected", None)
    return pack
