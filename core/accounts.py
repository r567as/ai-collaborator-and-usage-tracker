"""Archive readings only after an unexpected change has been explained."""
import json
import time

from . import config
from .engine import Refused


def active(store):
    return {r["member"]:r["label"] for r in store.rows("select * from accounts where active=1")}


DAILY = 5  # How often a day the page may ask by itself, for all assistants together
SOON, MOVED, LATE, QUICK, DAY = 60, 15*60, 45*60, 2*3600, 86400  # LATE: how old a value can be that a program passes on
FORM = {"limits","unit"}  # Other names or units. The reader may have to be adapted, so the page asks in another way.


def held(row):
    """A reading on hold. Files from version 0.1.0 have only the values."""
    body = json.loads(row["body"])
    return dict(dict(rows=body,why=[]) if isinstance(body,list) else body,at=row["at"])


def waiting(store):
    """What is on hold, for each member. The page asks every second or so, and it rarely changes."""
    with store.lock:
        count = store.db.total_changes
        if getattr(store,"held",(None,))[0]!=count:
            pending = {}
            for row in store.rows("select * from pending order by at"):
                body = held(row)
                item = pending.setdefault(row["member"],dict(at=body["at"],rows=body["rows"],why=body["why"],count=0,more=0,form=False))
                item["count"]+=1
                item["form"]|=any(w["kind"] in FORM for w in body["why"])
                item["more"]+=bool(body["why"] and body["at"]!=item["at"])
                item["now"]=body["rows"]
            store.held = (count,pending)
        return store.held[1]


def state(store):
    pending, known = waiting(store), {}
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
    # Nobody needs to be interrupted for an assistant that is paused.
    here = {m["id"] for m in config.members()[0] if m["id"] not in store.disabled() and not {"skip","unsupported"} & set(m.get("quota") or {})}
    return min(((x["at"],who) for who,x in pending.items() if who in here and (who,x["at"]) not in done),default=None)


def ask(store,shown=None):
    """The next question for the page to open by itself, with the state it belongs to.
    shown: a question the user opened and left for later. It doesn't open by itself again and isn't one of the five."""
    with store.lock:
        if shown:
            store.write("insert or ignore into asks values(?,?,'')",shown["member"],shown["at"])
            return {}
        found = due(store,waiting(store))
        if not found:
            return {}
        store.write("insert into asks values(?,?,?)",found[1],found[0],time.strftime("%Y-%m-%d"))
        return dict(member=found[1],at=found[0],changes=state(store))


def plan_of(store,member,label):
    return next((r["plan"] for r in store.rows("select plan from tiers where member=? and label=?",member,label)),None)


def limit_change(old,new,at):
    """What is odd about a limit in percent, or None. old and new are its last two readings."""
    from .quota import length,stamp
    was, left, planned, reset, long = old["value"], new["value"], stamp(old["resets_at"]), stamp(new["resets_at"]), length(old["name"])
    spare = long/10 if long else 0  # Months differ in length, and some programs report values that are a little old.
    passed = at-old["at"]

    def quick(lost,time):
        """Whether a limit of a week or more lost more than hard work explains: 30 points in an hour, 60 in two."""
        return bool(long) and long>=7*DAY and time<=QUICK and lost>=max(30,time/120)
    if planned and at+SOON>=planned:
        if not reset or reset<planned+MOVED:  # Nothing says yet that it has begun again.
            return "drop" if quick(was-left,passed) else None
        # It has begun again as planned. A period that ends too early for that belongs to someone else,
        # and so does a long one that has lost a lot right after it began.
        return "moved" if long and reset<planned+long-spare or quick(100-left,at-planned) else None
    rolling = planned and reset and reset-planned>max(SOON,passed/2) and abs((reset-at)-(planned-old["at"]))<300  # The reset stays equally far away.
    if planned and left-was>=10 and not (rolling and left<100):  # A rolling limit gets back what was used earlier.
        return "jump"
    if planned and reset and not rolling:
        # The less the value says, the more the reset has to move. A period that hasn't begun moves along with the clock.
        far = MOVED if abs(left-was)>=3 else 3600 if abs(left-was)>=1 else max(3600,spare)
        unused = was>=100 and planned<reset<=planned+passed+max(LATE,min(spare,3600)) and (not long or planned>=old["at"]+long-max(spare,LATE))
        if abs(reset-planned)>=far and not unused:
            return "moved"
    return "drop" if quick(was-left,passed) else None


def balance_change(old,new,at):
    was, left = old["value"], new["value"]
    more = round(left-was,4)
    if more>=max(1,round(abs(was)/10,4)):
        return "added"
    # Most of a small balance is spent quickly. A debt says nothing.
    return "drop" if was>0 and -more>=max(10,round(was*.75,4)) and at-old["at"]<=QUICK else None


def changes(before,rows,at,was,plan,twice=lambda row: False):
    """Why a reading may belong to another plan or account. An empty list if nothing is odd.
    before: the newest reading of every limit and balance, with its time. was, plan: the names of the plan, if known.
    twice(row): whether a limit without a reset time has already begun again in this period."""
    from .quota import unit_of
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
        if unit_of(old)!=unit_of(row):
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


def form(rows):
    """What a reading consists of, without its values."""
    from .quota import unit_of
    return json.dumps(sorted([r["name"],*map(str,unit_of(r))] for r in rows))


class Past:
    """What the next reading of an account is compared with: the newest value of everything, and its plan."""
    def __init__(self,store,member,label,at):
        self.store, self.member, self.label, self.held = store, member, label, {}
        self.plan = plan_of(store,member,label)
        self.last = {r["name"]:r for r in store.rows("""select q.* from quota q join (select name,max(at) at from quota where member=? and account=? and at<? group by name) l
            on q.name=l.name and q.at=l.at where q.member=? and q.account=?""",member,label,at,member,label)}
        # The user's AI has just adapted the reader, so other names are fine, as long as they aren't the wrong ones again.
        self.wrong = next((r["form"] for r in store.rows("select form from adapted where member=?",member)),None)

    def twice(self,row,at):
        """Whether a limit without a reset time has already begun again in this period."""
        from .quota import length,unit_of
        long = length(row["name"])
        if not long:
            return False
        args = self.member,self.label
        plan = max((r["at"] for r in self.store.rows("select at from marks where member=? and label=? and reason='plan'",*args)),default=0)
        found = {r["at"]:r for r in self.store.rows("select * from quota where member=? and account=? and name=? and at>? and at<? order by at",*args,row["name"],at-2*long,at)}
        found.update(self.held.get(row["name"],{}))
        mine = [found[x] for x in sorted(found) if unit_of(found[x])==unit_of(row)]
        since = max(plan,at-long+min(max(long/10,3600),long/3))
        return any(b["value"]-a["value"]>=10 and b["at"]>since for a,b in zip(mine,mine[1:]))

    def why(self,rows,at):
        why = changes(self.last,rows,at,self.plan,told(rows),lambda row: self.twice(row,at))
        if self.wrong and form(rows)!=self.wrong:
            return [w for w in why if w["kind"] not in FORM]
        if self.wrong and not any(w["kind"] in FORM for w in why):  # Not adapted yet, even if the plan is another one as well
            why.append(dict(kind="limits",before=[n for n in self.last if n not in {r["name"] for r in rows}],after=[r["name"] for r in rows]))
        return why

    def add(self,rows,at):
        for r in rows:
            self.last[r["name"]] = r = dict(dict(unit=None,resets_at=None),**r,at=at)
            self.held.setdefault(r["name"],{})[at] = r
        self.plan, self.wrong = told(rows) or self.plan, None


def told(rows):
    """The plan that a reading names, or None."""
    return next((r["plan"] for r in rows if r.get("plan")),None)


def save(store,member,label,at,rows):
    """Put a reading into the history of an account. The caller holds the lock and the transaction."""
    store.insert_quota(member,rows,at,label)
    if told(rows):
        store.db.execute("insert or replace into tiers values(?,?,?)",(member,label,told(rows)))
    store.db.execute("delete from adapted where member=?",(member,))


def stage(store,member,at,rows):
    """Save a reading, or hold it back until the user has said what happened. Returns whether it is on hold."""
    with store.lock,store.db:
        label = active(store).get(member,"")
        # A program without news repeats its last values, and an older reading says nothing about now. A time in the future comes from a wrong clock.
        if store.rows("select 1 from quota where member=? and at>=? and at<=? limit 1",member,at,max(at,time.time()+300)):
            return False
        queue = [held(r) for r in store.rows("select * from pending where member=? order by at",member)]
        if queue and at<=queue[-1]["at"]:
            return True
        past = Past(store,member,label,at)
        for body in queue:
            past.add(body["rows"],body["at"])
        why = past.why(rows,at)
        if queue or why:
            store.db.execute("insert into pending values(?,?,?)",(member,at,json.dumps(dict(rows=rows,why=why))))
            return True
        save(store,member,label,at,rows)
        return False


def decide(store,data):
    """The user's answer. It settles the first reading. The others are looked at again, because the answer can change
    what they are compared with. They are saved up to the next odd one, which gets a question of its own."""
    reason, member = data.get("reason"), data.get("member")
    with store.lock,store.db:
        queue = [held(r) for r in store.rows("select * from pending where member=? order by at",member)]
        if reason not in ("reset","plan","switch","topup","form","normal") or not queue or data.get("at")!=queue[0]["at"]:
            raise Refused(409,"Check the pending reading")
        first, label, clear = queue[0], active(store).get(member,""), reason=="plan"
        if reason=="form" and not any(w["kind"] in FORM for w in first["why"]):
            raise Refused(409,"Check the pending reading")
        marks = [reason]
        if reason=="switch":
            new = data.get("account")
            if not isinstance(new,str) or len(new.strip())>40 or config.redact(new)!=new or label==new.strip() or '@' in new:
                raise Refused(400,"Choose another account")
            label=new.strip()
            clear = bool(label) and not store.rows("select 1 from accounts where member=? and label=?",member,label)
            store.db.execute("update accounts set active=0 where member=?",(member,))
            store.db.execute("insert or replace into accounts values(?,?,1)",(member,label))
            before = plan_of(store,member,label)
            if before and told(first["rows"]) not in (None,before):
                marks.append("plan")  # The account itself has another plan than the last time.
        if clear:
            store.db.execute("delete from tiers where member=? and label=?",(member,label))
        store.db.executemany("insert into marks values(?,?,?,?)",[(member,label,first["at"],x) for x in marks])
        store.db.execute("delete from pending where member=?",(member,))
        if reason=="form":  # What the reader printed before it was adapted is wrong.
            wrong = form(first["rows"])
            store.db.execute("insert or replace into adapted values(?,?)",(member,wrong))
            while queue and form(queue[0]["rows"])==wrong:
                queue.pop(0)
        past, hold = Past(store,member,label,first["at"]), False
        for body in queue:
            rows, at = body["rows"], body["at"]
            why = [] if body is first else past.why(rows,at)
            past.add(rows,at)
            hold = hold or bool(why)
            if hold:
                store.db.execute("insert into pending values(?,?,?)",(member,at,json.dumps(dict(rows=rows,why=why))))
            else:
                save(store,member,label,at,rows)
        store.db.execute("delete from asks where member=? and at<? and day<?",(member,time.time(),time.strftime("%Y-%m-%d")))
    return state(store)


def events(store,series,readings,choices,since,until):
    from .quota import fits,reset_between
    selected = {**active(store),**choices}
    marks = [r for r in store.rows("select * from marks where at>=? and at<? order by at",since,until) if r["label"]==selected.get(r["member"],"")]
    manual = {(r["member"],r["at"]) for r in marks if r["reason"]!="topup"}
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
            if b["kind"]!="percent" or b.get("plan"):
                continue
            due=reset_between(a,b)
            if due and not (due=="early" and (member,b["at"]) in manual):  # The user has said what it was. A planned reset is one anyway.
                marks.append(dict(member=member,name=name,at=b["at"],reason="suspected" if due=="early" else "reset"))
    return marks
