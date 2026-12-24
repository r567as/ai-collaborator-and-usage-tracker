"""Everything personal lives in local/, which Git ignores. This file reads and checks it."""
import hashlib
import json
import os
from pathlib import Path
import re
import shutil
import subprocess
import sys
import threading
import tempfile
import time
import uuid
from urllib.parse import urlsplit

ROOT = Path(__file__).resolve().parent.parent
LOCAL = Path(os.environ.get("AI_HUB_LOCAL") or ROOT / "local").resolve()
# Windows looks for programs in the current folder first. A task folder must never supply one.
os.environ.setdefault("NoDefaultCurrentDirectoryInExePath", "1")

ID = re.compile(r"[a-z][a-z0-9_-]{0,23}")
MODEL = re.compile(r"[A-Za-z0-9][A-Za-z0-9._:/@\[\]-]{0,99}")
ENV_NAME = re.compile(r"[A-Za-z_][A-Za-z0-9_]{0,99}")
SECRET = re.compile(r"((?<![A-Za-z0-9])sk-[A-Za-z0-9_-]{12,}|AKIA[0-9A-Z]{16}|gh[pousr]_[A-Za-z0-9]{20,}|AIza[0-9A-Za-z_-]{20,}"
                    r"|xox[abprs]-[A-Za-z0-9-]{10,}|https://hooks\.slack\.com/services/[^\s\"'<>]+"
                    r"|https://(?:discord(?:app)?\.com/api/webhooks/|qyapi\.weixin\.qq\.com/cgi-bin/webhook/send\?key=|oapi\.dingtalk\.com/robot/send\?access_token="
                    r"|open\.(?:feishu\.cn|larksuite\.com)/open-apis/bot/v2/hook/)[^\s\"'<>]+|(?<!\d)\d{8,10}:[A-Za-z0-9_-]{35}(?![A-Za-z0-9_-]))")
CLI_FIELDS = {"command", "access", "model_args", "output", "answer_path", "env", "env_remove", "env_keep", "effort_args"}
API_FIELDS = {"style", "base_url", "key_env", "max_tokens"}
COMMON = {"id", "name", "kind", "models", "timeout", "quota", "color", "enabled", "notes", "efforts"}
EVENTS = ("done", "needs_you", "failed", "quota_low")  # What a notice can be about
SETTINGS = {"port": 8765, "browser": False, "quota_auto": True, "quota_minutes": 10, "quota_low": 20, "quota_basis": 0, "history_chars": 40000, "language": "auto",
            "popup": False, "popup_events": list(EVENTS), "popup_title": False}


class ConfigError(Exception):
    pass


def env_name(name):
    """Windows doesn't tell API_KEY from api_key."""
    return name.upper() if os.name == "nt" else name


def patiently(action):
    """On Windows a file can't be replaced or read in the moment another program has it open. That passes quickly."""
    for wait in (.01, .02, .05, .1, .2, .4, .8):
        try:
            return action()
        except PermissionError:
            time.sleep(wait)
    return action()


def _json(name, default):
    path = LOCAL / name
    try:
        return json.loads(patiently(lambda: path.read_text("utf-8-sig")))
    except FileNotFoundError:
        return default
    except (ValueError, OSError) as exc:
        raise ConfigError(f"{name} can't be read: {exc}") from None


def dotenv():
    """Keys may live in local/.env. A program gets one only if its settings name it."""
    rows = {}
    try:
        text = (LOCAL / ".env").read_text("utf-8-sig")
    except OSError:
        return rows
    for line in text.splitlines():
        name, mark, value = line.strip().partition("=")
        if mark and ENV_NAME.fullmatch(name.strip()):
            rows[env_name(name.strip())] = value.strip().strip("\"'")
    return rows


def secret(name):
    """What the user typed into local/.env wins over a variable that was set on the computer earlier."""
    rows, name = dotenv(), env_name(name)
    return rows[name] if name in rows else os.environ.get(name, "")


def key_place(name):
    """Whether a key is there and where, never what it is."""
    rows, name = dotenv(), env_name(name)
    if name in rows:
        return "set in local/.env" if rows[name] else "empty in local/.env"
    return "set on this computer" if os.environ.get(name) else "not set"


def key_names():
    """The names of all keys the hub uses."""
    names = set(dotenv())
    for file, rows in (("members.json", "members"), ("notify.json", "channels")):
        try:
            data = _json(file, {})
        except ConfigError:
            continue
        for row in (data.get(rows) if isinstance(data, dict) else None) or []:
            if isinstance(row, dict):
                quota = row.get("quota") if isinstance(row.get("quota"), dict) else {}
                lists = [x for x in (quota.get("env"), row.get("env")) if isinstance(x, list)]
                names.update(env_name(x) for x in [row.get("key_env"), *sum(lists, [])] if isinstance(x, str))
    return names


def child_environment(allowed=()):
    """The computer's own environment without the keys the hub uses, plus the ones this program was given by name."""
    names = key_names()
    env = {k: v for k, v in os.environ.items() if k not in names}
    return dict(env, **{env_name(name): secret(name) for name in allowed if secret(name)})


def env_names(value, what):
    if not all(ENV_NAME.fullmatch(x) for x in _list(value, what, True)):
        raise ConfigError(f"{what} must list names of variables, not keys")
    return value


def redactor(*values):
    """Read the configured keys once for a batch of messages, without caching them across requests."""
    hidden = sorted((v for v in (*values, *map(secret, key_names())) if v and len(v) > 7), key=len, reverse=True)

    def hide(text):
        for value in hidden:
            text = text.replace(value, "[hidden]")
        return SECRET.sub("[hidden]", text)
    return hide


def redact(text, *values):
    return redactor(*values)(text)


def _strings(value):
    if isinstance(value, str):
        yield value
    elif isinstance(value, dict):
        for item in value.values():
            yield from _strings(item)
    elif isinstance(value, list):
        for item in value:
            yield from _strings(item)


def _list(value, what, empty=False):
    if not isinstance(value, list) or not all(isinstance(x, str) for x in value) or not (value or empty):
        raise ConfigError(f"{what} must be a list of strings")
    return value


def command_list(value, what="command"):
    """A command is a list, never one string, so nothing is ever parsed by a shell."""
    return _list(value, what)


def expand(value):
    return [sys.executable if x == "{python}" else x.replace("{hub}", str(ROOT)).replace("{local}", str(LOCAL)) for x in value]


# Installers often use these folders without adding them to PATH.
FOLDERS = (".local/bin", "AppData/Roaming/npm", "AppData/Local/agy/bin", ".npm-global/bin")
# The Claude desktop app keeps its own copy of Claude Code here. The folder name changes with each update.
CLAUDE_APP = ("AppData/Roaming/Claude/claude-code/*/claude.exe", "AppData/Local/Claude-Data/*/claude-code/*/*/claude.exe")
_codex_app = None


def desktop_copy(name):
    """The copy that a Windows desktop app brings along, or None."""
    global _codex_app
    if os.name != "nt":
        return None
    if name == "claude":
        return max((p for pattern in CLAUDE_APP for p in Path.home().glob(pattern)), key=lambda p: p.stat().st_mtime, default=None)
    if name == "codex":
        if not (_codex_app and _codex_app.is_file()):
            try:
                place = subprocess.run(["powershell.exe", "-NoProfile", "-NonInteractive", "-Command", "(Get-AppxPackage OpenAI.Codex).InstallLocation"],
                                       capture_output=True, text=True, timeout=10, creationflags=subprocess.CREATE_NO_WINDOW).stdout.strip()
            except (OSError, subprocess.SubprocessError):
                place = ""
            _codex_app = Path(place, "app/resources/codex.exe") if place else None
        return _codex_app if _codex_app and _codex_app.is_file() else None
    return None


def program(name):
    found = shutil.which(name)
    if not found and Path(name).name == name:
        found = shutil.which(name, path=os.pathsep.join(str(Path.home() / x) for x in FOLDERS)) or desktop_copy(name)
    return str(Path(found).resolve()) if found else None


def member(raw):
    """Check one entry and fill in the defaults."""
    if not isinstance(raw, dict):
        raise ConfigError("each member must be an object")
    key = raw.get("id")
    if not isinstance(key, str) or not ID.fullmatch(key) or key == "user":
        raise ConfigError("id must be lowercase letters, digits, - or _")
    kind = raw.get("kind")
    if kind not in ("cli", "api"):
        raise ConfigError(f'{key}: kind must be "cli" or "api"')
    unknown = set(raw) - COMMON - (CLI_FIELDS if kind == "cli" else API_FIELDS)
    if unknown:
        raise ConfigError(f"{key}: unknown setting {', '.join(sorted(unknown))}")
    if any(SECRET.search(x) for x in _strings(raw)):
        raise ConfigError(f"{key}: this looks like a real key. Put it in an environment variable or local/.env and name it in key_env")
    row = dict(raw, name=(str(raw.get("name") or "").strip() or key)[:40], enabled=raw.get("enabled", True) is True)
    row["models"] = _list(raw.get("models", []), f"{key}: models", True)
    if not all(MODEL.fullmatch(x) for x in row["models"]):
        raise ConfigError(f"{key}: a model name has characters that aren't allowed")
    if raw.get("efforts") is not None and not all(re.fullmatch("[a-z]{1,20}", x) for x in _list(raw["efforts"], f"{key}: efforts", True)):
        raise ConfigError(f"{key}: efforts must be words such as low or high")
    row["timeout"] = raw.get("timeout", 900)
    if type(row["timeout"]) is not int or not 10 <= row["timeout"] <= 7200:
        raise ConfigError(f"{key}: timeout must be 10 to 7200 seconds")
    if raw.get("color") is not None and not re.fullmatch(r"#[0-9a-fA-F]{6}", str(raw["color"])):
        raise ConfigError(f"{key}: color must look like #2b62d2")
    (_cli if kind == "cli" else _api)(key, row)
    _quota(key, row)
    return row


def _cli(key, row):
    command = command_list(row.get("command"), f"{key}: command")
    access = row.setdefault("access", {})
    if not isinstance(access, dict) or set(access) - {"read", "edit"}:
        raise ConfigError(f'{key}: access may only have "read" and "edit"')
    for name in access:
        _list(access[name], f"{key}: access.{name}", True)
    if access and "{access}" not in command:
        raise ConfigError(f'{key}: put "{{access}}" in command where the access arguments go')
    row.setdefault("model_args", ["--model", "{model}"])
    _list(row["model_args"], f"{key}: model_args", True)
    if "effort_args" in row:
        _list(row["effort_args"], f"{key}: effort_args", True)
    if row["models"] and "{model}" not in command:
        raise ConfigError(f'{key}: put "{{model}}" in command where the model arguments go')
    row.setdefault("output", "text")
    if row["output"] not in ("text", "json"):
        raise ConfigError(f'{key}: output must be "text" or "json"')
    if row["output"] == "json" and not isinstance(row.get("answer_path"), str):
        raise ConfigError(f"{key}: json output needs answer_path, such as result")
    env = row.setdefault("env", {})
    if not isinstance(env, dict) or not all(ENV_NAME.fullmatch(k) and isinstance(v, str) for k, v in env.items()):
        raise ConfigError(f"{key}: env must map names to text")
    for name in ("env_remove", "env_keep"):
        env_names(row.setdefault(name, []), f"{key}: {name}")


def _api(key, row):
    if row.get("style") not in ("openai-chat", "anthropic-messages"):
        raise ConfigError(f'{key}: style must be "openai-chat" or "anthropic-messages"')
    try:
        url = urlsplit(row.get("base_url") or "")
        local = url.hostname in ("127.0.0.1", "localhost", "::1")
        url.port
    except ValueError:
        raise ConfigError(f"{key}: base_url isn't a valid address") from None
    if not url.hostname or url.scheme not in ("http", "https") or url.username or url.query or url.fragment:
        raise ConfigError(f"{key}: base_url must be a plain address such as https://api.example.com/v1")
    if url.scheme == "http" and not local:
        raise ConfigError(f"{key}: base_url must use https unless it is on this computer")
    if not row["models"]:
        raise ConfigError(f"{key}: list at least one model")
    if row.get("key_env") is not None and not (isinstance(row["key_env"], str) and ENV_NAME.fullmatch(row["key_env"])):
        raise ConfigError(f"{key}: key_env is the name of an environment variable, not the key")
    if type(row.setdefault("max_tokens", 8192)) is not int or not 1 <= row["max_tokens"] <= 200000:
        raise ConfigError(f"{key}: max_tokens must be a whole number")


def _quota(key, row):
    quota = row.get("quota")
    if quota is None:
        return
    if not isinstance(quota, dict) or set(quota) - {"command", "unsupported", "skip", "env"} or len({"command", "unsupported", "skip"} & set(quota)) != 1:
        raise ConfigError(f'{key}: quota needs one of "command", "unsupported" with a reason, or "skip": true')
    if "command" in quota:
        command_list(quota["command"], f"{key}: quota.command")
        env_names(quota.get("env", []), f"{key}: quota.env")
    elif "skip" in quota:
        if quota["skip"] is not True:
            raise ConfigError(f'{key}: quota.skip can only be true')
    elif not isinstance(quota["unsupported"], str) or not quota["unsupported"].strip():
        raise ConfigError(f"{key}: say why quota is unsupported")


def members():
    """Return the usable members and a list of problems. One bad entry never hides the others."""
    try:
        data = _json("members.json", None)
    except ConfigError as exc:
        return [], [str(exc)]
    if data is None:
        return [], []
    if not isinstance(data, dict) or not isinstance(data.get("members"), list):
        return [], ['members.json must look like {"members": [...]}']
    good, problems = [], []
    for raw in data["members"]:
        try:
            row = member(raw)
            if any(x["id"] == row["id"] for x in good):
                raise ConfigError(f"{row['id']}: this id is used twice")
            if row["enabled"]:
                good.append(row)
        except ConfigError as exc:
            problems.append(str(exc))
    return good, problems


def settings(data=None):
    data = _json("settings.json", {}) if data is None else data
    if not isinstance(data, dict) or set(data) - set(SETTINGS):
        raise ConfigError("settings.json may only have " + ", ".join(SETTINGS))
    row = dict(SETTINGS, **data)
    limits = {"port": (1024, 65535), "quota_minutes": (5, 1440), "quota_basis": (0, 720), "quota_low": (0, 100), "history_chars": (2000, 400000)}
    for name, (low, high) in limits.items():
        if type(row[name]) is not int or not low <= row[name] <= high:
            raise ConfigError(f"settings.json: {name} must be {low} to {high}")
    for name in ("browser", "quota_auto", "popup", "popup_title"):
        if type(row[name]) is not bool:
            raise ConfigError(f"settings.json: {name} must be true or false")
    if not isinstance(row["popup_events"], list) or any(x not in EVENTS for x in row["popup_events"]):
        raise ConfigError("settings.json: popup_events may only have " + ", ".join(EVENTS))
    if row["language"] not in ("auto", "en", "zh", "ko", "ja"):
        raise ConfigError("settings.json: language must be auto, en, zh, ko or ja")
    return row


saving = threading.Lock()


def picked(data):
    """A choice about notices from the page: on, title and single events, such as {"events": {"done": false}}."""
    events = data.get("events", {})
    if any(type(data.get(k, True)) is not bool for k in ("on", "title")) or not isinstance(events, dict) \
            or any(k not in EVENTS or type(v) is not bool for k, v in events.items()):
        raise ConfigError("Check the notification settings")


def merged(events, changes):
    """Only the events that were changed, so that two quick clicks can't undo each other."""
    return [e for e in EVENTS if changes.get(e, e in events)]


def save_settings(changes):
    """Change some settings and keep the rest of the user's file. Nothing is written if a value isn't allowed.
    changes may be a function that gets the settings as they are now."""
    with saving:  # Two changes at once must both stay.
        old = _json("settings.json", {})
        old = old if isinstance(old, dict) else {}
        new = dict(old, **(changes(settings(old)) if callable(changes) else changes))
        settings(new)
        write_json("settings.json", new)


def fingerprint(row):
    """Changing how a member is connected locks it again until it passes a new check."""
    fields = {k: v for k, v in row.items() if k in CLI_FIELDS | API_FIELDS | {"kind"}}
    if row["kind"] == "api":
        fields["models"] = row["models"]
    elif row["models"]:
        fields["default_model"] = row["models"][0]
    mark = hashlib.sha256(json.dumps(fields, sort_keys=True).encode())
    for part in expand(row.get("command", [])):
        path = Path(part)
        if path.is_absolute() and path.is_file() and (path.is_relative_to(LOCAL) or path.is_relative_to(ROOT)):
            mark.update(path.read_bytes())
    return mark.hexdigest()


def scratch(prefix):
    """A new empty folder. Python's own temporary folders on Windows admit only the owner of each file,
    and an assistant's sandbox may write as another account, so the user couldn't read the result."""
    if os.name != "nt":
        return Path(tempfile.mkdtemp(prefix=prefix))
    folder = Path(tempfile.gettempdir()) / (prefix + uuid.uuid4().hex)
    folder.mkdir()  # It takes the rights of the user's own Temp folder.
    return folder


def private_folder():
    """local/ is for this user only. Windows takes the rights from the folder above."""
    LOCAL.mkdir(parents=True, exist_ok=True)
    if os.name != "nt":
        LOCAL.chmod(0o700)


def write_json(name, data):
    private_folder()
    path, temp = LOCAL / name, LOCAL / f"{name}.{os.getpid()}-{threading.get_ident()}.tmp"
    try:
        temp.write_text(json.dumps(data, indent=2, ensure_ascii=False) + "\n", "utf8")
        patiently(lambda: os.replace(temp, path))
    finally:
        temp.unlink(missing_ok=True)
