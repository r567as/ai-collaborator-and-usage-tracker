"""The local web page and API. It listens on this computer only."""
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
import json
import os
import shutil
import re
import threading
import time
from urllib.parse import parse_qs, urlsplit

from . import accounts, browsing, desktop, integration, actions, turns, access, check, codex_route, config, copies, engine, files, lock, models, notes, notify, pace, popup, preflight, processes, quota, runner, store, topics, words

WEB = config.ROOT / "web"
FILES = {"/actions.js": ("actions.js", "text/javascript"), "/": ("index.html", "text/html"), "/app.js": ("app.js", "text/javascript"), "/text.js": ("text.js", "text/javascript"),
         "/motion.js": ("motion.js", "text/javascript"), "/said.js": ("said.js", "text/javascript"), "/work.js": ("work.js", "text/javascript"),
         "/track.js": ("track.js", "text/javascript"), "/start.js": ("start.js", "text/javascript"),
         "/style.css": ("style.css", "text/css"), "/icon.svg": ("icon.svg", "image/svg+xml")}
CSP = ("default-src 'none'; script-src 'self'; style-src 'self'; img-src 'self'; connect-src 'self'; "
       "base-uri 'none'; form-action 'none'; frame-ancestors 'none'")
BODY_LIMIT = 512 * 1024
TASK = re.compile(r"/api/tasks/([0-9a-f]{12})(?:/(rework|file|act|manage|restore|purge|answer|resume|live|reply|queue|stop|delete|notes|changes|validate|use|accept|access|topic))?")
DAY = 86400


class Hub:
    def __init__(self, port):
        self.port, self.store = port, store.Store()
        self.store.interrupted()
        copies.tidy()
        self.engine = engine.Engine(self.store, self.task_done)
        self.tracker = quota.Tracker(self.store, self.quota_low, self.tidy)
        self.engine.asked, self.told = self.question, {}  # told: {task: {question: who has heard of it}}
        self.goto, self.clicks, self.show = None, 0, lambda: None  # hub.py knows how to open a window.
        self.clicking = threading.Lock()
        popup.clicked = self.popup_clicked
        self.tidied = 0
        self.tidy()
        self.checking, self.listing = threading.Lock(), threading.Lock()

    def tidy(self):
        if time.time() - self.tidied > 3600:
            self.tidied = time.time()
            self.engine.expire()

    def question(self, key, setup, ident, who):
        """Tell the user at once, not only when the task pauses after ten minutes without an answer."""
        task, names = self.store.task(key), {m["id"]: m["name"] for m in config.members()[0]}
        notice = notify.task_notice("needs_you", key, setup, task["title"] if task else "", names, self.port)
        notify.publish(dict(notice, text=words.say("waiting", names.get(who, who))), self.told.setdefault(key, {}).setdefault(ident, set()))

    def task_done(self, status, key, setup):
        heard, told = self.told.pop(key, {}), set()
        task = self.store.task(key)
        names = {m["id"]: m["name"] for m in config.members()[0]}
        notice = notify.task_notice(status, key, setup, task["title"] if task else "", names, self.port)
        if task and status == "needs_you" and (pending := self.store.pending(key,self.store.turn(key))):
            notice["text"] = words.say("waiting", ", ".join(names.get(q["who"],q["who"]) for q in pending))
            told = set.intersection(*(heard.get(q["id"], set()) for q in pending))  # Whoever looked at the hub then got no pop-up.
        elif task and status == "needs_you" and task["note"] == engine.LOOPED:
            notice["text"] = words.say("stuck", ", ".join(names.get(s["who"], s["who"]) for s in turns.details(self.engine, key)["stuck"]))
        elif task and status == "needs_you" and task["note"] == pace.OVERDUE:
            notice["text"] = words.say("late", ", ".join(names.get(s["who"], s["who"]) for s in turns.details(self.engine, key)["late"]))
        elif task and status == "needs_you" and task["note"] == pace.LONG:
            notice["text"] = words.say("long", ", ".join(names.get(x, x) for x in setup["members"]))
        elif task and status == "needs_you" and self.store.plan(key, self.store.turn(key)).get("outcome") == "blocked":
            notice["text"] = words.say("blocked", ", ".join(names.get(x, x) for x in setup["members"]))
        notify.publish(notice, told)

    def quota_low(self, event, key, data):
        return notify.publish(dict(event=event, title="AI Collaborator", url=f"http://127.0.0.1:{self.port}/#usage",
                            text=words.say("quota_low", data["name"], f"{data['left']:g}", data["window"])))

    def popup_clicked(self, key, raised):
        """The page goes there as soon as it is in front, and then says that it did. A newer click replaces an older one."""
        with self.clicking:
            self.clicks += 1
            self.goto = dict(id=self.clicks, to=key)
        if not raised:
            self.show()

    def state(self):
        members, problems = config.members()
        try:
            lists = models.saved()
        except config.ConfigError as exc:
            lists = dict(found={}, default={}, picked={}, news={})
            problems.append(str(exc))
        saved, rows = check.passed(), []
        for m in members:
            worker, now = codex_route.resolve(m, saved, lists)
            now["disabled"] = m["id"] in self.store.disabled()
            if now["disabled"]:
                now["connected"]=False
            quota_state = m.get("quota")
            rows.append(dict(browser=browsing.supports(worker), id=m["id"], name=m["name"], kind=m["kind"], color=m.get("color"), models=m["models"], choice=dict(models.view(m, lists), can_ask=now["connected"] and bool(models.tool(m))), **now,
                             edit_set_up=m["kind"] == "cli" and "edit" in m["access"],
                             quota="missing" if not quota_state else "unsupported" if "unsupported" in quota_state else "skipped" if "skip" in quota_state else "ready"))
        try:
            popups = popup.view()
        except config.ConfigError as exc:
            popups = None
            problems.append(str(exc))
        try:
            channels = [dict(name=c["name"], on=bool(c.get("enabled", True)), title=c.get("include_title") is True, events=c.get("events", list(notify.EVENTS)),
                             last=notify.RESULTS.get(c["name"])) for c in notify.everyone()]
        except config.ConfigError as exc:
            channels = []
            problems.append(str(exc))
        memory = notes.load(self.store.note(engine.ALL, "memory"), "memory")
        jobs = self.store.rows("""select id,title,status,exists(select 1 from questions q where q.task=t.id and reply is null
            and q.turn=(select max(turn) from messages where task=t.id)) waiting
            from tasks t where removed=0 and status in ('running','needs_you','failed') order by updated desc""")
        news = {m["id"]: found for m in members if (found := models.news(m, lists))}
        return dict(browser=browsing.view(), news=news, jobs=display_titles(jobs), unlocked=any(r["connected"] for r in rows), members=rows, problems=problems, channels=channels, popup=popups,
                    folder=str(config.ROOT), checking=self.checking.locked(), usage=self.tracker.changed(), changes=accounts.state(self.store), running=list(self.engine.running),
                    memory=bool(memory["on"] and memory["text"]))

    def choose(self, data):
        """What the user picks on the models page: a default, or which models of a long list to offer."""
        member = next((m for m in config.members()[0] if m["id"] == data.get("member")), None)
        if not member:
            raise engine.Refused(404, "No such assistant")
        if "route" in data:
            key, route = member["id"], data["route"]
            if member["kind"] != "api" or route not in ("direct", "codex"):
                raise engine.Refused(400, "Choose an API member")
            with self.engine.lock:
                _, current = codex_route.resolve(member, check.passed(), models.saved())
                if route == "codex" and not current["route"]["ready"]:
                    raise engine.Refused(409, "Check the Codex connection first")
                if any(key in preflight.participants(job["setup"]) for job in self.engine.running.values()):
                    raise engine.Refused(409, "This task is still running")
                for pending in self.store.rows("select body from outbox where issue is null"):
                    body = json.loads(pending["body"])
                    if key in (body.get("members") or []) or key == body.get("summary"):
                        raise engine.Refused(409, "This assistant has queued messages")
                models.change("routes", key, route if route == "codex" else None)
            return models.view(member)
        if "picked" in data:
            picked = data["picked"]
            known = {x["id"] for x in models.view(member)["listed"]}
            if picked is not None and not (isinstance(picked, list) and all(isinstance(x, str) and x in known for x in picked)):
                raise engine.Refused(400, "Pick models from the list")
            models.change("picked", member["id"], picked)
        else:
            pair = [data.get("model"), data.get("effort")]
            if not all(isinstance(x, str) for x in pair) or not models.valid(member, *pair):
                raise engine.Refused(400, f"{member['name']} doesn't offer this model or effort")
            models.change("default", member["id"], pair)
        return models.view(member)

    def listable(self):
        saved, off = check.passed(), self.store.disabled()  # A changed connection gets no request and no key until it passes the check again.
        return [m for m in config.members()[0] if models.tool(m) and check.state(m, saved)["connected"] and m["id"] not in off]

    def daily_models(self):
        """Read every model list once a day, when the page is opened. A day without any answer, for example offline, is tried again."""
        today = time.strftime("%Y-%m-%d")
        if models.saved()["daily"].get("day") == today or not self.listable() or self.listing.locked():
            return dict(started=False)

        def work():
            try:
                found = self.refresh_models({})
                if any(not r["error"] for r in found.values()):
                    models.change("daily", "day", today)
            except (engine.Refused, config.ConfigError, OSError):
                pass  # The page shows each member's problem. The next opening tries again.
        threading.Thread(target=work, daemon=True).start()
        return dict(started=True)

    def refresh_models(self, data):
        rows = [m for m in Hub.listable(self) if (m["kind"] == data["kind"] if "kind" in data else m["id"] == data["member"] if "member" in data else True)]
        if not rows:
            raise engine.Refused(404, "No assistant here can list its models")
        if not self.listing.acquire(blocking=False):
            raise engine.Refused(409, "The model lists are already being read")
        try:
            found = models.refresh_all(rows)
        finally:
            self.listing.release()
        return {m["id"]: dict(error=(found.get(m["id"]) or {"error": "No answer"}).get("error"), count=len([x for x in (found.get(m["id"]) or {}).get("models", {}) if x])) for m in rows}

    def note(self, task, kind):
        """The newest version of a note and the older ones."""
        row, rows = self.store.note(task, kind), self.store.notes(task, kind)
        return dict(id=row["id"] if row else 0, at=row["at"] if row else None, who=row["who"] if row else None, value=notes.load(row, kind),
                    versions=[dict(id=x["id"], at=x["at"], who=x["who"], value=notes.load(x, kind)) for x in rows], limit=notes.LIMITS[kind])

    def save_note(self, task, kind, data):
        try:
            body = notes.check(kind, data.get("value"))
        except ValueError as exc:
            raise engine.Refused(400, str(exc)) from None
        old = self.store.note(task, kind)
        if type(data.get("from")) is int:  # An older version covers fewer messages, so the later ones go along again.
            old = next((x for x in self.store.notes(task, kind) if x["id"] == data["from"]), None)
        if type(data.get("after")) is not int or not self.store.add_note(task, kind, "user", body, old["upto"] if old else 0, data["after"]):
            raise engine.Refused(409, "This note changed in the meantime. Look at the new version first")
        return self.note(task, kind)

    @staticmethod
    def span(query):
        """The range of the usage page, in seconds since 1970."""
        try:
            since, until = (float(query[x][0]) for x in ("from", "to"))
        except (KeyError, ValueError):
            raise engine.Refused(400, "The range needs from and to") from None
        if not 0 < until - since <= 367 * DAY or since < 0:  # False for NaN too
            raise engine.Refused(400, "The range may be up to 366 days")
        return since, until

    def run_check(self, data):
        members = config.members()[0]
        only, edit = data.get("member"), data.get("edit") is True
        members = [m for m in members if only is None or m["id"] == only]
        if not members:
            raise engine.Refused(404, "No such assistant")
        tools = data.get("codex") is True
        if tools:
            if only is None or members[0]["kind"] != "api":
                raise engine.Refused(400, "Choose an API member")
            if not check.state(members[0])["connected"] or only in self.store.disabled():
                raise engine.Refused(423, f"{only} isn't connected. Run the check for it first")
        if edit and only is None:
            raise engine.Refused(400, "Test file changes for one assistant at a time")
        if not self.checking.acquire(blocking=False):
            raise engine.Refused(409, "A check is already running")
        try:
            out = {}

            def one(m):
                try:
                    out[m["id"]] = check.check(codex_route.build(m) if tools else m, edit)
                except Exception as exc:
                    out[m["id"]] = False, f"The hub hit an error: {type(exc).__name__}"
            jobs = [threading.Thread(target=one, args=(m,)) for m in members]
            for job in jobs:
                job.start()
            for job in jobs:
                job.join()
        finally:
            self.checking.release()
        return {k: dict(passed=v[0], message=v[1]) for k, v in out.items()}


def display_titles(rows):
    if rows:
        hide = config.redactor()
        for row in rows:
            row["title"] = hide(row["title"])
            if row.get("note"):
                row["note"] = hide(row["note"])
    return rows


def displayed(task):
    """The page exports these fields to Markdown. Leave the original history intact."""
    hide = config.redactor()
    task["title"] = hide(task["title"])
    for row in [task, *task["messages"], *task["queue"]]:
        for field in ("text", "error", "note", "issue"):
            if row.get(field):
                row[field] = hide(row[field])
    for q in [*task["asked"], *task["pending"]]:
        for item in q["body"]:
            item["question"] = hide(item["question"])
            if address := item.pop("login_url", None):  # The page shows where the button leads. The whole address stays here.
                item["login"] = urlsplit(address).netloc
            item["options"] = [hide(x) for x in item.get("options", [])]
            if item.get("note"):
                item["note"] = hide(item["note"])
        if q.get("reply"):
            q["reply"] = [hide(x) for x in q["reply"]]
    return task


class Handler(BaseHTTPRequestHandler):
    server_version, sys_version = "AIHub", ""
    protocol_version = "HTTP/1.1"
    timeout = 60

    def log_message(self, *args):
        pass

    def reply(self, status, body, kind="application/json"):
        data = body if isinstance(body, bytes) else json.dumps(body, ensure_ascii=False).encode("utf8")
        tag = None
        if self.command == "GET" and status == 200 and re.fullmatch(r"/api/(?:state|tasks(?:/[0-9a-f]{12}(?:/live)?)?)", self.path):
            # Compare the complete response after authentication. A timestamp alone misses live text and questions.
            tag = '"' + copies.digest(data) + '"'
            if self.headers.get("If-None-Match") == tag:
                status = 304
        self.send_response(status)
        if tag:
            self.send_header("ETag", tag)
        for name, value in {"Content-Type": kind + "; charset=utf-8", "Content-Length": str(len(data)), "Cache-Control": "no-store",
                            "Content-Security-Policy": CSP, "X-Content-Type-Options": "nosniff", "Referrer-Policy": "no-referrer",
                            "Cross-Origin-Resource-Policy": "same-origin", "Cross-Origin-Opener-Policy": "same-origin"}.items():
            self.send_header(name, value)
        if self.close_connection:
            self.send_header("Connection", "close")
        self.end_headers()
        if self.command != "HEAD" and status != 304:
            self.wfile.write(data)

    def allowed(self):
        """Another website open in the same browser must not reach the hub."""
        port = self.server.server_port
        hosts = {f"127.0.0.1:{port}", f"localhost:{port}"}
        origin = self.headers.get("Origin")
        return self.headers.get("Host") in hosts and (origin is None or origin in {"http://" + h for h in hosts})

    def handle_all(self):
        hub, url = self.server.hub, urlsplit(self.path)
        try:
            # Read the body first. Left in the pipe, it would be taken for the next request.
            size = int(self.headers.get("Content-Length") or 0) if (self.headers.get("Content-Length") or "0").isdigit() else -1
            if self.command == "POST" and url.path == "/api/upload":
                self.close_connection = True
                if not self.allowed() or not self.server.access.allowed(self.headers.get("X-AI-Hub")):
                    return self.reply(403, dict(error="Not found"))
                if size < 0 or size > files.MAX or self.headers.get("Transfer-Encoding"):
                    return self.reply(413, dict(error="File exceeds 200 MB"))
                name = parse_qs(url.query).get("name", [""])[0]
                return self.reply(201, files.record(hub.store, name, "attachment", self.rfile, size))
            if size < 0 or size > BODY_LIMIT or self.headers.get("Transfer-Encoding"):
                self.close_connection = True
                return self.reply(413, dict(error="The request is too large"))
            raw = self.rfile.read(size) if size else b""
            if not self.allowed():
                return self.reply(403, dict(error="Open the hub at http://127.0.0.1"))
            if self.command in ("GET", "HEAD") and url.path in FILES:
                name, kind = FILES[url.path]
                return self.reply(200, (WEB / name).read_bytes(), kind)
            if not url.path.startswith("/api/"):
                return self.reply(404, dict(error="Not found"))
            if (self.command, url.path) == ("GET", "/api/health"):  # Shows that this is the hub, and nothing else.
                challenge = parse_qs(url.query).get("challenge", [""])[0][:100]
                return self.reply(200, dict(ok=True, proof=access.proof(self.server.access.key, self.server.server_port, challenge)))
            if (self.command, url.path) == ("POST", "/api/open"):
                data = json.loads(raw or b"{}")
                key = self.server.access.redeem(data.get("ticket") if isinstance(data, dict) else None)
                return self.reply(200, dict(key=key)) if key else self.reply(401, dict(error="This link was already used or is too old"))
            if not self.server.access.allowed(self.headers.get("X-AI-Hub")):
                return self.reply(401, dict(error="Open the hub from its own window or start it again"))
            match = re.fullmatch(r"/api/tasks/([a-f0-9]{12})/files/([a-f0-9]{32}|zip)", url.path)
            if match and self.command == "GET":
                task, token = match.groups()
                if not hub.store.task(task):
                    raise engine.Refused(404, "No such task")
                with files.download(hub.store, task, token, parse_qs(url.query).get("message", [None])[0]) as stream:
                    self.send_response(200)
                    self.send_header("Content-Type", "application/octet-stream")
                    self.send_header("Content-Disposition", "attachment")
                    self.send_header("Content-Length", str(os.fstat(stream.fileno()).st_size))
                    self.send_header("Content-Security-Policy", CSP)
                    self.send_header("X-Content-Type-Options", "nosniff")
                    self.send_header("Cross-Origin-Resource-Policy", "same-origin")
                    self.send_header("Cache-Control", "no-store")
                    self.end_headers()
                    shutil.copyfileobj(stream, self.wfile)
                return
            data = {}
            if self.command == "POST":
                data = json.loads(raw or b"{}")
                if not isinstance(data, dict):
                    raise ValueError
            rid = data.pop("request_id",None)
            if rid is not None and (url.path=="/api/tasks" or url.path.endswith(("/reply","/queue","/act","/resume","/answer","/rework","/access"))):
                if not isinstance(rid,str) or not re.fullmatch(r"[a-zA-Z0-9_-]{12,80}",rid):
                    raise engine.Refused(400,"Check the task settings")
                approval = data.pop("folder_approval", None)
                signature=copies.digest((url.path+json.dumps(data,sort_keys=True)).encode())
                with hub.engine.lock:
                    old=hub.store.rows("select * from receipts where id=?",rid)
                    if old:
                        if old[0]["signature"]!=signature:
                            raise engine.Refused(409,"This request has changed")
                        return self.reply(200,dict(id=old[0]["task"]))
                    with preflight.submission(rid, signature, approval):
                        status,body=self.route(hub,self.command,url.path,{},data)
                    hub.store.write("insert into receipts values(?,?,?)",rid,body["id"],signature)
            else:
                status, body = self.route(hub, self.command, url.path, parse_qs(url.query), data)
            self.reply(status, body)
        except files.Invalid as exc:
            self.reply(400, dict(error=str(exc)))
        except engine.Refused as exc:
            payload = dict(error=str(exc))
            if isinstance(exc, engine.FolderBlocked):
                payload["folderCheck"] = exc.folder_check
            self.reply(exc.status, payload)
        except config.ConfigError as exc:
            self.reply(409, dict(error=str(exc)))
        except (ValueError, UnicodeDecodeError):
            self.reply(400, dict(error="The request isn't valid JSON"))
        except (ConnectionError, TimeoutError):
            self.close_connection = True
        except Exception as exc:
            self.reply(500, dict(error=f"The hub hit an error: {type(exc).__name__}"))

    do_GET = do_POST = do_HEAD = handle_all

    def route(self, hub, method, path, query, data):
        if (method,path)==("POST","/api/folder"):
            return 200,desktop.picker()
        if (method,path)==("GET","/api/performance"):
            return 200,desktop.performance(hub.store)
        if (method,path)==("POST","/api/enable"):
            key = data.get("member")
            if type(data.get("enabled")) is not bool or key not in [m["id"] for m in config.members()[0]]:
                raise engine.Refused(400,"No such assistant")
            hub.store.write("delete from paused where member=?" if data["enabled"] else "insert or ignore into paused values(?)",key)
            hub.tracker.wake.set()
            return 200,dict(done=True)
        if (method, path) == ("POST", "/api/discard"):
            files.discard(hub.store, str(data.get("id")))
            return 200, dict(done=True)
        if (method, path) in (("POST", "/api/browser"), ("POST", "/api/browser/login")):
            try:
                browsing.login(hub.engine, data) if path.endswith("/login") else browsing.change(data)
            except runner.RunError as exc:
                raise engine.Refused(409, str(exc)) from None
            return 200, dict(done=True)
        if (method, path) == ("POST", "/api/ticket"):
            return 200, dict(ticket=self.server.access.ticket())
        if (method, path) == ("GET", "/api/state"):
            return 200, dict(hub.state(), goto=hub.goto)
        if (method, path) == ("POST", "/api/looking"):
            if not isinstance(data.get("page"), str) or len(data["page"]) > 60 or type(data.get("n")) is not int or type(data.get("now")) is not bool:
                raise engine.Refused(400, "Nothing to change here")
            popup.looking(data["page"], data["n"], data["now"])
            with hub.clicking:
                if hub.goto and hub.goto["id"] == data.get("went"):
                    hub.goto = None
            return 200, dict(done=True)
        if (method, path) == ("POST", "/api/shutdown"):
            threading.Thread(target=self.server.shutdown, daemon=True).start()
            return 200, dict(closing=True)
        if (method, path) == ("POST", "/api/check"):
            return 200, hub.run_check(data)
        if (method,path)==("POST","/api/quota/account"):
            return 200,accounts.decide(hub.store,data)
        if (method,path)==("POST","/api/quota/prompt"):
            if data and not (isinstance(data.get("member"),str) and type(data.get("at")) in (int,float)):
                raise engine.Refused(409,"Check the pending reading")
            return 200,accounts.ask(hub.store,data or None)
        choices = {}
        if path in ("/api/quota","/api/quota.csv") and "accounts" in query:
            choices = json.loads(query["accounts"][0])
            if not isinstance(choices,dict) or any(not isinstance(v,str) for v in choices.values()):
                raise engine.Refused(400,"Choose another account")
        if (method, path) == ("GET", "/api/quota"):
            return 200, hub.tracker.view(*hub.span(query),choices) if "from" in query else hub.tracker.view(choices=choices)
        if (method, path) == ("GET", "/api/quota.csv"):
            return 200, dict(csv=hub.tracker.csv(*hub.span(query),choices))
        if (method, path) == ("POST", "/api/quota/settings"):
            if not data or set(data) - {"quota_auto", "quota_minutes", "quota_low", "quota_basis"}:
                raise engine.Refused(400, "Nothing to change here")
            if "quota_minutes" in data and (type(data["quota_minutes"]) is not int or not 5 <= data["quota_minutes"] <= 240):
                raise engine.Refused(409,"Choose 5 to 240 minutes")
            was_auto = config.settings()["quota_auto"]
            config.save_settings(data)
            if was_auto and data.get("quota_auto") is False:
                hub.store.write("insert into marks values(?,?,?,?)","","",time.time(),"off")
            hub.tracker.wake.set()
            return 200, {k: v for k, v in config.settings().items() if k.startswith("quota_")}
        if (method, path) == ("POST", "/api/quota/refresh"):
            only = data.get("member")
            hub.tracker.refresh({only} if only else None)
            return 200, dict(done=True, error=hub.tracker.latest.get(only, {}).get("error"))
        if (method, path) == ("POST", "/api/models/refresh"):
            return 200, hub.refresh_models(data)
        if (method, path) == ("POST", "/api/models/daily"):
            return 200, hub.daily_models()
        if (method, path) == ("POST", "/api/models/seen"):
            shown = data.get("news") or {}  # A list may have changed again while the user was reading.
            models.seen([m["id"] for m in config.members()[0] if m["id"] in (data.get("members") or []) and shown.get(m["id"]) in (None, models.news(m))])
            return 200, dict(done=True)
        if (method, path) == ("POST", "/api/models/choose"):
            return 200, hub.choose(data)
        if (method, path) == ("GET", "/api/page"):
            return 200, dict(saved=hub.store.page())
        if (method, path) == ("POST", "/api/page"):
            values = data.get("set")
            if not isinstance(values, dict) or len(values) > 500 or not all(isinstance(v, str) and len(v) <= 60000 for v in values.values()):
                raise engine.Refused(400, "Check the task settings")
            hub.store.save_page(values)
            return 200, dict(done=True)
        if path == "/api/memory":
            return 200, hub.note(engine.ALL, "memory") if method == "GET" else hub.save_note(engine.ALL, "memory", data)
        if (method, path) == ("GET", "/api/flows"):
            return 200, hub.store.flows()
        if (method, path) == ("POST", "/api/flows"):
            hub.engine.save_flow(data)
            return 200, hub.store.flows()
        if (method, path) == ("POST", "/api/flows/delete"):
            hub.store.delete_flow(str(data.get("name")))
            return 200, hub.store.flows()
        if (method, path) in (("POST", "/api/popup"), ("POST", "/api/notify/set")):
            picked = {k: v for k, v in data.items() if k != "name" or path == "/api/popup"}
            if not picked or set(picked) - {"on", "events", "title"}:
                raise engine.Refused(400, "Nothing to change here")
            if path == "/api/popup":
                popup.change(picked)
            elif not notify.change(data.get("name"), picked):
                raise engine.Refused(404, "No such channel")
            return 200, dict(done=True)
        if (method, path) == ("POST", "/api/popup/test"):
            error = popup.test()
            return 200, dict(sent=not error, error=error)
        if (method, path) == ("POST", "/api/notify/test"):
            row = notify.one(data.get("name"))
            if not row:
                raise engine.Refused(404, "No such channel")
            error = notify.send(row, dict(event="test", title="AI Collaborator", text=words.say("test"), url=f"http://127.0.0.1:{hub.port}/"))
            return 200, dict(sent=not error, error=error)
        if (method,path)==("GET","/api/trash"):
            hub.engine.expire()
            return 200,display_titles([dict(r,until=r["removed"]+engine.KEPT_DAYS*DAY) for r in hub.store.rows("select id,title,removed from tasks where removed!=0 order by removed desc")])
        if (method, path) == ("GET", "/api/tasks"):
            return 200, display_titles(hub.store.tasks(query.get("q", [""])[0][:100].strip(),query.get("favorite")==["1"]))
        if (method, path) == ("POST", "/api/tasks"):
            return 201, dict(id=hub.engine.create(data))
        found = TASK.fullmatch(path)
        if found:
            key, action = found.groups()
            if method=="POST" and action=="file":
                return 200,desktop.reveal(hub.store,key,data)
            if method=="POST" and action=="rework":
                with hub.engine.lock:
                    return 200,integration.rework(hub.engine,key,data)
            if method == "POST" and action=="purge":
                hub.engine.purge(key)
                return 200,dict(id=key)
            if method == "POST" and action=="restore":
                hub.store.write("update tasks set removed=0 where id=?",key)
                return 200,dict(id=key)
            if method == "POST" and action in ("act","manage"):
                with hub.engine.lock:
                    return 200, getattr(actions,action)(hub.engine,key,data)
            if method == "GET" and not action:
                task = hub.store.task(key)
                if not task:
                    raise engine.Refused(404, "No such task")
                kept = hub.store.changes(key)
                messages = hub.store.messages(key)
                files.recover_images(hub.store, key, messages)
                detail = dict(task, **turns.details(hub.engine,key), queue=hub.engine.queued(key), messages=messages, files=files.rows(hub.store, key), changes=dict(id=kept["id"], turn=kept["turn"], **copies.summary(kept["body"])) if kept else None,
                                 notes={k: bool(row) and bool(notes.load(row, k) if k == "card" else notes.show_facts(notes.load(row, k)))
                                        for k in ("card", "facts") for row in [hub.store.note(key, k)]})
                return 200, displayed(topics.detail(hub.store, detail))
            if method == "GET" and action == "live":
                return 200, turns.live(hub.engine, key)
            if action in ("notes", "changes", "validate", "use") and not hub.store.task(key):
                raise engine.Refused(404, "No such task")
            if method == "GET" and action == "notes":
                return 200, {k: hub.note(key, k) for k in ("card", "facts")}
            if method == "POST" and action == "notes":
                if data.get("kind") not in ("card", "facts"):
                    raise engine.Refused(400, "kind must be card or facts")
                return 200, hub.save_note(key, data["kind"], data)
            if method == "GET" and action == "changes":
                kept = hub.store.changes(key)
                if not kept:
                    raise engine.Refused(404, "No such changes")
                return 200, dict(copies.view(kept["body"]), id=kept["id"])
            if method == "POST" and action in ("use","validate"):
                if type(data.get("id")) is not int:
                    raise engine.Refused(400, "id must be a number")
                return 200, (hub.engine.inspect if action == "validate" else hub.engine.use)(key, data["id"], data.get("picks"), data)
            if method == "POST" and action in ("answer","resume") and hub.store.task(key):
                (turns.answer if action == "answer" else turns.resume)(hub.engine,key,data)
                return 200, dict(id=key)
            if method == "POST" and action == "access":
                turns.switch(hub.engine, key, data)
                return 200, dict(id=key)
            if method == "POST" and action == "reply":
                hub.engine.reply(key, data)
                return 200, dict(id=key)
            if method == "POST" and action == "queue":
                hub.engine.queue(key, data)
                return 200, dict(id=key)
            if method == "POST" and action == "stop":
                return 200, dict(stopping=hub.engine.stop(key, data.get("turn")))
            if method == "POST" and action == "topic":
                found = topics.choose(hub.engine, key, data)
                return 200, dict(tasks=display_titles(found["tasks"])) if "tasks" in found else found
            if method == "POST" and action == "accept":
                hub.engine.accept(key)
                return 200, dict(id=key)
            if method == "POST" and action == "delete":
                hub.engine.delete(key)
                return 200, dict(deleted=True)
        raise engine.Refused(404, "Not found")


class PortTaken(OSError):
    """Another program has the port, or the system keeps it for itself."""


class Server(ThreadingHTTPServer):
    daemon_threads = True
    allow_reuse_address = os.name != "nt"  # On Windows, reuse would let two hubs share one port.

    def __init__(self, port):
        try:
            super().__init__(("127.0.0.1", port), Handler)
        except OSError as exc:
            raise PortTaken(*exc.args) from None
        try:
            self.one = lock.FileLock("hub.lock").__enter__()  # Two hubs with the same data would overwrite each other.
            self.hub = Hub(self.server_port)
            self.access = access.Access(self.server_port)
        except BaseException:
            self.server_close()
            if hasattr(self, "one"):
                self.one.__exit__()
            raise

    def handle_error(self, request, address):
        """A closed browser tab is normal. Requests handle their own errors."""

    def close(self):
        self.access.forget()
        self.hub.show = lambda: None  # A click from now on would open a window that nobody answers.
        self.hub.tracker.quit.set()
        self.hub.tracker.wake.set()
        self.hub.engine.close()
        popup.helper.close()
        processes.end_all()  # Checks, usage readers and notifiers too.
        self.server_close()
        self.hub.store.close()
        self.one.__exit__()
