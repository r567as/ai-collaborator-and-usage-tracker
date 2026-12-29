"""Remaining usage. Each reader is a small command the user's AI set up and prints JSON:

{"windows": [{"name": "5 hours", "left_percent": 62, "resets_at": "2026-01-31T18:00:00+00:00"}],
 "balances": [{"name": "Credit", "amount": 12.5, "currency": "USD"}],
 "as_of": "2026-01-31T15:20:00+00:00", "plan": "plus", "complete": true}

plan and complete are optional. complete: the windows are all this account has, so a missing one is really gone."""
import bisect
import csv
from datetime import datetime, timezone
import io
import json
import math
import re
import threading
import time

from . import accounts, check, config, runner


def moment(value):
    if value is None:
        return None
    if not isinstance(value, str):
        raise ValueError("times must be text such as 2026-01-31T18:00:00+00:00")
    try:
        at = datetime.fromisoformat(value.replace("Z", "+00:00"))
    except ValueError:  # Python's own message would repeat the value, and that could be anything.
        raise ValueError("times must be text such as 2026-01-31T18:00:00+00:00") from None
    if at.tzinfo is None:
        raise ValueError("times need a time zone")
    return at.astimezone(timezone.utc).isoformat(timespec="seconds")


def number(value, low, high):
    if type(value) not in (int, float) or not math.isfinite(value) or not low <= value <= high:
        raise ValueError(f"numbers must be {low} to {high}")
    return round(value, 4)


def plan_name(value):
    """A short name such as "plus". Anything else, above all an address, is left out."""
    name = value.strip().lower() if isinstance(value, str) else ""
    return name if re.fullmatch(r"[\w .+-]{1,40}", name) and name not in ("unknown", "none", "null", "n/a") and config.redact(name) == name else None


def parse(text):
    data = json.loads(text)
    if not isinstance(data, dict):
        raise ValueError("the reader must print one JSON object")
    rows = []
    for x in data.get("windows") or []:
        rows.append(dict(name=config.redact(str(x["name"]))[:40], kind="percent", value=number(x["left_percent"], 0, 100),
                         resets_at=moment(x.get("resets_at"))))
    for x in data.get("balances") or []:
        rows.append(dict(name=config.redact(str(x["name"]))[:40], kind="amount", value=number(x["amount"], -1e9, 1e12), unit=config.redact(str(x["currency"])).strip()[:8]))
    if not rows:
        raise ValueError("the reader returned no usage")
    if len(rows) > 20 or len({r["name"] for r in rows}) != len(rows):
        raise ValueError("use up to 20 rows with different names")
    extra = dict(plan=plan) if (plan := plan_name(data.get("plan"))) else {}
    if data.get("complete") is True:
        extra["complete"] = True
    return [dict(r, **extra) for r in rows], moment(data.get("as_of"))


def read(member):
    args = config.expand(member["quota"]["command"])
    exe = config.program(args[0])
    if not exe:
        raise runner.RunError(f"The program {args[0]} was not found")
    env = dict(config.child_environment(member["quota"].get("env", [])), AI_HUB_LOCAL=str(config.LOCAL))
    code, out, err = runner.execute([exe, *args[1:]], str(config.ROOT), env, timeout=40, limit=200000)
    if code:
        raise runner.RunError(config.redact(runner.clean(err or out), *map(config.secret, member["quota"].get("env", [])))[-300:] or f"Exit code {code}")
    try:
        return parse(runner.clean(out))
    except (ValueError, KeyError, TypeError, AttributeError) as exc:
        raise runner.RunError(f"The reader's answer isn't valid: {exc}") from None


LENGTH = re.compile(r"(\d+) (minute|hour|day|week|month)s?$")
SECONDS = dict(minute=60, hour=3600, day=86400, week=604800, month=2592000)
DAY, ROUGH = 86400, 12 * 3600  # A forecast this early in a period is marked as rough.


def length(name):
    """How long a limit runs, from a name such as "Gemini: 5 hours". None if the name doesn't say."""
    found = LENGTH.search(name)
    return int(found[1]) * SECONDS[found[2]] if found else None


def stamp(value):
    return datetime.fromisoformat(value).timestamp() if value else None


def fits(gap, every):
    """Whether the hub kept reading between two readings."""
    return gap <= every * 90 + 120


def reset_between(old, new):
    """The moment of a known reset between two readings, "early" if the limit seems to have begun again without one, or None.
    Some providers report values that go up a little and down again. That is no reset, and neither is what the user called a fluctuation."""
    due, now_due = stamp(old["resets_at"]), stamp(new["resets_at"])
    if due and old["at"] < due <= new["at"]:
        return due
    rise = round(new["value"] - old["value"], 4)
    moved = not (due and now_due) or abs(now_due - due) >= accounts.MOVED
    if due and new["at"] < due <= new["at"] + accounts.SOON and rise > 1 and (new["value"] >= 100 or moved):
        return new["at"]  # The clocks of the provider and this computer can differ a little.
    return "early" if rise > 1 and (new["value"] >= 100 or rise >= 10 and moved) and not new.get("normal") else None


def unit_of(row):
    return row["kind"], (row.get("unit") or "").strip().casefold()


def spent(rows, since, until, day=None):
    """What was used between two moments, counting only what readings show.
    Returns {"used", "added", "partial"}. partial: something may be missing. day() collects the daily amounts."""
    out = dict(used=0.0, added=0.0, partial=False)
    seen = False
    for old, new in zip(rows, rows[1:]):
        if new["at"] < since or new["at"] >= until:
            continue
        reset = reset_between(old, new) if new["kind"] == "percent" else None
        if old["at"] < since - 7200 and (reset in (None, "early") or reset < since):  # Too long before the range to say on which side of it the usage was.
            out["partial"] |= old["value"] != new["value"]
            continue
        seen = True
        if new.get("fresh"):
            out["partial"] = True  # Another plan or a reset by hand lies in between, so the difference isn't use.
            continue
        change = old["value"] - new["value"]
        if new["kind"] == "percent":
            if reset == "early":
                out["partial"], change = True, 0
            elif reset:
                out["partial"] |= reset - max(old["at"], since) > 120 and old["value"] > 0
                change = 100 - new["value"]
            elif not old["resets_at"] and new["at"] - old["at"] > 7200:
                out["partial"] = True  # The limit may have begun again without anyone seeing it.
            change = max(0, change)
        elif change < 0:
            out["added"] -= change
            change = 0
        out["used"] += change
        if day and change:
            day(new["at"], change)
    return dict(out, used=round(out["used"], 4), added=round(out["added"], 4)) if seen else None


def forecast(rows, basis=0):
    """When a limit runs out if usage goes on like this. Returns (moment, rough) or None if it can't be said."""
    start, everything = 0, rows
    for i in range(1, len(rows)):
        if reset_between(rows[i - 1], rows[i]) or rows[i].get("fresh"):
            start = i
    rows, now = rows[start:], rows[-1]
    long, due = length(now["name"]), stamp(now["resets_at"])
    begin = due - long if due and long else None
    if len(rows) < 3:
        return None
    # The period began full, so its first moment counts too. That isn't so if the limit went up or down in the middle of it.
    if begin and begin <= rows[0]["at"] and not rows[0].get("fresh") and (not start or begin >= everything[start - 1]["at"]):
        points = [(begin, 100.0)] + [(r["at"], r["value"]) for r in rows]
    else:
        points = [(r["at"], r["value"]) for r in rows]
    if basis:
        points = [p for p in points if p[0] >= now["at"] - basis * 3600]
    rough = now["at"] - points[0][0] < ROUGH or len(points) < 3
    hours, used = now["at"] - points[0][0], points[0][1] - now["value"]
    if hours < 1800 or used < .5:
        return None
    return now["at"] + now["value"] / (used / hours), rough


def mood(value, ends, due, low):
    """How a limit is doing, from fine to used up."""
    if value <= 0:
        return "empty"
    early = due - ends if ends and due else 0
    plenty = value > 50  # A busy start says little about the whole period, so it is no alarm yet.
    if early >= 3 * DAY and not plenty:
        return "critical"
    if early > DAY and not plenty:
        return "danger"
    if early > 0 or value <= low:
        return "watch"
    return "fine" if ends or due else None


MOODS = (None, "fine", "watch", "danger", "critical", "empty")


def group_mood(rows):
    """A second, empty currency doesn't exhaust a funded wallet. Limits stay independent."""
    current = [row for row in rows if row["state"] != "gone"]
    funded = any(row["kind"] == "amount" and row["value"] > 0 for row in current)
    return max((row.get("mood") for row in current
                if not (funded and row["kind"] == "amount" and row["value"] <= 0)),
               key=MOODS.index, default=None)


class Tracker:
    """Reads usage on a schedule, just before a limit resets, and once more after a failure."""
    def __init__(self, store, notify=None, chores=None):
        self.store, self.notify, self.chores = store, notify or (lambda *a: None), chores or (lambda: None)
        self.latest, self.lock, self.quit = {}, threading.Lock(), threading.Event()
        self.wake, self.one_at_a_time = threading.Event(), threading.Lock()
        self.tidied = 0
        self.last_read, self.again = None, {}  # again: {member: (when, source)}
        self.done_resets = set()

    def readable(self):
        saved = check.passed()
        return [m for m in config.members()[0] if m["id"] not in self.store.disabled() and "command" in (m.get("quota") or {}) and check.state(m, saved)["connected"]]

    def refresh(self, only=None, source="manual"):
        """Read now. Several members are read at the same time and share one moment."""
        with self.one_at_a_time:
            now = time.time()
            members = [m for m in self.readable() if only is None or m["id"] in only]
            jobs = [threading.Thread(target=self.one, args=(m, now, source), daemon=True) for m in members]
            for job in jobs:
                job.start()
            for job in jobs:
                job.join(50)
            if only is None:
                self.last_read = now
            if abs(now - self.tidied) > DAY:
                self.tidied = now
                self.store.forget_quota(now)
            with self.lock:
                failed = [m["id"] for m in members if self.latest.get(m["id"], {}).get("error")]
                for m in members:
                    self.again.pop(m["id"], None)
                if source != "retry":
                    self.again.update({x: (time.time() + (10 if source == "reset" else 60), "retry") for x in failed})
        self.wake.set()

    def one(self, member, now, source):
        key, every = member["id"], 0
        try:
            setting = config.settings()
            every = setting["quota_minutes"] if setting["quota_auto"] else 0
            rows, as_of = read(member)
            at = stamp(as_of) if as_of else now
            if at > now + 300:
                raise runner.RunError("The reader's time is in the future. Check the clock of this computer")
            accounts.stage(self.store, key, at, rows)  # What is left now is low or not, whoever it belongs to.
        except Exception as exc:
            message = config.redact(str(exc)) if isinstance(exc, (runner.RunError, config.ConfigError)) else f"The reader failed: {type(exc).__name__}"
            with self.lock:
                self.latest[key] = dict(self.latest.get(key, {}), error=message, tried=now)
            self.store.add_reading(now, source, key, every, message)
            return
        with self.lock:
            self.latest[key] = dict(at=at, tried=now, error=None)
        self.store.add_reading(now, source, key, every, data=at)
        for row in rows:
            due = stamp(row["resets_at"])
            if row["kind"] != "percent" or due and due <= now:  # An old reading of a period that is over
                continue
            if row["value"] > setting["quota_low"]:
                if row["value"] >= min(100, setting["quota_low"] + 10):  # Not when a reading only goes up and down a little.
                    self.store.write("delete from lows where member=? and name=?", key, row["name"])
                continue
            told = self.store.rows("select until from lows where member=? and name=?", key, row["name"])
            again = not told or told[0]["until"] and stamp(told[0]["until"]) <= now  # Low once more, in a new period
            # It is told once in a period, also after a restart. If nobody gets such notices, it stays open until somebody does.
            if not again or self.notify("quota_low", key, dict(name=member["name"], window=row["name"], left=row["value"])) is not False:
                self.store.write("insert or replace into lows values(?,?,?)", key, row["name"], row["resets_at"])

    def changed(self):
        with self.lock:
            return max((x["tried"] for x in self.latest.values()), default=0)

    # When to read

    def plan(self, now=None):
        """The next automatic reading: (when, source, members or None for everyone). None if it is off."""
        setting = config.settings()
        if not setting["quota_auto"]:
            return None
        now = now or time.time()
        readable = {m["id"] for m in self.readable()}
        if not readable:
            return None
        last = self.last_read or self.store.last_reading()
        jobs = [((last + setting["quota_minutes"] * 60) if last else now, "auto" if self.last_read else "start", None)]
        with self.lock:
            jobs += [(when, source, {who}) for who, (when, source) in self.again.items() if who in readable]
        for row in self.store.newest():
            due = stamp(row["resets_at"])
            if row["member"] in readable and row["kind"] == "percent" and due and now < due and row["at"] < due - 65 and (row["member"], due) not in self.done_resets:
                jobs.append((due - 60, "reset", {row["member"]}))  # Late is fine as long as the reset is still ahead.
        when, source, who = min(jobs, key=lambda x: x[0])
        if who and source == "reset":  # Members whose limits reset at the same time share one reading.
            who = set().union(*(x[2] for x in jobs if x[1] == "reset" and abs(x[0] - when) < 5))
        return max(when, now), source, who

    def loop(self):
        while not self.quit.is_set():
            self.wake.clear()
            try:
                self.chores()
            except Exception:
                pass  # Tidying up can wait. Tracking goes on.
            try:
                job, now = self.plan(), time.time()
                if job and job[0] <= now + 1:
                    if job[1] == "reset":
                        for row in self.store.newest():
                            due = stamp(row["resets_at"])
                            if row["member"] in job[2] and due and now < due < now + 70:
                                self.done_resets.add((row["member"], due))
                    self.refresh(job[2], job[1])
                    self.quit.wait(1)
                    continue
                wait = min(job[0] - now, 60) if job else 60  # Never long, so a computer that slept notices the time.
            except Exception:
                wait = 60  # A broken settings file must not end tracking. The page shows the problem.
            self.wake.wait(wait)

    # What the page shows

    def rows(self, since, until, choices=None):
        """Every series in a range, with the last value before it, so the range can begin with that.
        Values in an earlier unit are a series of their own, such as "Credit (USD)"."""
        found = {}
        for r in [*self.store.quota_before(since,choices), *self.store.quota(since, until,choices)]:
            found.setdefault((r["member"], r["name"]), []).append(r)
        series = {}
        for (member, name), rows in found.items():
            for r in rows:
                if unit_of(r) != unit_of(rows[-1]):
                    r.update(name=f"{name} ({r['unit'] or '%'})", old=True)
                series.setdefault((member, r["name"]), []).append(r)
        said = {}
        for m in self.store.rows("select * from marks where reason in ('reset','plan','normal') order by at"):
            said.setdefault((m["member"], m["label"]), []).append(m)
        for (member, _), rows in series.items():
            times = [r["at"] for r in rows]
            for m in said.get((member, rows[0]["account"]), ()):
                i = bisect.bisect_left(times, m["at"])  # The first reading since then. It may have been left out at the time.
                if i == len(rows) or not i and times[0] != m["at"]:
                    continue
                r, last = rows[i], rows[i - 1] if i else None
                if m["reason"] == "plan":
                    r["fresh"] = r["plan"] = True
                elif m["reason"] == "normal":
                    r["normal"] = r.get("normal") or r["at"] == m["at"]
                elif r["kind"] == "percent" and last and (r["value"] > last["value"] or abs((stamp(r["resets_at"]) or 0) - (stamp(last["resets_at"]) or 0)) >= accounts.MOVED):
                    r["fresh"] = True  # The other limits went on, and a reset doesn't touch a balance.
        return series

    def view(self, since=None, until=None, choices=None):
        now, setting = time.time(), config.settings()
        choices = {**accounts.active(self.store), **(choices or {})}  # The same accounts throughout, also if the user switches now
        midnight = datetime.fromtimestamp(now).replace(hour=0, minute=0, second=0, microsecond=0).timestamp()
        since, until = midnight if since is None else since, now + 1 if until is None else min(until, now + 1)
        live = until >= now - 5
        saved, out = check.passed(), []
        series, today, recent = self.rows(since, until,choices), self.rows(midnight, now + 1,choices), self.rows(now - 40 * DAY, now + 1,choices)
        readings = self.store.readings(since, until)
        with self.lock:
            latest = dict(self.latest)
        totals = {}
        if live:
            # Copied history in a branch must not inflate the count.
            totals = {r["who"]:r for r in self.store.rows("""
                select m.who,count(*) replies,count(json_extract(c.details,'$.tokens.total_tokens')) measured,
                       sum(coalesce(json_extract(c.details,'$.tokens.total_tokens'),
                                    json_extract(c.details,'$.tokens.reported_tokens'))) tokens
                from messages m join tasks t on m.task=t.id join calls c on m.id=c.id
                where m.who!='user' and m.status='done' and t.removed=0 and m.id>t.fork_at group by m.who""")}
        for m in config.members()[0]:
            quota, have = m.get("quota"), latest.get(m["id"], {})
            item = dict(id=m["id"], name=m["name"], error=have.get("error"), rows=[], mood=None,
                        totals=totals.get(m["id"]),
                        state="unsupported" if quota and "unsupported" in quota else "skipped" if quota and "skip" in quota else "missing" if not quota
                        else "ready" if check.state(m, saved)["connected"] else "locked",
                        reason=(quota or {}).get("unsupported"))
            if item["state"] in ("ready", "locked"):
                mine = {name: rows for (key, name), rows in recent.items() if key == m["id"]}
                for (owner, key), points in series.items():
                    if owner==m["id"] and points[-1]["at"]>=since:
                        mine.setdefault(key,points)
                newest = max((rows[-1]["at"] for rows in mine.values()), default=0)
                marks = [r for r in readings if r["member"] == m["id"]]
                for name, all_rows in sorted(mine.items(), key=lambda x: (x[1][-1]["kind"] != "percent", x[0].rpartition(": ")[0], length(x[0]) or 0, x[0])):
                    rows = series.get((m["id"], name), [])
                    if (not live or all_rows[-1].get("old")) and (not rows or rows[-1]["at"] < since):
                        continue
                    item["rows"].append(self.row(name, all_rows, rows, today.get((m["id"], name), []), newest, since, until, midnight, setting, marks, live))
                long = [r for r in item["rows"] if r["kind"] == "percent" and r["state"] != "gone"]
                for r in item["rows"]:  # Without a longer limit that is used up, nobody knows why one is missing.
                    if r["state"] == "gone":
                        r["empty"] = any(x["value"] <= 0 and (x["length"] or 0) > (r["length"] or 0) for x in long)
                # Codex leaves out the 5 hour limit when a plan has none at the moment.
                if live and long and any("quota_codex" in x for x in quota["command"]) and all((length(r["name"]) or DAY) >= DAY for r in long) \
                        and not any(r["name"] == "5 hours" for r in item["rows"]):
                    item["rows"].insert(0, dict(name="5 hours", kind="percent", state="gone", empty=min(r["value"] for r in long) <= 0))
                if live and item["state"] == "ready":
                    item["mood"] = group_mood(item["rows"])
                    item["moods"] = {kind: group_mood(r for r in item["rows"] if r["kind"] == kind)
                                     for kind in ("percent", "amount")}
                    if newest and now - newest > max(2 * setting["quota_minutes"] * 60, 7200):
                        item["old"] = newest
            out.append(item)
        job = self.plan(now) if live else None
        events=accounts.events(self.store,series,readings,choices,since,until)
        if live and not setting["quota_auto"] and not any(e["reason"]=="off" for e in events):
            events.append(dict(member="",at=until,reason="off"))
        return dict(accounts=accounts.state(self.store),events=events,members=out, since=since, until=until, now=now, live=live, coverage=self.coverage(readings, since, min(until, now)),
                    last=self.store.last_reading(True), next=dict(at=job[0], source=job[1], who=sorted(job[2]) if job[2] else None) if job else None,
                    settings={k: setting[k] for k in ("quota_auto", "quota_minutes", "quota_low", "quota_basis")}, table=self.table(series, readings, None, since))

    @staticmethod
    def row(name, all_rows, rows, today, newest, since, until, midnight, setting, marks, live):
        last = all_rows[-1] if live else rows[-1]
        days = {}

        def day(at, amount):
            key = datetime.fromtimestamp(at).strftime("%Y-%m-%d")
            days[key] = round(days.get(key, 0) + amount, 4)
        used = spent(rows, since, until, day)
        out = dict(name=name, kind=last["kind"], value=last["value"], unit=last["unit"], resets_at=last["resets_at"] if live else None, at=last["at"],
                   state="gone" if live and last["at"] < newest - 1 else "ok", used=used, days=days, length=length(name), points=line(rows, since, marks))
        if last.get("old"):
            out["old"] = True
        if out["state"] == "gone":
            return out
        if last["kind"] == "percent":
            due = stamp(last["resets_at"])
            out["period"] = round(100 - last["value"], 4)
            if live and not (due and due < time.time()):
                found = forecast(all_rows, setting["quota_basis"]) if (out["length"] or DAY) >= DAY else None
                out.update(runs_out=found[0] if found else None, rough=bool(found and found[1]),
                           mood=mood(last["value"], found[0] if found else None, due, setting["quota_low"]))
                out["today"] = spent(today, midnight, time.time() + 1)
        else:
            if live:
                start = max((i for i, r in enumerate(all_rows) if r.get("fresh")), default=0)  # Not at the rate of an earlier plan
                week = [r for r in all_rows[start:] if r["at"] >= time.time() - 7 * DAY]
                gone = spent(week, week[0]["at"], time.time() + 1) if len(week) > 1 else None
                span = week[-1]["at"] - week[0]["at"] if week else 0
                out["days_left"] = round(last["value"] / (gone["used"] / span * DAY), 2) if gone and gone["used"] > 0 and span >= 6 * 3600 and last["value"] > 0 else None
                out["mood"] = "empty" if last["value"] <= 0 else "watch" if out["days_left"] is not None and out["days_left"] < 7 else "fine" if out["days_left"] else None
            out["net"] = round(rows[-1]["value"] - rows[0]["value"], 4) if len(rows) > 1 and not any(r.get("plan") for r in rows[1:]) else None
        return out

    @staticmethod
    def coverage(readings, since, until):
        """How long the hub was open and reading. A gap that is longer than the schedule doesn't count."""
        moments = {}
        for r in readings:
            moments.setdefault(r["at"], []).append(r)
        times, open_for = sorted(moments), 0
        for old, new in zip(times, times[1:]):
            if fits(new - old, moments[old][0]["every"]):
                open_for += new - old
        return dict(open=round(open_for), share=round(min(1, open_for / max(1, until - since)), 4), count=len(times),
                    failed=sum(any(r["error"] for r in rows) for rows in moments.values()))

    @staticmethod
    def table(series, readings, limit, since):
        """One line for each moment, newest first, with every value that was read."""
        lines, marks = {}, {}
        for r in readings:
            mark = marks.setdefault(r["at"] if r["error"] else r["data"] or r["at"], dict(source=r["source"], errors={}))
            if r["error"]:
                mark["errors"][r["member"]] = r["error"]
        for (member, name), rows in series.items():
            for old, new in zip([None, *rows], rows):
                if new["at"] >= since:  # The value before the range is only there to compare with.
                    cell = [new["value"], round(new["value"] - old["value"], 4) if old and not new.get("plan") else None]
                    if old and old["at"] < since - 7200:
                        cell.append(0)  # Some of the difference is from before the range, so nothing is added up from it. See spent().
                    lines.setdefault(new["at"], {})[f"{member}/{name}"] = cell
        times = sorted(lines.keys() | {t for t, m in marks.items() if m["errors"]}, reverse=True)
        return [dict(at=t, values=lines.get(t, {}), **marks.get(t, dict(source=None, errors={}))) for t in (times[:limit] if limit else times)]

    def csv(self, since, until,choices=None):
        series = self.rows(since, until,choices)
        names = sorted(f"{m}/{n}" for m, n in series)
        out = io.StringIO()
        sheet = csv.writer(out)
        sheet.writerow(["time", "source", *names, "errors"])
        for row in reversed(self.table(series, self.store.readings(since, until), None, since)):
            if since <= row["at"] < until:
                errors = "; ".join(f"{k}: {v}" for k, v in row["errors"].items())
                sheet.writerow([datetime.fromtimestamp(row["at"]).astimezone().isoformat(timespec="seconds"), row["source"] or "",
                                *(row["values"].get(n, [""])[0] for n in names), "'" + errors if errors[:1] in ("=", "+", "-", "@") else errors])
        return out.getvalue()


def line(rows, since, marks):
    """The points for a chart. None marks a gap, when the hub was closed or a reading failed."""
    out, every = [], {r["data"] or r["at"]: r["every"] for r in marks if not r["error"]}
    failed = sorted(r["at"] for r in marks if r["error"])
    for old, new in zip([None, *rows], rows):
        if old and (new.get("plan") or not fits(new["at"] - old["at"], every.get(old["at"]) or 30) or bisect.bisect_right(failed, old["at"]) < bisect.bisect_left(failed, new["at"])):
            out.append(None)
        elif old and new["kind"] == "percent" and isinstance(due := reset_between(old, new), float) and new["at"] - due < 7200:
            out += [[due, old["value"]], [due, 100]]  # The line jumps where the limit began again.
        out.append([new["at"], new["value"]])
    if len(out) > 900:
        step = len(out) // 600 + 1
        out = [p for i, p in enumerate(out) if p is None or i % step == 0 or i == len(out) - 1]
    return [p for i, p in enumerate(out) if p is None or p[0] >= since or i + 1 < len(out) and out[i + 1] and out[i + 1][0] >= since]
