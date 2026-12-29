"""Persistent steps, questions and recovery. Only a fresh grant can resume editing."""
import copy
import json
from pathlib import Path
import secrets
import tempfile
import time

from . import activity, browsing, config, copies, files, models, notes, pace, preflight, runner


def asked(store, key):
    """The questions that are settled, each with the message it belongs to. An open one in the latest turn isn't here."""
    turn, calls = store.turn(key), store.rows("select c.id,c.turn,c.slot,m.started from calls c join messages m using(id) where c.task=? order by c.id", key)
    out = []
    for q in store.rows("select * from questions where task=? order by id", key):
        if q["reply"] is None and q["turn"] == turn:
            continue
        mine = [c for c in calls if (c["turn"], c["slot"]) == (q["turn"], q["slot"])]
        found = [c for c in mine if c["started"] <= q["at"]][-1:] or mine[:1]
        out.append(dict(id=q["id"], who=q["who"], at=q["at"], message=found[0]["id"] if found else 0, body=json.loads(q["body"]), reply=json.loads(q["reply"]) if q["reply"] else None))
    return out


def told(q):
    """A settled question for the next assistant. Leave to change files was for the one who asked, so it isn't passed on as such."""
    if q["body"][0].get("asks"):
        return f"\n[Asked the user for the shared browser: {q['body'][0]['question']} The user {'allowed' if q['body'][0].get('allowed') else 'refused'} it for that work.]"
    if q["body"][0].get("permission"):
        return f"\n[Asked the user for leave to change files: {q['body'][0]['question']} The user {'allowed' if q['body'][0].get('granted') else 'refused'} it for that work.]"
    return "".join(f"\n[Asked the user: {x['question']} The user answered: {reply}]" for x, reply in zip(q["body"], q["reply"]))


def details(engine, key):
    store = engine.store
    turn = store.turn(key)
    rows = store.rows("select c.*,m.status,m.who from calls c join messages m using(id) where c.task=? order by id", key)
    latest = {r["slot"]:r for r in rows if r["turn"] == turn}
    waiting = store.pending(key, turn)
    stuck = [dict(slot=r["slot"], who=r["who"], **json.loads(r["details"])["loop"]) for r in latest.values()
             if r["status"] == "stopped" and "loop" in json.loads(r["details"])]
    late = [dict(slot=r["slot"], who=r["who"]) for r in latest.values() if r["status"] == "stopped" and json.loads(r["details"]).get("late")]
    plan=store.plan(key,turn)
    denied = plan.get("unavailable",{})
    failed = {r["slot"]:r["who"] for r in latest.values() if r["status"] in ("failed","stopped")}
    failed.update(denied)
    return dict(abandoned=bool(plan.get("abandoned")),outcome=plan.get("outcome"),late=late,long=bool(plan.get("long")),retry=engine.waits.get(key, []),stuck=stuck,layouts=store.layouts(key),asked=asked(store,key),grant=bool(plan) and preflight.edits(plan),pending=waiting, stats={r["id"]:json.loads(r["details"]) for r in rows},
                unfinished=[dict(slot=s,who=w) for s,w in failed.items()])


def live(engine, key):
    """What the assistants in this task are doing and writing right now. The page asks for it several times a second.
    details() leaves it out, so that a long conversation isn't sent again each time."""
    ids = {r["id"] for r in engine.store.rows("select id from calls where task=?", key)}
    with engine.lock:
        return {k: v.snapshot() for k, v in engine.live.items() if k in ids}


YES = "Yes. You may now change files in the current folder and run commands there."
YES_WORKERS = "Yes. The workers may now change files, each one in a copy of the project. You still only read."
NO = "No. Stay read-only, don't ask for this again, and put the full result in your reply."


def widen(plan, slot=None):
    """Give leave to change files: to the step that asked in a workflow, otherwise to the ones who do the work."""
    if plan["mode"] == "custom":
        who, _, n = slot.split("~")[0].split(":")  # n counts the steps of this assistant, not all of them.
        [s for s in plan["steps"] if s["who"] == who][int(n) - 1]["edit"] = True
    plan["edit"] = True
    plan["workspace"] = not plan["folder"]


def lasting(plan, slot):
    """Whether leave becomes the access of the conversation. Otherwise it is for this assistant and this message only."""
    role = slot.split(":")[1]
    if plan.get("action"):
        return False
    return role == "preflight" or role == "answer" and plan["mode"] in ("solo", "review") or role == "step" and bool(plan["folder"])


def allowed(plan, slot, member):
    """Whether a step may change files by now. The access it was started with can be older, for example in the next round of a long step."""
    if preflight.seat(slot) in plan.get("grants", ()):
        return plan.get("grant_owners", {}).get(preflight.seat(slot), slot.split(":")[0]) == member
    who, role, n = slot.split("~")[0].split(":")
    if role not in ("answer", "step") or not lasting(plan, slot):
        return False
    return bool([s for s in plan["steps"] if s["who"] == who][int(n) - 1]["edit"] if role == "step" else plan["edit"])


def give(plan, slot, member):
    if lasting(plan, slot):
        widen(plan, slot)
    else:
        seat = preflight.seat(slot)
        if seat not in plan.setdefault("grants", []):
            plan["grants"].append(seat)
        plan.setdefault("grant_owners", {})[seat] = member


def may_ask(run, member, role, access, slot):
    """Whether this call may ask the user for leave to change files. None if it has it already."""
    plan = run.setup
    if access == "edit":
        return None
    if member["kind"] != "cli" or refused(run, slot):
        return False
    if role == "preflight":
        return bool(plan["folder"]) and not plan["edit"] and all(run.members.get(x, {}).get("can_edit") for x in plan["members"][1:])
    if not member["can_edit"] or role == "summary" and run.work:  # What the others changed waits for the user first.
        return False
    return "review" if role == "review" else True


def refused(run, slot):
    """The user said no in this turn, so nobody asks again. Those who work at the same time ask and are answered one by one."""
    for r in run.store.rows("select slot,body from questions where task=? and turn=?", run.key, run.turn):
        if any(q.get("granted") is False for q in json.loads(r["body"])) and (
                not preflight.apart(run.setup, r["slot"].split(":")[1]) or preflight.seat(r["slot"]) == preflight.seat(slot)):
            return True
    return False


def scope(run, role, slot):
    """What the user allows with the button, for the text on the card."""
    if role == "preflight":
        return "team"
    if lasting(run.setup, slot):
        return "task"
    if run.setup["folder"] and preflight.apart(run.setup, role):
        return "copy"
    return "check" if role == "review" and run.setup["mode"] == "parallel" and run.setup["folder"] else "once"


def allow(engine, key, change, active, keep=True, edit=True):
    """Change the access of the latest turn and, with keep, of the conversation. change(plan) edits a plan, edit says which way. Everything is checked on a copy first."""
    store = engine.store
    turn, task = store.turn(key), store.task(key)
    plan, saved = engine.running[key]["setup"] if active else store.plan(key, turn), task["setup"]
    trial = copy.deepcopy(plan)
    change(trial)
    if preflight.edits(trial):
        engine.check_free(key, trial)
        engine.check_editors(trial)
        engine.check_access(trial)
    change(plan)  # The running turn reads this very plan before each of its steps.
    keep = keep and not plan.get("action")
    if keep:
        change(saved)
    store.save_access(key, saved, edit if keep else None, turn, plan)
    return plan


def switch(engine, key, data):
    """The user changes the access while a turn is running or unfinished. It counts from the next step on."""
    from .engine import Refused
    edit = data.get("edit")
    with engine.lock:
        task, active = engine.store.task(key), key in engine.running
        if "turn" in data and data["turn"] != engine.store.turn(key):
            raise Refused(409, "This request has changed")
        if type(edit) is not bool or not task or not active and task["status"] not in ("failed", "stopped", "needs_you"):
            raise Refused(409, "Nothing is running here. Send a message with the new access instead")
        plan = engine.running[key]["setup"] if active else engine.store.plan(key, engine.store.turn(key))
        if plan["mode"] not in ("solo", "review") or plan.get("action") or plan.get("rework"):
            raise Refused(409, "The access of this kind of turn can only change with the next message")

        def change(p):
            if edit:
                widen(p)
            else:
                p["edit"] = False
                p.pop("grants", None)  # Read-only is for everyone in this turn, also for a reviewer who was allowed more.
                p.pop("grant_owners", None)
        allow(engine, key, change, active, edit=edit)


def answer(engine, key, data):
    from .engine import Refused
    store = engine.store
    with engine.lock:
        turn = store.turn(key)
        q = next((q for q in store.pending(key, turn) if q["id"] == data.get("id")), None)
        values = data.get("answers")
        asks = bool(q and q["body"][0].get("asks"))
        if q and (asks or q["body"][0].get("permission")) and values == []:
            values = [""]
        if not q or not isinstance(values, list) or len(values) != len(q["body"]):
            raise Refused(409, "Check your answers")
        permission, granted = bool(q["body"][0].get("permission")), data.get("grant")
        for val in values:  # An option or the user's own words
            if not isinstance(val, str) or not (val.strip() or permission or asks) or len(val) > 4000:
                raise Refused(400, "Check your answers")
        if asks:  # Like the leave to change files, it only comes from the button.
            if type(granted) is not bool:
                raise Refused(400, "Check your answers")
            note = values[0].strip()
            values = [(browsing.YES if granted else browsing.NO) + (" The user added: " + note if note else "")]
            q["body"][0].update(allowed=granted, note=note)
        active = key in engine.running
        last = len(store.pending(key, turn)) == 1
        if permission:  # Only this button widens the access. Words never do.
            if type(granted) is not bool:
                raise Refused(400, "Check your answers")
            if granted and (active or not last):  # After a pause the last answer starts the work again, see resume.
                plan = store.plan(key, turn)
                allow(engine, key, lambda p: give(p, q["slot"], q["who"]), active, lasting(plan, q["slot"]))
            said = (YES_WORKERS if ":preflight:" in q["slot"] else YES) if granted else NO
            note = values[0].strip()
            values = [said + (" The user added: " + note if note else "")]
            q["body"][0].update(granted=granted, note=note)
        if active and last and not permission:
            engine.check_access(store.plan(key, turn))
        if not active and last:
            resume(engine, key, data, answering=q, values=values)
        else:
            store.write("update questions set body=? where id=?", json.dumps(q["body"]), q["id"])
            store.write("update questions set reply=? where id=?", json.dumps(values), q["id"])
    browsing.finished(key, q["id"])


def resume(engine, key, data, answering=None, values=None):
    from .engine import Refused, check_folder
    with engine.lock:
        store = engine.store
        task, turn = store.task(key), store.turn(key)
        if "turn" in data and data["turn"] != turn:
            raise Refused(409, "This request has changed")
        if not task or key in engine.running or task["status"] not in ("failed","stopped","needs_you"):
            raise Refused(409, "No unfinished step")
        state = details(engine, key)
        if any(not answering or q["id"] != answering["id"] for q in state["pending"]):
            raise Refused(409, "Check your answers")
        if task["status"] == "needs_you" and not state["unfinished"] and not answering and not state["long"]:
            raise Refused(409, "No unfinished step")
        plan = store.plan(key, turn)
        plan.pop("abandoned", None)
        plan.pop("before", None)
        plan.pop("long", None)  # The user chose to go on, so the working time starts again.
        if plan["folder"] and (check_folder(plan["folder"], False) != plan["folder"] or
                               plan.get("root") and plan["root"] != copies.same(plan["folder"])):
            raise Refused(409, "The project folder isn't there any more")
        granted = bool(answering and answering["body"][0].get("granted"))
        if preflight.edits(plan) and data.get("confirm") is not True:
            raise Refused(409, "Confirm file access again")
        if granted:  # The user has just allowed it with the button.
            give(plan, answering["slot"], answering["who"])
            engine.check_editors(plan)
        swap = data.get("replace", {})
        failed = {r["slot"]:r["who"] for r in state["unfinished"]}
        if not isinstance(swap,dict) or any(k not in failed or not isinstance(v,str) or v not in engine.ready() for k,v in swap.items()):
            raise Refused(400, "No unfinished step")
        if plan["edit"] and any(not engine.ready()[v]["can_edit"] for k,v in swap.items()
                                if ":review:" not in k and ":preflight:" not in k and plan["mode"]!="custom"):
            raise Refused(409,"Confirm file access again")
        for slot, who in swap.items():
            if plan["mode"] == "custom" and not engine.ready()[who]["can_edit"]:
                first, _, n = slot.split("~")[0].split(":")  # n counts the steps of this assistant, not all of them.
                if [s for s in plan["steps"] if s["who"] == first][int(n) - 1]["edit"]:
                    raise Refused(409, f"{engine.ready()[who]['name']} hasn't passed the file change check")
            if plan["mode"] in ("compare","review","parallel") and who in plan["members"] and who != failed[slot]:
                raise Refused(400, "Choose another assistant")
            if plan.get("action") in ("review","existing") and ":review:" in slot and who == plan.get("author"):
                raise Refused(400, "Choose another assistant")
            if plan.get("action") == "existing" and ":answer:" in slot and who in plan["targets"]:
                raise Refused(400, "Choose another assistant")
        if plan["mode"] in ("compare","review","parallel"):
            owners = {}
            for slot, who in {**plan.get("replacements",{}), **swap}.items():
                original = slot.split(":")[0]
                if owners.setdefault(who,original) != original:
                    raise Refused(400, "Choose another assistant")
        plan.pop("unavailable",None)
        plan.setdefault("replacements", {}).update(swap)
        if plan.get("grants"):  # Older plans didn't record who got leave. Don't guess after a swap.
            changed = set(map(preflight.seat, swap))
            replaced = set(map(preflight.seat, plan["replacements"]))
            plan["grants"] = [g for g in plan["grants"] if g not in changed and
                              (g not in replaced or g in plan.get("grant_owners", {}))]
        if plan["mode"] in ("compare", "parallel") and not plan["edit"]:
            # Someone else takes over and is read-only. What was changed before the error isn't theirs.
            for slot in swap:
                who, role, n = slot.split("~")[0].split(":")
                if role == "answer" and n == "1" and who in plan.get("copies", ()):
                    place = files.directory("tasks", key, "parallel", str(turn))
                    if (place / who).is_dir():
                        config.patiently(lambda: (place / who).rename(place / ("0-left-" + secrets.token_hex(4))))
                    plan["copies"].remove(who)
        text = next(m["text"] for m in store.messages(key) if m["turn"] == turn and m["who"] == "user")
        engine.start(key, plan, text, resume=turn, data={"answer":answering, "values":values})
        if granted and lasting(plan, answering["slot"]):  # It stays for the conversation, like the setting next to the folder.
            widen(task["setup"], answering["slot"])
            store.save_access(key, task["setup"], True)


def ask_user(run, slot, member, watch, items):
    store = run.store
    sent = time.time()
    ident = store.write("insert into questions(task,turn,slot,who,body,at) values(?,?,?,?,?,?)",
                        run.key, run.turn, slot, member, json.dumps(items), sent)
    watch.state = "waiting"
    try:
        run.engine.asked(run.key, run.setup, ident, member)
    except Exception:  # A notice that fails must not end the step.
        pass
    while not run.stop.wait(.2):
        if store.rows("select reply from questions where id=?", ident)[0]["reply"]:
            watch.waited += time.time() - sent
            watch.state, watch.last = "working", time.time()
            return bool(json.loads(store.rows("select body from questions where id=?", ident)[0]["body"])[0].get("granted"))
        if time.time()-sent >= activity.WAIT:
            raise activity.Paused()
    raise runner.Stopped("Stopped")


def visible(run, name, role, slot):
    """Use this same view for the prompt, attachments and the optional lookup file."""
    setup = run.setup
    rows = [m for m in run.store.messages(run.key) if m["status"] == "done"]
    if setup.get("anonymous"):
        return [m for m in rows if m["turn"] >= setup.get("anonymous_from",1) and not m["info"].get("source")]
    if setup.get("action") in ("mutual","review","reply","existing"):
        allowed = set(setup["sources"])
        return [m for m in rows if (m["who"] == "user" and (m["id"] <= max(allowed) or
                setup["action"] in ("review","existing") and m["turn"]<run.turn and not m["info"].get("action")) or m["id"] in allowed)
                and not (setup["action"] == "mutual" and m["who"] == name)]
    if setup["mode"] == "compare" and role == "summary":
        return [m for m in rows if m["who"]=="user" or m["turn"]==run.turn and m["info"].get("replaces",m["who"]) in run.names]
    if setup["mode"] == "compare" and role != "summary":
        return [m for m in rows if (m["who"] == "user" and not m["info"].get("source")) or
                (m["who"] == name and m["role"] == "answer" and not m["info"].get("source"))]
    if setup["mode"] == "parallel" and role == "answer":
        return [m for m in rows if not (m["turn"] == run.turn and m["role"] == "answer" and m["who"] != name)]
    return rows


def left_behind(watch):
    """The last thing an assistant said before its step ended early. The user and the next try can go on from there."""
    return watch.left()[:pace.HANDOFF]


def tries(store, key, turn, slot):
    """Earlier calls for this step that ended without an answer, oldest first."""
    return [dict(r, details=json.loads(r["details"])) for r in store.rows(
        """select m.id,m.status,m.text,m.error,c.details from calls c join messages m using(id)
           where c.task=? and c.turn=? and c.slot=? and m.status in ('failed','stopped') order by m.id""", key, turn, slot)]


def follow_up(old, loops):
    """What the next try has to know about the last one. Its changes to files are still there."""
    if loops:
        reason = ("was stopped because it did the same thing again and again with the same result: " + json.dumps(loops[-1]["what"], ensure_ascii=False)
                  + ". Try another way. If you can't get further, stop and say what is in the way.")
    elif old["details"].get("late"):
        reason = "was stopped because it handed nothing in for two and a half hours. Work in smaller pieces."
    elif old["error"]:
        reason = "ended with an error: " + json.dumps(old["error"].splitlines()[0][:300], ensure_ascii=False) + "."
    elif old["text"]:
        reason = "was interrupted."
    else:
        return ""
    return ("\nAn earlier try at this step " + reason + " Changes made so far are still there, so look at them first and don't start over."
            + ("\nThe last thing it wrote:\n" + old["text"] if old["text"] else ""))


def invoke(run, slot, name, role, rule, before, access, folder, write, step, choice, part=1, stand_in=None, retry=0, reports=None):
    """One call. Returns (answer, who gave it, whether they ask for another round).
    part: which round of a long step this is. reports: the calls of its earlier rounds. stand_in: who took over in one of them."""
    plan, store = run.setup, run.store
    done = run.completed.get(slot)
    if done:
        run.answers += 1
        if done["info"].get("early"):
            run.early = done["who"]
        return done["text"], done["who"], bool(done["info"].get("more"))
    original = name
    name = plan.get("replacements", {}).get(slot, stand_in or name)
    if run.stop.is_set():
        raise runner.Stopped("Stopped")
    if run.clock.total >= pace.TOTAL:
        raise pace.TooLong
    leave = False
    if access == "read" and allowed(plan, slot, name):
        access, leave, rule = "edit", preflight.seat(slot) in plan.get("grants", ()), run.widened(rule)
    member = run.engine.ready().get(name)
    if not member or access == "edit" and not member["can_edit"]:
        with run.engine.lock:
            plan.setdefault("unavailable",{})[slot]=name
            store.write("update plans set body=? where task=? and turn=?",json.dumps(plan),run.key,run.turn)
        if not member:
            raise runner.NotReady(f"{run.members.get(name, {}).get('name', name)} isn't connected any more")
        raise runner.NotReady(f"{member['name']} hasn't passed the file change check")
    if name != original:
        choice = models.default(member, models.saved())
    model, effort = choice or (plan["models"].get(name,""), plan["efforts"].get(name,""))
    info = {k:v for k,v in dict(model=model, effort=effort, step=step, source=plan.get("source"), retry=retry, part=part if part > 1 else 0).items() if v}
    if name!=original:
        info["replaces"]=original
    if role=="review":
        if plan.get("action")=="mutual":
            info["reviewed"]=[m["id"] for m in store.messages(run.key) if m["id"] in plan["sources"] and m["who"]!=original]
        elif not plan.get("source"):
            prior = [m for m in store.messages(run.key) if m["turn"]==run.turn and m["status"]=="done" and m["role"]=="answer"]
            info["reviewed"] = [m["id"] for m in prior if m["info"].get("step")==step] if plan["mode"]=="parallel" else [m["id"] for m in prior[-1:]]
    old = tries(store, run.key, run.turn, slot)
    row = store.add_message(run.key, run.turn, name, role, info=info)
    store.write("insert into calls values(?,?,?,?,?)", row, run.key, run.turn, slot, "{}")
    # An earlier try at this step that went in circles. The user chose to go on, so the next one gets more room.
    loops = [r["details"]["loop"] for r in old if "loop" in r["details"]]
    watch = activity.Watch(activity.REPEATS * (1 + len(loops)))
    usage_reports, web = [], browsing.Seat(run, slot)
    hand_in = bool(plan.get("milestones") and role == "answer")
    staged, ending, saved, again = None, {}, "", False
    with run.engine.lock:
        run.engine.live[row] = watch
    try:
        seen = {k:(store.note(run.key,k) or {"id":0})["id"] for k in ("card","facts")}
        rows = visible(run, name, role, slot)
        given = before is not None
        limited = bool(plan.get("anonymous") or plan["mode"] == "compare" and role != "summary" or plan.get("action"))
        if before is None:
            before = run.join([m for m in rows if m["who"] != "user" or m["turn"] != run.turn],
                              config.settings()["history_chars"], True) if limited else run.context()
        if plan.get("anonymous"):
            write = False
        if plan["mode"] == "compare" and role != "summary" and not plan.get("action"):
            memory = notes.load(store.note("*","memory"),"memory")
            if memory["on"] and memory["text"]:
                before = memory["text"] + "\n" + before
            before = ("=== Conversation so far ===\n" + before if before else "")
            if not plan["folder"]:
                folder = str(files.workspace(run.key, "compare-"+name))
        if plan.get("anonymous") and not plan["folder"]:
            folder = str(files.workspace(run.key, "anonymous-"+str(plan.get("anonymous_from",1))))
        if plan.get("action") == "mutual" and not plan["folder"]:
            folder = str(files.workspace(run.key, "review-"+original))
        if leave:
            rule, folder = run.leave(rule, role), run.own(original, role, folder)
        here = folder or run.folder
        cli = member["kind"] == "cli"
        # Claude reads only what is in a directory of its own. Never add local/, the shared upload store or other transcripts.
        if cli and models.tool(member) == "claude":
            staged = tempfile.TemporaryDirectory(prefix="inputs-", dir=files.directory("tasks", run.key))
        attached = files.materials(store, run.key, cli, {m["id"] for m in rows}, staged.name if staged else None)
        if reports and (given or plan.get("action")):  # Otherwise they are part of the conversation already.
            before += "\n=== Your stage reports in this step ===\n" + run.join([m for m in rows if m["id"] in reports] or [
                m for m in store.messages(run.key) if m["id"] in reports], pace.HANDOFF * 2)
        if attached:
            before += "\n=== User attachments ===\n" + attached
        if cli:
            history = Path(staged.name) if staged else files.directory("tasks",run.key,"history")
            path = history / (secrets.token_hex(12)+".md")
            with path.open("x", encoding="utf8") as f:
                f.write(config.redact(run.join(rows, 1 << 40, whole=True)))
            before += "\nFull allowed transcript for reference if needed: " + str(path)
        while True:
            if browsing.state(run, slot, name, member):  # Waiting for the browser can take long, so everything is checked after it.
                web.take(watch)
            # A new call after a question, retry or stage report uses the latest setting.
            if role == "answer" and lasting(plan, slot) and not plan.get("rework"):
                with run.engine.lock:
                    access = run.access
                    run.engine.running[run.key]["writing"] = access == "edit"
                rule = run.widened(rule) if access == "edit" else rule.replace(run.edit_rule(True), run.edit_rule(False))
            current = run.engine.ready().get(name)
            if not current or config.fingerprint(current)!=config.fingerprint(member):
                raise runner.NotReady(f"{member['name']} isn't connected any more")
            if not current.get("can_edit", False) and access == "edit":
                raise runner.NotReady(f"{member['name']} hasn't passed the file change check")
            token = secrets.token_hex(8)
            watch.code, follow = token, ""
            for q in store.rows("select * from questions where task=? and turn=? and slot=? and reply is not null order by id",run.key,run.turn,slot):
                questions = json.loads(q["body"])
                first = questions[0]
                if first.get("granted") and (q["who"] != name or access != "edit" and role != "preflight"):
                    continue
                answers = json.loads(q["reply"])
                # The page keeps a separate note. The reply already includes it after the decision.
                if (first.get("permission") or first.get("asks")) and first.get("note") and answers[0].endswith(" The user added: " + first["note"]):
                    del first["note"]
                follow += "\nQuestions: " + json.dumps(questions, ensure_ascii=False)
                follow += "\nUser answered: " + json.dumps(answers, ensure_ascii=False)
            if follow and saved:
                follow = "\nWhat you wrote down before you asked:\n" + saved + follow
            offer = may_ask(run, current, role, access, slot)
            surf = browsing.state(run, slot, name, current)
            if not surf:
                web.close()
            elif not web.held:
                surf = False
            extra = activity.instruction(token, offer) + (browsing.ASK if surf is None else browsing.rules(token) if surf else "") + follow
            if part > 1:
                extra += (f"\nThis is round {part} of your work on this step. Your last stage report says where things stand. Go on from there and don't start over. "
                          "When everything is done, give the complete result, so it can be read without the earlier reports.")
            if attached and cli:
                extra += ("\nThe user has already authorized you to open and read the listed attachments, including "
                          "images, for this task. Use your file or image reader directly, even in read-only mode. "
                          "Do not ask for permission to view them. If a reader fails, report the actual error. "
                          "This does not authorize changing the uploads or sending them to another service.")
            if old and not saved:
                extra += follow_up(old[-1], loops)
            if plan.get("early") and role == "answer":
                extra += f"\nIf the discussion can finish now, put <end-{token}/> alone on the last line of the answer before notes."
            prompt = run.prompt(member, rule+extra, before, token if write else None)
            start = time.time()
            track = cli and (access == "edit" or not plan["folder"])
            snapshot = files.inventory(here) if track else None
            box = history / (secrets.token_hex(12)+".txt") if cli else None
            watch.pace = pace.Pace(run.clock, token, hand_in, box, member["timeout"])
            # A question starts a new invocation on the same message. Protocol resets within it do not.
            watch.tokens = {}
            try:
                active = dict(member, _watch=watch)
                if staged:
                    active["_attachment_dir"] = staged.name
                if surf:
                    active["_shared_browser"] = web.folder.name
                text = runner.run(active, config.redact(prompt), here, access, model, run.stop, effort=effort)
            finally:
                usage_reports.append(watch.tokens)
                if snapshot is not None:
                    files.collect(store,run.key,row,here,snapshot)
            if cli and watch.session:
                tool = models.tool(member)
                if tool in files.GENERATORS and isinstance(watch.session,str) and files.SESSION.fullmatch(watch.session):
                    info["imageSession"] = watch.session
                    store.write("update messages set info=? where id=?",json.dumps(info),row)
                    files.generated(store,run.key,row,tool,watch.session,start)
            if cli and ("generated_images" in text or "antigravity-cli" in text):
                files.recover_images(store,run.key,[dict(id=row,who=name,text=text,info=info,status="done",started=start,ended=time.time())])
            text = activity.mend(text, token)
            if surf:
                text = browsing.collect(run, row, text, token, active["_shared_browser"])
            text, first = pace.more(text, token)
            text, card, facts = notes.split(text, token) if write else (text,"",None)
            text, second = pace.more(text, token)
            again = (first or second) and not hand_in
            if run.topic:
                text = run.topic.decide(text)
            q = activity.questions(text, token, offer, surf)
            if not q:
                if q == []:
                    text = text[:text.rindex(f"<ask-{token}>")].rstrip()
                elif plan["mode"] == "discuss":
                    text = activity.unmarked(text)
                break
            # Kept right away, so nothing is lost if the answer comes tomorrow or the hub closes.
            saved = config.redact(text[:text.rindex(f"<ask-{token}>")].strip())
            store.write("update messages set text=? where id=?", saved, row)
            if q[0].get("permission"):
                q[0]["scope"] = scope(run, role, slot)
            if ask_user(run, slot, name, watch, q):
                if preflight.seat(slot) in plan.get("grants", ()):
                    access, rule, folder = "edit", run.leave(rule, role), run.own(original, role, folder)
                    here = folder or run.folder
                else:
                    rule = run.widened(rule)
                    access = "edit" if role in ("answer", "step") else access
        if plan.get("early") and role == "answer" and text.strip().splitlines()[-1:] == [f"<end-{token}/>"]:
            run.early = name
            text = text.strip().rsplit("<end-",1)[0].rstrip()
            info["early"] = True
            store.write("update messages set info=? where id=?", json.dumps(info), row)
        if again:
            info["more"] = True
            store.write("update messages set info=? where id=?", json.dumps(info), row)
        # Keep source URLs outside the assistant's handoff and end-of-discussion markers.
        urls = [url for url in watch.sources if url not in text]
        if urls:
            text += "\n\n" + config.redact("\n".join(urls))
        found = [("facts", json.dumps({k:config.redact(v) for k,v in facts.items()},ensure_ascii=False),seen["facts"])] if facts else []
        if card:
            found.append(("card",config.redact(card),seen["card"]))
        store.finish(row,text,run.key,name,found)
        run.answers += 1
        return text, name, again
    except (runner.Stopped,activity.Paused) as exc:
        if isinstance(exc, activity.Stuck):
            ending = dict(loop=watch.stuck)
        if isinstance(exc, pace.Overdue):
            ending = dict(late=True)
        store.end_message(row,"stopped",text=saved or left_behind(watch))
        raise
    except Exception as exc:
        error = str(exc) if isinstance(exc,runner.RunError) else f"The hub hit an error: {type(exc).__name__}"
        store.end_message(row,"failed",text=saved or left_behind(watch),error=config.redact(error))
        raise
    finally:
        web.close()  # First, because saving can fail, and nobody else could use the browser then.
        details = dict(tokens=activity.token_totals(usage_reports), model=watch.model, waited=watch.waited, **ending)
        store.write("update calls set details=? where id=?", json.dumps(details), row)
        with run.engine.lock:
            run.engine.live.pop(row,None)
            if role == "answer" and lasting(plan, slot):
                run.engine.running[run.key].pop("writing", None)
        if staged:
            staged.cleanup()
