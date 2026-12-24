"""Sends short notices through commands the user's AI set up. The notice arrives as JSON on standard input."""
import json
import threading
import time

from . import config, popup, runner, words

EVENTS = config.EVENTS
RESULTS = {}
SENDING, LOCK = set(), threading.Lock()  # Threads that still send something


def everyone(data=None):
    """All chat apps that are set up, also those the user turned off."""
    data = config._json("notify.json", {"channels": []}) if data is None else data
    rows = data.get("channels") if isinstance(data, dict) else None
    if not isinstance(rows, list):
        raise config.ConfigError('notify.json must look like {"channels": [...]}')
    for row in rows:
        if not isinstance(row, dict) or set(row) - {"name", "command", "events", "include_title", "enabled", "env"}:
            raise config.ConfigError("notify.json: a channel may only have name, command, events, env, include_title and enabled")
        if not isinstance(row.get("name"), str) or not config.ID.fullmatch(row["name"]):
            raise config.ConfigError("notify.json: name must be lowercase letters, digits, - or _")
        config.command_list(row.get("command"), f"{row['name']}: command")
        if any(config.SECRET.search(x) for x in config._strings(row)):
            raise config.ConfigError(f"{row['name']}: keep keys and webhook addresses in local/.env")
        config.env_names(row.get("env", []), f"{row['name']}: env")
        events = row.get("events", list(EVENTS))
        if not isinstance(events, list) or set(events) - set(EVENTS):
            raise config.ConfigError(f"{row['name']}: events may only be " + ", ".join(EVENTS))
    return rows


def channels():
    return [r for r in everyone() if r.get("enabled", True)]


def one(name, rows=None):
    """The entry with this name, or None. Two entries with one name can't be told apart on the page."""
    found = [r for r in (everyone() if rows is None else rows) if r["name"] == name]
    if len(found) > 1:
        raise config.ConfigError("Two chat apps have the same name. Rename one in local/notify.json")
    return found[0] if found else None


def change(name, data):
    """What the user picks on the page for one chat app. The rest of its entry stays as it is."""
    config.picked(data)
    with config.saving:
        saved = config._json("notify.json", {"channels": []})
        row = one(name, everyone(saved))
        if row is None:
            return False
        for key, place in (("on", "enabled"), ("title", "include_title")):
            if key in data:
                row[place] = data[key]
        if "events" in data:
            row["events"] = config.merged(row.get("events", EVENTS), data["events"])
        config.write_json("notify.json", saved)
    return True


def start(target, *args):
    """Run it on the side. busy() knows about it from the first moment."""
    def run():
        try:
            target(*args)
        finally:
            with LOCK:
                SENDING.discard(thread)
    thread = threading.Thread(target=run, daemon=True)
    with LOCK:
        SENDING.add(thread)
    thread.start()


def busy():
    with LOCK:
        return bool(SENDING)


def send(channel, notice):
    """One try, no retry, so a message never arrives twice."""
    try:
        args = config.expand(channel["command"])
        exe = config.program(args[0])
        if not exe:
            raise runner.RunError(f"The program {args[0]} was not found")
        env = dict(config.child_environment(channel.get("env", [])), AI_HUB_LOCAL=str(config.LOCAL))
        code, out, err = runner.execute([exe, *args[1:]], str(config.ROOT), env, json.dumps(notice, ensure_ascii=False).encode("utf8"), 25)
        error = (config.redact(runner.clean(err or out), *map(config.secret, channel.get("env", [])))[-300:] or f"Exit code {code}") if code else None
    except runner.RunError as exc:
        error = str(exc)
    RESULTS[channel["name"]] = dict(at=time.time(), error=error)
    return error


def task_notice(status, key, setup, title, names, port):
    who = ", ".join(names.get(x, x) for x in setup["members"])
    return dict(event=status, title="AI Collaborator", text=words.say(status, who), task_title=config.redact(title), url=f"http://127.0.0.1:{port}/#{key}")


def publish(notice):
    """Task titles are private. A channel gets them only if it asks with include_title."""
    title = notice.pop("task_title", None)
    if show := popup.offer(notice, title):
        start(popup.show, *show)
    try:
        rows = [c for c in channels() if notice["event"] in c.get("events", EVENTS)]
    except config.ConfigError:
        return
    for row in rows:
        body = dict(notice, text=f"{notice['text']}: {title}") if title and row.get("include_title") is True else notice
        start(send, row, body)
