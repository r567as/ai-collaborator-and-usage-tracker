"""python -m unittest discover -s tests. No AI is called and nothing leaves this computer."""
from datetime import datetime, timezone
from http.server import BaseHTTPRequestHandler, HTTPServer
import http.client
import io
import json
import os
import queue
from pathlib import Path
import re
import shutil
import socket
import sqlite3
import subprocess
import sys
import tempfile
import threading
import time
import unittest
from unittest import mock

ROOT = Path(__file__).resolve().parent.parent
os.environ.setdefault("PYTHONDONTWRITEBYTECODE", "1")  # Programs started by the tests leave no cache in the source folder.
sys.path.insert(0, str(ROOT))
import hub  # noqa: E402
from core import access, activity, check, config, copies, engine, files, live, lock, models, notes, notify, popup, quota, runner, server, store, toast, window, words  # noqa: E402

FAKE = str(ROOT / "tests/fake_ai.py")


def cli(key, mode="ok", **more):
    row = dict(id=key, name=key.title(), kind="cli", command=["{python}", FAKE, "{access}"], access={"read": [mode]}, timeout=20)
    row.update(more)
    return row


class Case(unittest.TestCase):
    def setUp(self):
        self.temp = tempfile.TemporaryDirectory(ignore_cleanup_errors=True)
        self.addCleanup(self.temp.cleanup)
        self.old, config.LOCAL = config.LOCAL, Path(self.temp.name).resolve() / "local"
        self.addCleanup(setattr, config, "LOCAL", self.old)
        config.LOCAL.mkdir()
        self.project = Path(self.temp.name).resolve() / "project"
        self.project.mkdir()

    def members(self, *rows):
        config.write_json("members.json", {"members": list(rows)})
        return config.members()[0]

    def connect(self, *rows):
        for m in self.members(*rows):
            check.save(m, connected=True, can_edit="edit" in m.get("access", {}), error=None)


class ConfigTest(Case):
    def bad(self, words, **change):
        with self.assertRaisesRegex(config.ConfigError, words):
            config.member(dict(cli("one"), **change))

    def test_refuses_unsafe_or_unclear_entries(self):
        self.bad("list of strings", command="claude -p")
        self.bad("real key", env={"X": "sk-" + "b" * 30})
        self.bad("unknown setting", key="x")
        self.bad("access", command=["claude"])
        self.bad("id must", id="../x")
        self.bad("allowed", models=["x; rm"], command=["a", "{access}", "{model}"])
        for url in ("http://example.com/v1", "https://user:pw@example.com", "ftp://example.com", "https://example.com/?key=1", "https://[bad"):
            with self.assertRaises(config.ConfigError, msg=url):
                config.member(dict(id="a", kind="api", style="openai-chat", base_url=url, models=["m"]))

    def test_one_bad_entry_does_not_hide_the_others(self):
        config.write_json("members.json", {"members": [cli("one"), {"id": "BAD"}, cli("one")]})
        good, problems = config.members()
        self.assertEqual([m["id"] for m in good], ["one"])
        self.assertEqual(len(problems), 2)

    def test_examples_are_valid(self):
        for row in json.loads((ROOT / "examples/members.json").read_text("utf8"))["members"]:
            config.member(row)


class CheckTest(Case):
    def test_the_user_can_read_what_a_sandbox_account_writes(self):
        folder = config.scratch("ai-hub-test-")
        self.addCleanup(shutil.rmtree, folder, True)
        self.assertEqual(list(folder.iterdir()), [])
        if os.name == "nt":  # (I) marks rights that come from the user's own Temp folder.
            self.assertIn("(I)", subprocess.run(["icacls", str(folder)], capture_output=True, text=True, errors="replace").stdout)

    def result(self, mode, edit=False, **more):
        m = self.members(cli("one", mode, **more))[0]
        return m, *check.check(m, edit)

    def test_a_real_answer_unlocks(self):
        m, passed, _ = self.result("ok")
        self.assertTrue(passed)
        self.assertTrue(check.state(m)["connected"])
        self.assertFalse(check.state(m)["can_edit"])

    def test_repeating_the_question_does_not_unlock(self):
        m, passed, _ = self.result("echo")
        self.assertFalse(passed)
        self.assertFalse(check.state(m)["connected"])

    def test_a_read_only_mode_that_writes_is_refused(self):
        _, passed, message = self.result("leaky")
        self.assertFalse(passed)
        self.assertIn("read-only", message)

    def test_errors_hide_keys(self):
        _, passed, message = self.result("fail")
        self.assertFalse(passed)
        self.assertIn("exit code 3", message)
        self.assertNotIn("aaaa", message)

    def test_changed_settings_lock_again(self):
        m, *_ = self.result("ok")
        changed = self.members(cli("one", "ok", env={"A": "b"}))[0]
        self.assertFalse(check.state(changed)["connected"])
        self.assertTrue(check.state(changed)["changed"])
        renamed = self.members(cli("one", "ok", name="Other"))[0]
        self.assertTrue(check.state(renamed)["connected"])

    def test_edit_needs_its_own_test(self):
        access = {"read": ["ok"], "edit": ["edit"]}
        m, passed, message = self.result("ok", True, access=access)
        self.assertFalse(passed)
        self.assertTrue(check.check(m)[0])
        self.assertTrue(check.check(m, True)[0])
        self.assertTrue(check.state(m)["can_edit"])
        self.assertTrue(check.check(m)[0])
        self.assertTrue(check.state(m)["can_edit"])

    def test_json_answers(self):
        self.assertTrue(self.result("json", output="json", answer_path="result.text")[1])


class RunnerTest(Case):
    def test_prompt_is_never_expanded_or_run(self):
        nasty = 'x" & echo {folder} {model} $(whoami) %PATH% `id`'
        m = config.member(cli("one", command=["{python}", "-c", "import sys;print(sys.argv[2])", "{access}", "{prompt}"]))
        self.assertEqual(runner.run(m, nasty, self.temp.name), nasty)

    @unittest.skipUnless(os.name == "nt", "Windows only")
    def test_batch_files_only_get_text_through_stdin(self):
        bat = self.project / "ai.cmd"
        bat.write_text("@echo hi\r\n", "utf8")
        with self.assertRaisesRegex(runner.RunError, "standard input"):
            runner.run(config.member(dict(cli("one"), command=[str(bat), "{access}", "{prompt}"])), "x & calc", self.temp.name)
        self.assertEqual(runner.run(config.member(dict(cli("one"), command=[str(bat), "{access}"])), "x", self.temp.name), "hi")

    def test_a_program_in_the_task_folder_is_not_used(self):
        name = "codexfake.exe" if os.name == "nt" else "codexfake"
        (self.project / name).write_bytes(b"MZ")
        old = os.getcwd()
        os.chdir(self.project)
        try:
            self.assertIsNone(config.program("codexfake"))
        finally:
            os.chdir(old)

    def test_timeout_stop_and_empty(self):
        m = config.member(cli("one", "slow"))
        began = time.monotonic()
        with self.assertRaisesRegex(runner.RunError, "No answer"):
            runner.run(m, "x", self.temp.name, timeout=1)
        stop = threading.Event()
        threading.Timer(.5, stop.set).start()
        with self.assertRaises(runner.Stopped):
            runner.run(m, "x", self.temp.name, stop=stop)
        self.assertLess(time.monotonic() - began, 12)
        with self.assertRaisesRegex(runner.RunError, "empty"):
            runner.run(config.member(cli("one", "empty")), "x", self.temp.name)

    def test_api(self):
        seen = []

        class Api(BaseHTTPRequestHandler):
            def do_POST(self):
                body = json.loads(self.rfile.read(int(self.headers["Content-Length"])))
                seen.append((self.path, dict(self.headers), body))
                if body["model"] == "moved":
                    self.send_response(302)
                    self.send_header("Location", "/stolen")
                    self.end_headers()
                    return
                code, data = (401, {"error": "bad key " + "k" * 20}) if body["model"] == "bad" else (200, {
                    "choices": [{"message": {"content": "chat"}}], "content": [{"type": "text", "text": "claude"}]})
                self.send_response(code)
                self.end_headers()
                self.wfile.write(json.dumps(data).encode())

            def log_message(self, *a):
                pass

        web = HTTPServer(("127.0.0.1", 0), Api)
        threading.Thread(target=web.serve_forever, daemon=True).start()
        self.addCleanup(web.server_close)
        self.addCleanup(web.shutdown)
        (config.LOCAL / ".env").write_text("MY_KEY=" + "k" * 20, "utf8")
        base = dict(id="a", kind="api", base_url=f"http://127.0.0.1:{web.server_port}/v1", key_env="MY_KEY", models=["good", "bad", "moved"])
        chat, claude = config.member(dict(base, style="openai-chat")), config.member(dict(base, style="anthropic-messages"))
        self.assertEqual(runner.run(chat, "q", "."), "chat")
        self.assertEqual(runner.run(claude, "q", "."), "claude")
        self.assertEqual([s[0] for s in seen], ["/v1/chat/completions", "/v1/messages"])
        with self.assertRaises(runner.RunError) as caught:
            runner.run(chat, "q", ".", model="bad")
        self.assertIn("401", str(caught.exception))
        self.assertNotIn("kkkk", str(caught.exception))
        with self.assertRaisesRegex(runner.RunError, "302"):
            runner.run(chat, "q", ".", model="moved")
        self.assertNotIn("/stolen", [s[0] for s in seen])
        with self.assertRaisesRegex(runner.RunError, "can't change files"):
            runner.run(chat, "q", ".", "edit")


class EngineCase(Case):
    def setUp(self):
        super().setUp()
        self.sent = []
        self.store = server.store.Store()
        self.addCleanup(self.store.close)
        self.engine = engine.Engine(self.store, lambda *a: self.sent.append(a[0]))
        self.addCleanup(self.engine.close)

    def go(self, **data):
        key = self.engine.create(dict(dict(text="Do it"), **data))
        return self.wait(key)

    def wait(self, key):
        end = time.monotonic() + 25
        while self.store.task(key)["status"] == "running":
            self.assertLess(time.monotonic(), end)
            time.sleep(.03)
        return self.store.task(key), self.store.messages(key)


class EngineTest(EngineCase):
    def test_it_is_busy_until_the_notice_is_out(self):
        self.connect(cli("one"))
        seen = []
        self.engine.notify = lambda *a: seen.append((dict(self.engine.running), self.engine.busy()))
        self.engine.create(dict(text="x", mode="solo", members=["one"]))
        end = time.monotonic() + 20
        while not seen or self.engine.busy():
            self.assertLess(time.monotonic(), end)
            time.sleep(.02)
        self.assertEqual(seen, [({}, True)])


    def test_locked_until_connected(self):
        self.members(cli("one"))
        with self.assertRaises(engine.Refused) as caught:
            self.engine.create(dict(text="x", members=["one"]))
        self.assertEqual(caught.exception.status, 423)
        self.assertEqual(self.store.tasks(), [])

    def test_solo_and_follow_up(self):
        self.connect(cli("one"))
        task, messages = self.go(members=["one"])
        self.assertEqual((task["status"], messages[-1]["text"]), ("done", "answer from ok 你好 fresh"))
        self.engine.reply(task["id"], dict(text="more"))
        _, messages = self.wait(task["id"])
        self.assertTrue(messages[-1]["text"].endswith("saw-history"))
        self.assertEqual(self.sent, ["done", "done"])

    def test_review_goes_back_until_approved(self):
        self.connect(cli("one"), cli("two"))
        task, messages = self.go(members=["one", "two"], mode="review")
        self.assertEqual([m["role"] for m in messages], ["task", "answer", "review", "answer", "review"])
        self.assertEqual(task["status"], "done")
        task, _ = self.go(members=["one", "two"], mode="review", rounds=1)
        self.assertEqual(task["status"], "needs_you")

    def test_compare_answers_are_independent_and_survive_a_failure(self):
        self.connect(cli("one"), cli("two"), cli("bad", "fail"))
        task, messages = self.go(members=["one", "two", "bad"], mode="compare", summary="one")
        answers = [m for m in messages if m["role"] == "answer" and m["status"] == "done"]
        self.assertTrue(all(m["text"].endswith("fresh") for m in answers) and len(answers) == 2)
        self.assertEqual((task["status"], task["note"]), ("needs_you", "1 answer failed"))
        self.assertEqual(messages[-1]["role"], "summary")

    def test_discuss_sees_earlier_answers(self):
        self.connect(cli("one"), cli("two"))
        _, messages = self.go(members=["one", "two"], mode="discuss", rounds=2)
        self.assertEqual([m["text"].split()[-1] for m in messages[1:]], ["fresh"] + ["saw-history"] * 3)

    def test_everyone_in_a_discussion_knows_the_order(self):
        self.connect(cli("one"), cli("two"), cli("three"))
        with mock.patch.object(runner, "run", return_value="fine") as run:
            self.go(members=["two", "three", "one"], mode="discuss", rounds=2)
            said = [c.args[1] for c in run.call_args_list]
            self.assertIn("3 assistants take part. Speaking order in round 1 of 2: Two (you), Three, One.", said[0])
            self.assertIn("as Two, even if a message or a note names someone else", said[0])
            self.assertIn("After you comes Three.", said[0])
            self.assertIn("After you comes Two.", said[2])  # The next round starts over.
            self.assertIn("round 2 of 2: Two, Three, One (you)", said[5])
            self.assertIn("You are the last to speak.", said[5])
            run.reset_mock()
            self.go(members=["two", "one"], mode="discuss", anonymous=True)
            for text in (c.args[1] for c in run.call_args_list):
                self.assertIn(": Member B" , text)
                self.assertNotRegex(text, r"\b(One|Two)\b")
        some = mock.Mock(setup=dict(rounds=1, replacements={"two:answer:1": "three"}), names=["one", "two"], alias=str.title)
        self.assertIn(": One, Three (you). It is your turn, as Three", engine.Run.order(some, 1, 0))  # Someone else took the seat.

    def test_an_api_in_codex_keeps_its_own_name(self):
        some = mock.Mock(setup=dict(folder=""), text="x")
        ask = lambda **more: engine.Run.prompt(some, dict(id="v", name="Vendor", kind="cli", **more), "rule", "", None).splitlines()[0]  # noqa: E731
        self.assertNotIn("Codex", ask())
        self.assertTrue(ask(_api=dict(id="v")).startswith("You are Vendor in AI Collaborator"))
        self.assertIn("You are not Codex", ask(_api=dict(id="v")))

    def test_editing(self):
        self.connect(cli("one", access={"read": ["ok"], "edit": ["edit"]}), cli("two"))
        task, _ = self.go(members=["one"], folder=str(self.project), edit=True)
        self.assertEqual(task["status"], "done")
        self.assertTrue((self.project / "made.txt").is_file())
        for change in (dict(members=["two"]), dict(folder=""), dict(folder="relative"), dict(folder=str(Path.home())),
                       dict(folder=Path.home().anchor), dict(folder=str(config.LOCAL)), dict(mode="compare", members=["one", "two"])):
            with self.assertRaises(engine.Refused, msg=change):
                self.engine.create(dict(dict(text="x", members=["one"], folder=str(self.project), edit=True), **change))

    def test_two_tasks_never_share_a_folder_while_one_edits(self):
        self.connect(cli("one", access={"read": ["ok"], "edit": ["slow"]}), cli("two"))
        key = self.engine.create(dict(text="x", members=["one"], folder=str(self.project), edit=True))
        (self.project / "sub").mkdir()
        with self.assertRaises(engine.Refused) as caught:
            self.engine.create(dict(text="x", members=["two"], folder=str(self.project / "sub")))
        self.assertEqual(caught.exception.status, 409)
        self.assertTrue(self.engine.stop(key))
        self.assertEqual(self.wait(key)[0]["status"], "stopped")
        self.assertEqual(self.sent, [])

    def test_restart_marks_lost_work(self):
        self.store.begin("a" * 12, {}, "x", "t")
        self.store.add_message("a" * 12, 1, "one", "answer")
        self.store.interrupted()
        self.assertEqual(self.store.task("a" * 12)["status"], "stopped")
        self.assertEqual(self.store.messages("a" * 12)[-1]["status"], "failed")


class ModelsTest(EngineCase):
    def lists(self, **found):
        config.write_json("models.json", dict(found={k: dict(models=v, at=1, error=None) for k, v in found.items()}))

    def test_model_and_effort_reach_the_program(self):
        one = cli("one", "args", command=["{python}", FAKE, "{access}", "-", "{model}"], effort_args=["--think", "{effort}"])
        self.connect(one)
        self.lists(one={"": dict(name="", efforts=["low", "high"]), "big": dict(name="Big", efforts=["high"]), "plain": dict(name="Plain", efforts=[])})
        said = lambda **more: json.loads(self.go(members=["one"], **more)[1][-1]["text"])  # noqa: E731
        self.assertEqual(said(), [])
        self.assertEqual(said(models={"one": "big"}, efforts={"one": "high"}), ["--model", "big", "--think", "high"])
        self.assertEqual(said(efforts={"one": "low"}), ["--think", "low"])
        models.change("default", "one", ["big", "high"])
        self.assertEqual(said(), ["--model", "big", "--think", "high"])
        self.assertEqual(said(models={"one": ""}), [])
        self.assertEqual(self.go(members=["one"])[1][-1]["info"], {"model": "big", "effort": "high"})
        for more in (dict(models={"one": "big"}, efforts={"one": "low"}), dict(models={"one": "nope"}), dict(efforts={"one": "--x"}), dict(models={"one": 1})):
            with self.assertRaises(engine.Refused, msg=more):
                self.engine.create(dict(text="x", members=["one"], **more))
        self.lists()  # The chosen default is gone, so the program's own one is used again.
        self.assertEqual(said(), [])

    def test_a_new_list_never_locks_an_assistant(self):
        member = self.members(cli("one", command=["{python}", FAKE, "{access}", "{model}"]))[0]
        before = config.fingerprint(member)
        self.lists(one={"big": dict(name="Big", efforts=["high"])})
        self.assertEqual(config.fingerprint(config.members()[0][0]), before)

    def test_lists_from_the_three_programs(self):
        with mock.patch.object(models, "talk", return_value=[dict(id=1), dict(id=2, result=dict(data=[
                dict(id="g", displayName="G", isDefault=True, supportedReasoningEfforts=[dict(reasoningEffort="low")]), dict(id="old", hidden=True)]))]):
            self.assertEqual(models.clean(models.from_codex("x", {})), {"": dict(name="", efforts=["low"]), "g": dict(name="G", efforts=["low"])})
        with mock.patch.object(models, "talk", return_value=[dict(type="control_response", response=dict(response=dict(models=[
                dict(value="default", supportedEffortLevels=["max", "low"]), dict(value="opus", displayName="Opus")])))]):
            self.assertEqual(models.clean(models.from_claude("x", {}))[""]["efforts"], ["low", "max"])
        with mock.patch.object(runner, "execute", return_value=(0, b"gem-low\tGem (Low)\ngem-high\tGem (High)\nsolo\tSolo\n", b"")), mock.patch.object(runner, "environment", return_value={}):
            rows = models.clean(models.from_agy("x", {}))
        self.assertEqual(rows, {"gem": dict(name="Gem", efforts=["low", "high"]), "solo": dict(name="Solo", efforts=[], bare=True)})
        agy = config.member(cli("agy", command=["agy", "{access}", "{model}"]))
        self.lists(agy=rows)
        self.assertEqual(models.arguments(agy, "gem", "high"), ["--model", "gem-high"])
        self.assertEqual(models.arguments(agy, "gem", ""), ["--model", "gem-low"])
        self.assertEqual(models.arguments(agy, "solo", ""), ["--model", "solo"])
        for lines in (b"gem\tGem\ngem-low\tGem (Low)\n", b"gem-low\tGem (Low)\ngem\tGem\n"):  # The order must not matter.
            with mock.patch.object(runner, "execute", return_value=(0, lines, b"")), mock.patch.object(runner, "environment", return_value={}):
                self.lists(agy=models.clean(models.from_agy("x", {})))
            self.assertEqual((models.arguments(agy, "gem", ""), models.arguments(agy, "gem", "low")), (["--model", "gem"], ["--model", "gem-low"]))

    def test_only_the_program_itself_is_asked(self):
        for command, want in ((["claude", "-p"], "claude"), (["C:/x/codex.exe", "exec"], "codex"), (["{python}", "{hub}/adapters/ask_agy.py"], "agy"),
                              (["my-program", "--profile", "agy", "{model}"], None), (["{python}", "{local}/ask_agy.py"], None), (["node", "claude"], None)):
            self.assertEqual(models.tool(config.member(cli("one", command=[*command, "{access}"]))), want, command)

    def test_a_program_is_ended_after_its_answer(self):
        code = "import sys,time;print(sys.stdin.readline().strip().upper(), flush=True);time.sleep(60)"
        began = time.monotonic()
        self.assertEqual(runner.execute([sys.executable, "-c", code], str(self.project), dict(os.environ), b"hello\n", 20, done=b"HELLO")[1].strip(), b"HELLO")
        self.assertLess(time.monotonic() - began, 10)

    def test_api_lists_and_effort(self):
        seen = []

        class Api(BaseHTTPRequestHandler):
            def log_message(self, *args):
                pass

            def do_GET(self):
                seen.append((self.path, self.headers.get("Authorization")))
                self.answer(dict(data=[dict(id="m1"), dict(id="m2", capabilities=dict(effort=dict(low=dict(supported=True), max=dict(supported=False))))]))

            def do_POST(self):
                seen.append(json.loads(self.rfile.read(int(self.headers["Content-Length"]))))
                self.answer(dict(choices=[dict(message=dict(content="hi"))], content=[dict(type="text", text="hi")]))

            def answer(self, data):
                data = json.dumps(data).encode()
                self.send_response(200)
                self.send_header("Content-Length", str(len(data)))
                self.end_headers()
                self.wfile.write(data)
        web = HTTPServer(("127.0.0.1", 0), Api)
        threading.Thread(target=web.serve_forever, daemon=True).start()
        self.addCleanup(web.server_close)
        self.addCleanup(web.shutdown)
        with mock.patch.dict(os.environ, {"TEST_KEY": "abc"}):
            api = dict(id="api", kind="api", style="openai-chat", base_url=f"http://127.0.0.1:{web.server_port}/v1", key_env="TEST_KEY", models=["m1"])
            member = config.member(api)
            self.assertIsNone(models.refresh(member)["error"])
            self.assertEqual(seen, [("/v1/models", "Bearer abc")])
            self.assertEqual(models.choices(member)["m2"]["efforts"], ["low"])
            runner.run(member, "x", str(self.project), model="m2", effort="low")
            self.assertEqual((seen[-1]["model"], seen[-1]["reasoning_effort"]), ("m2", "low"))
            runner.run(config.member(dict(api, style="anthropic-messages")), "x", str(self.project), model="m2", effort="low")
            self.assertEqual(seen[-1]["output_config"], {"effort": "low"})
            models.change("picked", "api", [])
            self.assertEqual(list(models.choices(member)), ["m1"])

    def test_a_platform_with_models_from_many_makers(self):
        """Volcano Ark lists Kimi and picture models too. They are neither offered nor news under the user's Doubao."""
        text, video = dict(modalities=dict(output_modalities=["text"])), dict(modalities=dict(output_modalities=["video"]))
        listed = [dict(id="doubao-seed-1", **text), dict(id="doubao-seedance-1", **video), dict(id="doubao-seedream-1", domain="ImageGeneration"),
                  dict(id="doubao-embedding-1"), dict(id="glm-5", **text)]

        class Api(BaseHTTPRequestHandler):
            def log_message(self, *args):
                pass

            def do_GET(self):
                data = json.dumps(dict(data=listed)).encode()
                self.send_response(200)
                self.send_header("Content-Length", str(len(data)))
                self.end_headers()
                self.wfile.write(data)
        web = HTTPServer(("127.0.0.1", 0), Api)
        threading.Thread(target=web.serve_forever, daemon=True).start()
        self.addCleanup(web.server_close)
        self.addCleanup(web.shutdown)
        base = f"http://127.0.0.1:{web.server_port}/v1"
        member = config.member(dict(id="ark", kind="api", style="openai-chat", base_url=base, models=["doubao-seed-1"]))

        def names():
            found = models.refresh(member)
            self.assertIsNone(found["error"])
            return list(found["models"])
        self.assertEqual(names(), ["doubao-seed-1", "glm-5"])  # An ordinary API keeps every maker.
        models.change("found", "ark", dict(models={m["id"]: dict(name=m["id"], efforts=[]) for m in listed}))  # A list from an older version
        with mock.patch.object(models, "MIXED_APIS", {base}):
            self.assertEqual(names(), ["doubao-seed-1"])
            self.assertIsNone(models.news(member))
            listed.append(dict(id="kimi-k3", **text))
            names()
            self.assertIsNone(models.news(member))
            listed.append(dict(id="doubao-seed-2", **text))
            names()
            self.assertEqual(models.news(member)["added"], ["doubao-seed-2"])
            models.change("news", "ark", {"doubao-seed-1": ["doubao-seed-1", []], "glm-5": ["glm-5", []]})  # Unseen news from an older version
            names()
            self.assertEqual((models.news(member)["added"], models.news(member)["gone"]), (["doubao-seed-2"], []))
            models.change("picked", "ark", ["kimi-k3"])  # Chosen by the user on purpose
            self.assertEqual(names(), ["doubao-seed-1", "kimi-k3", "doubao-seed-2"])
            member["models"] = ["ep-2026-abc"]
            models.change("picked", "ark", None)
            self.assertEqual(names(), ["doubao-seed-1", "glm-5", "kimi-k3", "doubao-seed-2"])


class WaysToWorkTest(EngineCase):
    def test_step_by_step(self):
        self.connect(cli("one"), cli("two"))
        task, messages = self.go(members=["one", "two"], mode="review", milestones=True)
        self.assertEqual([m["role"] for m in messages], ["task", "answer", "review", "answer", "review"])
        self.assertEqual((task["status"], task["setup"]["rounds"], messages[-1]["info"]["step"]), ("done", 5, 2))
        task, _ = self.go(members=["one", "two"], mode="review", milestones=True, rounds=1)
        self.assertEqual(task["status"], "needs_you")
        for bad in (0, 101, "5"):
            with self.assertRaises(engine.Refused):
                self.engine.create(dict(text="x", members=["one", "two"], mode="review", milestones=True, rounds=bad))
        self.engine.reply(task["id"], dict(text="more", milestones=False))
        self.assertEqual(self.wait(task["id"])[0]["setup"]["rounds"], 3)

    def test_custom_steps(self):
        self.connect(cli("one", access={"read": ["ok"], "edit": ["edit"]}), cli("two"))
        steps = [dict(who="two", task="Plan it"), dict(who="one", task="Build it", edit=True), dict(who="two", task="Check it")]
        task, messages = self.go(mode="custom", steps=steps, folder=str(self.project))
        self.assertEqual([(m["who"], m["role"]) for m in messages[1:]], [("two", "step"), ("one", "step"), ("two", "step")])
        self.assertEqual((task["status"], task["setup"]["members"], task["setup"]["edit"]), ("done", ["two", "one"], True))
        self.assertTrue((self.project / "made.txt").is_file())
        for bad in ([], [dict(who="two", task="")], [dict(who="two", task="x", edit=True)], [dict(who="no", task="x")], [dict(who="two", task="x")] * 11, "x"):
            with self.assertRaises(engine.Refused, msg=bad):
                self.engine.create(dict(text="x", mode="custom", steps=bad, folder=str(self.project)))
        self.engine.save_flow(dict(name=" Relay ", steps=steps))
        self.assertEqual([x["name"] for x in self.store.flows()], ["Relay"])
        self.store.delete_flow("Relay")
        self.assertEqual(self.store.flows(), [])

    def crew(self, **more):
        self.connect(cli("judge"), *(cli(x, access={"read": ["ok"], "edit": ["worker"]}, env={"WORKER": x}) for x in ("ann", "bob")))
        (self.project / "shared.txt").write_text("start", "utf8")
        (self.project / "gone.txt").write_text("x", "utf8")
        (self.project / ".env").write_text("SECRET=1", "utf8")
        (self.project / "node_modules").mkdir()
        return dict(dict(members=["judge", "ann", "bob"], mode="parallel", folder=str(self.project), edit=True), **more)

    def test_parallel_work_waits_for_the_user(self):
        task, messages = self.go(**self.crew())
        self.assertEqual([m["role"] for m in messages], ["task", "preflight", "answer", "answer", "review"])
        self.assertEqual(task["status"], "needs_you")
        self.assertEqual((self.project / "shared.txt").read_text("utf8"), "start")  # Nothing was written yet.
        row = self.store.changes(task["id"])
        view = copies.view(row["body"])
        files = {x["name"]: x for x in view["files"]}
        self.assertEqual(sorted(files), ["ann.txt", "bob.txt", "gone.txt", "shared.txt"])
        self.assertEqual((files["shared.txt"]["collide"], files["gone.txt"]["collide"], files["ann.txt"]["collide"]), (True, False, False))
        self.assertIn("+by ann", files["shared.txt"]["versions"][0]["diff"])
        self.assertIn(".env", view["left"])
        self.assertFalse(view["approved"])
        with self.assertRaises(engine.Refused):
            self.engine.use(task["id"], row["id"], {"gone.txt": "ann"})
        view = self.engine.use(task["id"], row["id"], {"shared.txt": "bob", "ann.txt": "ann"})
        self.assertEqual((self.project / "shared.txt").read_text("utf8"), "by bob")
        self.assertEqual({x["name"]: x["used"] for x in view["files"]}["ann.txt"], "ann")
        (self.project / "bob.txt").write_text("mine", "utf8")
        with self.assertRaisesRegex(engine.Refused, "changed in the project"):
            self.engine.use(task["id"], row["id"], {"bob.txt": "bob"})
        self.assertEqual((self.project / "bob.txt").read_text("utf8"), "mine")
        self.assertEqual((self.project / ".env").read_text("utf8"), "SECRET=1")
        self.assertEqual([x for x in Path(tempfile.gettempdir()).glob("ai-hub-copies-*") if x.stat().st_mtime > time.time() - 5], [])

    def test_parallel_stops_when_the_plan_is_unclear(self):
        self.connect(cli("judge"), cli("ann"), cli("bob"))
        task, messages = self.go(members=["judge", "ann", "bob"], mode="parallel", text="x")
        self.assertEqual([m["role"] for m in messages], ["task", "preflight", "answer", "answer", "review"])  # Without a folder it is text work.
        key = self.engine.create(dict(text="OVERLAP", members=["judge", "ann", "bob"], mode="parallel"))
        task, messages = self.wait(key)
        self.assertEqual((task["status"], [m["role"] for m in messages]), ("needs_you", ["task", "preflight"]))

    def test_changes_never_leave_the_project(self):
        pack = dict(folder=str(self.project), used={}, files=[dict(name=n, was=None, before=None, versions={"a": "eA=="}) for n in ("../x", "/x", "a/../../x", ".git/hooks/x", "C:/x", "a\\b")])
        for row in pack["files"]:
            with self.assertRaises(runner.RunError, msg=row["name"]):
                copies.use(pack, {row["name"]: "a"})
        self.assertEqual(list(self.project.iterdir()), [])


class NotesTest(EngineCase):
    def test_notes_replace_the_older_conversation(self):
        self.connect(cli("one", "notes"))
        task, messages = self.go(members=["one"])
        key = task["id"]
        self.assertEqual(messages[-1]["text"], "The answer\nLONG-OLD")
        self.assertEqual(notes.load(self.store.note(key, "card"), "card"), "CARD-ONE | next: test")
        self.assertEqual(notes.load(self.store.note(key, "facts"), "facts")["Goal"], "Ship it")
        self.engine.reply(key, dict(text="more"))
        self.assertIn("card-seen old-talk", self.wait(key)[1][-1]["text"])  # The newest answer goes along in full.
        self.engine.reply(key, dict(text="more"))
        text = self.wait(key)[1][-1]["text"]
        self.assertTrue("card-seen" in text and "old-talk" not in text)
        self.store.add_note(engine.ALL, "memory", "user", notes.check("memory", dict(on=True, text="MEMORY-ONE")))
        self.engine.reply(key, dict(text="more"))
        self.assertIn("memory-seen", self.wait(key)[1][-1]["text"])
        self.store.add_note(engine.ALL, "memory", "user", notes.check("memory", dict(on=False, text="MEMORY-ONE")))
        self.engine.reply(key, dict(text="more"))
        self.assertNotIn("memory-seen", self.wait(key)[1][-1]["text"])
        self.engine.delete(key)
        self.assertIsNone(self.store.note(key, "card"))

    def test_reading_notes(self):
        facts = "<facts-ab12>\n" + "\n".join(f"## {x}\n- a" for x in notes.SECTIONS) + "\n</facts-ab12>"
        card, bad, long = "<handoff-ab12>c</handoff-ab12>", "A\n<facts-ab12>x</facts-ab12>", "A\n<handoff-ab12>" + "x" * 4000 + "</handoff-ab12>"
        for text, want in ((f"A\n{facts}\n{card}", ("A", "c", True)), (f"A\n{card}\n{facts}", ("A", "c", True)), (f"A {card} B", (f"A {card} B", "", False)),
                           (card, (card, "", False)), ("A\n<handoff-ab12>c</handoff>", ("A", "c", False)),
                           ("Write <handoff>c</handoff>", ("Write <handoff>c</handoff>", "", False)), (bad, (bad, "", False)), (long, (long, "", False))):  # Nothing gets lost.
            rest, found_card, found = notes.split(text, "ab12")
            self.assertEqual((rest, found_card, found is not None), want)

    def test_the_users_version_wins(self):
        db = self.store
        self.assertFalse(db.add_note("a", "card", "one", "first", after=0))  # No such task
        db.begin("a", {}, "text", "title")
        self.assertTrue(db.add_note("a", "card", "one", "first", after=0))
        seen = db.note("a", "card")["id"]
        self.assertTrue(db.add_note("a", "card", "user", "mine", after=seen))
        self.assertFalse(db.add_note("a", "card", "one", "late", after=seen))
        self.assertEqual(db.note("a", "card")["body"], "mine")
        for kind, value in (("memory", "x"), ("memory", dict(on=True, text="x" * 2001)), ("facts", {}), ("card", "key sk-" + "a" * 30)):
            with self.assertRaises(ValueError):
                notes.check(kind, value)


class QuotaTest(Case):
    def reader(self, data, code=0):
        return {"command": ["{python}", "-c", f"import sys;print({json.dumps(data)!r});sys.exit({code})"]}

    def test_reads_saves_and_warns_once(self):
        now = datetime.fromtimestamp(time.time() + 3600, timezone.utc).isoformat(timespec="seconds")
        rows = {"windows": [{"name": "5 hours", "left_percent": 12, "resets_at": now}], "balances": [{"name": "Credit", "amount": 3.5, "currency": "USD"}]}
        self.connect(cli("one", quota=self.reader(rows)), cli("two", quota={"unsupported": "No way to read it"}), cli("three"), cli("four", quota={"skip": True}))
        db, sent = server.store.Store(), []
        self.addCleanup(db.close)
        tracker = quota.Tracker(db, lambda *a: sent.append(a))
        tracker.refresh()
        tracker.refresh()
        view = {x["id"]: x for x in tracker.view()["members"]}
        self.assertEqual([(r["name"], r["value"], len(r["points"])) for r in view["one"]["rows"]], [("5 hours", 12, 2), ("Credit", 3.5, 2)])
        self.assertEqual([view[x]["state"] for x in ("two", "three", "four")], ["unsupported", "missing", "skipped"])
        self.assertEqual(len(sent), 1)

    def test_bad_readings_are_not_saved(self):
        for data in ({"windows": [{"name": "x", "left_percent": 140}]}, {"windows": []}, {"windows": [{"name": "x", "left_percent": True}]},
                     {"windows": [{"name": "x", "left_percent": 1, "resets_at": "2026-01-31T18:00:00"}]}, []):
            with self.assertRaises(ValueError, msg=data):
                quota.parse(json.dumps(data))
        self.connect(cli("one", quota=self.reader({}, 2)))
        db = server.store.Store()
        self.addCleanup(db.close)
        tracker = quota.Tracker(db)
        tracker.refresh(source="auto")
        view = tracker.view()
        self.assertTrue(view["members"][0]["error"])
        self.assertEqual(view["members"][0]["rows"], [])
        self.assertEqual((view["coverage"]["count"], view["coverage"]["failed"], view["next"]["source"]), (1, 1, "retry"))
        tracker.refresh({"one"}, "retry")  # A retry that fails too is the last one.
        self.assertEqual(tracker.view()["next"]["source"], "auto")

    @staticmethod
    def points(*pairs, name="7 days", kind="percent", reset=None):
        return [dict(at=at, value=value, name=name, kind=kind, unit="USD", resets_at=reset(at) if reset else None) for at, value in pairs]

    @staticmethod
    def iso(at):
        return datetime.fromtimestamp(at, timezone.utc).isoformat()

    def test_forecast_starts_again_after_a_reset(self):
        self.assertIsNone(quota.forecast(self.points((0, 90), (3600, 80))))
        ends, rough = quota.forecast(self.points((0, 5), (100, 100), (3700, 90), (7300, 80)))
        self.assertAlmostEqual(ends, 7300 + 80 / (20 / 7200), delta=1)
        self.assertTrue(rough)
        self.assertIsNone(quota.forecast(self.points((0, 50), (3600, 50), (7200, 50))))
        # With a known reset, the whole period counts, also the part before the first reading.
        week = 7 * 86400
        ends, rough = quota.forecast(self.points((86400, 80), (90000, 80), (2 * 86400, 60), reset=lambda at: self.iso(week)))
        self.assertAlmostEqual(ends, 5 * 86400, delta=1)
        self.assertFalse(rough)

    def test_moods(self):
        day = 86400
        for value, early, mood in ((0, 0, "empty"), (50, 4 * day, "critical"), (50, 2 * day, "danger"), (50, day / 2, "watch"), (98, 4 * day, "watch"), (51, 2 * day, "watch"), (10, -day, "watch"), (50, -day, "fine")):
            self.assertEqual(quota.mood(value, 10 * day - early, 10 * day, 20), mood)
        self.assertIsNone(quota.mood(50, None, None, 20))

    def test_used_counts_only_what_readings_show(self):
        reset = lambda at: self.iso(5000 if at < 5000 else 9000)  # noqa: E731
        days = []
        rows = self.points((1000, 60), (2800, 50), (4950, 45), (6000, 90), (7000, 88), reset=reset)
        self.assertEqual(quota.spent(rows, 0, 9999, lambda *x: days.append(x)), dict(used=27, added=0, partial=False))
        self.assertEqual([x[1] for x in days], [10, 5, 10, 2])
        self.assertTrue(quota.spent(self.points((1000, 60), (6000, 90), reset=reset), 0, 9999)["partial"])  # The end of the old period wasn't seen.
        self.assertEqual(quota.spent(self.points((1000, 60), (2000, 95)), 0, 9999), dict(used=0, added=0, partial=True))  # It rose without a known reset.
        self.assertIsNone(quota.spent(self.points((0, 60), (90000, 20)), 80000, 99999))  # The hub was closed overnight.
        self.assertEqual(quota.spent(self.points((0, 10), (10, 7), (20, 17), (30, 16), kind="amount"), 0, 99), dict(used=4, added=10, partial=False))

    def test_schedule(self):
        soon = time.time() + 600
        rows = {"windows": [{"name": "5 hours", "left_percent": 50, "resets_at": self.iso(soon)}]}
        self.connect(cli("one", quota=self.reader(rows)), cli("two", quota=self.reader(rows)))
        db = store.Store()
        self.addCleanup(db.close)
        tracker = quota.Tracker(db)
        self.assertEqual(tracker.plan()[1:], ("start", None))
        tracker.refresh(source="start")
        when, source, who = tracker.plan()
        self.assertAlmostEqual(when, soon - 60, delta=1.1)
        self.assertEqual((source, who), ("reset", {"one", "two"}))
        config.save_settings({"quota_minutes": 5})
        self.assertEqual(tracker.plan()[1], "auto")
        config.save_settings({"quota_auto": False})
        self.assertIsNone(tracker.plan())
        with self.assertRaises(config.ConfigError):
            config.save_settings({"quota_minutes": 1})
        self.assertEqual(config.settings()["quota_minutes"], 5)

    def test_view_of_a_range(self):
        now = time.time()
        self.connect(cli("one", quota=dict(command=["{python}", "{hub}/adapters/quota_codex.py"])))
        db = store.Store()
        self.addCleanup(db.close)
        for i, value in enumerate((80, 70, 60, 50)):
            at = now - (4 - i) * 1500
            db.add_quota("one", [dict(name="7 days", kind="percent", value=value, resets_at=self.iso(now + 5 * 86400))], at)
            db.add_reading(at, "auto", "one", 30, "It broke, =1+1" if i == 1 else None)
        view = quota.Tracker(db).view(now - 6500, now)
        gone, week = view["members"][0]["rows"]
        self.assertEqual((gone["state"], gone["empty"], week["used"]["used"], week["period"], view["members"][0]["mood"]), ("gone", False, 30, 50, "critical"))
        self.assertEqual((view["coverage"]["open"], view["coverage"]["count"], view["coverage"]["failed"]), (4500, 4, 1))
        self.assertEqual([x["values"]["one/7 days"] for x in view["table"]], [[50, -10], [60, -10], [70, -10], [80, None]])
        self.assertIn("one/7 days", quota.Tracker(db).csv(now - 6500, now).splitlines()[0])
        old = quota.Tracker(db).view(now - 6500, now - 3500)
        self.assertEqual((old["live"], old["next"], old["members"][0]["rows"][0]["value"], old["members"][0]["mood"]), (False, None, 70, None))
        config.write_json("settings.json", {})
        self.assertEqual(quota.line(db.quota(0), 0, [dict(at=now - 6000, every=5, error=None, data=None)])[1], None)  # The hub was closed.

    def test_claude_status_line(self):
        env = dict(os.environ, AI_HUB_LOCAL=str(config.LOCAL))
        script, later = str(ROOT / "adapters/quota_claude.py"), int(time.time()) + 3600
        data = dict(model=dict(display_name="Claude"), session_id="private", rate_limits=dict(five_hour=dict(used_percentage=30, resets_at=later), seven_day=dict(used_percentage=70, resets_at=1)))
        first = subprocess.run([sys.executable, script], env=env, capture_output=True, text=True)
        self.assertNotEqual(first.returncode, 0)
        line = subprocess.run([sys.executable, script, "--statusline"], env=env, input=json.dumps(data), capture_output=True, text=True)
        self.assertIn("5 hours: 70% left", line.stdout)
        self.assertNotIn("private", (config.LOCAL / "claude-usage.json").read_text("utf8"))
        rows, as_of = quota.parse(subprocess.run([sys.executable, script], env=env, capture_output=True, text=True).stdout)
        self.assertEqual([r["value"] for r in rows], [70, 100])
        self.assertTrue(as_of)


class NotifyTest(Case):
    def test_titles_stay_private_unless_asked(self):
        out = self.project / "out.txt"
        save = ["{python}", "-c", f"import sys;open({str(out)!r}+sys.argv[1],'wb').write(sys.stdin.buffer.read())"]
        config.write_json("notify.json", {"channels": [dict(name="a", command=save + ["a"], events=["done"]), dict(name="b", command=save + ["b"], include_title=True),
                                                       dict(name="c", command=save + ["c"], events=["failed"])]})
        notify.publish(notify.task_notice("done", "k", dict(members=["one"]), "Secret plan", {"one": "One"}, 1))
        end = time.monotonic() + 10
        while len(list(self.project.glob("out.txt*"))) < 2 or any(not p.stat().st_size for p in self.project.glob("out.txt*")):
            self.assertLess(time.monotonic(), end)
            time.sleep(.05)
        self.assertNotIn("Secret", (self.project / "out.txta").read_text("utf8"))
        self.assertIn("Secret plan", (self.project / "out.txtb").read_text("utf8"))
        self.assertFalse((self.project / "out.txtc").exists())

    def test_webhook_addresses_belong_in_env(self):
        config.write_json("notify.json", {"channels": [dict(name="a", command=["curl", "https://hooks.slack.com/services/T0/B0/x"])]})
        with self.assertRaisesRegex(config.ConfigError, "local/.env"):
            notify.channels()


class PopupTest(Case):
    def setUp(self):
        super().setUp()
        popup.looks.clear()
        self.addCleanup(popup.looks.clear)

    def offer(self, event="done", title="Secret plan", url="http://127.0.0.1:1/#0123456789ab"):
        return popup.offer(dict(event=event, text="One finished a task", url=url), title)

    def test_off_until_the_user_wants_them(self):
        self.assertIsNone(self.offer())
        config.save_settings({"popup": True, "popup_events": ["done", "quota_low"]})
        self.assertEqual(self.offer(), ("0123456789ab", "One finished a task", popup.second_line()))
        self.assertIsNone(self.offer("failed"))
        config.save_settings({"popup_title": True})
        for safe in (True, False):  # Where other accounts could read the title, it isn't shown.
            with mock.patch.object(popup, "titles", return_value=safe):
                self.assertEqual("Secret plan" in self.offer(), safe)

    def test_none_while_the_user_looks_at_the_hub(self):
        config.save_settings({"popup": True})
        popup.looking("a", 2, True)
        popup.looking("a", 1, False)  # An older report that arrives late changes nothing.
        self.assertIsNone(self.offer())
        self.assertEqual(self.offer("quota_low", None, "http://127.0.0.1:1/#usage")[0], "usage")
        popup.looking("b", 1, False)  # Another window
        self.assertIsNone(self.offer())
        popup.looking("a", 3, False)
        self.assertTrue(self.offer())

    def test_chat_apps_and_popups_do_not_change_each_other(self):
        row = dict(name="chat", command=["x"], env=["A_URL"], events=["failed"])
        config.write_json("notify.json", {"channels": [row]})
        with mock.patch.object(popup, "problem", return_value=None):
            popup.change(dict(on=True, events=dict(done=False)))
        self.assertEqual(notify.everyone(), [row])
        self.assertTrue(notify.change("chat", dict(on=False, title=True)))
        self.assertEqual(notify.everyone(), [dict(row, enabled=False, include_title=True)])
        self.assertEqual(notify.channels(), [])
        self.assertEqual((popup.view()["on"], popup.view()["events"], popup.view()["title"]), (True, ["needs_you", "failed", "quota_low"], False))
        self.assertFalse(notify.change("other", dict(on=True)))
        for wrong in (dict(on="yes"), dict(title=1), dict(events=["done"]), dict(events=dict(lunch=True)), dict(events=dict(done=1)), dict(events=None)):
            for change in (popup.change, lambda data: notify.change("chat", data)):
                with self.assertRaises(config.ConfigError), mock.patch.object(popup, "problem", return_value=None):
                    change(wrong)

    def test_quick_choices_all_count(self):
        config.write_json("notify.json", {"channels": [dict(name="chat", command=["x"])]})
        jobs = [threading.Thread(target=change, args=(dict(events={e: False}),)) for e in config.EVENTS[:3]
                for change in (popup.change, lambda data: notify.change("chat", data))]
        for job in jobs:
            job.start()
        for job in jobs:
            job.join(10)
        self.assertEqual(popup.view()["events"], ["quota_low"])
        self.assertEqual(notify.everyone()[0]["events"], ["quota_low"])

    def test_two_chat_apps_with_one_name(self):
        rows = [dict(name="chat", command=["x"], enabled=1), dict(name="chat", command=["y"])]  # Both worked before the page could change them.
        config.write_json("notify.json", {"channels": rows})
        self.assertEqual(notify.channels(), rows)
        for action in (lambda: notify.one("chat"), lambda: notify.change("chat", dict(title=True))):
            with self.assertRaisesRegex(config.ConfigError, "same name"):
                action()
        self.assertEqual(notify.everyone(), rows)

    def test_keys_in_a_title_are_hidden(self):
        config.save_settings({"popup": True, "popup_title": True})
        config.write_json("notify.json", {"channels": [dict(name="chat", command=["x"], include_title=True)]})
        key, sent = "sk-" + "b" * 30, []
        with mock.patch.object(notify, "start", lambda what, *args: sent.append(args)), mock.patch.object(popup, "titles", return_value=True):
            notify.publish(notify.task_notice("done", "k", dict(members=["one"]), f"Try {key}", {}, 1))
        self.assertEqual(len(sent), 2)
        self.assertNotIn(key, str(sent))
        self.assertEqual(str(sent).count("Try "), 2)

    def test_a_notice_on_its_way_is_known(self):
        go = threading.Event()
        notify.start(go.wait, 10)
        self.assertTrue(notify.busy())
        go.set()
        end = time.monotonic() + 5
        while notify.busy():
            self.assertLess(time.monotonic(), end)
            time.sleep(.01)

    def test_closing_waits_for_the_last_notice(self):
        busy, order = [True, True, False, False, True, False, False], []  # A new task starts just before it would close.
        made = mock.Mock()
        made.hub.engine.busy.side_effect = lambda: order.append("look") or busy.pop(0)
        made.shutdown.side_effect = lambda: order.append("close")
        with mock.patch.object(window, "wait_until_closed"), mock.patch.object(window, "is_open", return_value=False), \
                mock.patch.object(notify, "busy", side_effect=[True, False, False, False]), mock.patch.object(popup, "fresh", return_value=False), mock.patch.object(hub.time, "sleep"):
            hub.follow(made)
        self.assertEqual(order[-1], "close")
        self.assertEqual((busy, order.count("close")), ([], 1))

    def test_apple_script_keeps_the_text_in_quotes(self):
        self.assertEqual(popup.script('a "b" \\', "x\ny"), 'display notification "x y" with title "a \\"b\\" \\\\"')

    @unittest.skipUnless(os.name == "nt", "Windows only")
    def test_a_click_reaches_the_listener_and_nothing_is_kept(self):
        hits = []
        one = toast.Listener(lambda: hits.append(1))
        for name in ("clicked", "unknown", "agile"):
            toast.ask(one.pointer, name)
        with self.assertRaises(OSError):
            toast.ask(one.pointer, "xml")
        toast.call(one.pointer, 3, None, None)
        self.assertEqual((hits, one.count), ([1], 3))
        for _ in range(3):
            toast.release(one.pointer)
        with mock.patch.object(toast, "LISTENERS", [one, toast.Listener(None)]) as rows:
            toast.forget()
            self.assertNotIn(one, rows)

    def test_windows_learns_the_name_first(self):
        """Without this entry Windows accepts a pop-up and shows nothing. Its own service writes it, because a Python
        from the Microsoft Store would write to a private copy."""
        self.assertNotIn(" ", toast.APP)
        winreg = mock.MagicMock()
        with mock.patch.dict(sys.modules, winreg=winreg), mock.patch.dict(os.environ, PSModulePath="x"), mock.patch.object(toast.subprocess, "run") as run:
            toast.register()
            env = run.call_args.kwargs["env"]
            self.assertEqual((env["HUB_KEY"], env["HUB_NAME"]), ("Software\\Classes\\AppUserModelId\\" + toast.APP, "AI Collaborator"))
            self.assertTrue(Path(env["HUB_ICON"]).is_file())
            self.assertNotIn("PSMODULEPATH", {k.upper() for k in env})
            self.assertFalse(winreg.CreateKey.called)
            run.side_effect = toast.subprocess.TimeoutExpired("powershell", 10)
            toast.register()  # The service doesn't work here, so the hub writes it itself.
        self.assertEqual(winreg.CreateKey.call_args.args[1], toast.PLACE)
        self.assertEqual({c.args[1]: c.args[4] for c in winreg.SetValueEx.call_args_list}["DisplayName"], "AI Collaborator")

    def test_an_old_helper_leaves_the_new_one_alone(self):
        helper = popup.Helper()
        old, new = mock.Mock(stdout=io.StringIO("")), mock.Mock()
        helper.waiting = {n: dict(process=p, told=threading.Event()) for n, p in ((1, old), (2, new))}
        helper.listen(old)
        self.assertEqual([r["told"].is_set() for r in helper.waiting.values()], [True, False])

    def test_a_click_that_fails_does_not_end_the_helper(self):
        helper, seen = popup.Helper(), []
        process = mock.Mock(stdout=io.StringIO('{"id":1,"clicked":true,"raised":true}\n' * 2))
        helper.waiting = {1: dict(key="k", process=process, told=threading.Event())}

        def fails(*args):
            seen.append(args)
            raise OSError
        with mock.patch.object(popup, "clicked", fails):
            helper.listen(process)
        self.assertEqual(len(seen), 2)

    def test_text_cannot_change_the_layout(self):
        from xml.dom import minidom
        page = minidom.parseString(toast.layout(dict(title="<a> & 'b'", text="</text><actions/>", image="file:///C:/it's/i.png")))
        self.assertEqual([t.firstChild.data for t in page.getElementsByTagName("text")], ["<a> & 'b'", "</text><actions/>"])
        self.assertFalse(page.getElementsByTagName("actions"))

    def test_the_helper_reports_errors_and_clicks(self):
        fake = self.project / "fake.py"
        fake.write_text("""import json,sys
for line in sys.stdin:
    row=json.loads(line)
    if row["title"]=="silent":continue
    print(json.dumps(dict(id=row["id"],error="no" if row["title"]=="bad" else None)),flush=True)
    if row["title"]=="click":print(json.dumps(dict(id=row["id"],clicked=True,raised=False)),flush=True)
    if row["title"]=="end":break
""", "utf8")
        seen, helper = queue.Queue(), popup.Helper()
        with mock.patch.object(popup, "HELPER", fake), mock.patch.object(popup, "clicked", lambda *a: seen.put(a)):
            self.assertEqual(helper.show("a", "bad", "x"), "no")
            self.assertIsNone(helper.show("b", "click", "x"))
            self.assertEqual(seen.get(timeout=10), ("b", False))
            old = helper.process
            self.assertIsNone(helper.show("c", "end", "x"))
            old.wait(10)
            with mock.patch.object(popup, "SLOW", 1.5):
                self.assertTrue(helper.show("e", "silent", "x"))  # It hangs, so it is ended.
            self.assertIsNone(helper.show("d", "again", "x"))  # It starts again if it has ended.
            old = helper.process
            old.stdin.close()  # It ends at the very moment the next one arrives.
            self.assertIsNone(helper.show("f", "again", "x"))
            self.assertIsNot(helper.process, old)
            last = helper.process
            helper.close()
            last.wait(10)
            self.assertIsNone(helper.process)

    def test_a_question_is_told_at_once_and_only_once(self):
        config.write_json("notify.json", {"channels": [dict(name="chat", command=["x"]), dict(name="off", command=["x"], events=["done"])]})
        config.save_settings({"popup": True})
        sent, told = [], set()
        notice = lambda: notify.task_notice("needs_you", "0123456789ab", dict(members=["one"]), "t", {}, 1)
        with mock.patch.object(notify, "start", lambda what, *args: sent.append("popup" if what is popup.show else args[0]["name"])):
            with mock.patch.object(popup, "watched", return_value=True):
                self.assertTrue(notify.publish(notice(), told))
            self.assertEqual(sent, ["chat"])
            self.assertTrue(notify.publish(notice(), told))  # The task pauses later. By now the user has left the page.
            self.assertFalse(notify.publish(notice(), told))
        self.assertEqual(sent, ["chat", "popup"])

    def test_the_hub_waits_for_a_click_on_its_last_popup(self):
        with mock.patch.object(popup.os, "name", "nt"), mock.patch.dict(popup.last, shown=time.monotonic()):
            self.assertTrue(popup.fresh())
            popup.last["shown"] -= popup.STAY
            self.assertFalse(popup.fresh())

    def test_wrong_entries_for_chat_apps(self):
        for wrong in (dict(enabled="false"), dict(include_title="yes"), dict(events=[{"done": True}]), dict(events="done")):
            config.write_json("notify.json", {"channels": [dict(dict(name="chat", command=["x"]), **wrong)]})
            self.assertRaises(config.ConfigError, notify.channels)
        for address in ("https://discord.com/api/webhooks/1/abc", "https://qyapi.weixin.qq.com/cgi-bin/webhook/send?key=1-2", "https://oapi.dingtalk.com/robot/send?access_token=1",
                        "https://open.feishu.cn/open-apis/bot/v2/hook/1", "https://api.telegram.org/bot123456789:" + "A" * 35 + "/sendMessage"):
            config.write_json("notify.json", {"channels": [dict(name="chat", command=["curl", address])]})
            with self.assertRaisesRegex(config.ConfigError, "local/.env"):
                notify.channels()
        self.assertEqual(config.redact("At 12:30 see https://discord.com/channels/1"), "At 12:30 see https://discord.com/channels/1")

    def test_other_systems_say_why_nothing_appeared(self):
        done = mock.Mock(returncode=1, stderr=b"No notification service\n", stdout=b"")
        with mock.patch.object(popup, "problem", return_value=None), mock.patch.object(popup.os, "name", "posix"), \
                mock.patch.object(popup.subprocess, "run", return_value=done), mock.patch.dict(popup.last):
            self.assertEqual(popup.show("k", "a", "b"), "The pop-up did not appear\nNo notification service")


class PortTest(Case):
    def test_a_port_that_another_program_has(self):
        with socket.socket() as other:
            other.bind(("127.0.0.1", 0))
            other.listen()
            port = other.getsockname()[1]
            self.assertRaises(OSError, hub.open_server, port, True)  # The user named this port.
            first = hub.open_server(port)
            try:
                self.assertTrue(port < first.server_port < port + 20)
                self.assertEqual(json.loads((config.LOCAL / "run.json").read_text("utf8"))["port"], first.server_port)
                self.assertRaises(lock.Busy, hub.open_server, port)  # Never a second hub with the same data.
            finally:
                first.close()

    def test_a_hub_that_runs_already_keeps_its_port(self):
        with mock.patch("core.server.Server", side_effect=server.PortTaken) as tried, mock.patch.object(hub.access, "find", return_value=("x", "y")):
            self.assertRaises(OSError, hub.open_server, 9000)
        self.assertEqual(tried.call_count, 1)


class ServerTest(Case):
    def setUp(self):
        super().setUp()
        self.server = server.Server(0)
        self.port = self.server.server_port
        threading.Thread(target=self.server.serve_forever, daemon=True).start()
        self.addCleanup(self.server.close)
        self.addCleanup(self.server.shutdown)

    def call(self, method, path, body=None, **headers):
        web = http.client.HTTPConnection("127.0.0.1", self.port, timeout=20)
        send = {"X-AI-Hub": self.server.access.key, **{k.replace("_", "-"): v for k, v in headers.items()}}
        web.request(method, path, None if body is None else json.dumps(body), {k: v for k, v in send.items() if v is not None})
        reply = web.getresponse()
        data = reply.read()
        web.close()
        return reply.status, data, reply.headers

    def test_notification_settings(self):
        config.write_json("notify.json", {"channels": [dict(name="chat", command=["x"])]})
        with mock.patch.object(popup, "problem", return_value=None):
            self.assertEqual(self.call("POST", "/api/popup", dict(on=True))[0], 200)
        self.assertEqual(self.call("POST", "/api/notify/set", dict(name="chat", events=dict(failed=False)))[0], 200)
        for path, body in (("popup", {}), ("popup", dict(name="x")), ("popup", dict(on=1)), ("notify/set", dict(name="chat")), ("notify/set", dict(name="chat", command=["y"]))):
            self.assertIn(self.call("POST", "/api/" + path, body)[0], (400, 409), (path, body))
        self.assertEqual(self.call("POST", "/api/notify/set", dict(name="other", on=True))[0], 404)
        state = lambda: json.loads(self.call("GET", "/api/state")[1])
        look = lambda **data: self.call("POST", "/api/looking", dict(dict(page="p", n=1, now=True), **data))[0]
        self.server.hub.popup_clicked("0123456789ab", True)
        self.server.hub.popup_clicked("usage", True)
        self.assertEqual((state()["goto"], state()["popup"]["on"], state()["channels"][0]["events"]), (dict(id=2, to="usage"), True, ["done", "needs_you", "quota_low"]))
        self.assertEqual(look(went=1), 200)
        self.assertEqual(state()["goto"]["to"], "usage")  # It waits until the page in front has followed this click.
        self.assertEqual(look(n=2, went=2), 200)
        self.assertIsNone(state()["goto"])
        self.assertTrue(popup.watched())
        self.assertEqual([look(page=5), look(n="3"), look(now="yes")], [400] * 3)

    def test_other_sites_are_refused(self):
        for key in (None, "", "1", "x" * 43):
            self.assertEqual(self.call("GET", "/api/state", X_AI_Hub=key)[0], 401)
            self.assertEqual(self.call("POST", "/api/ticket", {}, X_AI_Hub=key)[0], 401)
        self.assertEqual(self.call("GET", "/api/state", Host="evil.example")[0], 403)
        self.assertEqual(self.call("GET", "/", Host=f"evil.example:{self.port}")[0], 403)
        self.assertEqual(self.call("POST", "/api/tasks", {}, Origin="https://evil.example")[0], 403)
        self.assertEqual(self.call("OPTIONS", "/api/state")[0], 501)
        for path in ("/../hub.py", "/local/members.json", "/%2e%2e/local/.env", "/core/server.py"):
            self.assertEqual(self.call("GET", path)[0], 404, path)
        self.assertIn("default-src 'none'", self.call("GET", "/")[2]["Content-Security-Policy"])

    def test_the_page_gets_all_its_files_and_knows_about_memory(self):
        page = self.call("GET", "/")[1].decode("utf8")
        for name in re.findall(r'(?:src|href)="/?([\w.]+\.(?:js|css|svg))"', page):
            self.assertEqual(self.call("GET", "/" + name)[0], 200, name)
        for name in ("work.js", "track.js", "start.js"):
            self.assertIn(name, page)
        state = lambda: json.loads(self.call("GET", "/api/state")[1])["memory"]
        self.assertFalse(state())
        self.assertEqual(self.call("POST", "/api/memory", dict(value=dict(on=True, text="Short answers"), after=0))[0], 200)
        self.assertTrue(state())

    def test_a_ticket_opens_the_page_once(self):
        ticket = json.loads(self.call("POST", "/api/ticket", {})[1])["ticket"]
        self.assertEqual(self.call("POST", "/api/open", dict(ticket="wrong"), X_AI_Hub=None)[0], 401)
        self.assertEqual(self.call("POST", "/api/open", dict(ticket=ticket), X_AI_Hub=None, Origin="https://evil.example")[0], 403)
        status, body, _ = self.call("POST", "/api/open", dict(ticket=ticket), X_AI_Hub=None)
        self.assertEqual((status, json.loads(body)["key"]), (200, self.server.access.key))
        self.assertEqual(self.call("POST", "/api/open", dict(ticket=ticket), X_AI_Hub=None)[0], 401)
        self.server.access.tickets["old"] = time.monotonic() - 1
        self.assertIsNone(self.server.access.redeem("old"))

    def test_the_memory_command_asks_a_running_hub(self):
        """What the user turned off stays off."""
        self.server.hub.store.add_note(engine.ALL, "memory", "user", notes.check("memory", dict(on=False, text="old")))
        with mock.patch("sys.argv", ["hub.py", "memory", "new"]), mock.patch.object(hub, "show") as shown, mock.patch.dict(os.environ):
            os.environ.pop("AI_HUB_TASK", None)
            hub.main()
        self.assertEqual(shown.call_args[0][0], dict(sent_with_every_task=False, text="new", limit=2000))
        self.assertEqual(self.server.hub.note(engine.ALL, "memory")["value"], dict(on=False, text="new"))

    def test_commands_find_only_the_real_hub(self):
        self.assertEqual(access.find(), (f"http://127.0.0.1:{self.port}", self.server.access.key))
        run = json.loads((config.LOCAL / "run.json").read_text("utf8"))
        config.write_json("run.json", dict(run, key="another"))
        self.assertIsNone(access.find())

    def test_lock_check_work(self):
        self.members(cli("one", env={"PRIVATE": "value"}))
        state = json.loads(self.call("GET", "/api/state")[1])
        self.assertFalse(state["unlocked"])
        self.assertNotIn("PRIVATE", json.dumps(state))
        self.assertEqual(self.call("POST", "/api/tasks", dict(text="x", members=["one"]))[0], 423)
        self.assertTrue(json.loads(self.call("POST", "/api/check", {})[1])["one"]["passed"])
        status, body, _ = self.call("POST", "/api/tasks", dict(text="x", members=["one"]))
        self.assertEqual(status, 201)
        path = "/api/tasks/" + json.loads(body)["id"]
        end = time.monotonic() + 20
        while (task := json.loads(self.call("GET", path)[1]))["status"] == "running":
            self.assertLess(time.monotonic(), end)
            time.sleep(.05)
        self.assertEqual(task["status"], "done")
        self.assertEqual(self.call("POST", path + "/delete", {})[0], 200)
        self.assertEqual(self.call("GET", path)[0], 404)

    def test_bad_requests(self):
        self.connect(cli("one"))
        for body in ([1], dict(text="x"), dict(text="", members=["one"]), dict(text="x", members="one"), dict(text="x", members=["one"], rounds="2"),
                     dict(text="x", members=["one"], models={"one": "other"}), dict(text="x", members=["nope"]), dict(text="x", members=["one"], mode="boom")):
            self.assertIn(self.call("POST", "/api/tasks", body)[0], (400, 423), body)
        self.assertEqual(self.call("GET", "/api/nothing")[0], 404)

    def test_models_notes_and_usage(self):
        self.connect(cli("one", "notes", command=["{python}", FAKE, "{access}", "-", "{model}"]))
        config.write_json("models.json", dict(found=dict(one=dict(models={"": dict(name="", efforts=["low"]), "big": dict(name="Big", efforts=["high"])}))))
        ask = lambda path, body=None: (lambda r: (r[0], json.loads(r[1])))(self.call("GET" if body is None else "POST", path, body))  # noqa: E731
        self.assertEqual(ask("/api/models/choose", dict(member="one", model="big", effort="low"))[0], 400)
        self.assertEqual(ask("/api/models/choose", dict(member="one", model="", effort="low"))[1]["default"], ["", "low"])
        self.assertEqual(ask("/api/models/choose", dict(member="one", picked=["x"]))[0], 400)
        self.assertEqual([x["id"] for x in ask("/api/models/choose", dict(member="one", picked=[]))[1]["choices"]], [""])
        self.assertEqual(ask("/api/models/refresh", dict(kind="cli"))[0], 404)  # The test assistant is no known program.
        status, memory = ask("/api/memory", dict(value=dict(on=True, text="Short answers"), after=0))
        self.assertEqual((status, memory["value"]["text"], len(memory["versions"])), (200, "Short answers", 1))
        self.assertEqual(ask("/api/memory", dict(value=dict(on=True, text="x"), after=0))[0], 409)
        path = "/api/tasks/" + ask("/api/tasks", dict(text="x", members=["one"]))[1]["id"]
        end = time.monotonic() + 20
        while (task := ask(path)[1])["status"] == "running":
            self.assertLess(time.monotonic(), end)
            time.sleep(.05)
        self.assertEqual((task["notes"], task["changes"]), (dict(card=True, facts=True), None))
        card = ask(path + "/notes")[1]["card"]
        self.assertEqual(ask(path + "/notes", dict(kind="card", value="mine", after=card["id"]))[1]["value"], "mine")
        self.assertEqual(ask(path + "/changes")[0], 404)
        self.assertEqual(ask("/api/flows", dict(name="A", steps=[dict(who="one", task="x")]))[1][0]["name"], "A")
        self.assertEqual(ask("/api/flows/delete", dict(name="A"))[1], [])
        now = time.time()
        self.assertEqual(ask(f"/api/quota?from={now - 100}&to={now}")[1]["coverage"]["count"], 0)
        for bad in ("from=x&to=1", "from=5&to=1", "from=0&to=99999999", "from=nan&to=nan", "from=1&to=inf"):
            self.assertEqual(ask("/api/quota?" + bad)[0], 400, bad)
        self.assertEqual(ask("/api/quota/settings", dict(quota_auto=False))[1]["quota_auto"], False)
        self.assertEqual(ask("/api/quota/settings", dict(quota_minutes=1))[0], 409)
        self.assertEqual(ask("/api/quota/settings", dict(port=9000))[0], 400)
        self.assertIn("time,source", ask(f"/api/quota.csv?from={now - 100}&to={now}")[1]["csv"])


class DesktopCopies(unittest.TestCase):
    def test_newest_copy_is_used_and_a_path_is_taken_as_it_is(self):
        with tempfile.TemporaryDirectory() as folder, mock.patch.object(Path, "home", return_value=Path(folder)), \
                mock.patch.object(config.shutil, "which", return_value=None):
            for age, version in ((200, "2.1.9"), (100, "2.1.10")):
                exe = Path(folder, "AppData/Roaming/Claude/claude-code", version, "claude.exe")
                exe.parent.mkdir(parents=True)
                exe.write_bytes(b"")
                os.utime(exe, (time.time() - age,) * 2)
            if os.name == "nt":
                self.assertIn("2.1.10", config.program("claude"))
            self.assertIsNone(config.program(str(Path(folder, "claude"))))
            self.assertIsNone(config.program("no-such-tool"))


class ScriptsTest(Case):
    def test_usage_scripts_start_and_fail_politely(self):
        for script, args in (("quota_codex.py", ["no-such-program"]), ("quota_agy.py", ["no-such-program"]), ("quota_claude.py", [])):
            done = subprocess.run([sys.executable, str(config.ROOT / "adapters" / script), *args], input=b"", capture_output=True, timeout=30,
                                  env=dict(os.environ, AI_HUB_LOCAL=str(config.LOCAL)))
            self.assertNotEqual(done.returncode, 0)
            self.assertNotIn(b"Traceback", done.stderr)

    def test_a_declined_reading_is_not_asked_for_again(self):
        self.members(cli("one"), cli("two", quota={"skip": True}))
        todo = " ".join(x for x in hub.status()["still_to_do"] if "usage" in x)
        self.assertIn("of one.", todo)
        self.assertNotIn("two", todo)
        for bad in ({"skip": False}, {"skip": True, "unsupported": "x"}, {}):
            with self.assertRaises(config.ConfigError):
                config.member(cli("one", quota=bad))

    def test_keys_are_found_by_name_and_never_shown(self):
        (config.LOCAL / ".env").write_text("HERE_KEY=very-private\nEMPTY_KEY=\n", "utf8")
        env = dict(os.environ, AI_HUB_LOCAL=str(config.LOCAL), OTHER_KEY="also-private")
        run = lambda *names: subprocess.run([sys.executable, str(config.ROOT / "hub.py"), "key", *names], env=env, capture_output=True, text=True, timeout=30)
        done = run("HERE_KEY", "EMPTY_KEY", "OTHER_KEY", "NO_SUCH_KEY_X")
        self.assertEqual(done.stdout.splitlines(), ["HERE_KEY: set in local/.env", "EMPTY_KEY: empty in local/.env", "OTHER_KEY: set on this computer", "NO_SUCH_KEY_X: not set"])
        self.assertNotEqual(run("sk-" + "a" * 40).returncode, 0)
        api = dict(id="a", kind="api", style="openai-chat", base_url="https://api.example.com/v1", models=["m"], key_env="NO_SUCH_KEY_X", quota={"skip": True})
        self.members(api)
        self.assertIn("NO_SUCH_KEY_X: not set", " ".join(hub.status()["still_to_do"]))
        self.members(dict(api, key_env="HERE_KEY"))
        self.assertNotIn(".env", " ".join(hub.status()["still_to_do"]))
        self.assertNotIn("very-private", json.dumps(hub.status()))

    def test_memory_from_the_command_line(self):
        env = {k: v for k, v in dict(os.environ, AI_HUB_LOCAL=str(config.LOCAL)).items() if k != "AI_HUB_TASK"}

        def run(*words, **more):
            return subprocess.run([sys.executable, str(config.ROOT / "hub.py"), "memory", *words], env=dict(env, **more.pop("env", {})),
                                  capture_output=True, encoding="utf8", timeout=30, **more)
        self.assertEqual(json.loads(run().stdout), dict(sent_with_every_task=True, text="", limit=2000))
        self.assertEqual(json.loads(run("回答要短").stdout)["text"], "回答要短")
        self.assertEqual(json.loads(run("-", input="Answer in English.\nKeep it short.\n").stdout)["text"], "Answer in English.\nKeep it short.")
        for words, more in ((("x",), dict(env={"AI_HUB_TASK": "1"})), (("sk-" + "a1" * 20,), {}), (("x" * 2001,), {})):
            self.assertNotEqual(run(*words, **more).returncode, 0)
        db = store.Store()
        self.addCleanup(db.close)
        self.assertEqual([notes.load(x, "memory")["text"] for x in db.notes(engine.ALL, "memory")], ["Answer in English.\nKeep it short.", "回答要短"])

    def test_antigravity_scripts_read_its_output(self):
        sys.path.insert(0, str(config.ROOT / "adapters"))
        self.addCleanup(sys.path.remove, str(config.ROOT / "adapters"))
        import ask_agy
        import quota_agy
        events = ['warning', '{"event": "init"}', '{"event": "result", "result": {"status": "SUCCESS", "response": "hi"}}']
        self.assertEqual(ask_agy.answer(events)["response"], "hi")
        self.assertEqual(ask_agy.answer(["nothing"]), {})
        rows = [dict(window="weekly", remaining_fraction=.4733, reset_time="2026-12-28T01:33:19Z"), dict(window="5h", remaining_fraction=1)]
        made = quota_agy.windows(dict(command=dict(data=dict(groups=[dict(name="Gemini Models", buckets=rows)]))))
        self.assertEqual([(r["name"], r["value"]) for r in quota.parse(json.dumps(dict(windows=made)))[0]], [("Gemini: 7 days", 47.3), ("Gemini: 5 hours", 100)])

    def test_window_is_open_while_the_browser_holds_its_lock(self):
        folder = config.LOCAL / "window"
        folder.mkdir(parents=True)
        self.assertFalse(window.is_open())
        if os.name == "nt":
            (folder / "lockfile").write_bytes(b"")
        else:
            (folder / "SingletonLock").symlink_to(f"host-{os.getpid()}")
        self.assertTrue(window.is_open())

    def test_the_window_forgets_task_titles(self):
        """The browser's history would keep the titles of deleted tasks. Sizes and settings of the window stay."""
        profile = Path(tempfile.mkdtemp(dir=config.LOCAL))
        (profile / "Default/Sessions").mkdir(parents=True)
        for name in ("History", "Sessions/Session_1", "Preferences"):
            (profile / "Default" / name).write_text("title")
        window.forget_history(profile)
        window.forget_history(profile)  # Nothing left to remove is fine.
        self.assertEqual([p.name for p in (profile / "Default").rglob("*") if p.is_file()], ["Preferences"])


class WorkCase(Case):
    def engine(self):
        kept = store.Store()
        self.addCleanup(kept.close)
        made = engine.Engine(kept)
        self.addCleanup(made.close)
        return made

    def finish(self, made, key):
        end = time.monotonic() + 20
        while key in made.running:
            self.assertLess(time.monotonic(), end)
            time.sleep(.02)
        return made.store.task(key)


class ReleaseTest(WorkCase):
    """Problems found in the review before the first release."""
    def test_readme_identifies_the_test_release_in_each_language(self):
        readme = (ROOT / "README.md").read_text("utf8")
        for language, label in (("English", "test version"), ("简体中文", "测试版"),
                                ("한국어", "테스트 버전"), ("日本語", "テスト版")):
            with self.subTest(language=language):
                section = readme.split("## " + language + "\n", 1)[1].split("\n## ", 1)[0]
                self.assertTrue(any("0.1.2" in line and label in line for line in section.splitlines()))

    @unittest.skipUnless(shutil.which("node"), "needs Node.js")
    def test_page(self):
        done = subprocess.run([shutil.which("node"), str(ROOT / "tests" / "page_checks.cjs")], capture_output=True, timeout=60)
        self.assertEqual(done.returncode, 0, done.stdout.decode("utf8", "replace") + done.stderr.decode("utf8", "replace"))

    def test_one_hub_for_one_private_folder(self):
        first = server.Server(0)
        try:
            with self.assertRaises(lock.Busy):
                server.Server(0)
        finally:
            first.close()
        server.Server(0).close()

    def test_a_reply_saves_its_setup_and_edit_stays_with_one_assistant(self):
        self.connect(cli("one", access={"read": [], "edit": []}), cli("two", access={"read": [], "edit": []}))
        made = self.engine()
        key = made.create(dict(text="x", members=["one"], folder=str(self.project), edit=True))
        self.assertTrue(self.finish(made, key)["setup"]["edit"])
        made.reply(key, dict(text="y", members=["two"]))
        setup = self.finish(made, key)["setup"]
        self.assertEqual((setup["members"], setup["edit"]), (["two"], False))

    def test_a_turn_is_saved_completely_or_not_at_all(self):
        kept = self.engine().store
        self.assertIsNone(kept.begin("b" * 12, {}, "x"))
        self.assertEqual(kept.messages("b" * 12), [])
        kept.begin("a" * 12, {}, "x", "t")
        kept.set_task("a" * 12, "done")
        kept.db.execute("create trigger full before insert on messages begin select raise(abort, 'disk full'); end")
        with self.assertRaises(sqlite3.Error):
            kept.begin("a" * 12, {}, "y")
        self.assertEqual(kept.task("a" * 12)["status"], "done")

    def test_a_late_answer_changes_nothing(self):
        kept = self.engine().store
        kept.begin("a" * 12, {}, "x", "t")
        row = kept.add_message("a" * 12, 1, "one", "answer")
        kept.interrupted()
        kept.end_message(row, "done", "late")
        self.assertEqual(kept.messages("a" * 12)[-1]["status"], "failed")

    def test_search_reaches_old_tasks(self):
        kept = self.engine().store
        for i in range(301):
            kept.begin(f"{i:012x}", {}, "x", f"Task number {i}.")
        self.assertEqual(len(kept.tasks()), 300)
        self.assertEqual([t["title"] for t in kept.tasks("NUMBER 0.")], ["Task number 0."])

    def test_programs_get_only_the_keys_named_for_them(self):
        (config.LOCAL / ".env").write_text("HOOK_ONE=from-file\nAPI_ONE=mine\n", "utf8")
        config.write_json("members.json", {"members": [dict(id="a", kind="api", key_env="API_TWO")]})
        with mock.patch.dict(os.environ, {"API_ONE": "older", "API_TWO": "x", "UNRELATED": "stays"}):
            self.assertEqual(config.secret("API_ONE"), "mine")
            env = config.child_environment(["HOOK_ONE"])
        self.assertEqual(env["HOOK_ONE"], "from-file")
        self.assertEqual(env["UNRELATED"], "stays")
        self.assertNotIn("API_ONE", env)
        self.assertNotIn("API_TWO", env)

    def test_nothing_goes_on_after_the_program_ended(self):
        beat = self.project / "beat"
        child = f"import time\nfor i in range(200):\n    open({str(beat)!r}, 'a').write('x')\n    time.sleep(.05)"
        parent = f"import subprocess, sys, time\nsubprocess.Popen([sys.executable, '-c', {child!r}], stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)\ntime.sleep(1)\nprint('ok')"
        code, out, _ = runner.execute([sys.executable, "-c", parent], str(self.project), dict(os.environ), timeout=20)
        self.assertEqual((code, out.strip()), (0, b"ok"))
        time.sleep(.3)
        size = beat.stat().st_size
        self.assertGreater(size, 0)
        time.sleep(.6)
        self.assertEqual(beat.stat().st_size, size)

    def test_api_has_one_deadline(self):
        with mock.patch.object(runner, "call_api", side_effect=lambda *a: time.sleep(3)):
            began = time.monotonic()
            with self.assertRaisesRegex(runner.RunError, "No answer after"):
                runner.run(dict(id="a", name="A", kind="api", base_url="http://127.0.0.1", models=["m"], timeout=900), "x", str(self.project), timeout=.3)
            self.assertLess(time.monotonic() - began, 2)

    def test_a_new_default_model_needs_a_new_check(self):
        row = dict(cli("one"), command=[*cli("one")["command"], "{model}"])
        marks = {config.fingerprint(config.member(dict(row, models=m))) for m in (["a", "b"], ["b", "a"])}
        self.assertEqual(len(marks), 2)
        self.assertEqual(config.member(dict(row, name="  "))["name"], "one")

    def test_approval_of_a_cut_answer_needs_the_user(self):
        self.connect(cli("one"), cli("two"))
        made = self.engine()
        answers = iter(["long " * 20000, "APPROVED"])
        with mock.patch.object(runner, "run", side_effect=lambda *a, **k: next(answers)):
            key = made.create(dict(text="x", mode="review", members=["one", "two"]))
            self.assertEqual(self.finish(made, key)["status"], "needs_you")


class SecondReviewTest(WorkCase):
    """Problems found in the second review."""
    def test_output_of_a_leftover_program_stays_out_of_the_answer(self):
        child = "import time; time.sleep(.3); print('noise', flush=True); time.sleep(9)"
        parent = f"import subprocess, sys; subprocess.Popen([sys.executable, '-c', {child!r}]); print('ok', flush=True)"
        began = time.monotonic()
        code, out, _ = runner.execute([sys.executable, "-c", parent], str(self.project), dict(os.environ), timeout=20)
        self.assertEqual((code, out.strip()), (0, b"ok"))
        self.assertLess(time.monotonic() - began, 3)

    @unittest.skipUnless(os.name == "nt", "only Windows ignores the case of variable names")
    def test_names_of_keys_ignore_case_on_windows(self):
        (config.LOCAL / ".env").write_text("some_api_key=mine\nEMPTY_ONE=\n", "utf8")
        member = config.member(dict(cli("one"), env_remove=["other_key"]))
        with mock.patch.dict(os.environ, {"SOME_API_KEY": "older", "OTHER_KEY": "x", "EMPTY_ONE": "older"}):
            self.assertNotIn("SOME_API_KEY", config.child_environment())
            self.assertNotIn("OTHER_KEY", runner.environment(member))
            self.assertEqual((config.secret("SOME_API_KEY"), config.secret("EMPTY_ONE")), ("mine", ""))

    def test_a_short_answer_after_a_long_one_can_be_approved(self):
        self.connect(cli("one"), cli("two"))
        made = self.engine()
        answers = iter(["long " * 20000, "CHANGES shorter", "short", "APPROVED"])
        with mock.patch.object(runner, "run", side_effect=lambda *a, **k: next(answers)):
            key = made.create(dict(text="x", mode="review", members=["one", "two"]))
            self.assertEqual(self.finish(made, key)["status"], "done")

    def test_keys_from_the_computer_are_hidden_in_errors(self):
        channel = dict(name="a", env=["SOME_HOOK"], command=[sys.executable, "-c", "import os, sys; sys.exit('no: ' + os.environ['SOME_HOOK'])"])
        config.write_json("notify.json", {"channels": [channel]})
        with mock.patch.dict(os.environ, {"SOME_HOOK": "https://example.com/hook/very-private"}):
            self.assertEqual(notify.send(channel, {}), "no: [hidden]")

    def test_saving_while_others_read(self):
        errors, stop = [], threading.Event()

        def read():
            while not stop.is_set():
                try:
                    config._json("unlock.json", {})
                except Exception as exc:
                    errors.append(exc)
        reader = threading.Thread(target=read)
        reader.start()
        try:
            for n in range(150):
                config.write_json("unlock.json", {"n": n})
        finally:
            stop.set()
            reader.join()
        self.assertEqual(errors, [])
        self.assertEqual([x.name for x in config.LOCAL.glob("*.tmp")], [])

    def test_a_window_opened_again_keeps_the_hub(self):
        looks = iter([True, False])
        made = mock.MagicMock()
        made.hub.engine.busy.return_value = False
        with mock.patch.object(window, "wait_until_closed") as waits, mock.patch.object(window, "is_open", side_effect=lambda: next(looks)):
            hub.follow(made)
        self.assertEqual((waits.call_count, made.shutdown.call_count), (2, 1))

    def test_the_link_is_private_where_others_can_see_arguments(self):
        with mock.patch.object(access.os, "name", "posix"), mock.patch.object(config, "private_folder"), \
                mock.patch.object(Path, "as_uri", lambda self: "file:///" + self.name):
            self.assertEqual(access.doorway("http://127.0.0.1:1/#open=abc"), "file:///open.html")
        self.assertIn("#open=abc", (config.LOCAL / "open.html").read_text("utf8"))
        made = access.Access(1)
        self.assertEqual(made.redeem(made.ticket()), made.key)
        self.assertFalse((config.LOCAL / "open.html").exists())

    def test_a_stopped_api_call_is_closed(self):
        closed = threading.Event()

        class Slow(BaseHTTPRequestHandler):
            def do_POST(self):
                self.rfile.read(int(self.headers["Content-Length"]))
                self.connection.settimeout(5)
                try:
                    if self.connection.recv(1) == b"":
                        closed.set()
                except OSError:
                    closed.set()

            def log_message(self, *args):
                pass
        web = HTTPServer(("127.0.0.1", 0), Slow)
        threading.Thread(target=web.serve_forever, daemon=True).start()
        self.addCleanup(web.server_close)
        self.addCleanup(web.shutdown)
        member = config.member(dict(id="a", kind="api", style="openai-chat", base_url=f"http://127.0.0.1:{web.server_port}/v1", models=["m"]))
        with self.assertRaises(runner.RunError):
            runner.run(member, "x", str(self.project), timeout=.4)
        self.assertTrue(closed.wait(3))


class ThirdReviewTest(EngineCase):
    """Problems found in the review of parallel work, workflows, notes and usage tracking."""
    def pack(self, *files, **more):
        code = lambda x: None if x is None else copies.base64.b64encode(x.encode()).decode()  # noqa: E731
        return dict(dict(folder=str(self.project), used={}, left=[], approved=True, stamp=1, failed=[], files=[
            dict(name=n, was=None if old is None else copies.digest(old.encode()), before=code(old), versions={k: code(v) for k, v in versions.items()}) for n, old, versions in files]), **more)

    def test_copies_leave_out_what_points_elsewhere(self):
        (self.project / ".git").write_text("gitdir: elsewhere", "utf8")
        (self.project / ".env").write_text("KEY=1", "utf8")
        (self.project / "sub").mkdir()
        (self.project / "sub" / ".GIT").mkdir()
        (self.project / "sub" / ".GIT" / "config").write_text("x", "utf8")
        (self.project / "ok.txt").write_text("ok", "utf8")
        os.link(self.project / ".env", self.project / "other.txt")
        if os.name == "nt":
            with open("\\\\?\\" + str(self.project / ".env."), "w") as file:
                file.write("odd")
            self.addCleanup(os.unlink, "\\\\?\\" + str(self.project / ".env."))
        files, left = copies.walk(self.project)
        self.assertEqual([name for name, _ in files], ["ok.txt"])
        self.assertIn("other.txt", left)

    @unittest.skipUnless(copies.ANY_CASE, "Names differ by case here")
    def test_one_file_with_two_spellings_is_one_choice(self):
        work = copies.Work(self.project, ["a", "b"])
        self.addCleanup(work.close)
        (work.people["a"] / "FILE.txt").write_text("a", "utf8")
        (work.people["b"] / "file.txt").write_text("b", "utf8")
        files = copies.view(work.changes(1, ["b"]))["files"]
        self.assertEqual((len(files), files[0]["collide"], [v["failed"] for v in files[0]["versions"]]), (1, True, [False, True]))

    def test_a_folder_can_become_a_file(self):
        (self.project / "x").mkdir()
        (self.project / "x" / "a.txt").write_text("a", "utf8")
        work = copies.Work(self.project, ["a", "b"])
        self.addCleanup(work.close)
        shutil.rmtree(work.people["a"] / "x")
        (work.people["a"] / "x").write_text("now a file", "utf8")
        self.assertEqual((work.together(work.changes(1)) / "x").read_text("utf8"), "now a file")

    def test_the_user_sees_every_change(self):
        rows = copies.view(self.pack(("a", "title\n", {"x": "title"}), ("b", "-- old\n", {"x": "++ new\n"}), ("c", "one\n", {"x": "one\r\n"})))["files"]
        self.assertEqual([r["versions"][0]["diff"] for r in rows], [copies.ENDINGS, "@@ -1 +1 @@\n--- old\n+++ new", copies.ENDINGS])

    def test_an_edit_during_writing_stays(self):
        for name in "ab":
            (self.project / name).write_text("old", "utf8")
        pack, real = self.pack(("a", "old", {"x": "new"}), ("b", "old", {"x": "new"})), copies.replace

        def replace(temp, path):
            real(temp, path)
            (self.project / "b").write_text("typed just now", "utf8")
        with mock.patch.object(copies, "replace", replace), self.assertRaisesRegex(runner.RunError, "just changed"):
            copies.use(pack, {"a": "x", "b": "x"})
        self.assertEqual(((self.project / "b").read_text("utf8"), pack["used"]), ("typed just now", {"a": "x"}))
        pack["used"] = {}  # As if the result couldn't be saved. A second try finds the file in place.
        self.assertEqual(copies.use(pack, {"a": "x"})["used"], {"a": "x"})

    def test_a_replaced_folder_gets_nothing(self):
        pack = self.pack(("a", None, {"x": "new"}), root=copies.same(self.project))
        self.project.rename(self.project.with_name("moved"))
        self.project.mkdir()
        with self.assertRaises(runner.RunError):
            copies.use(pack, {"a": "x"})
        self.assertEqual(list(self.project.iterdir()), [])

    @unittest.skipUnless(os.name == "nt", "Only Windows has these")
    def test_streams_stay_with_the_file(self):
        (self.project / "a").write_text("old", "utf8")
        Path(str(self.project / "a") + ":info").write_text("kept", "utf8")
        copies.use(self.pack(("a", "old", {"x": "new"})), {"a": "x"})
        self.assertEqual(((self.project / "a").read_text("utf8"), Path(str(self.project / "a") + ":info").read_text("utf8")), ("new", "kept"))

    @unittest.skipUnless(os.name == "nt", "Only Windows has these")
    def test_another_spelling_is_the_same_folder(self):
        self.assertEqual(engine.check_folder("\\\\?\\" + str(self.project), True), str(self.project))
        for path in ("\\\\?\\" + str(config.LOCAL), "\\\\.\\C:\\", "\\\\?\\GLOBALROOT\\x"):
            with self.assertRaises(engine.Refused, msg=path):
                engine.check_folder(path, True)
        self.assertTrue(engine.inside(Path("\\\\?\\" + str(self.project)), self.project))
        self.assertFalse(engine.inside(config.LOCAL, self.project))

    def test_leave_to_edit_ends_with_the_way_of_working(self):
        self.connect(cli("one", "yes", access={"read": ["yes"], "edit": ["edit"]}), cli("two", "yes", access={"read": ["yes"], "edit": ["edit"]}))
        task, _ = self.go(members=["one", "two"], mode="review", folder=str(self.project), edit=True)
        self.assertTrue(task["setup"]["edit"])
        self.engine.reply(task["id"], dict(text="more"))
        self.assertTrue(self.wait(task["id"])[0]["setup"]["edit"])
        self.engine.reply(task["id"], dict(text="more", mode="parallel"))
        self.assertFalse(self.wait(task["id"])[0]["setup"]["edit"])

    def test_leave_to_edit_can_be_taken_back_during_a_task(self):
        rows = [cli("one", "slow"), cli("two", access={"read": ["ok"], "edit": ["edit"]})]
        self.connect(*rows)

        def run(member, *args, **more):
            check.save(config.members()[0][1], can_edit=False)
            return "fine"
        with mock.patch.object(runner, "run", run):
            task, messages = self.go(mode="custom", steps=[dict(who="one", task="a"), dict(who="two", task="b", edit=True)], folder=str(self.project))
        self.assertEqual((task["status"], len(messages)), ("failed", 2))
        self.assertIn("file change check", task["note"])

    def test_only_a_clear_verdict_counts(self):
        for text, want in (("READY", True), ("**READY**\nGo on", True), ("# Ready. All fine", True), ("> READY\nSTOP. Two workers need the same file.", False), ("> READY", False),
                           ('"READY"', False), ("READY\nSTOP: no", False), ("STOP", False), ("Not READY", False), ("READYish", False)):
            self.assertEqual(engine.first(text, "READY", "STOP"), want, text)

    def test_old_changes_dont_hide_a_new_failure(self):
        self.store.begin("t", dict(folder=""), "one", "title")
        row = self.store.save_changes("t", 1, self.pack(("a", None, {"x": "new"}), ("b", None, {"x": "new"})))
        self.store.begin("t", dict(folder=""), "two")
        self.store.set_task("t", "failed", "It broke")
        self.engine.use("t", row, {"a": "x", "b": "x"})
        self.assertEqual((self.store.task("t")["status"], self.store.task("t")["note"]), ("failed", "It broke"))

    def test_keys_go_no_further(self):
        key, plain = "sk-" + "a1" * 12, "plain-looking-value-77"
        (config.LOCAL / ".env").write_text(f"MY_KEY={plain}", "utf8")
        with self.assertRaises(ValueError):
            notes.check("memory", dict(on=True, text="use " + plain))
        self.assertEqual(notes.check("card", "risk-assessment-framework"), "risk-assessment-framework")  # Not a key
        self.connect(cli("one"))
        seen, facts = [], "\n".join(f"## {x}\n- a" for x in notes.SECTIONS).replace("- a", "- https://hooks.slack.com/services/T0/B0/" + "x" * 20, 1)

        def run(member, prompt, *args, **more):
            seen.append(prompt)
            code = re.search(r"<handoff-(\w+)>", prompt)[1]
            return f"Found {key} and {plain}\n<facts-{code}>\n{facts}\n</facts-{code}>\n<handoff-{code}>next</handoff-{code}>"
        with mock.patch.object(runner, "run", run):
            task, _ = self.go(members=["one"])
            self.engine.reply(task["id"], dict(text="more"))
            self.wait(task["id"])
        self.assertIn("Found [hidden] and [hidden]", seen[1])
        self.assertEqual(notes.load(self.store.note(task["id"], "facts"), "facts")["Goal"], "- [hidden]")
        view = copies.view(self.pack(("a", None, {"x": "k"}), ("big", None, {"x": "long line\n" * 400})))
        shown, unseen = engine.show_changes(view, 2000)
        self.assertEqual((unseen, "--- a" in shown, "big" in shown), ({"big"}, True, True))

    def test_a_damaged_note_hides_no_others(self):
        self.assertEqual(notes.load(dict(body='{"Goal": "x'), "facts")["Goal"], "")

    def test_two_settings_at_once_both_stay(self):
        config.write_json("settings.json", {})
        jobs = [threading.Thread(target=config.save_settings, args=(x,)) for x in ({"quota_auto": False}, {"quota_minutes": 15}, {"quota_low": 5}, {"quota_basis": 24})]
        real = config.write_json
        with mock.patch.object(config, "write_json", lambda *a: (time.sleep(.05), real(*a))):
            for job in jobs:
                job.start()
            for job in jobs:
                job.join()
        row = config.settings()
        self.assertEqual((row["quota_auto"], row["quota_minutes"], row["quota_low"], row["quota_basis"]), (False, 15, 5, 24))

    def test_usage_at_the_edges(self):
        at = 1_800_000_000
        reset = QuotaTest.iso(at)
        rows = [dict(kind="percent", name="7 days", at=t, value=v, resets_at=r) for t, v, r in ((at - 14400, 60, reset), (at + 600, 60, None), (at + 1200, 55, None))]
        self.assertEqual(quota.spent(rows, at, at + 3600), dict(used=45, added=0, partial=False))
        rows = [dict(kind="percent", name="x", at=t, value=v, resets_at=None) for t, v in ((at, 90), (at + 18000, 50))]
        self.assertTrue(quota.spent(rows, at, at + 20000)["partial"])  # It may have begun again in between.
        rows = [dict(kind="percent", name="7 days", at=at - h * 3600, value=v, resets_at=None) for h, v in ((48, 100), (36, 90), (1, 80), (0, 60))]
        self.assertTrue(quota.forecast(rows, 24)[1])
        with self.assertRaises(ValueError) as caught:
            quota.parse(json.dumps({"windows": [{"name": "a", "left_percent": 5, "resets_at": "sk-" + "a" * 30}]}))
        self.assertNotIn("sk-", str(caught.exception))

    def test_an_old_range_shows_only_its_own_values(self):
        now = time.time()
        self.connect(cli("one", quota=dict(command=["{python}", "x.py"])))
        for ago, value in ((120, 95), (60, 80), (10, 70)):
            self.store.add_quota("one", [dict(name="7 days", kind="percent", value=value)], now - ago)
            self.store.add_reading(now - ago + 1, "manual", "one", 30, data=now - ago)  # The reader passed on a value it had kept.
        view = quota.Tracker(self.store).view(now - 90, now - 30)
        self.assertEqual((view["live"], view["members"][0]["rows"][0]["value"], len(view["table"]), view["table"][0]["source"]), (False, 80, 1, "manual"))
        self.assertEqual(quota.Tracker(self.store).view(now - 50, now - 30)["members"][0]["rows"], [])

    def test_a_late_start_still_reads_before_the_reset(self):
        now = time.time()
        self.connect(cli("one", quota=dict(command=["{python}", "x.py"])))
        self.store.add_quota("one", [dict(name="5 hours", kind="percent", value=50, resets_at=QuotaTest.iso(now + 45))], now - 60)
        self.store.add_reading(now - 60, "auto", "one", 30)
        when, source, who = quota.Tracker(self.store).plan(now)
        self.assertEqual((when, source, who), (now, "reset", {"one"}))

    def test_a_restored_card_brings_back_later_messages(self):
        hub_ = mock.Mock(store=self.store)
        self.store.begin("t", {}, "x", "title")
        self.store.add_note("t", "card", "one", "first", 5)
        first = self.store.note("t", "card")["id"]
        self.store.add_note("t", "card", "one", "second", 9)
        server.Hub.save_note(hub_, "t", "card", dict(value="first", after=first + 1, **{"from": first}))
        self.assertEqual(self.store.note("t", "card")["upto"], 5)

    def test_a_changed_connection_is_not_asked_for_models(self):
        self.members(dict(id="far", name="Far", kind="api", style="openai-chat", base_url="https://example.com", models=["m"]))
        with mock.patch.object(models, "refresh_all") as asked, self.assertRaises(engine.Refused):
            server.Hub.refresh_models(mock.Mock(listing=threading.Lock()), dict(kind="api"))
        asked.assert_not_called()


class LastReviewTest(EngineCase):
    """Problems found in the last check before the release."""
    def test_an_effort_level_keeps_the_live_line(self):
        settings, thread = live.codex_options(["--sandbox", "read-only", "--model", "x", "--effort", "high", "-"])
        self.assertEqual((settings, thread["model"]), (["-c", 'model_reasoning_effort="high"'], "x"))

    def test_a_refused_line_is_noticed_at_once(self):
        code = "import time;print('{\"id\":1,\"error\":{}}',flush=True);time.sleep(30)"
        watch, begin = activity.Watch(), time.monotonic()
        watch.reset(live.Codex("x", {}))
        self.assertRaises(live.Unsupported, runner.execute, [sys.executable, "-c", code], str(self.project), dict(os.environ), watch=watch)
        self.assertLess(time.monotonic() - begin, 15)

    def test_a_read_only_file_is_reported_and_leaves_nothing_behind(self):
        path = self.project / "a.txt"
        path.write_text("old", "utf8")
        path.chmod(0o444)
        self.addCleanup(path.chmod, 0o644)
        pack = ThirdReviewTest.pack(self, ("a.txt", "old", {"x": "new"}))
        if os.name == "nt":
            with self.assertRaisesRegex(runner.RunError, "could not be written"):
                copies.use(pack, {"a.txt": "x"})
        else:
            copies.use(pack, {"a.txt": "x"})
        self.assertEqual([x.name for x in self.project.iterdir()], ["a.txt"])

    @unittest.skipUnless(copies.ANY_CASE, "Names differ by case here")
    def test_a_file_and_a_folder_with_other_capitals_clash(self):
        work = copies.Work(self.project, ["a", "b"])
        self.addCleanup(work.close)
        (work.people["a"] / "Foo").write_text("a", "utf8")
        (work.people["b"] / "foo").mkdir()
        (work.people["b"] / "foo" / "bar.txt").write_text("b", "utf8")
        pack = work.changes(1)
        self.assertTrue(all(map(copies.collide, pack["files"])))
        work.together(pack)

    def test_an_answer_survives_a_file_that_cannot_be_kept(self):
        (self.project / "a.txt").write_text("a", "utf8")
        with mock.patch.object(copies, "target", side_effect=runner.RunError("a link")):
            files.collect(self.store, "t", 1, self.project, {})
        self.assertEqual([(r["name"], r["kind"]) for r in self.store.rows("select * from assets")], [("a.txt", "oversize")])

    def test_claude_numbers_with_other_letters_in_the_path(self):
        data = dict(cwd="C:/\u4e0d\u80fd", model=dict(display_name="Claude"), rate_limits=dict(five_hour=dict(used_percentage=40, resets_at=time.time() + 900)))
        env = dict(os.environ, AI_HUB_LOCAL=str(config.LOCAL), PYTHONUTF8="0", PYTHONIOENCODING="cp1252")
        done = subprocess.run([sys.executable, str(ROOT / "adapters/quota_claude.py"), "--statusline"], input=json.dumps(data, ensure_ascii=False).encode(), env=env, capture_output=True, timeout=30)
        self.assertEqual(done.returncode, 0, done.stderr)
        self.assertIn(b"60% left", done.stdout)

    def test_only_a_taken_port_moves_the_hub(self):
        for port in ("70000", "0", "-1"):
            done = subprocess.run([sys.executable, str(ROOT / "hub.py"), "start", "--no-browser", f"--port={port}"], env=dict(os.environ, AI_HUB_LOCAL=str(config.LOCAL)), capture_output=True, timeout=30)
            self.assertIn(b"--port must be", done.stderr)
        with mock.patch("core.server.Hub", side_effect=PermissionError("no access")) as tried:
            self.assertRaises(PermissionError, hub.open_server, 9000)
        self.assertEqual(tried.call_count, 1)

    def test_a_model_on_this_computer_needs_no_proxy(self):
        self.assertTrue(runner.no_proxy("http://localhost:11434/v1") and runner.no_proxy("http://127.0.0.1:1/v1"))
        self.assertFalse(runner.no_proxy("https://api.example.com/v1"))

    def test_a_long_test_script_blocks_nobody(self):
        self.store.begin("t", dict(folder=""), "one", "title")
        row, busy = self.store.save_changes("t", 1, self.pack_of("a")), []

        def slow(*args):
            other = threading.Thread(target=lambda: busy.append(self.engine.lock.acquire(timeout=5)) or self.engine.lock.release())
            other.start()
            other.join()
            return dict(issues=[], checked=1)
        with mock.patch.object(engine.integration, "validate", slow):
            self.assertEqual(self.engine.inspect("t", row, {"a": "x"}, {})["checked"], 1)
            self.assertEqual(busy, [True])
        with mock.patch.object(engine.integration, "validate", lambda pack, *args: self.store.save_changes("t", 1, dict(pack, used={"a": "x"}), row)):
            self.assertRaises(engine.Refused, self.engine.inspect, "t", row, {"a": "x"}, {})  # Taken in another window meanwhile

    def pack_of(self, name):
        return ThirdReviewTest.pack(self, (name, None, {"x": "new"}))


class LanguageTest(Case):
    def test_notices_use_the_chosen_or_the_computers_language(self):
        for chosen, words_ in (("en", "finished a task"), ("zh", "完成了"), ("ko", "마쳤습니다"), ("ja", "完了しました")):
            config.write_json("settings.json", {"language": chosen})
            self.assertIn(words_, words.say("done", "Codex"))
        config.write_json("settings.json", {})
        with mock.patch.object(words, "system", return_value="ko"):
            self.assertIn("마쳤습니다", words.say("done", "Codex"))
        self.assertIn(words.system(), words.LANGUAGES)
        config.write_json("settings.json", {"language": "zh"})
        self.assertEqual(words.say("quota_low", "Codex", "15", "Gemini: 5 hours"), "Codex 还剩 15%（Gemini: 5 小时）")
        answers = {"AppleLanguages": '(\n    "zh-Hans-US",\n    "en-US"\n)', "AppleLocale": "en_US"}
        with mock.patch.object(words.os, "name", "posix"), mock.patch.object(words.sys, "platform", "darwin"), \
                mock.patch.object(words.subprocess, "run", lambda args, **_: mock.Mock(stdout=answers[args[-1]])):
            self.assertEqual(words.system(), "zh")
            answers["AppleLanguages"] = ""
            self.assertEqual(words.system(), "en")
        config.write_json("settings.json", {"language": "fr"})
        with self.assertRaises(config.ConfigError):
            config.settings()

    def test_every_sentence_has_four_languages_and_the_same_parts(self):
        for key, row in words.WORDS.items():
            self.assertEqual(len(row), 4, key)
            self.assertEqual(len({tuple(sorted(re.findall(r"{\d}", x))) for x in row}), 1, key)


if __name__ == "__main__":
    unittest.main()
