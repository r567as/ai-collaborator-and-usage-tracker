"""Archive readings only after an unexpected change has been explained."""
import json

from . import config
from .engine import Refused


def active(store):
    return {r["member"]:r["label"] for r in store.rows("select * from accounts where active=1")}


def state(store):
    pending = {}
    for row in store.rows("select * from pending order by at"):
        item = pending.setdefault(row["member"],dict(at=row["at"],rows=json.loads(row["body"]),count=0))
        item["count"]+=1
    known = {}
    for r in store.rows("select member,label from accounts order by label"):
        known.setdefault(r["member"],[""]).append(r["label"]) if r["label"] else known.setdefault(r["member"],[""])
    return dict(active=active(store),known=known,pending=pending)


def stage(store,member,at,rows):
    from .quota import reset_between
    with store.lock:
        old = {r["name"]:r for r in store.newest() if r["member"]==member}
        def unexpected(row):
            before = old.get(row["name"])
            if not before:
                return False
            if row["kind"]!=before["kind"] or row.get("unit")!=before["unit"]:
                return True
            if row["kind"]=="percent":
                delta = row["value"] - before["value"]
                return delta <= -50 or delta >= 15 and reset_between(before,dict(row,at=at))=="early"
            delta = row["value"] - before["value"]
            return abs(delta)>=1 and (delta>0.5*before["value"] or delta<=-0.75*before["value"])
        if (store.rows("select 1 from pending where member=?",member) or any(map(unexpected,rows)) or
                (old and not any(r["name"] in old for r in rows))):
            store.write("insert or ignore into pending values(?,?,?)",member,at,json.dumps(rows))
            return True
        store.add_quota(member,rows,at)
        return False


def decide(store,data):
    reason, member = data.get("reason"), data.get("member")
    with store.lock,store.db:
        rows = store.rows("select * from pending where member=? order by at",member)
        if reason not in ("reset","plan","switch","normal") or not rows or data.get("at")!=rows[0]["at"]:
            raise Refused(409,"Check the pending reading")
        label = active(store).get(member,"")
        if reason=="switch":
            new = data.get("account")
            if not isinstance(new,str) or len(new.strip())>40 or config.redact(new)!=new or label==new.strip() or '@' in new:
                raise Refused(400,"Choose another account")
            label=new.strip()
            store.db.execute("update accounts set active=0 where member=?",(member,))
            store.db.execute("insert or replace into accounts values(?,?,1)",(member,label))
        for row in rows:
            store.insert_quota(member,json.loads(row["body"]),row["at"],label)
        store.db.execute("insert into marks values(?,?,?,?)",(member,label,rows[0]["at"],reason))
        store.db.execute("delete from pending where member=?",(member,))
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
