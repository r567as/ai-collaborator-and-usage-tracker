"""A follow-up that is about something else: undone without a trace, kept for the user, and handed out once."""
import io
import json
import re
import threading
import time
from types import SimpleNamespace
from unittest import mock
import test_hub as base
from core import engine, files, runner, server, topics, turns


def signal(prompt, extra=""):
    return re.findall(r"<topic-\w+/>", prompt)[-1] + extra


class TopicTest(base.EngineCase):
    def setUp(self):
        super().setUp()
        self.connect(base.cli("one", access={"read": [], "edit": []}), base.cli("two"))
        self.asked, self.says, self.gate = [], lambda prompt, member: "fine", None
        patch = mock.patch.object(runner, "run", self.fake)
        patch.start()
        self.addCleanup(patch.stop)
        self.addCleanup(lambda: self.gate and self.gate.set())
        self.key = self.go(text="Plan the spring campaign", members=["one"])[0]["id"]
        self.store.add_note(self.key, "card", "one", "Keep the spring theme")
        self.before = self.snapshot()
        self.asked.clear()

    def fake(self, member, prompt, *rest, **more):
        self.asked.append(prompt)
        if self.gate:
            self.gate.wait(10)
        return self.says(prompt, member)

    def snapshot(self):
        return [self.store.task(self.key), self.store.messages(self.key), self.store.notes(self.key, "card"),
                *(self.store.rows(f"select * from {t} where task=?", self.key) for t in ("plans", "calls", "questions"))]

    def ask(self, text="Write a rental contract", **more):
        self.engine.reply(self.key, dict(text=text, topic_guard=True, **more))

    def over(self):
        end = time.monotonic() + 15
        while self.key in self.engine.running:
            self.assertLess(time.monotonic(), end)
            time.sleep(.02)
        return self.store.task(self.key)["status"]

    def until(self, what):
        end = time.monotonic() + 15
        while not what():
            self.assertLess(time.monotonic(), end)
            time.sleep(.02)

    def route(self, path="", key=None, **data):
        hub = SimpleNamespace(engine=self.engine, store=self.store)
        return server.Handler.route(object.__new__(server.Handler), hub, "POST" if data else "GET", f"/api/tasks/{key or self.key}{path}", {}, data)[1]

    def item(self):
        return self.route()["topicDraft"]

    def test_a_follow_up_takes_one_call_and_saves_its_notes(self):
        self.says = lambda prompt, member: "Shorter\n<handoff-{0}>Text approved</handoff-{0}>".format(member["_watch"].code)
        self.ask("Make it shorter")
        self.assertEqual(self.over(), "done")
        self.assertEqual(len(self.asked), 1)
        self.assertTrue(all(x in self.asked[0] for x in ("<topic-", "Keep the spring theme", "Make it shorter")))
        self.assertEqual([m["text"] for m in self.store.messages(self.key)[-2:]], ["Make it shorter", "Shorter"])
        self.assertEqual(self.store.note(self.key, "card")["body"], "Text approved")
        self.assertIsNone(self.item())
        self.assertEqual(self.store.rows("select * from outbox"), [])

    def test_a_new_topic_leaves_no_trace_and_waits_through_a_restart(self):
        self.gate, self.says = threading.Event(), lambda prompt, member: signal(prompt)
        self.ask("  Write a rental contract\n")
        self.until(lambda: self.asked)
        self.assertEqual(self.route()["messages"][-2]["text"], "Write a rental contract")
        self.assertEqual((self.store.tasks("rental"), self.engine.queued(self.key)), ([], []))
        self.gate.set()
        self.assertEqual(self.over(), "done")
        self.assertEqual(self.sent, ["done"])  # Only for the first turn
        self.assertEqual(self.snapshot(), self.before)
        item = self.item()
        self.store.interrupted()
        self.assertEqual((self.item(), self.engine.queued(self.key), len(self.asked)), (item, [], 1))
        self.assertEqual(self.route("/topic", item=item), dict(text="  Write a rental contract\n", redacted=False, files=[]))
        for action in ("guide", "send", "cancel"):
            self.assertRaises(engine.Refused, self.engine.queue, self.key, dict(action=action, item=item, turn=1))
        self.assertEqual(self.route("/topic", item=item, take=True), dict(taken=True))
        self.assertRaises(engine.Refused, self.route, "/topic", item=item, take=True)
        self.assertIsNone(self.item())
        self.assertEqual(self.snapshot(), self.before)

    def test_files_go_along_to_the_conversation_the_user_picks(self):
        self.says = lambda prompt, member: "fine" if "Rental" in prompt else signal(prompt)
        other = self.go(text="Rental contracts", members=["two"])[0]["id"]
        gone = self.go(text="Rental, deleted", members=["two"])[0]["id"]
        self.engine.delete(gone)
        row = files.record(self.store, "sample.txt", "attachment", io.BytesIO(b"demo"), 4)
        self.ask(attachments=[row["id"]])
        self.over()
        self.assertEqual((files.rows(self.store, self.key), self.snapshot()), ([], self.before))
        self.assertEqual([(t["id"], sorted(t)) for t in self.route("/topic", list=True)["tasks"]], [(other, ["id", "status", "title", "updated"])])
        found = self.route("/topic", item=self.item())
        self.assertEqual(found["files"], [dict(id=row["id"], name="sample.txt", size=4)])
        self.assertRaises(engine.Refused, self.route, "/topic", key=other, item=self.item(), take=True)
        self.route("/topic", item=self.item(), take=True)
        self.engine.reply(other, dict(text=found["text"], attachments=[row["id"]]))
        self.wait(other)
        self.assertEqual(files.rows(self.store, other)[0]["name"], "sample.txt")

    def test_a_review_stops_before_the_reviewer_even_after_a_failed_try(self):
        def flaky(prompt, member):
            if len(self.asked) == 1:
                raise runner.RunError("temporary")
            return signal(prompt)
        self.says = flaky
        with mock.patch("core.pace.WAITS", (0, 0, 0)):
            self.ask(mode="review", members=["one", "two"], milestones=True)
            self.over()
        self.assertEqual(len(self.asked), 2)
        self.assertEqual(self.snapshot(), self.before)
        self.assertTrue(self.item())

    def test_only_the_exact_signal_counts(self):
        for answer in ("<topic-1234567890ABCDEF/>", None):
            self.says = lambda prompt, member, answer=answer: answer or signal(prompt, "\nThat is a new subject")
            self.ask()
            self.assertEqual(self.over(), "done")
            self.assertEqual(self.store.messages(self.key)[-1]["text"], answer or "That is a new subject")
        self.assertIsNone(self.item())

    def test_a_code_with_one_wrong_character_is_read(self):
        def slip(prompt, member):
            mark = signal(prompt)
            return mark[:9] + ("0" if mark[9] != "0" else "1") + mark[10:]
        self.says = slip
        self.ask()
        self.over()
        self.assertTrue(self.item())

    def test_undoing_never_brings_back_edit_access(self):
        self.engine.reply(self.key, dict(text="go on", edit=True, workspace=True))
        self.over()
        self.asked.clear()
        self.gate = threading.Event()
        self.says = lambda prompt, member: signal(prompt, "\n<handoff-{0}>not wanted</handoff-{0}>".format(member["_watch"].code))
        self.ask(edit=True)
        self.until(lambda: self.asked)
        turns.switch(self.engine, self.key, dict(edit=False, turn=3))
        self.gate.set()
        self.over()
        self.assertTrue(self.item())
        self.assertFalse(self.store.task(self.key)["setup"]["edit"])
        self.assertEqual(self.store.note(self.key, "card")["body"], "Keep the spring theme")

    def test_changed_files_are_never_undone(self):
        def works(prompt, member):
            (files.workspace(self.key) / "made.txt").write_text("x", "utf8")
            return signal(prompt)
        self.says = works
        self.ask(edit=True, workspace=True)
        self.assertEqual(self.over(), "failed")
        self.assertEqual(self.store.messages(self.key)[-2]["text"], "Write a rental contract")
        self.assertEqual([f["name"] for f in files.rows(self.store, self.key)], ["made.txt"])
        self.assertIsNone(self.item())

    def test_an_error_or_a_stop_keeps_the_message(self):
        def fail(prompt, member):
            raise runner.RunError("temporary")
        self.says = fail
        self.ask("Check it again")
        self.assertEqual(self.over(), "failed")
        self.assertEqual(self.store.messages(self.key)[-2]["text"], "Check it again")
        self.assertEqual(self.store.rows("select * from outbox"), [])
        with mock.patch.object(engine, "Run", side_effect=OSError):
            self.ask("And again")
            self.assertEqual(self.over(), "failed")
        self.assertEqual(self.store.messages(self.key)[-1]["text"], "And again")

    def test_a_restart_during_the_check_keeps_the_message(self):
        self.gate = threading.Event()
        self.ask()
        self.until(lambda: self.asked)
        self.store.interrupted()
        self.assertEqual(self.store.messages(self.key)[-2]["text"], "Write a rental contract")
        self.assertIsNone(self.item())
        self.gate.set()
        self.over()

    def test_a_queued_message_is_checked_when_its_turn_comes(self):
        self.gate, self.says = threading.Event(), lambda prompt, member: signal(prompt) if "<topic-" in prompt else "fine"
        self.engine.reply(self.key, dict(text="from a script"))
        self.until(lambda: self.asked)
        self.engine.queue(self.key, dict(turn=2, text="something else", topic_guard=True))
        self.gate.set()
        self.until(lambda: len(self.asked) == 2)
        self.over()
        self.assertNotIn("<topic-", self.asked[0])
        self.assertEqual((bool(self.item()), self.store.turn(self.key)), (True, 2))

    def test_where_it_does_not_apply(self):
        plain = dict(mode="solo")
        self.assertTrue(topics.wanted(plain, dict(topic_guard=True)))
        for setup, data in ((plain, {}), (plain, dict(topic_guard=True, quotes=[{}])), (dict(mode="compare"), dict(topic_guard=True)), (dict(mode="solo", action="reply"), dict(topic_guard=True))):
            self.assertFalse(topics.wanted(setup, data))
        self.go(text="first", members=["one"], topic_guard=True)
        self.assertNotIn("<topic-", self.asked[-1])

    def test_a_key_in_the_text_is_hidden_and_reported(self):
        self.says = lambda prompt, member: signal(prompt)
        self.ask("Use sk-" + "a1" * 20)
        self.over()
        found = self.route("/topic", item=self.item())
        self.assertTrue(found["redacted"])
        self.assertNotIn("a1a1", json.dumps(found))
