"""Merge UTF-8 changes by original line range. Never accept replacement text from the browser."""
import base64
import difflib
import json
from pathlib import Path
import re
import sys
import tempfile

from . import config, copies, files, runner


def split(row):
    versions = list(row["versions"].items())
    if len(versions) < 2 or row.get("clash") or any(v is None or len(v)>1_000_000 for _,v in versions):
        return None
    def lines(value):
        data = base64.b64decode(value or "")
        if b"\0" in data:
            raise ValueError
        return data.decode("utf8").splitlines(True)
    try:
        base = lines(row["before"])
        edits = set()
        for who, raw in versions:
            after = lines(raw)
            for tag, a, b, c, d in difflib.SequenceMatcher(None,base,after).get_opcodes():
                if tag != "equal":
                    edits.add((a,b,who,"".join(after[c:d])))
    except ValueError:
        return None
    groups = []
    for a,b,who,value in sorted(edits):
        if not groups or a > groups[-1][1] or (a == groups[-1][1] and groups[-1][0] < a):
            groups.append([a,b,[]])
        groups[-1][1] = max(groups[-1][1],b)
        groups[-1][2].append((a,b,who,value))
    result, pos = [], 0
    for start,end,changes in groups:
        result.append("".join(base[pos:start]))
        variants = {}
        for who,_ in versions:
            own = [c for c in changes if c[2]==who]
            if not own:
                continue
            chunk = base[start:end]
            for a,b,_,value in reversed(own):
                chunk[a-start:b-start]=[value]
            variants[who]="".join(chunk)
        if len(set(variants.values()))==1:
            result.append(next(iter(variants.values())))
        else:
            result.append(variants)
        pos=end
    return [*result,"".join(base[pos:])]


def compose(parts, choices):
    out, used = [], 0
    for part in parts:
        if isinstance(part,str):
            out.append(part)
        else:
            seq = choices[used] if used < len(choices) else []
            if not isinstance(seq,list) or not seq or any(not isinstance(x,str) or x not in part for x in seq) or len(set(seq))!=len(seq):
                raise runner.RunError("Choose each conflict once")
            out.append("".join(part[x] for x in seq))
            used+=1
    if len(choices)!=used:
        raise runner.RunError("Choose each conflict once")
    return base64.b64encode("".join(out).encode()).decode()


def prepare(pack):
    for r in pack["files"]:
        if not copies.collide(r) or any(x in pack.get("failed",[]) for x in r["versions"]):
            continue
        parts = split(r)
        if parts:
            conflicts = [p for p in parts if isinstance(p,dict)]
            if conflicts:
                r["conflicts"] = conflicts
            else:
                r["versions"] = {"@auto":compose(parts,[]),**r["versions"]}
                r["merged"] = True
    return pack


def chosen(pack, picks, pieces):
    if not isinstance(picks,dict) or not picks or not isinstance(pieces,dict):
        raise runner.RunError("Pick the files to put into the project")
    rows = {r["name"]:r for r in pack["files"]}
    data = {}
    for name,who in picks.items():
        row = rows.get(name)
        if not row or not isinstance(who,str) or name in pack["used"] or not files.safe(name):
            raise runner.RunError("Pick the files to put into the project")
        if who=="@parts" and row.get("conflicts"):
            choices = pieces.get(name)
            if not isinstance(choices,list):
                raise runner.RunError("Choose each conflict once")
            orig = dict(row,versions={k:v for k,v in row["versions"].items() if k!="@parts"})
            row["versions"][who]=compose(split(orig),choices)
        if row["versions"].get(who) is None:
            raise runner.RunError("Pick the files to put into the project")
        data[name] = base64.b64decode(row["versions"][who])
    return data


def syntax(data):
    issues, checked = [], 0
    node = config.program("node")
    for name,raw in data.items():
        suffix = Path(name).suffix.lower()
        try:
            if suffix==".py":
                checked+=1
                compile(raw,name,"exec",dont_inherit=True)
            elif suffix==".json":
                checked+=1
                json.loads(raw,parse_constant=lambda s: (_ for _ in ()).throw(ValueError(s)))
            elif node and suffix in (".js",".cjs",".mjs"):
                checked+=1
                with tempfile.TemporaryDirectory() as temp:
                    p = Path(temp)/("check"+suffix)
                    p.write_bytes(raw)
                    code,_,err = runner.execute([node,"--check",str(p)],temp,config.child_environment([]),timeout=15)
                    if code:
                        msg = runner.clean(err)
                        line = re.search(r":(\d+)",msg)
                        issues.append(dict(name=name,line=int(line[1]) if line else None,error=config.redact(msg[:600])))
        except (ValueError,SyntaxError,RecursionError) as exc:
            issues.append(dict(name=name,line=getattr(exc,"lineno",None),error=config.redact(str(exc)[:500])))
    return dict(checked=checked, issues=issues)


def baseline(root):
    return {name:copies.digest(path.read_bytes()) for name,path in copies.walk(root)[0]}


def script_test(pack, data, script, confirmed):
    if not confirmed or not files.safe(script) or Path(script).suffix not in (".py",".js",".mjs",".cjs") or any(p.startswith("-") for p in script.split("/")):
        raise runner.RunError("Confirm an existing test script")
    root = Path(pack["folder"])
    src = copies.target(root,script)
    if not files.regular(src) or script not in pack.get("baseline",{}) or copies.digest(src.read_bytes())!=pack["baseline"][script] or any(
            r["name"].casefold()==script.casefold() for r in pack["files"]):
        raise runner.RunError("Confirm an existing test script")
    work = copies.Work(root, [])
    try:
        dest = work.base/"0-start"
        for name,raw in data.items():
            copies.Work.put(dest,name,raw)
        path = copies.target(dest,script)
        if copies.digest(path.read_bytes())!=pack["baseline"][script]:
            raise runner.RunError("Confirm an existing test script")
        exe = sys.executable if script.endswith(".py") else config.program("node")
        if not exe:
            raise runner.RunError("Confirm an existing test script")
        code,out,err = runner.execute([exe,str(path)],str(path.parent),config.child_environment([]),timeout=60)
        if code:
            detail = config.redact(runner.clean(err or out))[-1400:]
            mark = re.search(r'File "([^"]+)", line (\d+)|([^\s()]+?\.[cm]?js):(\d+)',detail)
            return [dict(name=(mark[1] or mark[3]) if mark else script,line=int(mark[2] or mark[4]) if mark else None,error=detail)]
        return []
    finally:
        work.close()


def selection_id(data):
    return copies.digest(json.dumps({n:copies.digest(v) for n,v in data.items()},sort_keys=True).encode())


def validate(pack,picks,pieces,script="",confirm=False,writing=False):
    root = Path(pack["folder"])
    if not root.is_dir() or copies.linked(root) or root.resolve()!=root or pack.get("root",copies.same(root))!=copies.same(root):
        raise runner.RunError("The project folder isn't there any more")
    data = chosen(pack,picks,pieces)
    report = syntax(data)
    signature = selection_id(data)
    if not writing and script:
        if not isinstance(script,str) or confirm is not True:
            raise runner.RunError("Confirm an existing test script")
        pack["required"] = script
        pack.pop("verified",None)
        if not report["issues"]:
            before = baseline(root)
            report["issues"].extend(script_test(pack,data,script,True))
            if not report["issues"]:
                pack["verified"] = [signature, before]
    if pack.get("required") and not report["issues"]:
        if pack.get("verified") != [signature,baseline(root)]:
            raise runner.RunError("Run the test again for this selection")
    pack["report"] = report
    pack["selection"] = signature
    if writing and report["issues"]:
        raise runner.RunError("Check failed")
    return report


def rejected(pack, names, picks):
    """The changes that the user turned down. They stay in the list, so the user can still take them later."""
    rows = {r["name"]:r for r in pack["files"]}
    if names is None:
        return []
    if not isinstance(names,list) or picks and not isinstance(picks,dict) or any(not isinstance(n,str) or n not in rows or n in pack["used"] or n in (picks or {}) for n in names):
        raise runner.RunError("Pick the files to put into the project")
    return [rows[n] for n in names]


def rework(engine,key,data):
    """Send changes back: what the check found, or what the user wants changed in some files (notes)."""
    from .engine import Refused
    row = engine.store.changes(key)
    who = data.get("member")
    if not row or row["id"] != data.get("id") or not engine.store.task(key) or data.get("confirm") is not True:
        raise Refused(409,"Confirm file access again")
    pack = row["body"]
    report, notes = pack.get("report") or {}, data.get("notes")
    if notes is None and (not report.get("issues") or pack.get("used")):
        raise Refused(409,"No unfinished step")
    try:
        candidate = chosen(pack,data.get("picks"),data.get("pieces",{}))
        refused = [r["name"] for r in rejected(pack,data.get("rejected"),data["picks"])]
    except runner.RunError as exc:
        raise Refused(409,str(exc)) from None
    approved = data.get("approved",[])
    if not isinstance(approved,list) or any(n not in candidate for n in approved):
        raise Refused(400,"Check the task settings")
    if notes is not None:
        if not isinstance(notes,dict) or not notes or any(n not in candidate or n in approved or not isinstance(v,str) or not v.strip() or len(v)>4000 for n,v in notes.items()):
            raise Refused(400,"Say what should change in each file")
    elif pack.get("selection") != selection_id(candidate):
        raise Refused(409,"Run the test again for this selection")
    plan = engine.setup(dict(members=[who],folder=pack["folder"],edit=True))
    if copies.same(plan["folder"])!=pack["root"]:
        raise Refused(409,"The project folder isn't there any more")
    plan.update(rework=row["id"],picks=data.get("picks"),pieces=data.get("pieces",{}),refused=refused,agreed=approved,notes=notes)
    text = "\n\n".join(f"{n}: {v.strip()}" for n,v in notes.items()) if notes else (
        "Fix the validation errors in the proposed changes and report the checks you ran.\n" + config.redact(json.dumps(report["issues"],ensure_ascii=False)[:8000]))
    engine.start(key,plan,text,keep=engine.store.task(key)["setup"])
    return dict(id=key)


def revise(run):
    pack = run.store.changes(run.key,run.setup["rework"])["body"]
    who = run.names[0]
    data = chosen(pack,run.setup["picks"],run.setup["pieces"])
    work = copies.Work(run.folder,[who])
    try:
        if pack["root"]!=work.root:
            raise runner.RunError("The project folder isn't there any more")
        rows = {r["name"]:r for r in pack["files"]}
        for name,raw in data.items():
            if work.before.get(name) != rows[name]["was"]:
                raise runner.RunError(f"{name} changed in the project since the work began. Nothing was written")
            copies.Work.put(work.people[who],name,raw)
        refused, agreed = run.setup.get("refused",[]), run.setup.get("agreed",[])
        rule = ""
        if run.setup.get("notes"):
            rule = ("The user looked through the proposed changes and wants some files changed. The message names each file and says what to change. "
                    "The current folder is a copy of the project with the proposed changes in it. Change only what the user asks for, and other files only if they need it to keep working. ")
            if refused:
                rule += "The user turned down the changes to these files, so they aren't in the copy. Leave the files as they are: " + ", ".join(refused) + ". "
        run.ask(who,"answer",rule+run.edit_rule(),access="edit",folder=str(work.people[who]))
        updated = work.changes(run.turn)
        for r in updated["files"]:  # What came back as it was keeps its author, and the user's yes.
            if r["name"] in data and r["versions"].get(who) == base64.b64encode(data[r["name"]]).decode():
                r["versions"] = {run.setup["picks"][r["name"]]:r["versions"][who]}
                r["kept"] = r["name"] in agreed
        # Nothing gets lost: files that the user turned down, or where a version has to be picked first, stay in the list.
        there = {r["name"] for r in updated["files"]}
        updated["files"] += [dict(r,rejected=r["name"] in refused or r.get("rejected",False)) for n,r in rows.items()
                             if n not in there and n not in data and n not in pack["used"]]
        updated["approved"] = None  # The user checks this round, not a reviewer.
        updated["required"], updated["several"] = pack.get("required"), pack.get("several")
        revised = {r["name"]:base64.b64decode(next(iter(r["versions"].values()))) for r in updated["files"]
                   if r["name"] in there and next(iter(r["versions"].values())) is not None}
        updated["selection"] = selection_id(revised)
        updated["report"] = syntax(revised)
        run.store.save_changes(run.key,run.turn,updated)
        return "needs_you","Check the revised files"
    finally:
        work.close()
