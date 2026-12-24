"""The shared browser, with a stand-in for the assistant, the browser and Playwright MCP. No window is opened."""
import json
import os
from pathlib import Path
import re
import subprocess
import sys
import threading
import time
from unittest import mock

import test_hub as base
from core import activity, browser_server, browsing, config, engine, files, runner, server, turns, window

PNG = b"\x89PNG\r\n\x1a\n" + b"0" * 20
FAKE_MCP = '''
import json, os, sys
for line in sys.stdin:
    m = json.loads(line)
    if m["method"] == "tools/list":
        r = {"tools": [{"name": "browser_" + n, "inputSchema": {"properties": {"filename": {}, "url": {}}}} for n in ("navigate", "run_code_unsafe", "evaluate", "file_upload", "network_request")]}
    else:
        r = {"seen": m["params"], "args": sys.argv[1:], "env": [k for k in os.environ if k.startswith("PLAYWRIGHT_MCP_")], "cwd": os.getcwd()}
    print(json.dumps({"jsonrpc": "2.0", "id": m["id"], "result": r}), flush=True)
'''


class Browser(base.EngineCase):
    def setUp(self):
        super().setUp()
        self.shown, self.open, self.closed, self.calls = [], False, 0, []
        self.says = lambda member, prompt, token, shots: "Done"
        for name, value in (("missing", lambda: []), ("supports", lambda m: m["id"] != "plain"), ("is_open", lambda: self.open),
                            ("show", lambda url=None: self.look(url)), ("ask_to_close", self.close_window)):
            self.patch(mock.patch.object(browsing, name, value))
        self.patch(mock.patch.object(runner, "run", self.fake))
        for name in ("owner", "opened", "closing"):
            self.addCleanup(setattr, browsing, name, None)
        config.save_settings(dict(browser=True))
        self.connect(base.cli("one"), base.cli("two"), base.cli("plain"))

    def patch(self, what):
        what.start()
        self.addCleanup(what.stop)

    def look(self, url):
        self.shown.append(url)
        self.open = True

    def close_window(self):
        self.closed += 1
        self.open = False

    def fake(self, member, prompt, *rest, **more):
        folder = member.get("_shared_browser")
        self.calls.append((member["id"], prompt, folder))
        return self.says(member, prompt, re.search(r"<ask-(\w+)>", prompt)[1], folder and Path(folder, "shots"))

    def until(self, what):
        end = time.monotonic() + 15
        while not (found := what()):
            self.assertLess(time.monotonic(), end)
            time.sleep(.02)
        return found

    def test_it_is_off_until_the_user_turns_it_on(self):
        self.assertFalse(config.SETTINGS["browser"])
        config.save_settings(dict(browser=False))
        with self.assertRaisesRegex(engine.Refused, "turned off"):
            self.engine.create(dict(text="x", members=["one"], browser=True))
        self.go(members=["one"])
        self.assertNotIn("shared browser", self.calls[-1][1])
        self.assertIsNone(self.calls[-1][2])

    def test_the_grant_counts_for_one_message(self):
        def says(member, prompt, token, shots):
            if shots:
                (shots / "page.png").write_bytes(PNG)
                (shots.parent / "secret.png").write_bytes(PNG)
                (shots / "page.yml").write_text("x")
                return f"Look\n<shot-{token}>./page.png</shot-{token}>\n<shot-{token}>../secret.png</shot-{token}>\n<shot-{token}>page.yml</shot-{token}>\nend"
            return "Done"
        self.says = says
        task, rows = self.go(members=["one"], browser=True)
        self.assertEqual((task["status"], rows[-1]["text"]), ("done", "Look\nend"))
        self.assertEqual([f["name"] for f in files.rows(self.store, task["id"])], ["page.png"])
        self.assertFalse(Path(self.calls[0][2]).exists())
        self.assertIsNone(browsing.owner)
        self.engine.reply(task["id"], dict(text="again"))
        task, _ = self.wait(task["id"])
        self.assertIsNone(self.calls[-1][2])
        self.assertNotIn("browser", task["setup"])
        self.assertIn(browsing.ASK, self.calls[-1][1])  # It may ask again.

    def test_only_the_button_gives_it_and_only_to_the_one_who_asked(self):
        def says(member, prompt, token, shots):
            if browsing.ASK in prompt and member["id"] == "one":
                return f'<ask-{token}>[{{"question":"Read my orders","asks":"browser"}}]</ask-{token}>'
            return "APPROVED" if member["id"] == "two" else "With it" if shots else "Without it"
        self.says = says
        for grant, answer in ((True, "With it"), (False, "Without it")):
            with self.subTest(grant=grant):
                self.calls.clear()
                key = self.engine.create(dict(text="x", mode="review", members=["one", "two"]))
                q = self.until(lambda: self.store.pending(key, 1))[0]
                self.assertEqual(q["body"], [dict(question="Read my orders", options=[], asks="browser")])
                for bad in (dict(answers=["Yes, use it"]), dict(answers=["yes"], grant="true"), dict(answers=[])):
                    self.assertRaises(engine.Refused, turns.answer, self.engine, key, dict(id=q["id"], **bad))
                turns.answer(self.engine, key, dict(id=q["id"], answers=["be quick"], grant=grant))
                task, rows = self.wait(key)
                self.assertEqual((task["status"], rows[1]["text"]), ("done", answer))
                self.assertIn("The user added: be quick", self.calls[1][1])
                self.assertEqual([bool(c[2]) for c in self.calls], [False, grant, False])
                self.assertEqual(sum(browsing.ASK in c[1] for c in self.calls if c[0] == "one"), 1)  # A no isn't asked twice.
                self.assertFalse(task["setup"]["edit"])

    def test_it_is_not_offered_where_it_cannot_work(self):
        for more in (dict(mode="compare", members=["one", "two"]), dict(mode="discuss", members=["one", "two"], anonymous=True), dict(members=["plain"])):
            with self.subTest(more):
                self.calls.clear()
                self.go(browser=True, **more)
                self.assertTrue(self.calls and all(c[2] is None and "shared browser" not in c[1] for c in self.calls))
        text = '<ask-a>[{"question":"x","asks":"browser","login_url":"https://example.com"}]</ask-a>'
        self.assertEqual(activity.questions(text, "a"), [dict(question="x", options=[])])

    def test_a_sign_in_opens_the_saved_address_and_the_window_closes_before_going_on(self):
        self.says = lambda member, prompt, token, shots: (self.assertFalse(self.open), "In")[1] if "User answered" in prompt else (
            f'<ask-{token}>[{{"question":"Sign in","options":["Signed in","Skip"],"login_url":"https://shop.example/login?next=1"}}]</ask-{token}>')
        key = self.engine.create(dict(text="x", members=["one"], browser=True))
        q = self.until(lambda: self.store.pending(key, 1))[0]
        page = server.displayed(dict(self.store.task(key), pending=[json.loads(json.dumps(q, default=str))], asked=[], messages=[], queue=[]))["pending"][0]["body"][0]
        self.assertEqual((page["login"], "login_url" in page), ("shop.example", False))
        for bad in (dict(task=key, id=q["id"], index=1), dict(task=key, id=q["id"], index=True), dict(task="other", id=q["id"], index=0), dict(task=key, id="1", index=0)):
            self.assertRaises(engine.Refused, browsing.login, self.engine, bad)
        self.assertRaises(engine.Refused, browsing.change, dict(action="clear"))  # It belongs to this task now.
        browsing.login(self.engine, dict(task=key, id=q["id"], index=0, url="https://evil.example"))
        self.assertEqual(self.shown, ["https://shop.example/login?next=1"])
        turns.answer(self.engine, key, dict(id=q["id"], answers=["Signed in"]))
        self.assertEqual(self.wait(key)[1][-1]["text"], "In")
        self.assertRaises(engine.Refused, browsing.login, self.engine, dict(task=key, id=q["id"], index=0))

    def test_a_window_of_the_user_is_not_closed(self):
        self.open = True
        with mock.patch.object(browsing, "WAIT", .3):
            task, rows = self.go(members=["one"], browser=True)
        self.assertEqual((task["status"], self.calls, self.open), ("failed", [], True))
        self.assertIn("still open", rows[-1]["text"] + str(task["note"]))
        self.assertIsNone(browsing.owner)

    def asks_for_a_sign_in(self):
        self.says = lambda member, prompt, token, shots: "In" if "User answered" in prompt else (
            f'<ask-{token}>[{{"question":"Sign in","options":["Signed in","Skip"],"login_url":"https://shop.example/"}}]</ask-{token}>')
        key = self.engine.create(dict(text="x", members=["one"], browser=True))
        return key, self.until(lambda: self.store.pending(key, 1))[0]

    def test_only_the_window_of_this_question_is_closed(self):
        key, q = self.asks_for_a_sign_in()
        self.open = True  # The user opened it, and answers without the button on the question.
        with mock.patch.object(browsing, "WAIT", .3):
            turns.answer(self.engine, key, dict(id=q["id"], answers=["Skip"]))
            self.assertEqual(self.wait(key)[0]["status"], "failed")
        self.assertEqual((self.open, self.closed), (True, 0))
        # The same when the page of the question went into that window as one more tab.
        self.open = False
        key, q = self.asks_for_a_sign_in()
        self.open = True
        browsing.login(self.engine, dict(task=key, id=q["id"], index=0))
        self.assertIsNone(browsing.opened)
        self.engine.stop(key)
        self.wait(key)
        self.assertEqual((self.open, self.closed), (True, 0))

    def test_the_window_closes_even_if_the_browser_is_off_by_then(self):
        for end in ("answer", "stop"):
            with self.subTest(end):
                config.save_settings(dict(browser=True))
                self.closed = 0
                key, q = self.asks_for_a_sign_in()
                browsing.login(self.engine, dict(task=key, id=q["id"], index=0))
                self.assertTrue(self.open)
                config.save_settings(dict(browser=False))
                if end == "answer":
                    turns.answer(self.engine, key, dict(id=q["id"], answers=["Signed in"]))
                else:
                    self.engine.stop(key)
                self.wait(key)
                self.until(lambda: not self.open)
                self.assertEqual((self.closed, browsing.opened), (1, None))

    def test_what_changes_while_waiting_counts(self):
        gate = threading.Event()
        self.connect(base.cli("one"), base.cli("two", access={"read": ["ok"], "edit": ["ok"]}))
        got = []

        def fake(member, prompt, folder, access, *rest, **more):
            got.append((member["id"], access, bool(member.get("_shared_browser")), "shared browser" in prompt))
            if member["id"] == "one":
                gate.wait(10)
            return "Done"
        with mock.patch.object(runner, "run", fake):
            for what in ("off", "read"):
                with self.subTest(what):
                    got.clear()
                    gate.clear()
                    config.save_settings(dict(browser=True))
                    first = self.engine.create(dict(text="a", members=["one"], browser=True))
                    self.until(lambda: got)
                    second = self.engine.create(dict(text="b", members=["two"], browser=True, folder=str(self.project), edit=True, confirm=True))
                    self.until(lambda: any(w.waited or "shared browser" in str(vars(w)) for w in list(self.engine.live.values())))
                    if what == "off":
                        config.save_settings(dict(browser=False))
                    else:
                        turns.switch(self.engine, second, dict(turn=1, edit=False))
                    gate.set()
                    self.assertEqual([self.wait(k)[0]["status"] for k in (first, second)], ["done", "done"])
                    self.assertEqual(got[-1], ("two", "edit", False, False) if what == "off" else ("two", "read", True, True))
                    self.assertIsNone(browsing.owner)

    def test_the_browser_is_free_again_when_saving_fails(self):
        write = self.store.write

        def broken(text, *values):
            if text.startswith("update calls set details"):
                raise OSError("disk full")
            return write(text, *values)
        with mock.patch.object(self.store, "write", broken):
            self.go(members=["one"], browser=True)
        self.assertIsNone(browsing.owner)

    def test_a_screenshot_must_be_a_picture_of_its_own(self):
        def says(member, prompt, token, shots):
            (shots / "text.png").write_text("not a picture")
            (shots.parent / "other.png").write_bytes(PNG)
            os.link(shots.parent / "other.png", shots / "twice.png")
            return f"a\n<shot-{token}>text.png</shot-{token}>\n<shot-{token}>twice.png</shot-{token}>\nb"
        self.says = says
        task, rows = self.go(members=["one"], browser=True)
        self.assertEqual((rows[-1]["text"], files.rows(self.store, task["id"])), ("a\nb", []))

    def test_one_at_a_time_and_stopping_while_waiting(self):
        gate = threading.Event()
        self.says = lambda *a: gate.wait(10) and "Done"
        first = self.engine.create(dict(text="a", members=["one"], browser=True))
        self.until(lambda: self.calls)
        second = self.engine.create(dict(text="b", members=["two"], browser=True))
        third = self.engine.create(dict(text="c", members=["two"], browser=True))
        time.sleep(.5)
        self.assertEqual(len(self.calls), 1)
        self.engine.stop(third)
        self.wait(third)
        gate.set()
        self.assertEqual([self.wait(k)[0]["status"] for k in (first, second)], ["done", "done"])
        self.assertEqual(len(self.calls), 2)
        self.assertIsNone(browsing.owner)

    def test_addresses_and_clearing(self):
        for bad in ("file:///etc/passwd", "javascript:alert(1)", "http://", "https://user:pw@example.com", "https://a b", "https://a\\b", "https://a\n", "--flag", None, 3, "https://[bad"):
            self.assertIsNone(browsing.login_url(bad), bad)
        place = browsing.room() / "profile"
        place.mkdir()
        (place / "Cookies").write_text("x")
        self.open = True
        self.assertRaises(engine.Refused, browsing.change, dict(action="clear"))
        self.assertTrue((place / "Cookies").exists())
        self.open = False
        browsing.change(dict(action="clear"))
        self.assertFalse(place.exists())
        self.assertIsNone(browsing.owner)
        self.assertRaises(engine.Refused, browsing.change, dict(action="install"))

    def test_another_hub_can_bring_its_own(self):
        with mock.patch.object(browsing, "offered", lambda: False):
            self.assertIsNone(browsing.view())
            self.assertRaises(engine.Refused, browsing.change, dict(action="on"))
            self.go(members=["one"])
        self.assertNotIn("shared browser", self.calls[-1][1])


class Commands(base.Case):
    def test_only_the_browser_itself_is_ended(self):
        ours = f"/opt/chrome --user-data-dir={browsing.profile()} --no-first-run"
        for command, found in ((ours, 4242), ("/usr/bin/editor notes.txt", None), ("", None)):
            with self.subTest(command), mock.patch.object(os, "readlink", lambda path: "host-4242"), \
                    mock.patch.object(subprocess, "run", lambda *a, **kw: mock.Mock(stdout=command)):
                self.assertEqual(browsing.browser_process(), found)
        with mock.patch.object(os, "readlink", lambda path: "host-4242"), mock.patch.object(subprocess, "run", side_effect=OSError):
            self.assertEqual(browsing.browser_process(), 0)  # Unknown: it counts as open, and nothing is ended.

    def test_the_command_leaves_a_busy_hub_alone(self):
        import hub
        from core import lock
        with mock.patch.object(hub.access, "find", lambda: None), mock.patch.object(browsing, "change") as change, mock.patch.dict(os.environ):
            os.environ.pop("AI_HUB_TASK", None)
            with lock.FileLock("hub.lock"):
                self.assertRaises(SystemExit, hub.shared_browser, mock.Mock(do_what="open"))
            change.assert_not_called()

    def test_each_program_gets_it_for_one_run(self):
        folder = Path(self.temp.name).resolve() / "step"
        (folder / "shots").mkdir(parents=True)
        examples = {m["id"]: config.member(m) for m in json.loads((base.ROOT / "examples/members.json").read_text("utf8"))["members"]}
        plain = {}
        with mock.patch.object(config, "program", lambda name: name), mock.patch.object(window, "browser", lambda: "edge"):
            for name in ("claude", "codex", "antigravity"):
                self.assertTrue(browsing.supports(examples[name]))
                for access in ("read", "edit"):
                    with self.subTest(name=name, access=access):
                        member = dict(examples[name], _watch=activity.Watch())
                        plain[name] = runner.arguments(member, "Hi", "", access, "")
                        args = runner.arguments(dict(member, _shared_browser=str(folder)), "Hi", "", access, "")
                        args = args[0] if isinstance(args, tuple) else args
                        self.assertNotIn("hub_browser", str(plain[name]))
                        if name == "codex":
                            self.assertEqual(args[1], "exec")
                            self.assertTrue(any(a.startswith("mcp_servers.hub_browser.command=") for a in args))
                            from core import live
                            self.assertIsNotNone(live.codex_options(args[2:]))
                        elif name == "claude":
                            path = args[args.index("--mcp-config") + 1]
                            self.assertEqual(list(json.loads(Path(path).read_text("utf8"))["mcpServers"]), ["hub_browser"])
                            self.assertTrue(args[args.index("--mcp-config") + 2].startswith("-"))
                            self.assertIn("mcp__hub_browser", str(args))
                        else:
                            rules = json.loads(args[args.index("--settings") + 1])["permissions"]
                            self.assertIn("mcp(hub_browser/*)", rules["allow"])
                            self.assertNotIn("mcp(*)", rules.get("deny", []))
        self.assertFalse(browsing.supports(config.member(base.cli("one"))))

    def test_only_harmless_tools_pass(self):
        fake, out = Path(self.temp.name) / "mcp.py", Path(self.temp.name) / "out"
        fake.write_text(FAKE_MCP, "utf8")
        out.mkdir()
        calls = [("browser_run_code_unsafe", {}), ("browser_evaluate", {}), ("browser_file_upload", {}), ("other", {}), ("browser_navigate", dict(url="file:///x")),
                 ("browser_tabs", dict(action="new", url="chrome://settings")), ("browser_navigate", dict(url="C:\\x")), ("browser_navigate", dict(url=["https://a.b"])), (["browser_navigate"], {}), ({}, {}), ("browser_navigate", ["https://a.b"])]
        good = [("browser_navigate", dict(url="https://example.com")), ("browser_take_screenshot", dict(filename="../../x.png"))]
        lines = [dict(id=0, method="tools/list")] + [dict(id=i, method="tools/call", params=dict(name=n, arguments=a)) for i, (n, a) in enumerate(calls + good, 1)]
        lines.append(dict(id=99, method="resources/read", params=dict(uri="file:///x")))
        text = json.dumps([lines[1]]) + "\nnot json\n" + json.dumps(dict(method=["x"])) + "\n" + "".join(json.dumps(dict(x, jsonrpc="2.0")) + "\n" for x in lines)
        done = subprocess.run([sys.executable, "-I", "-B", browser_server.__file__, sys.executable, str(fake), "edge", "profile", str(out)], input=text.encode(), capture_output=True,
                              timeout=30, env=dict(os.environ, PLAYWRIGHT_MCP_CAPS="devtools", PLAYWRIGHT_MCP_ALLOW_UNRESTRICTED_FILE_ACCESS="1"))
        rows = {r["id"]: r.get("result") for r in map(json.loads, done.stdout.splitlines())}
        self.assertEqual(len(rows), len(lines), done.stderr)
        self.assertEqual(rows[0]["tools"], [dict(name="browser_navigate", inputSchema=dict(properties=dict(url={})))])
        for n in range(1, len(calls) + 1):
            self.assertTrue(rows[n].get("isError"), calls[n - 1])
        self.assertIsNone(rows[99])  # An error, and the browser never sees it.
        first, second = rows[len(calls) + 1], rows[len(calls) + 2]
        self.assertEqual((first["seen"]["arguments"], first["env"]), (dict(url="https://example.com"), []))
        self.assertIn("--headless", first["args"])
        self.assertEqual(Path(first["cwd"]).resolve(), out.resolve())
        self.assertEqual(second["seen"]["arguments"], {})


class Requests(base.ServerTest):
    def test_the_page_can_switch_it(self):
        def ask(data, path="/api/browser"):
            return self.call("POST", path, data)
        with mock.patch.object(browsing, "missing", lambda: ["playwright"]):
            self.assertEqual(ask(dict(action="on"))[0], 409)
            self.assertEqual(json.loads(self.call("GET", "/api/state")[1])["browser"], dict(on=False, missing=["playwright"], modes=list(browsing.MODES)))
        with mock.patch.object(browsing, "missing", lambda: []):
            self.assertEqual(ask(dict(action="on"))[0], 200)
            self.assertTrue(json.loads(self.call("GET", "/api/state")[1])["browser"]["on"])
            self.assertEqual(ask(dict(task="x", id=1, index=0), "/api/browser/login")[0], 409)
            self.assertEqual(ask(dict(action="off"))[0], 200)
        self.assertEqual(ask(dict(action="nothing"))[0], 400)


for name in [n for n in dir(base.ServerTest) if n.startswith("test_")]:
    setattr(Requests, name, None)  # They already run in test_hub.py.


if __name__ == "__main__":
    import unittest
    unittest.main()
