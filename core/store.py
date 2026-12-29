"""One SQLite file in local/. Tasks, messages and usage history."""
import json
import re
import sqlite3
import threading
import time

from . import config, files, topics

SCHEMA = """
create table if not exists tasks(id text primary key, title text, status text, note text, setup text, created real, updated real);
create table if not exists messages(id integer primary key autoincrement, task text not null references tasks(id), turn integer, who text, role text, status text,
  text text, error text, started real, ended real);
create index if not exists by_task on messages(task, id);
create table if not exists quota(at real, member text, name text, kind text, value real, unit text, resets_at text);
create index if not exists by_time on quota(member, at);
create table if not exists readings(id integer primary key autoincrement, at real, source text, member text, every integer, error text, data real);
create index if not exists by_reading on readings(at);
create table if not exists notes(id integer primary key autoincrement, task text not null, kind text, at real, who text, body text, upto integer);
create index if not exists by_note on notes(task, kind, id);
create table if not exists changes(id integer primary key autoincrement, task text not null, turn integer, at real, body text);
create table if not exists questions(id integer primary key, task text, turn integer, slot text, who text, body text, reply text, at real);
create table if not exists calls(id integer primary key, task text, turn integer, slot text, details text);
create index if not exists change_task on changes(task);
create index if not exists question_task on questions(task, turn);
create index if not exists call_task on calls(task, turn);
create table if not exists plans(task text, turn integer, body text, primary key(task,turn));
create table if not exists outbox(id text primary key, task text not null, body text not null, issue text, priority integer default 0);
create index if not exists outbox_task on outbox(task);
create table if not exists receipts(id text primary key, task text, signature text);
create table if not exists accounts(member text,label text,active integer,primary key(member,label));
create table if not exists pending(member text, at real, body text,primary key(member,at));
create table if not exists marks(member text,label text,at real,reason text);
create table if not exists tiers(member text,label text,plan text,primary key(member,label));
create table if not exists asks(member text,at real,day text,primary key(member,at));
create table if not exists lows(member text,name text,until text,primary key(member,name));
create table if not exists adapted(member text primary key,form text);
create table if not exists paused(member text primary key);
create table if not exists assets(id text primary key, task text, message integer, name text, kind text, size integer, image integer, at real);
create index if not exists asset_task on assets(task,message);
create table if not exists fork_assets(task text, message integer, asset text, primary key(task,asset));
create view if not exists task_assets as
  select * from assets union all
  select a.id,f.task,f.message,a.name,a.kind,a.size,a.image,a.at from fork_assets f join assets a on a.id=f.asset;
create table if not exists flows(name text primary key, body text);
create table if not exists leftovers(path text primary key);
create table if not exists page(name text primary key, task text, value text);
"""


# What the page may keep here. Anything else is ignored, above all the key of a run.
PAGE = re.compile(r"theme|lang|zone|side|stack|range|guide|last|defaultFolder|draft-|(?:draft|access|collapse|fold)-([0-9a-f]{12})(?:-\d+)?")


def follow(body, setup, edit):
    """Bring the access of a queued message in line with the conversation. What it had before read-only comes back with edit access."""
    steps = [x for x in body.get("steps") or () if isinstance(x, dict)]
    if not edit:
        if body.get("edit") or any(x.get("edit") for x in steps):
            body["had"] = [bool(body.get("edit")), *(bool(x.get("edit")) for x in steps)]
        body["edit"] = False
        for x in steps:
            x["edit"] = False
        return
    had = body.pop("had", None)
    if had:
        body["edit"] = had[0]
        for x, value in zip(steps, had[1:]):
            x["edit"] = value
    elif body.get("mode", setup["mode"]) != setup["mode"]:
        return
    elif setup["mode"] == "custom":
        if [(x.get("who"), x.get("task")) for x in steps] == [(x["who"], x["task"]) for x in setup["steps"]]:
            for x, now in zip(steps, setup["steps"]):
                x["edit"] = now["edit"]
    elif body.get("members", setup["members"]) == setup["members"]:
        body.update(edit=setup["edit"], workspace=setup["workspace"])


class Store:
    def __init__(self, path=None):
        config.private_folder()
        self.lock = threading.RLock()
        self.db = sqlite3.connect(path or config.LOCAL / "hub.db", check_same_thread=False)
        self.db.row_factory = sqlite3.Row
        self.db.execute("pragma foreign_keys=on")
        self.db.execute("pragma secure_delete=on")  # What is deleted for good is overwritten in the file, too.
        with self.lock, self.db:
            self.db.executescript(SCHEMA)
            if "info" not in [x[1] for x in self.db.execute("pragma table_info(messages)")]:  # A file from before version 0.1.0
                self.db.execute("alter table messages add column info text")
            if "data" not in [x[1] for x in self.db.execute("pragma table_info(readings)")]:
                self.db.execute("alter table readings add column data real")

            if "account" not in [x[1] for x in self.db.execute("pragma table_info(quota)")]:
                self.db.execute("alter table quota add column account text default ''")
            self.db.execute("create index if not exists quota_series on quota(member,account,name,at)")
            self.db.execute("create index if not exists quota_time on quota(at)")
            if "parent" not in [x[1] for x in self.db.execute("pragma table_info(tasks)")]:
                self.db.execute("alter table tasks add column parent text")
            self.db.execute("create index if not exists task_parent on tasks(parent)")
            for col in ("pinned", "removed", "favorite", "fork_at"):
                if col not in [x[1] for x in self.db.execute("pragma table_info(tasks)")]:
                    self.db.execute(f"alter table tasks add column {col} integer default 0")
            # Totals saved before the hub added the cached input that Antigravity reports apart, see activity.usage. A corrected one no longer matches.
            self.db.execute("""update calls set details=json_set(details,'$.tokens.total_tokens',
                json_extract(details,'$.tokens.total_tokens')+json_extract(details,'$.tokens.cache_read_tokens'))
                where json_extract(details,'$.tokens.cache_read_tokens')>0 and json_extract(details,'$.tokens.total_tokens')=
                json_extract(details,'$.tokens.input_tokens')+json_extract(details,'$.tokens.output_tokens')""")

    def plan(self, task, turn):
        result = self.rows("select * from plans where task=? and turn=?", task, turn)
        return json.loads(result[0]["body"]) if result else self.task(task)["setup"]

    def layouts(self, key):
        """Only the display fields from the plan actually used on each turn."""
        result = {}
        # Older forks saved messages but no plans. Look only as far as the fork point.
        original, limit, visited = key, None, set()
        while key and key not in visited:
            visited.add(key)
            for row in self.rows("select turn,body from plans where task=? and (? is null or turn<=?)", key, limit, limit):
                plan = json.loads(row["body"])
                result.setdefault(row["turn"], dict(mode="direct" if plan.get("action") or plan.get("rework") else plan["mode"],
                    members=plan["members"], dropped=plan.get("dropped", [])))
            parent = self.rows("""select t.parent, m.turn from tasks t join messages m on m.id=t.fork_at
                                  where t.id=? and m.task=t.id""", key)
            if not parent or 1 in result:
                break
            key, turn = parent[0]["parent"], parent[0]["turn"]
            limit = min(limit, turn) if limit else turn
        if not result:
            # Tasks created before turn plans were recorded still have the last saved setup.
            if task := self.task(original):
                setup = task["setup"]
                result[self.turn(original)] = dict(mode=setup["mode"], members=setup["members"], dropped=setup.get("dropped",[]))
        return result

    def disabled(self):
        return {r["member"] for r in self.rows("select * from paused")}

    def pending(self, task, turn):
        return [dict(q, body=json.loads(q["body"])) for q in
                self.rows("select * from questions where task=? and turn=? and reply is null", task, turn)]

    def close(self):
        with self.lock:
            self.db.close()

    def rows(self, sql, *values):
        with self.lock:
            return [dict(x) for x in self.db.execute(sql, values)]

    def write(self, sql, *values):
        with self.lock, self.db:
            return self.db.execute(sql, values).lastrowid

    def save_access(self, key, setup, edit, turn=None, plan=None):
        """Save what the user chose. edit: True or False if it is for the conversation, None if only for this turn.
        Messages in the queue follow the choice, so none of them undoes it."""
        with self.lock, self.db:
            self.db.execute("update tasks set setup=? where id=?", (json.dumps(setup), key))
            if plan:
                self.db.execute("update plans set body=? where task=? and turn=?", (json.dumps(plan), key, turn))
            for ident, raw in self.db.execute("select id,body from outbox where task=?", (key,)).fetchall() if edit is not None else ():
                body = json.loads(raw)
                follow(body, setup, edit)
                self.db.execute("update outbox set body=? where task=? and id=?", (json.dumps(body, ensure_ascii=False), key, ident))

    def interrupted(self):
        """After a restart nothing is running any more. Say so instead of showing it as active."""
        note = "The hub closed while this was running"
        for topic in topics.held(self):  # It may have used tools already, so it is never sent again by itself.
            topic.accept()
        self.write("update messages set status='failed', error=?, ended=? where status='running'", note, time.time())
        self.write("update tasks set status='stopped', note=? where status='running'", note)

        self.write("update outbox set issue='paused' where issue is null")

    def begin(self, key, setup, text, title=None, uploads=None, info=None, plan=None, queued=None, guard=None):
        """A new task (with a title) or the next turn of one, all or nothing. Returns the turn, or None if the task is gone.
        guard: the text as the user typed it, if the first answer decides whether it belongs here, see topics.py."""
        now = time.time()
        with self.lock, self.db:
            if queued is not None:
                # Consume the entry and insert its user message in the same transaction.
                if not self.db.execute("delete from outbox where task=? and id=?", (key,queued)).rowcount:
                    return None
            if title is None:
                # Preserve the layout of a pre-upgrade task before replacing its settings.
                self.db.execute("""insert or ignore into plans(task,turn,body)
                    select id,(select max(turn) from messages where task=tasks.id),setup
                    from tasks where id=? and removed=0 and fork_at=0""", (key,))
            prior = guard and self.db.execute("select status,note,setup,updated from tasks where id=?", (key,)).fetchone()
            if title is not None:
                self.db.execute("insert into tasks(id,title,status,note,setup,created,updated) values(?,?,?,?,?,?,?)", (key, title, "running", None, json.dumps(setup), now, now))
            elif self.db.execute("update tasks set status='running', note=null, setup=?, updated=? where id=? and removed=0", (json.dumps(setup), now, key)).rowcount != 1:
                return None
            if guard:
                info, text = topics.hold(self.db, key, dict(prior), guard, uploads, info), ""
            turn = self.db.execute("select coalesce(max(turn), 0) + 1 from messages where task=?", (key,)).fetchone()[0]
            row = self.db.execute("insert into messages(task,turn,who,role,status,text,started,ended) values(?,?,'user','task','done',?,?,?)", (key, turn, text, now, now))
            self.db.execute("insert into plans values(?,?,?)", (key, turn, json.dumps(plan or setup)))
            if uploads is not None:
                files.attach(self, uploads, key, row.lastrowid)
            if info:
                self.db.execute("update messages set info=? where id=?", (json.dumps(info), row.lastrowid))
        return turn

    def set_task(self, key, status, note=None):
        self.write("update tasks set status=?, note=?, updated=? where id=?", status, note, time.time(), key)

    def task(self, key):
        found = self.rows("select * from tasks where id=? and removed=0", key)
        return dict(found[0], setup=json.loads(found[0]["setup"])) if found else None

    def turn(self, key):
        return self.rows("select max(turn) turn from messages where task=?", key)[0]["turn"]

    def tasks(self, words="", favorites=False):
        """Include the family of a recent task. Search and favorites also reach old tasks."""
        fields = """id,title,status,note,updated,pinned,favorite,parent,exists(select 1 from questions q
            where q.task=tasks.id and reply is null
            and q.turn=(select max(turn) from messages where task=tasks.id)) waiting"""
        if words or favorites:
            return self.rows(f"""select {fields},
                (select max(m.id) from messages m where task=tasks.id and ?!='' and instr(lower(m.text),lower(?))) hit
                from tasks where removed=0 and (?=0 or favorite=1)
                and (instr(lower(title),lower(?)) or hit is not null)
                order by pinned desc, updated desc limit ?""",words,words,favorites,words,-1 if favorites else 300)
        return self.rows(f"""with recursive recent as (
                select id from tasks where removed=0 order by pinned desc,updated desc limit 300
            ), family(id) as (
                select id from recent
                union select t.parent from tasks t join family f on t.id=f.id where t.parent is not null and t.removed=0
                union select t.id from tasks t join family f on t.parent=f.id where t.removed=0
            )
            select {fields},null hit from tasks where removed=0 and id in family
            order by pinned desc,updated desc""")

    def fork(self, task, new, source, title, setup):
        """Snapshot the prefix atomically. Saved files already have immutable ids."""
        key, now = task["id"], time.time()
        with self.lock, self.db:
            db, ids = self.db, {}
            db.execute("""insert into tasks(id,title,status,setup,created,updated,parent)
                          values(?,?,'done',?,?,?,?)""", (new,title,json.dumps(setup),now,now,key))
            layouts = self.layouts(key)
            for m in self.messages(key):
                if m["id"] > source["id"]:
                    break
                if m["status"] != "done":
                    continue
                if m["who"] == "user" and m["turn"] in layouts:
                    layout = layouts[m["turn"]]
                    snapshot = dict(setup, **layout, edit=False, workspace=False)
                    if layout["mode"] == "direct":
                        snapshot = dict(setup, action="history")
                    db.execute("insert into plans values(?,?,?)", (new, m["turn"], json.dumps(snapshot)))
                info = m["info"]
                if "source" in info:
                    info["source"] = ids.get(info["source"])
                if "reviewed" in info:
                    info["reviewed"] = [ids[x] for x in info["reviewed"] if x in ids]
                mid = db.execute("""insert into messages(task,turn,who,role,status,text,started,ended,info)
                    values(?,?,?,?,'done',?,?,?,?)""",
                    (new,m["turn"],m["who"],m["role"],m["text"],m["started"],m["ended"],json.dumps(info))).lastrowid
                ids[m["id"]] = mid
                db.execute("insert into calls select ?,?,turn,slot,details from calls where id=?",(mid,new,m["id"]))
            slots = {(r["turn"], r["slot"]) for r in db.execute("select turn,slot from calls where task=?", (new,))}
            for q in db.execute("select * from questions where task=? and reply is not null order by id",(key,)).fetchall():
                if (q["turn"], q["slot"]) in slots:
                    db.execute("insert into questions(task,turn,slot,who,body,reply,at) values(?,?,?,?,?,?,?)",(new,*[q[k] for k in ("turn","slot","who","body","reply","at")]))
            db.execute("update tasks set fork_at=? where id=?",(ids[source["id"]],new))
            for row in files.rows(self,key):
                if row["message"] in ids:
                    db.execute("insert into fork_assets values(?,?,?)",(new,ids[row["message"]],row["id"]))
            for kind in ("card","facts"):
                for note in reversed(self.notes(key,kind)):
                    upto = note["upto"]
                    if upto and upto not in ids:
                        continue
                    if (not upto or note["who"]=="user") and note["at"] > (source["ended"] or source["started"]):
                        continue
                    db.execute("insert into notes(task,kind,at,who,body,upto) values(?,?,?,?,?,?)",
                               (new,kind,note["at"],note["who"],note["body"],ids.get(upto,0)))

    def messages(self, key):
        return [dict(x, info=json.loads(x["info"]) if x["info"] else {}) for x in self.rows("select * from messages where task=? order by id", key)]

    def add_message(self, task, turn, who, role, status="running", text="", info=None):
        now = time.time()
        return self.write("insert into messages(task,turn,who,role,status,text,started,ended,info) values(?,?,?,?,?,?,?,?,?)",
                          task, turn, who, role, status, text, now, now if status != "running" else None, json.dumps(info) if info else None)

    def end_message(self, key, status, text="", error=None):
        self.write("update messages set status=?, text=?, error=?, ended=? where id=? and status='running'", status, text, error, time.time(), key)

    def finish(self, key, text, task, who, found):
        """Save an answer together with the notes it came with, all or nothing. found: [(kind, body, the version it knew)]"""
        with self.lock, self.db:
            if self.db.execute("update messages set status='done', text=?, ended=? where id=? and status='running'", (text, time.time(), key)).rowcount == 1:
                for kind, body, after in found:
                    self._add_note(task, kind, who, body, key, after)

    def delete_task(self, key):
        self.write("update tasks set removed=? where id=?", int(time.time()), key)

    def page(self):
        return {r["name"]: r["value"] for r in self.rows("select name,value from page")}

    def save_page(self, values):
        """Display settings, drafts and choices from the page. An empty value removes the entry."""
        with self.lock, self.db:
            for name, value in values.items():
                known = PAGE.fullmatch(name)
                if not known or known[1] and not self.db.execute("select 1 from tasks where id=?", (known[1],)).fetchone():
                    continue
                if value and config.redact(value) == value:  # A draft with a key in it isn't kept.
                    self.db.execute("insert or replace into page values(?,?,?)", (name, known[1] or "", value))
                else:
                    self.db.execute("delete from page where name=?", (name,))

    def purge(self, key):
        """Remove a deleted task and everything that belongs to it. Returns False if it isn't in the trash.
        A branch keeps the files that it shares with this task. Folders are noted first and removed after that."""
        with self.lock, self.db:
            db = self.db
            if not db.execute("select 1 from tasks where id=? and removed!=0", (key,)).fetchone():
                return False
            for row in db.execute("select asset, min(rowid) first from fork_assets where task!=? and asset in (select id from assets where task=?) group by asset", (key, key)).fetchall():
                heir = db.execute("select task,message from fork_assets where rowid=?", (row["first"],)).fetchone()
                db.execute("update assets set task=?, message=? where id=?", (heir["task"], heir["message"], row["asset"]))
                db.execute("delete from fork_assets where rowid=?", (row["first"],))
            folders = [f"files/{x['id']}" for x in db.execute("select id from assets where task=?", (key,))]
            for row in db.execute("select body from outbox where task=?", (key,)).fetchall():
                for token in json.loads(row["body"]).get("attachments", []):
                    if db.execute("delete from assets where id=? and task=''", (token,)).rowcount:
                        folders.append(f"files/{token}")
            db.executemany("insert or ignore into leftovers values(?)", [(x,) for x in [*folders, f"tasks/{key}"]])
            for table in ("messages", "notes", "changes", "questions", "calls", "plans", "outbox", "receipts", "fork_assets", "assets", "page"):
                db.execute(f"delete from {table} where task=?", (key,))
            db.execute("update tasks set parent=null where parent=?", (key,))
            db.execute("delete from page where name='last' and value=?", (key,))
            db.execute("delete from tasks where id=?", (key,))
            db.execute("pragma user_version=0")
            return True

    def compact(self):
        """Write the file anew after something was deleted for good. Older versions left pieces of text in unused parts of it."""
        with self.lock:
            if self.db.execute("pragma user_version").fetchone()[0] == 0:
                try:
                    self.db.execute("vacuum")
                    self.db.execute("pragma user_version=1")
                except sqlite3.Error:
                    pass  # For example no room on the disk. It is tried again later.

    # Notes. The newest one counts, the older ones stay as versions.

    def note(self, task, kind):
        found = self.rows("select * from notes where task=? and kind=? and task not in (select id from tasks where removed!=0) order by id desc limit 1", task, kind)
        return found[0] if found else None

    def notes(self, task, kind):
        return self.rows("select id,at,who,body,upto from notes where task=? and kind=? and task not in (select id from tasks where removed!=0) order by id desc limit 50", task, kind)

    def add_note(self, task, kind, who, body, upto=0, after=None):
        """Save a version. With after, only if that one is still the newest. Returns False if it isn't."""
        with self.lock, self.db:
            if task != "*" and not self.db.execute("select 1 from tasks where id=? and removed=0", (task,)).fetchone():
                return False  # Deleted a moment ago
            return self._add_note(task, kind, who, body, upto, after)

    def _add_note(self, task, kind, who, body, upto, after):
        last = self.note(task, kind)
        if after is not None and after != (last["id"] if last else 0):
            return False
        if not last or last["body"] != body or last["upto"] != upto:
            self.db.execute("insert into notes(task,kind,at,who,body,upto) values(?,?,?,?,?,?)", (task, kind, time.time(), who, body, upto))
            self.db.execute("delete from notes where task=? and kind=? and id not in (select id from notes where task=? and kind=? and task not in (select id from tasks where removed!=0) order by id desc limit 50)",
                            (task, kind, task, kind))
        return True

    # What parallel work changed

    def save_changes(self, task, turn, pack, key=None):
        body = json.dumps(pack)
        if key:
            self.write("update changes set body=? where id=?", body, key)
            return key
        return self.write("insert into changes(task,turn,at,body) values(?,?,?,?)", task, turn, time.time(), body)

    def changes(self, task, key=None):
        found = self.rows("select * from changes where task=? and (? is null or id=?) order by id desc limit 1", task, key, key)
        return dict(found[0], body=json.loads(found[0]["body"])) if found else None

    # Saved workflows

    def flows(self):
        return [json.loads(x["body"]) for x in self.rows("select body from flows order by lower(name)")]

    def save_flow(self, flow):
        self.write("insert or replace into flows values(?,?)", flow["name"], json.dumps(flow, ensure_ascii=False))

    def delete_flow(self, name):
        self.write("delete from flows where name=?", name)

    def add_reading(self, at, source, member, every, error=None, data=None):
        """That the hub tried to read, whether or not it worked. every: minutes until the next automatic try, 0 if there is none.
        data: when the values are from, if a reader passed on older ones."""
        self.write("insert into readings(at,source,member,every,error,data) values(?,?,?,?,?,?)", at, source, member, every, error, data or at)

    def last_reading(self, worked=False):
        return self.rows("select max(at) at from readings where source!='reset'" + (" and error is null" if worked else ""))[0]["at"]

    def newest(self):
        """The newest value of every series."""
        return self.quota_before(time.time() + 3600)

    def readings(self, since, until):
        return self.rows("select * from readings where at>=? and at<? order by at, id", since, until)

    def add_quota(self, member, rows, at=None):
        from .accounts import active
        with self.lock,self.db:
            self.insert_quota(member,rows,at or time.time(),active(self).get(member,""))

    def insert_quota(self,member,rows,at,label):
        # Left to itself, SQLite searches by account here and goes through the whole history.
        self.db.execute("delete from quota indexed by by_time where member=? and at=? and account=?", (member,at,label))
        self.db.executemany("insert into quota(at,member,name,kind,value,unit,resets_at,account) values(?,?,?,?,?,?,?,?)", [
            (at,member,r["name"],r["kind"],r["value"],r.get("unit"),r.get("resets_at"),label) for r in rows])

    def forget_quota(self, now):
        """Drop readings from over 400 days ago. A clock that is wrong by a year must not empty the history, so there have to be readings from many recent days."""
        with self.lock, self.db:
            if self.db.execute("select count(distinct cast(at/86400 as integer)) from readings where at>? and at<=?", (now - 60 * 86400, now)).fetchone()[0] >= 20:
                for table in ("quota", "readings"):
                    self.db.execute(f"delete from {table} where at<?", (now - 400 * 86400,))

    def account_rows(self,rows,choices):
        from .accounts import active
        selected={**active(self),**(choices or {})}
        return [r for r in rows if r["account"]==selected.get(r["member"],"")]

    def quota(self, since, until=None, choices=None):
        return self.account_rows(self.rows("select * from quota where at>=? and at<? order by at", since, until or time.time()+3600),choices)

    def quota_before(self,at,choices=None):
        return self.account_rows(self.rows("select q.* from quota q join (select member,name,account,max(at) at from quota where at<? group by member,name,account) l "
                        "on q.member=l.member and q.name=l.name and q.at=l.at and q.account=l.account", at),choices)
