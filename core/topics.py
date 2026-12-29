"""One check for a new topic, by the assistant that answers anyway. There is no extra call and no keyword search.

A follow-up in Assign and Do + review may carry topic_guard. Until its first answer, the text waits in the outbox under
an issue that never runs, and its place in the conversation is empty. If the assistant sends the signal, the turn is
undone and the page asks the user where the message belongs. Any other answer puts the text into the conversation.
"""
import json
import uuid

from . import config, runner

CHECK, CHOOSE = "topic.check", "topic.choose"  # Being checked, and waiting for the user's choice


def wanted(setup, data):
    """Directed replies, quotes and the ways of working with several answers belong to the conversation anyway."""
    return data.get("topic_guard") is True and not data.get("quotes") and setup["mode"] in ("solo", "review") \
        and not setup.get("action") and not setup.get("rework")


def hold(db, key, prior, text, uploads, info):
    """Put the text aside. Runs inside the transaction of Store.begin. Returns the info for the empty message."""
    ident = uuid.uuid4().hex
    body = dict(text=text, attachments=uploads or [], info=info, previous=prior)
    db.execute("insert into outbox(id,task,body,issue) values(?,?,?,?)", (ident, key, json.dumps(body), CHECK))
    return dict(info or {}, topic=ident)


class Topic:
    """A message that no assistant has taken up yet."""
    def __init__(self, store, row):
        self.store, self.key, self.turn = store, row["task"], row["turn"]
        self.ident, self.message, self.body = row["id"], row["message"], json.loads(row["body"])
        self.token, self.new, self.done = None, False, False

    def rule(self, code):
        if self.done:
            return ""
        self.token = code
        return ("\n\nBefore acting, compare the request with this conversation, the handoff card and the key facts. "
                "If it is clearly independent of them, even if the same kind of work is wanted for another subject, "
                f"reply ONLY <topic-{code}/> without using tools or writing notes. "
                "For edits, corrections and follow-ups, or if you are not sure, go on normally.")

    def decide(self, text):
        """Only the signal of this very call counts, and only if it stands alone. Returns the text of a normal answer."""
        if self.done or not self.token:
            return text
        mark = f"<topic-{self.token}/>"
        if text.strip() != mark:
            self.accept()
            return text.replace(mark, "").strip() or text if mark in text else text
        if self.store.rows("select 1 from assets a join messages m on a.message=m.id where m.task=? and m.turn=? and m.who!='user' limit 1", self.key, self.turn):
            self.accept()  # Work that was saved already must not disappear.
            raise runner.RunError("The assistant changed files before it checked the topic")
        self.new = True
        raise runner.Stopped("Choose the conversation")

    def ended(self, status):
        """Called when the turn is over. True if it was undone, so its status must not be saved."""
        if self.done:
            return False
        if self.new and status == "stopped":
            self.undo()
            return True
        self.accept()
        return False

    def accept(self):
        """The message belongs here, so its text goes into the conversation."""
        info = self.body.get("info")
        with self.store.lock, self.store.db as db:
            db.execute("update messages set text=?, info=? where id=? and text=''",
                       (self.body["text"].strip(), json.dumps(info) if info else None, self.message))
            db.execute("delete from outbox where id=? and issue=?", (self.ident, CHECK))
        self.done = True

    def undo(self):
        """Take back this turn only. Earlier answers and notes stay as they are."""
        prior = self.body["previous"]
        with self.store.lock, self.store.db as db:
            saved, now = json.loads(prior["setup"]), self.store.task(self.key)
            if now and not now["setup"].get("edit"):  # The user may have switched to read-only in the meantime.
                saved["edit"] = False
                for step in saved.get("steps") or ():
                    step["edit"] = False
                saved.pop("grants", None)
                saved.pop("grant_owners", None)
            db.execute("update assets set task='', message=0 where task=? and message=? and kind='attachment'", (self.key, self.message))
            for table in ("calls", "messages", "plans"):
                db.execute(f"delete from {table} where task=? and turn=?", (self.key, self.turn))
            db.execute("update tasks set status=?, note=?, setup=?, updated=? where id=?",
                       (prior["status"], prior["note"], json.dumps(saved), prior["updated"], self.key))
            db.execute("update outbox set issue=?, body=? where id=?",
                       (CHOOSE, json.dumps({k: self.body[k] for k in ("text", "attachments")}), self.ident))
        self.done = True


def held(store, key=None):
    return [Topic(store, r) for r in store.rows("""select o.id,o.task,o.body,m.id message,m.turn from outbox o join messages m on m.task=o.task
        and m.who='user' and m.text='' and json_extract(m.info,'$.topic')=o.id where o.issue=? and (? is null or o.task=?)""", CHECK, key, key)]


def find(store, key, turn):
    return next((t for t in held(store, key) if t.turn == turn), None)


def detail(store, task):
    """What the page has to know: the text that is being checked, and a message that waits for a choice."""
    if task["status"] == "running":
        waiting = {t.message: t.body["text"].strip() for t in held(store, task["id"])}
        for m in task["messages"]:
            m["text"] = waiting.get(m["id"], m["text"])
    found = store.rows("select id from outbox where task=? and issue=? order by rowid limit 1", task["id"], CHOOSE)
    return dict(task, topicGuard=True, topicDraft=found[0]["id"] if found else None)


def choose(engine, key, data):
    """The message that waits for a choice, or with take, hand it to this window. With list, the titles it can go to."""
    from .engine import Refused
    store = engine.store
    with engine.lock:
        if not store.task(key):
            raise Refused(404, "No such task")
        if data.get("list") is True:
            return dict(tasks=store.rows("select id,title,status,updated from tasks where removed=0 and id!=? order by updated desc, id", key))
        found = store.rows("select id,body from outbox where task=? and id=? and issue=?", key, data.get("item"), CHOOSE) if isinstance(data.get("item"), str) else []
        if not found or key in engine.running:
            raise Refused(409, "This request has changed")
        body = json.loads(found[0]["body"])
        files = [r for x in body["attachments"] for r in store.rows("select id,name,size from assets where id=? and task='' and kind='attachment'", x)]
        if len(files) != len(body["attachments"]):
            raise Refused(409, "This request has changed")
        if data.get("take") is True:
            store.write("delete from outbox where id=?", found[0]["id"])
            return dict(taken=True)
    text = config.redact(body["text"])
    return dict(text=text, redacted=text != body["text"], files=files)
