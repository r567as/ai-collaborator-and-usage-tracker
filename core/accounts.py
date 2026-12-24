"""Archive readings only after an unexpected change has been explained."""
import json
import time

from . import config
from .engine import Refused


def active(store):
    return {r["member"]:r["label"] for r in store.rows("select * from accounts where active=1")}


DAILY = 5  # How often a day the page may ask by itself, for all assistants together
WEEK, SOON, MOVED = 604800, 60, 15*60


def held(row):
    """A reading on hold. Files from version 0.1.0 have only the values."""
    body = json.loads(row["body"])
    return dict(dict(rows=body,why=[],plan=None) if isinstance(body,list) else body,at=row["at"])


def state(store):
    pending = {}
    for row in store.rows("select * from pending order by at"):
        body = held(row)
        item = pending.setdefault(row["member"],dict(at=body["at"],rows=body["rows"],why=body["why"],count=0,more=0))
        item["count"]+=1
        item["more"]+=bool(body["why"] and body["at"]!=item["at"])
    known = {}
    for r in store.rows("select member,label from accounts order by label"):
        known.setdefault(r["member"],[""]).append(r["label"]) if r["label"] else known.setdefault(r["member"],[""])
    return dict(active=active(store),known=known,pending=pending,ask=bool(due(store,pending)))


def due(store,pending):
    """The oldest question the page may still ask by itself. It asks once, however many windows are open."""
    day = time.strftime("%Y-%m-%d")
    asked = store.rows("select * from asks")
    if sum(r["day"]==day for r in asked)>=DAILY:
        return None
    done = {(r["member"],r["at"]) for r in asked}
    here = {m["id"] for m in config.members()[0]}
    return min(((x["at"],who) for who,x in pending.items() if who in here and (who,x["at"]) not in done),default=None)


def ask(store):
    with store.lock:
        found = due(store,state(store)["pending"])
        if not found:
            return {}
        store.write("insert into asks values(?,?,?)",found[1],found[0],time.strftime("%Y-%m-%d"))
        return dict(member=found[1],at=found[0])


def plan_of(store,member,label):
    return next((r["plan"] for r in store.rows("select plan from tiers where member=? and label=?",member,label)),None)


def changes(old,rows,at,plan):
    """Why a reading may belong to another plan or account, or None of it. old: the reading before, as held() returns it."""
    from .quota import length,stamp
    before = {r["name"]:r for r in old["rows"] if r["kind"]=="percent"}
    now = {r["name"]:r for r in rows if r["kind"]=="percent"}
    why = []
    if old["plan"] and plan and old["plan"]!=plan:
        why.append(dict(kind="plan",before=old["plan"],after=plan))
    elif not (old["plan"] and plan):
        for name in now.keys() & before.keys():
            short = name.removesuffix("7 days")+"5 hours"
            if name.endswith("7 days") and now[name].get("complete") and (short in now)!=(short in before):
                why.append(dict(kind="window",name=short,on=short in now))
    for name,row in now.items():
        if name not in before:
            continue
        was, left = before[name]["value"], row["value"]
        planned, reset = stamp(before[name]["resets_at"]), stamp(row["resets_at"])
        if planned and at+SOON>=planned:  # It has begun again as planned.
            continue
        if length(name)==WEEK and planned and reset and abs(reset-planned)>=MOVED and abs(left-was)>=1:
            kind = "moved"
        elif planned and left-was>=10:
            kind = "jump"
        else:
            continue
        why.append(dict(kind=kind,name=name,before=was,after=left,due=planned,reset=reset))
    return why


def stage(store,member,at,rows):
    """Save a reading, or hold it back until the user has said what happened. Returns whether it is on hold."""
    with store.lock:
        label = active(store).get(member,"")
        waiting = store.rows("select * from pending where member=? order by at desc limit 1",member)
        if waiting:
            old = held(waiting[0])
        else:
            last = [r for r in store.newest() if r["member"]==member and r["kind"]=="percent"]
            newest = max((r["at"] for r in last),default=0)
            old = dict(rows=[r for r in last if r["at"]==newest],plan=plan_of(store,member,label))
        plan = next((r["plan"] for r in rows if r.get("plan")),None)
        why = changes(old,rows,at,plan)
        if waiting or why:
            body = dict(rows=rows,why=why,plan=plan if why else plan or old["plan"])
            store.write("insert or ignore into pending values(?,?,?)",member,at,json.dumps(body))
            return True
        store.add_quota(member,rows,at)
        if plan:
            store.write("insert or replace into tiers values(?,?,?)",member,label,plan)
        return False


def decide(store,data):
    """The user's answer. It settles the readings up to the next change, which gets a question of its own."""
    reason, member = data.get("reason"), data.get("member")
    with store.lock,store.db:
        rows = [held(r) for r in store.rows("select * from pending where member=? order by at",member)]
        if reason not in ("reset","plan","switch","normal") or not rows or data.get("at")!=rows[0]["at"]:
            raise Refused(409,"Check the pending reading")
        label, fresh = active(store).get(member,""), reason=="plan"
        if reason=="switch":
            new = data.get("account")
            if not isinstance(new,str) or len(new.strip())>40 or config.redact(new)!=new or label==new.strip() or '@' in new:
                raise Refused(400,"Choose another account")
            label=new.strip()
            fresh = bool(label) and not store.rows("select 1 from accounts where member=? and label=?",member,label)
            store.db.execute("update accounts set active=0 where member=?",(member,))
            store.db.execute("insert or replace into accounts values(?,?,1)",(member,label))
        end = next((i for i,r in enumerate(rows) if i and r["why"]),len(rows))
        for row in rows[:end]:
            store.insert_quota(member,row["rows"],row["at"],label)
            store.db.execute("delete from pending where member=? and at=?",(member,row["at"]))
        plan = rows[end-1]["plan"]
        if plan:
            store.db.execute("insert or replace into tiers values(?,?,?)",(member,label,plan))
        elif fresh:
            store.db.execute("delete from tiers where member=? and label=?",(member,label))
        store.db.execute("insert into marks values(?,?,?,?)",(member,label,rows[0]["at"],reason))
        store.db.execute("delete from asks where member=? and at<? and day<?",(member,time.time(),time.strftime("%Y-%m-%d")))
    return state(store)


def events(store,series,readings,choices,since,until):
    from .quota import fits,reset_between
    selected = {**active(store),**choices}
    marks = [r for r in store.rows("select * from marks where at>=? and at<?",since,until) if r["label"]==selected.get(r["member"],"")]
    manual = {(r["member"],r["at"]) for r in marks}
    schedule = {}
    for r in readings:
        schedule.setdefault(r["member"],[]).append(r)
    for member,rows in schedule.items():
        for i,r in enumerate(rows):
            if r["error"]:
                marks.append(dict(member=member,at=r["at"],reason="failed"))
            if i and not fits(r["at"]-rows[i-1]["at"],rows[i-1]["every"] or 30):
                if not any(m["reason"]=="off" and rows[i-1]["at"] <= m["at"] <= r["at"] for m in marks):
                    marks.append(dict(member=member,at=r["at"],reason="closed" if rows[i-1]["every"] else "off"))
    for (member,name),rows in series.items():
        for a,b in zip(rows,rows[1:]):
            if b["kind"]!="percent" or (member,b["at"]) in manual:
                continue
            due=reset_between(a,b)
            if due:
                marks.append(dict(member=member,name=name,at=b["at"],reason="suspected" if due=="early" else "reset"))
    return marks
