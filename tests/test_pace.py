"""Long work: stage reports, saving after twelve hours, silence, retries and what is passed on. Local stand-ins, short limits."""
import io
import json
from pathlib import Path
import re
import sys
import time
from unittest import mock
import test_hub as base
from core import activity, config, engine, files, live, notify, pace, runner, server, turns, words

# Plays one program. What it does depends on words in the task. It speaks the event streams of the real ones.
ACTOR = r'''
import json, os, queue, re, sys, threading, time
from pathlib import Path
kind = sys.argv[1]
def out(**e): print(json.dumps(e), flush=True)
inbox = queue.Queue()
def listen():
    for line in sys.stdin.buffer: inbox.put(json.loads(line))
    inbox.put(None)
def body(m): return m["message"]["content"] if kind == "claude" else m["params"]["input"][0]["text"]
def tell(text):
    if kind == "claude": out(type="assistant", message=dict(model="m", content=[dict(type="text", text=text)]))
    elif kind == "codex": out(method="item/completed", params=dict(threadId="T", item=dict(type="agentMessage", text=text)))
    else: print(text, file=sys.stderr, flush=True)
def end(text):
    if kind == "claude": out(type="result", result=text, usage=dict(input_tokens=1, output_tokens=2))
    elif kind == "codex":
        tell(text); out(method="turn/completed", params=dict(threadId="T", turn=dict(id="U", status="completed")))
    else: print(text, flush=True)
if kind == "claude":
    if "--input-format" not in sys.argv: sys.stdin.read(); print("plain answer"); sys.exit()
    threading.Thread(target=listen, daemon=True).start(); task = body(inbox.get())
elif kind == "codex":
    if sys.argv[2] == "exec":
        sys.stdin.read(); out(type="item.completed", item=dict(type="agent_message", text="old way")); sys.exit()
    if Path("old.txt").exists(): sys.exit(2)
    Path("args.json").write_text(json.dumps(sys.argv))
    threading.Thread(target=listen, daemon=True).start()
    while True:
        m = inbox.get()
        if m.get("method") == "initialize": out(id=m["id"], result=dict(ok=1))
        if m.get("method") == "thread/start": Path("thread.json").write_text(json.dumps(m["params"])); out(id=m["id"], result=dict(thread=dict(id="T"), model="m"))
        if m.get("method") == "turn/start": out(id=m["id"], result=dict(turn=dict(id="U"))); task = body(m); break
else:
    task = sys.stdin.buffer.read().decode()
with open("tasks.jsonl", "a", encoding="utf8") as f: f.write(json.dumps(task) + "\n")
if "single word COMPLETE" in task: end("COMPLETE"); sys.exit()
if "SILENT" in task: time.sleep(30)
if "FAILS" in task:
    n = len(open("tasks.jsonl", encoding="utf8").readlines())
    if n <= int(re.search(r"FAILS(\d)", task)[1]): tell("half a page"); print("network down", file=sys.stderr); sys.exit(4)
if "is round 2 of your work" in task: end("ALL DONE"); sys.exit()
if "QUICK" in task: end("quick answer"); sys.exit()
box = re.search(r"read the file (.+?\.txt)\. The hub", task)
began, note = time.time(), None
while time.time() - began < 20:
    tell("working on part %d" % int((time.time() - began) * 20))
    time.sleep(.05)
    if kind == "text": note = Path(box[1]).read_text("utf8") if Path(box[1]).exists() else None
    elif not inbox.empty(): note = body(inbox.get())
    if note and "IGNORE" not in task: break
mark = re.search(r"<more-\w+/>", note or "")
end("STAGE REPORT" + (" saved" if "12 hours of work" in (note or "") else "") + ("\n" + mark[0] if mark else ""))
'''


class PaceTest(base.EngineCase):
    def test_long_runs_of_text_and_spaces_do_not_stall_updates(self):
        from core import notes
        word, gap = "x" * 20000, " " * 20000
        text = "a" + gap + "b"
        start = time.process_time()
        self.assertEqual(activity.visible(word + " ", "code", True), word)
        self.assertEqual(activity.visible("ok " + word, "code", True), "ok")
        self.assertEqual(pace.more(text, "code"), (text, False))
        self.assertEqual(notes.split(text, "code"), (text, "", None))
        self.assertLess(time.process_time() - start, .5)
        self.assertEqual(pace.more(text + gap + "<more-code/>", "code"), (text, True))
        self.assertEqual(notes.split(text + gap + "<handoff-code>saved</handoff-code>", "code"),
                         (text, "saved", None))

    def test_malformed_events_do_not_prevent_the_next_answer(self):
        watch = activity.Watch()
        watch.reset(tool="codex")
        for line in ["[" * 10000 + "]" * 10000, '{"type":"item.completed","item":"bad"}']:
            watch.feed((line + "\n").encode())
        watch.feed(b'{"type":"item.completed","item":{"type":"agent_message","text":"ok"}}\n')
        self.assertEqual(watch.result(), "ok")

    def test_an_empty_question_block_is_not_shown(self):
        self.connect(base.cli("one"))

        def answer(m, p, *a, **kw):
            return f"all done\n\n<ask-{re.search(r'<ask-(\w+)>', p)[1]}>[]</ask-{re.search(r'<ask-(\w+)>', p)[1]}>"
        with mock.patch.object(runner, "run", answer):
            task, rows = self.go(members=["one"])
        self.assertEqual((task["status"], rows[-1]["text"]), ("done", "all done"))

    def test_invalid_question_blocks_stay_text(self):
        for value in ("[" * 10000 + "]" * 10000, r'[{"question":"\ud800","permission":"edit"}]'):
            with self.subTest(length=len(value)):
                self.assertIsNone(activity.questions(f"answer\n<ask-code>{value}</ask-code>", "code", True))

    def setUp(self):
        super().setUp()
        self.actor = Path(self.temp.name) / "actor.py"
        self.actor.write_text(ACTOR, "utf8")
        examples = {m["id"]: m for m in json.loads((base.ROOT / "examples/members.json").read_text("utf8"))["members"]}
        self.connect(*(dict(examples[k], id=k) for k in ("claude", "codex")),
                     dict(base.cli("plain"), command=["{python}", str(self.actor), "text"], access={}), base.cli("two"))
        start = runner.processes.Group
        def play(args, **more):  # The standard commands stay as they are. Only the program behind them is a stand-in.
            name = args[0] if args[0] in ("claude", "codex") else None
            return start([sys.executable, str(self.actor), name, *args[1:]] if name else args, **more)
        program = config.program
        for patch in (mock.patch.object(runner.processes, "Group", play),
                      mock.patch.object(config, "program", lambda x: x if x in ("claude", "codex") else program(x)),
                      mock.patch.object(engine.preflight, "check", return_value=[]),  # Codex's sandbox has no rights in this temporary folder.
                      mock.patch.object(pace, "WAITS", (0, 0, 0))):
            patch.start()
            self.addCleanup(patch.stop)

    def limits(self, **values):
        patch = mock.patch.multiple(pace, **values)
        patch.start()
        self.addCleanup(patch.stop)

    def seen(self):
        return [json.loads(x) for x in (self.project / "tasks.jsonl").read_text("utf8").splitlines()]

    def test_limits(self):
        self.assertEqual((pace.ROUND, pace.ROUND + pace.GRACE, pace.TOTAL, pace.QUIET), (7200, 9000, 43200, 1800))
        self.assertEqual((pace.RETRIES, len(pace.WAITS), activity.WAIT, engine.MAX_ROUNDS, pace.HANDOFF), (3, 3, 600, 100, 30000))

    def test_a_stage_report_and_another_round(self):
        """All three ways to reach a program: Claude's open input, Codex's turn/steer and a file for the others."""
        self.limits(ROUND=.5, GRACE=15)
        for who in ("claude", "codex", "plain"):
            with self.subTest(who), mock.patch.object(notify, "publish") as sent:
                (self.project / "tasks.jsonl").unlink(missing_ok=True)
                task, rows = self.go(members=[who], text="Write the whole book", folder=str(self.project))
                self.assertEqual((task["status"], [m["text"] for m in rows[1:]]), ("done", ["STAGE REPORT", "ALL DONE"]))
                self.assertEqual([(m["info"].get("part"), m["info"].get("more")) for m in rows[1:]], [(None, True), (2, None)])
                first, second = self.seen()
                self.assertIn("STAGE REPORT", second)  # The next round knows the report.
                self.assertEqual("The hub can't reach you while you work" in first, who == "plain")
                sent.assert_not_called()

    def test_a_round_without_a_report_is_stopped(self):
        self.limits(ROUND=1, GRACE=2)  # Long enough for a slow computer to start the program first
        task, rows = self.go(members=["claude"], text="IGNORE it", folder=str(self.project))
        self.assertEqual((task["status"], task["note"], rows[-1]["status"]), ("needs_you", pace.OVERDUE, "stopped"))
        self.assertIn("working on part", rows[-1]["text"])  # The user sees where it was.
        self.assertEqual([x["who"] for x in turns.details(self.engine, task["id"])["late"]], ["claude"])
        with mock.patch.object(notify, "publish") as sent:
            server.Hub.task_done(mock.Mock(store=self.store, engine=self.engine, port=1), "needs_you", task["id"], task["setup"])
        self.assertIn(words.say("late", "|").split("|")[1], sent.call_args.args[0]["text"])
        turns.resume(self.engine, task["id"], {})
        self.wait(task["id"])
        again = self.seen()[1]
        self.assertIn("handed nothing in for two and a half hours", again)
        self.assertIn("working on part", again)
        self.engine.stop(task["id"], 1)
        self.assertEqual(self.store.task(task["id"])["status"], "stopped")

    def test_step_by_step_is_never_cut_off(self):
        self.limits(ROUND=.3, GRACE=.4)
        began = time.time()
        with mock.patch.object(live.Claude, "say", autospec=True, side_effect=lambda line, text: self.told.append(text) or dict(type="user", message=dict(content=text))):
            self.told = []
            run = mock.Mock(clock=pace.Clock())
            watch = activity.Watch()
            watch.reset(live.Claude("x"))
            own = pace.Pace(run.clock, "t", True)
            while time.time() - began < 1.2:
                watch.last = time.time()
                own.tick(watch)
                time.sleep(.02)
        self.assertEqual(len(self.told), 1)
        self.assertIn("hand it in for review", self.told[0])
        self.assertNotIn("<more-", self.told[0])
        task, rows = self.go(members=["claude", "plain"], mode="review", milestones=True, rounds=100, folder=str(self.project), text="Long work")
        self.assertEqual((task["status"], [m["role"] for m in rows]), ("done", ["task", "answer", "review"]))

    def test_twelve_hours(self):
        self.limits(ROUND=30, TOTAL=.5, GRACE=10)
        task, rows = self.go(members=["codex"], text="Endless", folder=str(self.project))
        key = task["id"]
        self.assertEqual((task["status"], task["note"], rows[-1]["text"]), ("needs_you", pace.LONG, "STAGE REPORT saved"))
        self.assertTrue(turns.details(self.engine, key)["long"])
        with mock.patch.object(notify, "publish") as sent:
            server.Hub.task_done(mock.Mock(store=self.store, engine=self.engine, port=1), "needs_you", key, task["setup"])
        self.assertIn("12", sent.call_args.args[0]["text"])
        pace.TOTAL = 60
        turns.resume(self.engine, key, {})  # Going on starts the time again and continues with the next round.
        task, rows = self.wait(key)
        self.assertEqual((task["status"], rows[-1]["text"], rows[-1]["info"]["part"]), ("done", "ALL DONE", 2))
        self.assertFalse(turns.details(self.engine, key)["long"])

    def test_twelve_hours_without_a_report(self):
        self.limits(ROUND=30, TOTAL=.3, GRACE=.4)
        task, rows = self.go(members=["plain"], text="IGNORE", folder=str(self.project))
        self.assertEqual((task["note"], rows[-1]["status"]), (pace.LONG, "stopped"))

    def test_silence(self):
        self.limits(QUIET=.5)
        task, _ = self.go(members=["claude"], text="SILENT", folder=str(self.project))
        self.assertEqual(task["status"], "failed")
        self.assertIn("No sign of life", task["note"])
        # A program without a stream may take as long as its own timeout allows.
        own, watch = pace.Pace(pace.Clock(), "t", patience=20), activity.Watch()
        for _ in range(40):
            own.tick(watch)
            time.sleep(.02)
        # Sleeping isn't silence.
        self.limits(QUIET=30)
        own = pace.Pace(pace.Clock(), "t")
        with mock.patch.object(pace.time, "monotonic", side_effect=[0, 0, 1, 1, 90000, 90000]):
            for _ in range(3):
                own.tick(watch)
        self.assertLess(own.now, 10)
        self.assertLess(own.clock.total, 10)

    def test_errors_in_long_work_are_tried_again(self):
        setup = dict(members=["claude", "plain"], mode="review", milestones=True, folder=str(self.project))
        task, rows = self.go(text="QUICK FAILS3", **setup)
        self.assertEqual(task["status"], "done")
        self.assertEqual([m["status"] for m in rows if m["who"] == "claude"], ["failed"] * 3 + ["done"])
        self.assertEqual([m["info"].get("retry") for m in rows if m["who"] == "claude"], [None, 1, 2, 3])
        self.assertIn("ended with an error", self.seen()[1])
        self.assertIn("half a page", self.seen()[1])
        (self.project / "tasks.jsonl").unlink()
        task, rows = self.go(text="QUICK FAILS9", **setup)
        self.assertEqual((task["status"], len(rows)), ("failed", 5))  # Three more tries, then the user decides.
        (self.project / "tasks.jsonl").unlink()
        task, rows = self.go(text="QUICK FAILS9", members=["claude"], folder=str(self.project))
        self.assertEqual((task["status"], len(rows)), ("failed", 2))  # A short task says so at once.
        with mock.patch.object(runner, "run", side_effect=runner.NotReady("x")) as sent:
            self.assertEqual(self.go(text="x", **setup)[0]["status"], "failed")
        self.assertEqual(sent.call_count, 1)

    def test_a_wait_can_be_seen_and_stopped(self):
        self.limits(WAITS=(30, 30, 30))
        key = self.engine.create(dict(text="QUICK FAILS9", members=["claude", "plain"], mode="review", milestones=True, folder=str(self.project)))
        end = time.time() + 15
        while not (waits := turns.details(self.engine, key)["retry"]) and time.time() < end:
            time.sleep(.02)
        self.assertEqual((waits[0]["who"], waits[0]["n"], waits[0]["most"]), ("claude", 1, 3))
        self.engine.stop(key)
        self.assertEqual(self.wait(key)[0]["status"], "stopped")
        self.assertFalse(turns.details(self.engine, key)["retry"])

    def test_old_programs_still_work(self):
        (self.project / "old.txt").touch()
        task, rows = self.go(members=["codex"], text="QUICK", folder=str(self.project))
        self.assertEqual((task["status"], rows[-1]["text"]), ("done", "old way"))

    def test_codex_keeps_its_limits(self):
        for edit, sandbox, approval in ((False, "read-only", "never"), (True, "workspace-write", "on-request")):
            self.go(members=["codex"], text="QUICK", folder=str(self.project), edit=edit)
            thread = json.loads((self.project / "thread.json").read_text())
            self.assertEqual((thread["sandbox"], thread["approvalPolicy"], thread["ephemeral"]), (sandbox, approval, True))
            self.assertNotIn("cwd", thread)
            args = json.loads((self.project / "args.json").read_text())
            self.assertIn('web_search="live"', args)
            self.assertEqual("sandbox_workspace_write.network_access=true" in args, edit)
        for odd in (["--dangerously-bypass-approvals-and-sandbox", "-"], ["--profile", "x", "-"], ["--sandbox"], ["task"]):
            self.assertIsNone(live.codex_options(odd), odd)
        line = live.Codex("x", {})
        for method, answer in (("item/commandExecution/requestApproval", "decline"), ("item/fileChange/requestApproval", "decline"), ("execCommandApproval", "denied")):
            self.assertEqual(line.event(dict(id=9, method=method, params={}))[1][0]["result"]["decision"], answer)
        self.assertIn("error", line.event(dict(id=9, method="item/permissions/requestApproval", params={}))[1][0])
        self.assertRaises(live.Unsupported, line.event, dict(id=2, error={}))
        line.thread, line.turn, line.started = "T", "U", True
        self.assertEqual(line.event(dict(method="turn/completed", params=dict(threadId="other", turn=dict(status="completed")))), ([], []))
        self.assertFalse(line.over)
        line.event(dict(method="turn/completed", params=dict(threadId="T", turn=dict(status="failed", error=dict(message="limit")))))
        self.assertEqual((line.over, line.error, line.say("x")), (True, "limit", None))

    def test_a_long_stream_is_not_too_long(self):
        with mock.patch.object(runner, "OUTPUT_LIMIT", 1000):
            self.limits(ROUND=1.5, GRACE=15)
            task, _ = self.go(members=["claude"], text="Long", folder=str(self.project))
        self.assertEqual(task["status"], "done")
        watch = activity.Watch()
        watch.reset(tool="claude")
        data = json.dumps(dict(type="result", result="你好" * 50), ensure_ascii=False).encode()
        for i in range(0, len(data), 7):
            watch.feed(data[i:i + 7])
        watch.close()
        self.assertEqual(watch.result(), "你好" * 50)

    def test_the_text_is_shown_while_it_is_written(self):
        """The page gets the words as they come. A mark for the hub, half a key and a helper's text stay out."""
        delta = lambda text, **more: dict(type="stream_event", event=dict(type="content_block_delta", index=0, delta=dict(type="text_delta", text=text)), **more)
        whole = lambda text, **more: dict(type="assistant", message=dict(content=[dict(type="text", text=text)]), **more)
        streams = dict(
            claude=[delta("Hello "), delta("there. "), delta("no ", parent_tool_use_id="x"), whole("no", parent_tool_use_id="x"), whole("Hello there."), delta("Next ")],
            codex=[dict(method="item/agentMessage/delta", params=dict(threadId="T", itemId=i, delta=t)) for i, t in (("a", "Hello "), ("a", "there. "))]
                  + [dict(method="item/agentMessage/delta", params=dict(threadId="other", itemId="a", delta="no "))]
                  + [dict(method="item/completed", params=dict(threadId="T", item=dict(type="agentMessage", text="Hello there.")))]
                  + [dict(method="item/agentMessage/delta", params=dict(threadId="T", itemId="b", delta="Next "))],
            agy=[dict(event="step_update", step_update=dict(step_index=i, state=s, step_type="agent_response", text_delta=t))
                 for i, s, t in ((1, "ACTIVE", "Hello "), (1, "ACTIVE", "there."), (1, "DONE", "Hello there."), (2, "ACTIVE", "Next "))])
        for tool, events in streams.items():
            line = dict(claude=live.Claude("x"), codex=live.Codex("x", {})).get(tool)
            watch, seen = activity.Watch(), []
            watch.reset(line, tool)
            if tool == "codex":
                line.thread = "T"
            for e in events:
                watch.feed((json.dumps(e) + "\n").encode())
                seen.append(watch.snapshot()["text"])
            self.assertEqual((seen[0], seen[-1]), ("Hello", "Hello there.\n\nNext"), tool)
            self.assertEqual(watch.left()[-4:], "Next", tool)
        watch = activity.Watch()
        watch.code = "ab12"
        key = "sk-" + "a1" * 12
        for i in range(0, len(text := f"Use {key} now.\n<handoff-ab12>private</handoff-ab12> end "), 3):
            watch.write(1, text[i:i + 3])
            for part in ("sk-", "handoff", "private", "<"):
                self.assertNotIn(part, watch.preview())
        self.assertEqual(watch.preview(), "Use [hidden] now.")
        # A very long answer shows its end, and code that was cut stays code.
        watch = activity.Watch()
        watch.write(1, "```\n" + "a line of code\n" * 3000)
        self.assertLess(len(watch.preview()), activity.SHOWN + 50)
        self.assertTrue(watch.preview().startswith("…\n\n```\na line"))
        for n in range(200):
            watch.settle(f"{n} " + "x" * 1000)
        self.assertLess(sum(map(len, watch.draft[0])), activity.SHOWN * 2 + 1100)

    def test_the_page_can_follow_and_a_stop_keeps_the_text(self):
        def write(member, prompt, *args, **kw):
            member["_watch"].write(1, "The first half ")
            ready.set()
            args[3].wait(10)
            raise runner.Stopped("Stopped")
        ready = base.threading.Event()
        with mock.patch.object(runner, "run", write):
            key = self.engine.create(dict(text="x", members=["plain"]))
            self.assertTrue(ready.wait(10))
            row, = turns.live(self.engine, key).values()
            self.assertEqual((row["text"], turns.live(self.engine, "0" * 12)), ("The first half", {}))
            self.engine.stop(key)
            task, rows = self.wait(key)
        self.assertEqual((task["status"], rows[-1]["text"]), ("stopped", "The first half"))

    def test_a_question_keeps_the_work(self):
        def program(m, p, *a, **kw):
            seen.append(p)
            token = re.search(r"<ask-(\w+)>", p)[1]
            return "done" if "User answered:" in p else f'Two of three parts are done.\n<ask-{token}>[{{"question":"why","options":[]}}]</ask-{token}>'
        seen = []
        with mock.patch.object(runner, "run", program), mock.patch.object(activity, "WAIT", 0):
            task, rows = self.go(members=["plain"])
            self.assertEqual((task["status"], rows[-1]["status"], rows[-1]["text"]), ("needs_you", "stopped", "Two of three parts are done."))
            q, = self.store.pending(task["id"], 1)
            turns.answer(self.engine, task["id"], dict(id=q["id"], answers=["because"]))
            self.assertEqual(self.wait(task["id"])[0]["status"], "done")
        self.assertIn("leave your work in a state that can be picked up later", seen[0])
        self.assertIn("Two of three parts are done.", seen[1])
        self.assertIn("because", seen[1])

    def test_what_is_passed_on(self):
        run = mock.Mock(alias=str)
        def row(text, who="one"):
            return dict(who=who, role="answer", text=text)
        run.store.rows.return_value = []
        text = engine.Run.join(run, [row("a" * 30000)], 40000, True)
        self.assertNotIn("cut off", text)
        text = engine.Run.join(run, [row("a" * 30001)], 40000, True)
        self.assertIn("cut off here", text)
        self.assertTrue(run.cut)
        self.assertNotIn("cut off", engine.Run.join(run, [row("a" * 90000)], 1 << 40, whole=True))
        self.assertNotIn("cut off", engine.Run.join(run, [row("a" * 39000, "user")], 40000))
        with mock.patch.object(runner, "run", return_value="b" * 31000) as sent:
            self.go(mode="custom", steps=[dict(who="plain", task="a"), dict(who="two", task="b")])
        prompt = sent.call_args.args[1]
        self.assertIn("b" * 30000 + "\n[cut off here", prompt)
        path = re.search(r"Full allowed transcript for reference if needed: (.*)", prompt)[1]
        self.assertIn("b" * 31000, Path(path).read_text("utf8"))

    def test_results_of_any_size(self):
        with mock.patch.object(files, "MAX", 10):
            place, size = files.workspace("abc"), 5000
            (place / "big.bin").write_bytes(b"x" * size)
            files.collect(self.store, "abc", 1, place, {})
            row, = files.rows(self.store, "abc")
            self.assertEqual((row["kind"], row["size"], files.location(row).stat().st_size), ("added", size, size))
            self.assertRaises(files.Invalid, files.record, self.store, "f.txt", "attachment", io.BytesIO(b"x" * 11), 11, most=10)
        with mock.patch.object(files.shutil, "disk_usage", return_value=mock.Mock(free=files.SPARE)):
            files.collect(self.store, "def", 1, place, {})
        self.assertEqual(files.rows(self.store, "def")[0]["kind"], "oversize")

    def test_claude_can_read_the_transcript(self):
        """Without write access Claude Code reads only its current folder and the folders it was given."""
        start, seen = runner.processes.Group, []
        def look(args, **more):
            place = Path(args[args.index("--add-dir") + 1])
            seen.append((place, {p.name: p.read_text("utf8") for p in place.iterdir()}))
            return start(args, **more)
        with mock.patch.object(runner.processes, "Group", look):
            task, _ = self.go(members=["claude"], text="QUICK", folder=str(self.project))
        self.assertEqual(task["status"], "done")
        (place, found), = seen
        path = Path(re.search(r"Full allowed transcript for reference if needed: (.*)", self.seen()[0])[1])
        self.assertEqual((path.parent, list(found)), (place, [path.name]))  # Only the one for this call
        self.assertFalse(place.exists())

    def test_wrong_keys_are_not_tried_again(self):
        line, member = mock.Mock(closed=False), dict(config.member(dict(id="x", name="X", kind="api", style="openai-chat", base_url="http://127.0.0.1:9", models=["m"])))
        line.handlers.return_value = []
        for code, wanted in ((401, True), (402, True), (403, True), (404, True), (429, False), (500, False)):
            error = runner.urllib.error.HTTPError("http://x", code, "", {}, io.BytesIO(b"no"))
            with mock.patch.object(runner.urllib.request.OpenerDirector, "open", side_effect=error), self.assertRaises(runner.RunError) as caught:
                runner.call_api(member, "x", "m", 5, line)
            self.assertEqual(isinstance(caught.exception, runner.NotReady), wanted, code)

    def test_files_and_browsers(self):
        with mock.patch.object(runner, "run", return_value="ok") as sent:
            self.go(members=["plain"], folder=str(self.project))
        self.assertIn("search the whole folder for it before you say it is missing", sent.call_args.args[1])
        member = config.member(base.cli("one"))
        self.assertEqual(runner.environment(dict(member, _watch=activity.Watch()))["PLAYWRIGHT_MCP_ISOLATED"], "true")
        self.assertNotIn("PLAYWRIGHT_MCP_ISOLATED", runner.environment(member))
        own = config.member(dict(base.cli("one"), env={"PLAYWRIGHT_MCP_ISOLATED": "false"}))
        self.assertEqual(runner.environment(dict(own, _watch=activity.Watch()))["PLAYWRIGHT_MCP_ISOLATED"], "false")
