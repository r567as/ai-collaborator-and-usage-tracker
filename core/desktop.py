"""Local window operations and summaries of local records."""
import json
import os
from pathlib import Path
import subprocess
import sys
import time

from . import config, files
from .engine import Refused, grade

PICK = """import tkinter as tk
from tkinter.filedialog import askdirectory
w=tk.Tk()
w.withdraw()
w.attributes('-topmost',True)
try:
    print(askdirectory(parent=w,mustexist=True))
finally:
    w.destroy()
"""


def picker():
    try:
        result = subprocess.run([sys.executable,"-I","-B","-X","utf8","-c",PICK],
                                capture_output=True,env=config.child_environment([]),timeout=120,
                                creationflags=getattr(subprocess,"CREATE_NO_WINDOW",0))
        if not result.returncode:
            return dict(folder=result.stdout.decode("utf8").strip())
    except (OSError,subprocess.TimeoutExpired):
        pass
    raise Refused(409,"Enter the folder path instead")


def reveal(store,key,data):
    row = next((x for x in files.rows(store,key) if x["id"]==data.get("id")),None)
    if not row or not store.task(key):
        raise Refused(404,"File unavailable")
    path = files.location(row)
    if data.get("show") is True:
        cmd = ([str(Path(os.environ["SystemRoot"])/"explorer.exe"),"/select,",str(path)] if os.name=="nt" else
               ["/usr/bin/open","-R",str(path)] if sys.platform=="darwin" else ["xdg-open",str(path.parent)])
        try:
            subprocess.Popen(cmd,env=config.child_environment([]),stdin=subprocess.DEVNULL,stdout=subprocess.DEVNULL,stderr=subprocess.DEVNULL,
                             creationflags=getattr(subprocess,"CREATE_NO_WINDOW",0))
        except OSError:  # No file manager here. The page still shows the path.
            pass
    return dict(path=str(path))


def performance(store):
    rows = store.rows("""select m.*,c.details from messages m left join calls c using(id)
         join tasks t on t.id=m.task where t.removed=0 and m.id>t.fork_at and m.started>=? and m.who!='user' and m.ended is not null order by m.id""",time.time()-30*86400)
    members, pairs, leads, counted = {}, {}, {}, set()
    for m in rows:
        who,turn = m["who"], (m["task"],m["turn"])
        item = members.setdefault(who,dict(n=0,done=0,seconds=0,timeouts=0))
        item["n"]+=1
        item["done"]+=m["status"]=="done"
        item["seconds"]+=max(0,m["ended"]-m["started"]-json.loads(m["details"] or "{}").get("waited",0))
        item["timeouts"]+=(m["error"] or "").startswith(("No answer after", "No sign of life"))
        if m["role"]=="answer":
            leads[turn]=who
        if m["role"]=="review" and turn in leads and turn not in counted:
            if store.plan(*turn)["mode"]!="review":
                continue
            counted.add(turn)
            pair=pairs.setdefault((leads[turn],who),dict(lead=leads[turn],reviewer=who,n=0,passed=0))
            pair["n"]+=1
            pair["passed"]+=grade(m["text"],"COMPLETE" if store.plan(*turn).get("milestones") else "APPROVED") in ("done","next")
    return dict(members=members,pairs=list(pairs.values()))
