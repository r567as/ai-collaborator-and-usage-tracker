"""Which models and effort levels each assistant offers, and which one it uses unless a task says otherwise.

Programs and APIs are asked for their list. That sends no message to a model. The lists live in local/models.json,
apart from the connection, so a new list never locks an assistant."""
import json
from pathlib import Path
import re
import shutil
import subprocess
import threading
import time
import urllib.error
import urllib.request

from . import config, runner

FILE = "models.json"
LEVELS = ("none", "minimal", "low", "medium", "high", "xhigh", "max", "ultra")
LEVEL = re.compile(r"[a-z]{1,20}")
# Efforts that a provider documents but doesn't report. A list called "efforts" in members.json wins.
KNOWN_APIS = {"https://api.deepseek.com": ["low", "medium", "high", "max"]}
# These also list models from other makers. Only the makers the user has chosen a model from are kept.
MIXED_APIS = {"https://ark.cn-beijing.volces.com/api/v3", "https://api.minimax.cn/v1"}
SHOW = 20  # A longer list from an API is only shown in full on the models page. The user ticks what they need.
lock = threading.Lock()


def tool(member):
    """The program behind a member, if the hub knows how to ask it for its models."""
    if member["kind"] == "api":
        return "api"
    command = config.expand(member["command"])  # Only the program itself counts, not a word among its options.
    if any(Path(x) == config.ROOT / "adapters" / "ask_agy.py" for x in command[1:4]) and re.fullmatch(r"py|pythonw?[\d.]*", Path(command[0]).stem.lower()):
        return "agy"
    name = re.sub(r"\.(exe|cmd|bat)$", "", Path(command[0]).name.lower())
    return name if name in ("agy", "claude", "codex") else None


def saved():
    data = config._json(FILE, {})
    data = data if isinstance(data, dict) else {}
    return {k: data[k] if isinstance(data.get(k), dict) else {} for k in ("found", "default", "picked", "routes", "news", "daily")}


def change(kind, key, value):
    with lock:
        data = saved()
        if value is None:
            data[kind].pop(key, None)
        else:
            data[kind][key] = value
        config.write_json(FILE, data)


def efforts_of(member, row):
    if member.get("efforts") is not None:
        return member["efforts"]
    known = KNOWN_APIS.get(member["base_url"].rstrip("/").removesuffix("/v1"), []) if member["kind"] == "api" else []
    return row.get("efforts") or known


def choices(member, data=None):
    """{model: {"name": label, "efforts": [...]}}. The name "" stands for the program's own default."""
    member = member.get("_api", member)  # Codex supplies tools. This provider still supplies the models.
    data = data or saved()
    found = data["found"].get(member["id"], {}).get("models", {})
    if member["kind"] == "cli" and "{model}" not in member["command"]:
        return {"": dict(name="", efforts=[])}
    rows = {}
    for name in member["models"]:
        rows[name] = dict(name=found.get(name, {}).get("name") or name, efforts=efforts_of(member, found.get(name, {})))
    if not rows:
        rows[""] = dict(name="", efforts=efforts_of(member, found.get("", {})))
    picked = data["picked"].get(member["id"])
    if picked is None:
        picked = list(found) if member["kind"] == "cli" or len(found) <= SHOW else []
    for name in picked:
        if name and name in found and name not in rows:
            rows[name] = dict(name=found[name].get("name") or name, efforts=efforts_of(member, found[name]))
    return rows


def valid(member, model, effort, data=None):
    rows = choices(member, data)
    return model in rows and (not effort or effort in rows[model]["efforts"])


def default(member, data=None):
    """What the user chose on the models page, as long as it still exists. Otherwise the first model."""
    data = data or saved()
    pair = data["default"].get(member["id"])
    if isinstance(pair, list) and len(pair) == 2 and all(isinstance(x, str) for x in pair) and valid(member, *pair, data):
        return pair
    return [next(iter(choices(member, data))), ""]


# Asking for the lists

def clean(rows):
    out = {}
    for name, row in rows.items():
        if name == "" or config.MODEL.fullmatch(name):
            levels = [x for x in row.get("efforts") or [] if isinstance(x, str) and LEVEL.fullmatch(x)]
            out[name] = dict(name=str(row.get("name") or name)[:60], efforts=sorted(levels, key=lambda x: LEVELS.index(x) if x in LEVELS else 99),
                             **({"bare": True} if row.get("bare") else {}))
    if not any(out):
        raise runner.RunError("No models were found")
    return out


def talk(args, requests, wanted, member, timeout=30):
    """Write a few JSON lines to a program and collect the answers by their id. The program is ended afterwards."""
    folder = config.scratch("ai-hub-models-")
    try:
        code, out, err = runner.execute(args, str(folder), runner.environment(member), "".join(json.dumps(x) + "\n" for x in requests).encode(), timeout, done=wanted)
    finally:
        shutil.rmtree(folder, ignore_errors=True)
    rows = []
    for line in out.decode("utf8", "replace").splitlines():
        try:
            rows.append(json.loads(line))
        except ValueError:
            continue
    return [x for x in rows if isinstance(x, dict)]


def from_claude(exe, member):
    """The list Claude Code gives to programs that embed it. No message is sent."""
    args = [exe, "-p", "--no-session-persistence", "--strict-mcp-config", "--tools", "", "--input-format", "stream-json", "--output-format", "stream-json", "--verbose"]
    ask = dict(type="control_request", request_id="models", request=dict(subtype="initialize"))
    for row in talk(args, [ask], b'"control_response"', member):
        if row.get("type") == "control_response":
            models = ((row.get("response") or {}).get("response") or {}).get("models") or []
            return {("" if m.get("value") == "default" else str(m.get("value") or "")): dict(name=m.get("displayName"), efforts=m.get("supportedEffortLevels"))
                    for m in models if isinstance(m, dict)}
    return {}


def from_codex(exe, member):
    asks = [dict(id=1, method="initialize", params=dict(clientInfo=dict(name="ai_hub", title="AI Collaborator", version="1.0"))),
            dict(method="initialized"), dict(id=2, method="model/list", params={})]
    for row in talk([exe, "app-server"], asks, b'"id":2', member):
        if row.get("id") == 2 and isinstance(row.get("result"), dict):
            rows = {}
            for m in row["result"].get("data") or []:
                if isinstance(m, dict) and not m.get("hidden"):
                    levels = [x.get("reasoningEffort") for x in m.get("supportedReasoningEfforts") or [] if isinstance(x, dict)]
                    rows[str(m.get("id") or "")] = dict(name=m.get("displayName"), efforts=levels)
                    if m.get("isDefault"):
                        rows[""] = dict(name="", efforts=levels)
            return rows
    return {}


def from_agy(exe, member):
    """Antigravity puts the effort at the end of the model's name, so models are grouped here."""
    folder = config.scratch("ai-hub-models-")
    try:
        code, out, err = runner.execute([exe, "models"], str(folder), runner.environment(member), timeout=30)
    finally:
        shutil.rmtree(folder, ignore_errors=True)
    rows = {}
    for line in runner.clean(out).splitlines():
        name, mark, label = line.partition("\t")
        if not mark or not config.MODEL.fullmatch(name.strip()):
            continue
        name, label = name.strip(), label.strip()
        base, _, level = name.rpartition("-")
        if base and level in LEVELS:
            row = rows.setdefault(base, dict(name=re.sub(r"\s*\([^()]*\)$", "", label), efforts=[]))
            row["efforts"].append(level)
        else:
            rows[name] = dict(rows.get(name, dict(efforts=[])), name=label, bare=True)  # It also exists without an effort.
    return rows


def maker(name):
    return re.split(r"[-_./:]", name.lower())[0]


def writes_text(row):
    """False only if the provider says that a model makes something else, such as pictures, video or embeddings."""
    kinds = row.get("modalities")
    kinds = kinds.get("output_modalities") if isinstance(kinds, dict) else None
    if isinstance(kinds, list) and kinds:
        return "text" in kinds
    return not str(row.get("domain") or "").endswith("Generation") and "embedding" not in row["id"].lower()


def left_out(member, rows):
    """The names in a provider's list that aren't offered here. A model in members.json is always offered."""
    out = {m["id"] for m in rows if not writes_text(m)}
    if member["base_url"].rstrip("/") in MIXED_APIS:
        data = saved()
        pair, picked = data["default"].get(member["id"]), data["picked"].get(member["id"])
        used = [*member["models"], *(picked if isinstance(picked, list) else []), *(pair[:1] if isinstance(pair, list) else [])]
        makers = {maker(x) for x in used if isinstance(x, str) and x}
        if any(maker(m["id"]) in makers for m in rows):  # Otherwise the user has only named an endpoint of their own.
            out |= {m["id"] for m in rows if maker(m["id"]) not in makers}
    return out


def from_api(member):
    """GET /models, which both API styles document. It costs nothing. A model that isn't offered here has None."""
    key = config.secret(member["key_env"]) if member.get("key_env") else ""
    if member.get("key_env") and not key:
        raise runner.RunError(f"{member['name']}: {member['key_env']} isn't set")
    headers = {"User-Agent": "ai-hub"}
    if member["style"] == "anthropic-messages":
        headers.update({"anthropic-version": "2023-06-01", **({"x-api-key": key} if key else {})})
    elif key:
        headers["Authorization"] = f"Bearer {key}"
    address = member["base_url"].rstrip("/") + "/models" + ("?limit=1000" if member["style"] == "anthropic-messages" else "")
    try:
        with urllib.request.build_opener(runner.NoRedirect, *runner.no_proxy(address)).open(urllib.request.Request(address, headers=headers), timeout=20) as reply:
            data = json.loads(reply.read(runner.OUTPUT_LIMIT))
        rows, out = {}, left_out(member, data["data"])
        for m in data["data"]:
            if m["id"] in out:
                rows[m["id"]] = None
                continue
            effort = (m.get("capabilities") or {}).get("effort") or {}
            rows[m["id"]] = dict(name=m.get("display_name"), efforts=[k for k, v in effort.items() if k in LEVELS and isinstance(v, dict) and v.get("supported")])
        return rows
    except urllib.error.HTTPError as exc:
        exc.close()
        raise runner.RunError(f"{member['name']} answered with HTTP {exc.code}") from None
    except (KeyError, TypeError, AttributeError, ValueError):
        raise runner.RunError(f"{member['name']} sent an answer in an unexpected format") from None
    except OSError as exc:
        raise runner.RunError(f"{member['name']} could not be reached: {config.redact(str(getattr(exc, 'reason', None) or type(exc).__name__), key)}") from None


def slim(rows):
    return {k: [v.get("name") or k, v.get("efforts") or []] for k, v in rows.items() if k}


def news(member, data=None):
    """What changed in a list since the user last saw it, or None. "usual" is the user's own default, if it is gone."""
    data = data or saved()
    before, now = data.get("news", {}).get(member["id"]), slim(data["found"].get(member["id"], {}).get("models", {}))
    if not isinstance(before, dict):
        return None
    pair = data["default"].get(member["id"])
    lost = pair[0] if isinstance(pair, list) and pair and pair[0] in before and pair[0] not in now and pair[0] not in choices(member, data) else None
    out = dict(added=[v[0] for k, v in now.items() if k not in before], gone=[v[0] for k, v in before.items() if k not in now],
               efforts=[dict(name=v[0], now=v[1]) for k, v in now.items() if k in before and before[k][1] != v[1]], usual=before[lost][0] if lost else None)
    return out if any(out.values()) else None


def seen(ids):
    for key in ids:
        change("news", key, None)


def refresh(member):
    """Ask one member for its list and keep it. After a failure the old list stays."""
    kind, old, out = tool(member), saved()["found"].get(member["id"], {}), set()
    try:
        if not kind:
            raise runner.RunError(f"{member['name']} has no known way to list its models. Write them in local/members.json")
        if kind == "api":
            rows = from_api(member)
        else:
            exe = config.program(kind if member["command"][0] == "{python}" else config.expand(member["command"])[0])
            if not exe:
                raise runner.RunError(f"The program {kind} was not found")
            rows = dict(claude=from_claude, codex=from_codex, agy=from_agy)[kind](exe, member)
        out = {k for k, v in rows.items() if v is None}
        now = dict(models=clean({k: v for k, v in rows.items() if v is not None}), at=time.time(), error=None)
    except (runner.RunError, OSError, subprocess.SubprocessError) as exc:
        now = dict(old, error=str(exc) if isinstance(exc, runner.RunError) else type(exc).__name__)
    except Exception as exc:
        now = dict(old, error=f"The hub hit an error: {type(exc).__name__}")
    # Kept until the user has seen what is new. A model that is still there but no longer offered here isn't gone.
    waiting = saved()["news"].get(member["id"])
    before = {k: v for k, v in (waiting if isinstance(waiting, dict) else slim(old.get("models") or {})).items() if k not in out}
    if isinstance(waiting, dict) and before != waiting or waiting is None and before and before != slim(now["models"]):
        change("news", member["id"], before)
    change("found", member["id"], now)
    return now


def refresh_all(members):
    out = {}
    jobs = [threading.Thread(target=lambda m=m: out.update({m["id"]: refresh(m)}), daemon=True) for m in members]
    for job in jobs:
        job.start()
    for job in jobs:
        job.join(60)
    return out


def view(member, data=None):
    """For the page."""
    data = data or saved()
    found = data["found"].get(member["id"], {})
    return dict(choices=[dict(id=k, **v) for k, v in choices(member, data).items()], default=default(member, data),
                listed=[dict(id=k, name=v.get("name") or k) for k, v in found.get("models", {}).items() if k],
                asked=found.get("at"), problem=found.get("error"), can_ask=bool(tool(member)))


def arguments(member, model, effort):
    """The command line parts that choose a model and an effort level."""
    kind = tool(member)
    if kind == "agy" and model:
        levels = choices(member).get(model, {}).get("efforts") or []
        if levels and (effort or not saved()["found"].get(member["id"], {}).get("models", {}).get(model, {}).get("bare")):
            model, effort = f"{model}-{effort or ('medium' if 'medium' in levels else levels[0])}", ""
    args = [x.replace("{model}", model) for x in member["model_args"]] if model else []
    if effort:
        args += [x.replace("{effort}", effort) for x in member.get("effort_args", ["--effort", "{effort}"])]
    return args
