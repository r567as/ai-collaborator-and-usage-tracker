"""A one-turn reply or review doesn't change the participants in a task."""
import json
from pathlib import Path
import re
import uuid

from . import config, copies, files, notes, runner
from .engine import Refused, first


def selection(rows, data, limit=8):
    parts = data.get("quotes", [])
    if not isinstance(parts, list) or len(parts) > limit:
        raise Refused(400, "Check the selected passages")
    lines = []
    for part in parts:
        if not isinstance(part, dict):
            raise Refused(400, "Check the selected passages")
        target = next((m for m in rows if m["id"] == part.get("id") and m["status"] == "done" and m["who"] != "user"), None)
        text, opinion = part.get("text"), part.get("note","")
        if not target or not isinstance(text,str) or not text.strip() or len(text) > 12000 or not isinstance(opinion,str) or len(opinion)>2000:
            raise Refused(400, "Check the selected passages")
        # Selections from formatted text omit Markdown emphasis and list markers.
        plain = lambda s: re.sub(r"[\s*#_~" + chr(96) + r"|>-]", "", s)
        if not plain(text) or plain(text) not in plain(target["text"]):
            raise Refused(400, "Check the selected passages")
        lines.append(f"[{target['who']} #{target['id']}]\n{text}\n{opinion}")
    return "\n\n".join(lines)


def comparison_plan(store, key, setup, turn):
    layouts = store.layouts(key)
    if turn is None:
        turn = max((n for n, row in layouts.items() if row["mode"] == "compare"), default=None)
    if type(turn) is not int or layouts.get(turn, {}).get("mode") != "compare":
        raise Refused(400, "No proposals to compare")
    current = setup["mode"] == "compare" and not any(
        n > turn and row["mode"] != "direct" for n, row in layouts.items())
    plan = store.plan(key, turn)
    if plan["mode"] != "compare":
        plan = dict(setup, **layouts[turn], edit=False, workspace=False)
    # Restoring a member brings back their last answer in this comparison, even if
    # they sat out this turn. Never import an answer from a different mode.
    boundary = max((n for n, row in layouts.items() if n < turn and row["mode"] not in ("compare","direct")), default=0)
    previous = {n for n, row in layouts.items() if boundary < n <= turn and row["mode"] == "compare"}
    return turn, plan, current, previous


def manage(engine, key, data):
    with engine.lock:
        store = engine.store
        task = store.task(key)
        if task and type(data.get("favorite")) is bool:
            store.write("update tasks set favorite=? where id=?",data["favorite"],key)
            return dict(id=key)
        if not task or key in engine.running:
            raise Refused(409, "This task is still running")
        setup = task["setup"]
        if "title" in data:
            title = data["title"]
            if not isinstance(title,str) or not 0 < len(title.strip()) <= 100:
                raise Refused(400,"Check the task name")
            store.write("update tasks set title=? where id=?",title.strip(),key)
        elif type(data.get("pinned")) is bool:
            store.write("update tasks set pinned=? where id=?",data["pinned"],key)
        elif type(data.get("abandon")) is bool:
            abandon(engine, key, task, data)
        elif type(data.get("drop")) is bool:
            turn, plan, current, _ = comparison_plan(store, key, setup, data.get("turn"))
            if data.get("member") not in plan["members"]:
                raise Refused(400,"Choose another assistant")
            dropped = set((setup if current else plan).get("dropped",[]))
            (dropped.add if data["drop"] else dropped.discard)(data["member"])
            if not set(plan["members"])-dropped:
                raise Refused(400,"Keep at least one proposal")
            with store.lock, store.db:
                for target in (plan, setup) if current else (plan,):
                    target["dropped"] = sorted(dropped)
                    if target.get("summary") in dropped:
                        target["summary"] = ""
                store.db.execute("insert or replace into plans values(?,?,?)", (key,turn,json.dumps(plan)))
                if current:
                    store.db.execute("update tasks set setup=? where id=?", (json.dumps(setup),key))
        else:
            raise Refused(400,"Check the task name")
        return dict(id=key)


def abandon(engine, key, task, data):
    """The user doesn't want the unfinished step any more, or takes that back. Nothing that was written is deleted."""
    store, turn = engine.store, engine.store.turn(key)
    if data.get("turn") != turn:
        raise Refused(409, "This request has changed")
    if task["status"] not in ("failed", "stopped", "needs_you") or store.pending(key, turn):
        raise Refused(409, "No unfinished step")
    plan, kept = store.plan(key, turn), store.changes(key)
    if data["abandon"] and not plan.get("abandoned"):
        plan["before"] = [task["status"], task["note"]]
    before = None if data["abandon"] else plan.pop("before", None)
    plan["abandoned"] = data["abandon"]
    store.write("insert or replace into plans values(?,?,?)", key, turn, json.dumps(plan))
    if before:
        store.set_task(key, *before)
    # Files that still wait for the user, or a last review to decide on, keep the task open.
    if data["abandon"] and not (task["status"] == "needs_you" and (plan.get("outcome") or kept and kept["turn"] == turn and copies.waiting(kept["body"]))):
        store.set_task(key, "stopped", None)


def act(engine, key, data):
    store = engine.store
    task = store.task(key)
    if not task or key in engine.running:
        raise Refused(409,"This task is still running")
    old = task["setup"]
    rows = store.messages(key)
    action = data.get("action")
    if action == "fork":
        source = next((m for m in rows if type(data.get("source")) is int and m["id"]==data["source"] and m["status"]=="done"),None)
        if not source:
            raise Refused(400,"Choose a completed message")
        plan = store.plan(key,source["turn"])
        if plan.get("action") or plan.get("rework"):
            plan = old
        setup = {k:v for k,v in plan.items() if k in (
            "mode","members","models","efforts","folder","root","summary","rounds","milestones","draft_only",
            "anonymous","anonymous_from","early","dropped")}
        setup.update(edit=False,workspace=False,steps=[dict(s,edit=False) for s in plan.get("steps",[])])
        new = uuid.uuid4().hex[:12]
        title=task["title"].removesuffix(" (fork)")[:93]+" (fork)"
        store.fork(task,new,source,title,setup)
        return dict(id=new)
    source = next((m for m in rows if m["id"] == data.get("source") and m["status"] == "done" and m["who"] != "user"), None)
    targets = data.get("targets",[])
    if not isinstance(targets,list) or not all(isinstance(t,str) for t in targets) or len(set(targets)) != len(targets):
        raise Refused(400,"Choose another assistant")
    if action in ("reply","review","existing"):
        if not source or not 1 <= len(targets) <= 6:
            raise Refused(400,"Choose another assistant")
        sources = [source["id"]]
        if action != "reply":
            if len(targets)!=1 or source["who"] in targets:
                raise Refused(400,"Choose another assistant")
            prior = [m for m in rows if m["id"] < source["id"] and m["who"] == source["who"] and
                     m["role"] in ("answer","step") and m["status"] == "done"]
            if prior:
                sources.insert(0,prior[-1]["id"])
        if action == "existing" and (old["mode"]!="review" or old["milestones"] or old["members"]!=[source["who"],targets[0]]
                                     or source["role"]!="answer"):
            raise Refused(400,"Choose another assistant")
        text = engine.text(data)
    else:
        requested = source["turn"] if source and action == "pick" else data.get("turn")
        turn, plan, current, previous = comparison_plan(store, key, old, requested)
        if not current:
            old = plan
        def seat(m):
            return m["info"].get("replaces",m["who"])
        eligible = [m for m in rows if m["turn"] in previous and m["role"] == "answer" and not m["info"].get("source") and m["status"] == "done"
                    and seat(m) in old["members"] and seat(m) not in old.get("dropped",[])]
        if not eligible:
            raise Refused(400,"No proposals to compare")
        latest = {seat(m):m for m in eligible}
        proposals = list(latest.values())
        sources = [m["id"] for m in proposals]
        request = next(m["text"] for m in rows if m["turn"]==turn and m["who"]=="user")
        if action == "pick":
            if not source or source not in eligible:
                raise Refused(400,"No proposals to compare")
            target = source["who"]
            new = uuid.uuid4().hex[:12]
            plan = engine.setup(dict(members=[target],models=old["models"],efforts=old["efforts"]))
            reason = config.redact(str(data.get("reason","")))[:500]
            original = next(m["text"] for m in rows if m["turn"]==source["turn"] and m["who"]=="user")
            store.begin(new,plan,original,task["title"][:60]+" · "+target)
            row = store.add_message(new,1,target,"answer","done",source["text"],source["info"])
            rejected = [m["who"]+" · "+m["text"][:100] for m in rows if m["role"]=="answer" and m["turn"]==source["turn"] and m["who"]!=target]
            facts = dict(Goal=original[:400], Decisions=target+" · "+reason, Rejected="\n".join(rejected)[:800],Files="",Open="")
            store.add_note(new,"facts","user",config.redact(json.dumps(facts,ensure_ascii=False)))
            try:
                for m in rows:
                    if m["who"] == "user" and m["turn"] <= source["turn"]:
                        files.clone(store,key,new,m["id"],row)
                files.clone(store,key,new,source["id"],row)
                store.set_task(new,"done")
            except (OSError,files.Invalid,runner.RunError):  # The answer is there. Only a file is missing.
                store.set_task(new,"needs_you","Some files could not be copied. They are still in the first task")
            return dict(id=new)
        if action == "synthesize" and len(targets)==1:
            chosen = selection(proposals,data,100)
            body = chosen or "\n\n".join(f"[{m['who']}]\n{m['text']}" for m in proposals)
            text = request + "\n\n" + engine.text(data) + "\n\n" + body
            return dict(id=engine.create(dict(text=text, members=targets,models=old["models"],efforts=old["efforts"])))
        if action != "mutual" or len(proposals)<2:
            raise Refused(400,"No proposals to compare")
        targets = [m["who"] for m in proposals]
        text = engine.text(data)
    plan = engine.setup(dict(mode="solo" if len(targets)==1 else "compare", members=targets,
                             models=old["models"],efforts=old["efforts"],folder=old["folder"]))
    plan.update(action=action, targets=targets, sources=sources, source=source["id"] if source else None,
                author=source["who"] if source else None)
    if action=="existing":
        if old.get("root") and (not Path(old["folder"]).is_dir() or old["root"] != copies.same(old["folder"])):
            raise Refused(409,"The project folder isn't there any more")
        if old["edit"] and data.get("confirm") is not True:
            raise Refused(409,"Confirm file access again")
        if old["edit"]:
            engine.check_editors(old)
        plan.update(edit=old["edit"], models=old["models"], efforts=old["efforts"])
    engine.start(key,plan,text,keep=task["setup"])
    return dict(id=key)


def direct(run):
    plan = run.setup
    rows = run.store.messages(run.key)
    sources = [m for m in rows if m["id"] in plan["sources"]]
    ask = plan["action"] == "reply"
    mutual = plan["action"] == "mutual"
    failures = 0
    for who in plan["targets"]:
        chosen = [m for m in sources if not mutual or m["who"] != who]
        review = not ask and not mutual
        history = [m for m in rows if m["who"]=="user" and (m["id"] <= max(plan["sources"]) or
                   review and m["turn"]<run.turn and not m["info"].get("action"))]
        context = run.join(history,config.settings()["history_chars"])
        if review and history and history[0]["text"] not in context:
            context = "Initial request:\n" + history[0]["text"] + "\n" + context
        if not ask and not mutual:
            context += "\nHandoff card:\n" + notes.load(run.store.note(run.key,"card"),"card")
        before = context + "\n\nQuoted for " + run.members.get(who,{}).get("name",who) + ":\n" + run.join(chosen,1<<40)
        rule = ("Answer the follow-up about the quoted reply." if ask else
                "Check the quoted work against the original request and updates. Report findings only. Do not change files.")
        if plan["action"] == "existing":
            verdict = run.ask(who,"review",rule+" Start your reply with the single word APPROVED if complete. Otherwise start with CHANGES.",before)
            if not first(verdict,"APPROVED","CHANGES"):
                run.ask(plan["author"],"answer","Fix what the review found. "+run.edit_rule(),before+"\nReview:\n"+verdict,
                        access=run.access,write=True)
            return "done",None
        failures += not run.attempt(who,"answer" if ask else "review",rule,before)
    return ("needs_you",f"{failures} answer{'s' if failures>1 else ''} failed") if failures else ("done",None)
