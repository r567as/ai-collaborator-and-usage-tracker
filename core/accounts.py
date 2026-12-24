"""Archive readings only after an unexpected change has been explained."""
import json
import time

from . import config
from .engine import Refused


def active(store):
    return {r["member"]:r["label"] for r in store.rows("select * from accounts where active=1")}


DAILY = 5  # How often a day the page may ask by itself, for all assistants together
SOON, MOVED, QUICK, DAY = 60, 15*60, 2*3600, 86400
FORM = {"limits","unit"}  # Other names or units. The reader may have to be adapted, so the page asks in another way.


def held(row):
    """A reading on hold. Files from version 0.1.0 have only the values."""
    body = json.loads(row["body"])
    return dict(dict(rows=body,why=[],plan=None) if isinstance(body,list) else body,at=row["at"])


def state(store):
    pending = {}
    for row in store.rows("select * from pending order by at"):
        body = held(row)
        item = pending.setdefault(row["member"],dict(at=body["at"],rows=body["rows"],why=body["why"],count=0,more=0,form=False))
        item["count"]+=1
        item["form"]|=any(w["kind"] in FORM for w in body["why"])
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


def limit_change(old,new,at):
    """What is odd about a limit in percent, or None. old and new are its last two readings."""
    from .quota import length,stamp
    was, left, planned, reset, long = old["value"], new["value"], stamp(old["resets_at"]), stamp(new["resets_at"]), length(old["name"])
    spare = long/10 if long else 0  # Months differ in length, and some programs report values that are a little old.
    if planned and at+SOON>=planned:
        # It has begun again as planned. A period that ends too early for that belongs to someone else,
        # and so does a long one that has lost a lot right after it began.
        early = long and reset and planned+MOVED<=reset<planned+long-spare
        used = long and long>=DAY and reset and reset>=planned+MOVED and left<=70 and at-planned<=QUICK
        return "moved" if early or used else None
    if planned and left-was>=10:
        return "jump"
    # Without a change of the value, only a clear move counts.
    if planned and reset and abs(reset-planned)>=(MOVED if abs(left-was)>=1 else max(3600,spare)):
        # A period that hasn't begun moves along with the clock, and so do rolling ones. Some programs pass on a value that is a little old.
        slack = max(MOVED,min(spare,3600))
        waiting = was>=100 and planned<reset<=planned+(at-old["at"])+slack and (not long or planned>=old["at"]+long-spare)
        rolling = abs((reset-at)-(planned-old["at"]))<300
        if not (waiting or rolling):
            return "moved"
    if long and long>=DAY and was-left>=30 and at-old["at"]<=QUICK:
        return "drop"
    return None


def balance_change(old,new,at):
    was, left = old["value"], new["value"]
    if left-was>=max(1,abs(was)/10):
        return "added"
    return "drop" if was-left>=max(1,abs(was)*.75) and at-old["at"]<=QUICK else None


def changes(before,rows,at,was,plan,twice=lambda row: False):
    """Why a reading may belong to another plan or account. An empty list if nothing is odd.
    before: the newest reading of every limit and balance, with its time. was, plan: the names of the plan, if known.
    twice(row): whether a limit without a reset time has already begun again in this period."""
    why, now = [], {r["name"]:r for r in rows}
    newest = max((r["at"] for r in before.values()),default=0)
    last = {n for n,r in before.items() if r["at"]==newest and r["kind"]=="percent"}
    limits = {n for n,r in now.items() if r["kind"]=="percent"}
    new, lost = [n for n in now if n not in before], [n for n,r in before.items() if r["at"]==newest and n not in now]
    if was and plan and was!=plan:
        why.append(dict(kind="plan",before=was,after=plan))
    elif before and now and (new and lost or not any(n in now and r["at"]>=newest-DAY for n,r in before.items())):
        why.append(dict(kind="limits",before=lost,after=new or [*now]))
    elif not (was and plan) and last and limits and any(now[n].get("complete") for n in limits):
        why += [dict(kind="window",name=n,on=n in limits) for n in [*(x for x in now if x in limits-last),*sorted(last-limits)]]
    for name,row in now.items():
        old = before.get(name)
        if not old:
            continue
        if (old["kind"],old["unit"])!=(row["kind"],row.get("unit")):
            why.append(dict(kind="unit",name=name,before=old["value"],after=row["value"],units=[old["unit"],row.get("unit")]))
            continue
        if row["kind"]=="percent":
            from .quota import stamp
            kind = limit_change(old,row,at) or ("again" if row["value"]-old["value"]>=10 and not old["resets_at"] and twice(row) else None)
            more = dict(due=stamp(old["resets_at"]),reset=stamp(row.get("resets_at")))
        else:
            kind, more = balance_change(old,row,at), dict(unit=row["unit"])
        if kind:
            why.append(dict(kind=kind,name=name,before=old["value"],after=row["value"],**more))
    return why


def stage(store,member,at,rows):
    """Save a reading, or hold it back until the user has said what happened. Returns whether it is on hold."""
    from .quota import length
    with store.lock:
        label = active(store).get(member,"")
        if store.rows("select 1 from quota where member=? and at=? limit 1",member,at):  # A program without news repeats its last values.
            return False
        was, waiting = plan_of(store,member,label), [held(r) for r in store.rows("select * from pending where member=? order by at",member)]
        if waiting and at<=waiting[-1]["at"]:
            return True
        past = {}  # Every value in order, those on hold too
        for r in store.rows("select * from quota where member=? and account=? and at<? order by at",member,label,at):
            past.setdefault(r["name"],[]).append(r)
        for body in waiting:
            was = body["plan"] or was
            for r in body["rows"]:
                past.setdefault(r["name"],[]).append(dict(dict(unit=None,resets_at=None),**r,at=body["at"]))

        def twice(row):
            long = length(row["name"])
            mine = past[row["name"]]
            return bool(long) and any(b["value"]-a["value"]>=10 and b["at"]>at-long+max(long/10,3600) for a,b in zip(mine,mine[1:]))
        plan = next((r["plan"] for r in rows if r.get("plan")),None)
        why = changes({n:r[-1] for n,r in past.items()},rows,at,was,plan,twice)
        # The reader has just been adapted. Its first new reading may look different from the last one before the change.
        saved = max((r[-1]["at"] for r in past.values()),default=0)
        if why and not waiting and store.rows("select 1 from marks where member=? and label=? and reason='form' and at>?",member,label,saved):
            why = [w for w in why if w["kind"] not in FORM]
        if waiting or why:
            body = dict(rows=rows,why=why,plan=plan if why else plan or was)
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
        if reason not in ("reset","plan","switch","topup","form","normal") or not rows or data.get("at")!=rows[0]["at"]:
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
        start = 0
        if reason=="form":  # What the reader printed before it was adapted is wrong, so only the readings since then count.
            form = [{(x["name"],x["kind"],x.get("unit")) for x in r["rows"]} for r in rows]
            start = max((i for i in range(1,len(rows)) if form[i]-form[i-1] and form[i-1]-form[i]),default=len(rows))
        end = next((i for i,r in enumerate(rows) if i>start and r["why"]),len(rows))
        for i,row in enumerate(rows[:end]):
            if i>=start:
                store.insert_quota(member,row["rows"],row["at"],label)
            store.db.execute("delete from pending where member=? and at=?",(member,row["at"]))
        plan = rows[end-1]["plan"] if start<end else None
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
