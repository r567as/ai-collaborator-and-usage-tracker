"""Daily workflows with local fixtures. No real connection settings."""
import io
import json
from pathlib import Path
import re
import threading
import time
import zipfile
from unittest import mock
import test_hub as base
from core import activity, config, engine, files, runner


class Daily(base.EngineCase):
    def test_A1(self):
        self.connect(base.cli("one"))
        source = b"x" * 100001
        row = files.record(self.store, "sample.txt", "attachment", io.BytesIO(source), len(source))
        other = files.record(self.store, "skip.pdf", "attachment", io.BytesIO(b"x"), 1)
        task, _ = self.go(members=["one"], attachments=[row["id"], other["id"]])
        name = task["id"]
        value = files.materials(self.store, name, False)
        self.assertIn("skip.pdf: [Not sent", value)
        self.assertIn("x" * 100000, value)
        self.assertNotIn("x" * 100001, value)
        self.engine.reply(name, {"text":"again"})
        self.wait(name)
        self.assertIn(str(files.location(row)), files.materials(self.store, name, True))
        for bad in ("../x", "f:ads", "con.pdf", "com1", "foo\\x", ".env", "/tmp/a", "NUL .txt", "a."):
            self.assertRaises(files.Invalid, files.record, self.store, bad, "attachment")
        self.assertRaises(files.Invalid, files.record, self.store, "f", "attachment", None, files.MAX+1)
        self.assertRaises(files.Invalid, files.attach, self.store, [row["id"]])
        self.assertRaises(files.Invalid, files.attach, self.store, list("1234567"))

    def test_A2(self):
        self.connect(base.cli("one", "edit"))
        task, messages = self.go(members=["one"])
        name = task["id"]
        original = files.workspace(name) / "made.txt"
        self.assertEqual(original.read_bytes(), b"hello")
        row, = files.rows(self.store, name)
        original.write_bytes(b"something else")
        with files.download(self.store, name, row["id"]) as f:
            self.assertEqual(f.read(), b"hello")
        with files.download(self.store, name, "zip") as f, zipfile.ZipFile(f) as z:
            self.assertEqual(z.read(z.namelist()[0]), b"hello")
        with self.assertRaises(files.Invalid), files.download(self.store, "another", row["id"]):
            pass
        before = files.inventory(original.parent)
        original.unlink()
        files.collect(self.store, name, messages[-1]["id"], original.parent, before)
        self.assertEqual(files.rows(self.store, name)[-1]["kind"], "deleted")
        for ext in ("svg","html","jpg"):
            self.assertFalse(files.record(self.store,"file."+ext,"attachment",io.BytesIO(b"<x>"),3)["image"])

    def test_claude_attachment_read(self):
        from pathlib import Path
        member = next(m for m in json.loads((base.ROOT/"examples/members.json").read_text("utf8"))["members"]
                      if m["id"] == "claude")
        self.connect(dict(member, id="guest"))
        data = [b"\x89PNG\r\n\x1a\nfirst", b"\x89PNG\r\n\x1a\nsecond"]
        assets = [files.record(self.store, "user image.png", "attachment", io.BytesIO(raw), len(raw)) for raw in data]
        files.record(self.store, "elsewhere.txt", "attachment", io.BytesIO(b"other"), 5)
        calls = []
        def inspect(args, cwd, env, stdin, stop=None, watch=None):
            root = Path(args[args.index("--add-dir")+1])
            seen = sorted(root.glob("*/*"))
            calls.append((args, watch.line_open.prompt, root, seen, [p.read_bytes() for p in seen]))
            watch.feed(b'{"type":"result","result":"ok"}\n')
            return 0, b"", b""
        with mock.patch.object(config, "program", side_effect=str), mock.patch.object(runner, "execute", inspect):
            task, _ = self.go(members=["guest"], folder=str(self.project), attachments=[a["id"] for a in assets])
            self.assertEqual(task["status"], "done")
            self.engine.reply(task["id"], {"text":"again"})
            self.assertEqual(self.wait(task["id"])[0]["status"], "done")
        self.assertEqual(len(calls), 2)
        for args, prompt, root, seen, contents in calls:
            self.assertEqual(args.count("--add-dir"), 1)
            self.assertIn("dontAsk", args)
            self.assertIn("already authorized you to open and read", prompt)
            self.assertEqual(sorted(contents), data)  # Both uploads can carry the same time.
            self.assertTrue(all(str(p) in prompt for p in seen))
            self.assertNotIn(str(config.LOCAL/"files"), prompt)
            self.assertFalse(root.exists())
        self.assertEqual([files.location(a).read_bytes() for a in assets], data)
        self.assertFalse(list(self.project.iterdir()))

    def test_marks_with_a_miscopied_code(self):
        from core import activity, notes
        code, wrong = "7103f0f33b1f1405", "7103f0f33b1f51405"
        card = f"answer\n\n<handoff-{wrong}>\nwhere it stands\n</handoff-{code}>"
        self.assertEqual(notes.split(activity.mend(card, code), code), ("answer", "where it stands", None))
        self.assertEqual(activity.visible(card, code), "answer")
        ask = f'done\n<ask-{code[:-1]}>[{{"question":"why","options":[]}}]</ask-{wrong}>'
        self.assertEqual(activity.questions(activity.mend(ask, code), code), [dict(question="why", options=[])])
        for other in ("<handoff-a90be1c27d3f4e58>x</handoff-a90be1c27d3f4e58>", "<ask-old>[]</ask-old>", f"the code {wrong}"):  # Not this call's
            self.assertEqual(activity.mend(other, code), other)

    def test_a_question_without_marks_can_be_read(self):
        from core import activity
        block = '```json\n[{"question": "What now?", "options": ["Go on", "Stop"]}]\n```'
        self.assertEqual(activity.unmarked("answer\n\n" + block), "answer\n\nWhat now?\n\n- Go on\n- Stop")
        for text in ("answer", block + "\nmore", '```json\n{"a": 1}\n```', '```json\n[{"question": "x", "permission": "edit"}]\n```', "```\n[broken\n```"):
            self.assertEqual(activity.unmarked(text), text)
        self.connect(base.cli("one"), base.cli("two"))
        with mock.patch.object(runner, "run", return_value="answer\n\n" + block):
            _, talk = self.go(members=["one", "two"], mode="discuss")
            _, alone = self.go(members=["one"])
        self.assertNotIn("```", talk[-1]["text"])
        self.assertIn(block, alone[-1]["text"])  # Elsewhere it may be what the user wanted.

    def test_A3(self):
        from core import turns, activity
        import re
        self.connect(base.cli("one"))

        def question(m,p,*a,**kw):
            token=re.search(r"<ask-(\w+)>",p)[1]
            return "done" if 'User answered:' in p else f'<ask-{token}>[{{"question":"why","options":["yes","no"]}}]</ask-{token}>'
        self.assertIsNone(activity.questions("<ask-old>[]</ask-old>","new"))
        with mock.patch.object(runner,"run",question), mock.patch.object(activity,"WAIT",0):
            task,_=self.go(members=["one"])
            key=task["id"]
            self.assertEqual(task["status"],"needs_you")
            q,=self.store.pending(key,1)
            for bad in ([""],["  "],["x"*4001],[1],[],["yes","no"]):
                self.assertRaises(engine.Refused,turns.answer,self.engine,key,dict(id=q["id"],answers=bad))
            self.assertTrue(self.store.tasks()[0]["waiting"])
            with self.assertRaisesRegex(engine.Refused,"open question"):
                self.engine.reply(key,dict(text="Never mind"))
            turns.answer(self.engine,key,dict(id=q["id"],answers=["yes"]))
            task,rows=self.wait(key)
            self.assertEqual(rows[-1]["text"],"done")
            self.assertFalse(task["setup"]["edit"])
            # The options are suggestions. The user's own words reach the assistant as written.
            task,_=self.go(members=["one"])
            q,=self.store.pending(task["id"],1)
            seen=[]
            with mock.patch.object(runner,"run",lambda m,p,*a,**kw: seen.append(p) or "done"):
                turns.answer(self.engine,task["id"],dict(id=q["id"],answers=["Neither, keep the old one"]))
                task,rows=self.wait(task["id"])
            self.assertEqual((task["status"],rows[-1]["text"]),("done","done"))
            self.assertIn("Neither, keep the old one",seen[-1])
            # Someone who stops at a question can go on with another message.
            task,_=self.go(members=["one"])
            key=task["id"]
            self.engine.stop(key,1)
            self.assertEqual(self.store.task(key)["status"],"stopped")
            self.assertTrue(self.store.pending(key,1))  # The question can still be answered.
            with mock.patch.object(runner,"run",return_value="fine"):
                self.engine.reply(key,dict(text="Never mind"))
                task,rows=self.wait(key)
            self.assertEqual((task["status"],rows[-1]["text"]),("done","fine"))
            self.assertFalse(next(t for t in self.store.tasks() if t["id"]==key)["waiting"])  # An old question no longer counts.

    def test_A6(self):
        from core import turns
        self.connect(base.cli("one",access={"read":["ok"],"edit":["edit"]}),base.cli("two","fail"),base.cli("new"))
        task,_=self.go(mode="custom",folder=str(self.project),steps=[dict(who="one",task="a",edit=True),dict(who="two",task="b")])
        key=task["id"]
        self.assertRaises(engine.Refused,turns.resume,self.engine,key,{})
        turns.resume(self.engine,key,dict(confirm=True,replace={"two:step:1":"new"}))
        task,rows=self.wait(key)
        self.assertEqual([m["who"] for m in rows],["user","one","two","new"])
        self.assertEqual(task["status"],"done")
        self.assertTrue((self.project/"made.txt").exists())

    def test_growing_roster(self):
        from core import activity
        ids = ["m"+str(i) for i in range(7)] + ["codex"]
        self.connect(*(base.cli(key) for key in ids))
        members = self.engine.ready()
        self.assertEqual(set(members), set(ids))
        for key in ids:
            self.assertEqual(self.engine.setup({"members":[key]})["members"], [key])
        # A custom program can have the same display name and id as a built-in client.
        new = members["codex"]
        args, stdin = runner.arguments(dict(new, _watch=activity.Watch()), "task", self.project, "read", "")
        self.assertEqual((args, stdin), runner.arguments(new, "task", self.project, "read", ""))
        task, rows = self.go(members=["codex"])
        self.assertEqual(task["status"], "done")
        self.assertEqual(rows[-1]["who"], "codex")

    def test_web_option_rejected(self):
        from core import activity
        member = config.member(dict(id="new", kind="api", base_url="https://openrouter.ai/api/v1",
                                    style="openai-chat", models=["next-model"]))
        member["_watch"] = activity.Watch()
        def rejection(code, reason):
            return runner.urllib.error.HTTPError("https://example.org", code, "Rejected", {}, io.BytesIO(reason))
        with mock.patch.object(runner.urllib.request, "build_opener") as build:
            send = build.return_value.open
            send.side_effect = [rejection(400, b"unsupported parameter: tools"),
                                io.BytesIO(b'{"choices":[{"message":{"content":"ok"}}]}')]
            self.assertEqual(runner.run(member, "task", self.project), "ok")
            first, second = [call.args[0] for call in send.call_args_list]
            self.assertEqual(first.full_url, second.full_url)
            body = json.loads(first.data)
            self.assertTrue(body.pop("tools"))
            self.assertEqual(body, json.loads(second.data))
            for code, reason in [(400,b"unsupported model"), (403,b"tools not supported"),
                                 (429,b"tools not supported"), (503,b"unsupported tools")]:
                send.reset_mock()
                send.side_effect = rejection(code, reason)
                self.assertRaises(runner.RunError, runner.run, member, "task", self.project)
                self.assertEqual(send.call_count, 1)

    def test_background_browser(self):
        from core import activity
        name = "PLAYWRIGHT_MCP_HEADLESS"
        member = config.member(base.cli("new"))
        task = dict(member, _watch=activity.Watch())
        with mock.patch.object(config, "child_environment", return_value={}):
            self.assertNotIn(name, runner.environment(member))
            self.assertEqual(runner.environment(task)[name], "true")
            self.assertEqual(runner.environment(dict(task, env={name: "false"}))[name], "false")
            self.assertNotIn(name, runner.environment(dict(task, env_remove=[name])))
        self.connect(base.cli("new"))
        with mock.patch.object(runner, "run", return_value="ok") as send:
            self.go(members=["new"])
            self.assertIn("headless", send.call_args.args[1])

    def test_web_programs(self):
        from core import activity
        examples = json.loads((base.ROOT/"examples/members.json").read_text("utf8"))["members"]
        with mock.patch.object(config, "program", side_effect=str):
            for row in examples:
                if row["kind"] != "cli":
                    continue
                member = config.member(row)
                before = config.fingerprint(member)
                for access in ("read", "edit"):
                    plain, stdin = runner.arguments(member, "task", self.project, access, "")
                    self.assertEqual(activity.stream(member, plain, stdin), ("", plain, stdin))
                    task = dict(member, _watch=activity.Watch())
                    args, stdin = runner.arguments(task, "task", self.project, access, "")
                    tool, sent, _ = activity.stream(task, args, stdin)
                    self.assertEqual(tool, base.models.tool(member))
                    if tool == "codex":
                        self.assertEqual(sent.count('web_search="live"'), 1)
                        self.assertEqual("sandbox_workspace_write.network_access=true" in sent, access == "edit")
                        self.assertIn("read-only" if access == "read" else "--approve-for-me", sent)
                    if tool == "claude":
                        self.assertEqual(sent[sent.index("--allowedTools")+1], "WebSearch,WebFetch")
                        if access == "read":
                            self.assertEqual(sent[sent.index("--tools")+1], "Read,Glob,Grep,WebSearch,WebFetch")
                        else:
                            self.assertNotIn("--tools", sent)
                    if tool == "agy":
                        self.assertEqual(sent.count("--settings"), 1)
                        rules = json.loads(sent[sent.index("--settings")+1])["permissions"]
                        self.assertIn("read_url(*)", rules["allow"])
                        self.assertIn("execute_url(*)", rules["allow"])
                        if access == "read":
                            self.assertEqual(rules["deny"], ["write_file(*)","command(*)","mcp(*)","download_url(*)"])
                        else:
                            self.assertIn("download_url(*)", rules["allow"])
                    self.assertEqual(config.fingerprint(task), before)
            custom = config.member(base.cli("other"))
            self.assertEqual(runner.arguments(custom, "task", ".", "read", ""),
                             runner.arguments(dict(custom, _watch=activity.Watch()), "task", ".", "read", ""))

    def test_web_api(self):
        from core import web_access
        model = "deepseek-flash"
        row = dict(id="demo", kind="api", base_url="https://api.deepseek.com/v1",
                   models=[model], style="openai-chat")
        self.connect(row)
        link = "https://example.org/source"
        ref = {"type":"url_citation", "url_citation":{"url":link}}
        reply = {"choices":[{"message":{"content":"answer", "annotations":[ref,ref]}}]}
        with mock.patch.object(runner.urllib.request, "build_opener") as build:
            send = build.return_value.open
            send.return_value = io.BytesIO(json.dumps(reply).encode())
            task, rows = self.go(members=["demo"])
            self.assertEqual(task["status"], "done")
            self.assertEqual(rows[-1]["text"], "answer\n\n"+link)
            request, = send.call_args.args
            self.assertEqual(request.full_url, row["base_url"]+"/chat/completions")
            body = json.loads(request.data)
            self.assertEqual(body["model"], model)
            self.assertIn("permission to go online", body["messages"][0]["content"])
            self.assertEqual(body["tools"], [{"type":"deepseek_web_search"},{"type":"deepseek_read_url"}])
        for host, style, name, key in (
            ("api.deepseek.com","anthropic-messages",model,"tools"),
            ("api.anthropic.com","anthropic-messages","claude","tools"),
            ("api.openai.com","openai-chat","gpt-5-search-api","web_search_options"),
            ("openrouter.ai","openai-chat","any","tools"),
            ("dashscope.aliyuncs.com","openai-chat","qwen-plus","enable_search")):
            self.assertIn(key, web_access.api_options(dict(row, base_url="https://"+host, style=style),name))
        self.assertEqual(web_access.api_options(dict(row, base_url="https://other.example/v1"), model), {})
        self.assertEqual(web_access.api_options(row,"deepseek-v4-pro"), {})
        self.assertEqual(web_access.sources({"content":[{"type":"text","citations":[{"url":link}]}]}), [link])

    def test_A9_B6(self):
        from core import activity
        w=activity.Watch()
        self.assertFalse(w.snapshot()["idle"])
        for _ in range(5):
            w.feed(b'{"type":"item.completed","item":{"type":"command_execution","command":"npm test","aggregated_output":"1 failed","exit_code":1}}\n')
        self.assertTrue(w.snapshot()["loop"])
        w.last-=301
        self.assertTrue(w.snapshot()["idle"])
        self.assertEqual(activity.unpack(w,"codex",'{"type":"item.completed","item":{"type":"agent_message","text":"ok"}}\n{"usage":{"input_tokens":3,"output_tokens":4}}'),"ok")
        self.assertEqual(w.tokens["total_tokens"],7)
        self.assertEqual(activity.unpack(w,"agy",'{"event":"result","result":{"response":"test","status":"SUCCESS"}}'),"test")
        self.assertEqual(activity.unpack(w,"claude",'{"type":"result","result":"text","modelUsage":{"test-model":{}}}'),"text")
        self.assertEqual(w.model,"test-model")
        self.assertFalse(activity.Watch().tokens)
        w.usage({"usage":{"cached_tokens":4}})
        self.assertNotIn("total_tokens",w.tokens)

    def test_A4_A5_B1(self):
        from core import actions
        self.connect(base.cli("one"),base.cli("two"),base.cli("three"))
        task,rows=self.go(members=["one"])
        key=task["id"]
        self.engine.reply(key,dict(text="change"))
        _,rows=self.wait(key)
        data=dict(action="review",source=rows[-1]["id"],targets=["one"],text="check")
        self.assertRaises(engine.Refused,actions.act,self.engine,key,data)
        data["targets"]=["two"]
        with mock.patch.object(runner,"run",return_value="review") as sent:
            actions.act(self.engine,key,data)
            t,after=self.wait(key)
            self.assertEqual(t["setup"],task["setup"])
            self.assertEqual(after[-1]["role"],"review")
            self.assertEqual(sent.call_args.args[1].count("answer from ok"),2)
            self.assertIn("change",sent.call_args.args[1])
            self.assertEqual(sent.call_args.args[3],"read")
        actions.act(self.engine,key,dict(data,action="reply",targets=["one","three"]))
        self.assertEqual(len(self.wait(key)[1]),len(after)+3)
        self.assertRaises(engine.Refused,actions.act,self.engine,key,dict(data,source=-1))
        note=dict(id=rows[1]["id"],text="answer",note="clarify")
        self.assertIn("clarify",actions.selection(rows,dict(quotes=[note])))
        self.assertRaises(engine.Refused,actions.selection,rows,dict(quotes=[note]*9))
        self.assertRaises(engine.Refused,actions.selection,rows,dict(quotes=[dict(note,text="invented")]))

    def test_A7_B12(self):
        from core import actions
        from pathlib import Path
        import re
        self.connect(base.cli("one"),base.cli("two"))
        seen=[]
        def capture(m,p,*a,**kw):
            path=re.search(r"Full allowed transcript for reference if needed: (.*)",p)[1]
            seen.append((m["id"],p,Path(path).read_text("utf8")))
            return "secret-"+m["id"]
        with mock.patch.object(runner,"run",capture):
            task,rows=self.go(mode="compare",members=["one","two"])
            key=task["id"]
            self.engine.reply(key,dict(text="again"))
            self.wait(key)
            for who,p,h in seen[2:]:
                other="two" if who=="one" else "one"
                self.assertIn("secret-"+who,p)
                self.assertNotIn("secret-"+other,p+h)
            actions.act(self.engine,key,dict(action="mutual",text="check"))
            self.wait(key)
            for who,p,h in seen[-2:]:
                self.assertNotIn("secret-"+who,p+h)
            actions.manage(self.engine,key,dict(member="one",drop=True))
            self.assertRaises(engine.Refused,actions.manage,self.engine,key,dict(member="two",drop=True))
            self.engine.reply(key,dict(text="again"))
            self.wait(key)
            self.assertEqual([m[0] for m in seen[6:]],["two"])
            actions.manage(self.engine,key,dict(member="one",drop=False))
            branch=actions.act(self.engine,key,dict(action="pick",source=rows[1]["id"],reason="reason"))["id"]
            self.assertEqual(len(seen),7)
            self.assertIn("reason",self.store.note(branch,"facts")["body"])
            summary=actions.act(self.engine,key,dict(action="synthesize",targets=["one"],text="combine"))["id"]
            self.assertNotEqual(key,summary)
            self.wait(summary)
            self.assertIn("secret-one",seen[-1][1])
            self.assertIn("secret-two",seen[-1][1])

    def test_mixed_layouts(self):
        from core import actions, turns
        self.connect(base.cli("one"),base.cli("two"),base.cli("third"))
        with mock.patch.object(runner, "run", side_effect=lambda member,*a,**kw: member["id"]+"-answer"):
            task, rows = self.go(mode="compare", members=["one","two"])
            key = task["id"]
            # A pre-upgrade conversation might have only the current setup.
            self.store.write("delete from plans where task=?",key)
            self.engine.reply(key, dict(mode="solo", members=["third"], text="another member"))
            self.wait(key)
            self.engine.reply(key, dict(mode="discuss", members=["two","one"], text="discuss"))
            _, all_rows = self.wait(key)
            layouts = turns.details(self.engine,key)["layouts"]
            self.assertEqual([layouts[i]["mode"] for i in [1,2,3]], ["compare","solo","discuss"])
            self.assertEqual(layouts[1]["members"], ["one","two"])
            actions.manage(self.engine,key,dict(member="one",drop=True,turn=1))
            self.assertEqual(self.store.layouts(key)[1]["dropped"], ["one"])
            self.assertEqual(self.store.task(key)["setup"]["mode"], "discuss")
            self.assertFalse(self.store.task(key)["setup"].get("dropped"))
            actions.manage(self.engine,key,dict(member="one",drop=False,turn=1))
            picked = actions.act(self.engine,key,dict(action="pick",source=rows[1]["id"]))["id"]
            self.assertEqual(self.store.messages(picked)[1]["text"],rows[1]["text"])
            branch = actions.act(self.engine,key,dict(action="fork",source=all_rows[-1]["id"]))["id"]
            self.assertEqual(self.store.layouts(branch), layouts)
            actions.act(self.engine,key,dict(action="mutual",turn=1,text="verify"))
            self.wait(key)
            self.assertEqual(self.store.task(key)["setup"]["mode"], "discuss")
            self.assertEqual(set(self.store.plan(key,4)["sources"]), {m["id"] for m in rows[1:]})
            self.assertRaises(engine.Refused, actions.act,self.engine,key,dict(action="pick",source=all_rows[-1]["id"]))

    def test_currencies(self):
        from core import quota
        self.connect(base.cli("one",quota={"command":["fake"]}))
        tracker=quota.Tracker(self.store)
        for i,(a,b,empty) in enumerate(((78.2,0,False),(0,50,False),(0,0,True))):
            self.store.add_quota("one",[dict(name=c,kind="amount",unit=c,value=n) for c,n in (("CNY",a),("USD",b))],
                                  time.time()-600+60*i)
            m=tracker.view()["members"][0]
            self.assertEqual(m["mood"]=="empty",empty)
            self.assertEqual(m["moods"]["amount"]=="empty",empty)
        # A real subscription limit still applies independently of currency balances.
        rows=[dict(state="ok",kind="percent",value=0,mood="empty"),dict(state="ok",kind="amount",value=22)]
        self.assertEqual(quota.group_mood(rows),"empty")

    def test_branch_point(self):
        from core import actions, desktop
        self.connect(base.cli("one",access={"read":["ok"],"edit":["edit"]}))
        asset=files.record(self.store,"note.txt","attachment",io.BytesIO(b"first"),5)
        task,rows=self.go(members=["one"],attachments=[asset["id"]],folder=str(self.project),edit=True)
        key=task["id"]
        self.engine.reply(key,dict(text="later"))
        self.wait(key)
        self.store.add_note(key,"card","user","future")
        original=self.store.messages(key)
        with mock.patch.object(runner,"run") as send:
            child=actions.act(self.engine,key,dict(action="fork",source=rows[-1]["id"]))["id"]
            self.assertRaises(engine.Refused,actions.act,self.engine,key,dict(action="fork",source=-1))
            send.assert_not_called()
        self.assertEqual(self.store.task(child)["parent"],key)
        self.assertFalse(self.store.task(child)["setup"]["edit"])
        self.assertEqual([m["text"] for m in self.store.messages(child)],[m["text"] for m in rows])
        self.assertNotIn("future",str(self.store.notes(child,"card")))
        self.assertEqual(desktop.performance(self.store)["members"]["one"]["n"],2)
        self.assertIn("first",files.materials(self.store,child,False))
        result=next(r for r in files.rows(self.store,child) if r["kind"]=="added")
        with files.download(self.store,child,result["id"]) as saved:
            self.assertEqual(saved.read(),b"hello")
        self.engine.reply(child,dict(text="different"))
        self.assertEqual(self.wait(child)[0]["status"],"done")
        self.assertEqual(self.store.messages(key),original)

    def test_a_branch_only_inherits_questions_up_to_the_selected_answer(self):
        from core import actions, turns
        self.connect(base.cli("one", "yes"), base.cli("two", "yes"))
        task, _ = self.go(mode="review", members=["one", "two"])
        key = task["id"]
        self.engine.reply(key, dict(text="one more"))
        _, messages = self.wait(key)
        for m in messages:
            if m["role"] == "review":
                slot = self.store.rows("select slot from calls where id=?", m["id"])[0]["slot"]
                self.store.write("insert into questions(task,turn,slot,who,body,reply,at) values(?,?,?,?,?,?,?)",
                                 key, m["turn"], slot, "two", '[{"question":"Which?"}]',
                                 json.dumps([str(m["turn"])]), m["started"])
        self.assertEqual([q["reply"] for q in turns.asked(self.store, key)], [["1"], ["2"]])
        point = next(m for m in messages if m["turn"] == 2 and m["role"] == "answer")
        child = actions.act(self.engine, key, dict(action="fork", source=point["id"]))["id"]
        self.assertEqual([q["reply"] for q in turns.asked(self.store, child)], [["1"]])

    def test_A10_C9(self):
        from core import actions
        self.connect(base.cli("one"))
        t,rows=self.go(members=["one"])
        key=t["id"]
        actions.manage(self.engine,key,dict(title="abc"))
        actions.manage(self.engine,key,dict(pinned=True))
        self.assertEqual(self.store.tasks("你好")[0]["hit"],rows[-1]["id"])
        self.assertEqual(self.store.tasks()[0]["pinned"],1)
        self.assertRaises(engine.Refused,actions.manage,self.engine,key,dict(title=" "))
        self.engine.delete(key)
        self.assertIsNone(self.store.task(key))
        self.assertFalse(self.store.add_note(key,"card","user","gone"))
        self.store.write("update tasks set removed=0 where id=?",key)
        self.assertEqual(self.store.task(key)["title"],"abc")
        self.assertEqual(self.store.messages(key),rows)

    def test_A8(self):
        from core import integration, copies
        import base64
        (self.project/"main.py").write_bytes(b"x=0\ny=0\n")
        (self.project/"test.py").write_bytes(b"from main import x,y\nassert x+y==3")
        work=copies.Work(self.project,["a","b"])
        self.addCleanup(work.close)
        for who,text in [("a",b"x=1\ny=0\n"),("b",b"x=0\ny=2\n")]:
            (work.people[who]/"main.py").write_bytes(text)
        pack=integration.prepare(work.changes(1))
        picks={"main.py":"@auto"}
        self.assertEqual(integration.chosen(pack,picks,{})["main.py"],b"x=1\ny=2\n")
        self.assertFalse(copies.collide(pack["files"][0]))
        for path,ok in [("test.py",False),("../test.py",True),("test.py & dir",True),("main.py",True)]:
            self.assertRaises(runner.RunError,integration.validate,pack,picks,{},path,ok)
        result=integration.validate(pack,picks,{},"test.py",True)
        self.assertEqual(result,dict(checked=1,issues=[]))
        self.assertRaises(runner.RunError,integration.validate,pack,{"main.py":"a"},{},writing=True)
        self.assertTrue(integration.validate(pack,{"main.py":"a"},{},"test.py",True)["issues"])
        self.assertRaises(runner.RunError,integration.validate,pack,{"main.py":"a"},{},writing=True)
        (work.people["b"]/"main.py").write_bytes(b"x=3\ny=0\n")
        pack=integration.prepare(work.changes(1))
        picks={"main.py":"@parts"}
        self.assertRaises(runner.RunError,integration.chosen,pack,picks,{})
        for order,want in [(["a"],b"x=1\n"),(["b"],b"x=3\n"),(["b","a"],b"x=3\nx=1\n"),(["a","b"],b"x=1\nx=3\n")]:
            self.assertEqual(integration.chosen(pack,picks,{"main.py":[order]})["main.py"],want+b"y=0\n")
        report=integration.syntax({"a.py":b"x=","a.json":b"{","a.js":b"let ="})
        self.assertEqual(len(report["issues"]),3 if config.program("node") else 2)
        self.assertEqual(report["issues"][0]["line"],1)
        pack["files"][0]["versions"]["a"]=base64.b64encode(b"x=").decode()
        self.assertRaises(runner.RunError,integration.validate,pack,{"main.py":"a"},{},writing=True)

    def test_A8_rework(self):
        from pathlib import Path
        from core import integration, copies
        self.connect(base.cli("one",access={"read":["ok"],"edit":["worker"]}),base.cli("two"))
        t,_=self.go(members=["one"])
        key=t["id"]
        src=self.project/"bad.py"
        src.write_bytes(b"x=0")
        work=copies.Work(self.project,["one","two"])
        self.addCleanup(work.close)
        (work.people["one"]/src.name).write_bytes(b"x=")
        (work.people["two"]/src.name).write_bytes(b"x=2")
        pack=integration.prepare(work.changes(1))
        picks={src.name:"one"}
        self.assertTrue(integration.validate(pack,picks,{})["issues"])
        change=self.store.save_changes(key,1,pack)
        data=dict(id=change,member="one",confirm=True,picks=picks)
        for invalid in (dict(confirm=False),dict(member="two"),dict(picks={src.name:"two"})):
            self.assertRaises(engine.Refused,integration.rework,self.engine,key,dict(data,**invalid))
        def fix(member,prompt,folder,access,*a,**kw):
            self.assertEqual(access,"edit")
            self.assertNotEqual(Path(folder),self.project)
            self.assertEqual((Path(folder)/src.name).read_bytes(),b"x=")
            (Path(folder)/src.name).write_bytes(b"x=1")
            return "fixed"
        with mock.patch.object(runner,"run",fix):
            integration.rework(self.engine,key,data)
            task,_=self.wait(key)
        self.assertEqual(task["status"],"needs_you")
        self.assertEqual(src.read_bytes(),b"x=0")
        updated=self.store.changes(key)
        self.assertFalse(updated["body"]["report"]["issues"])
        self.engine.use(key,updated["id"],picks)
        self.assertEqual(src.read_bytes(),b"x=1")

    @staticmethod
    def editor(name):
        return base.cli(name,access=dict(read=["ok"],edit=["ok"]))

    def leave(self, grant, wait=60, note="use tabs", **more):
        """Start a read-only task whose doer asks for leave, and press one of the two buttons."""
        from core import turns
        calls=[]
        def reply(member,prompt,folder,access,*args,**kw):
            calls.append((member["id"],access,prompt))
            token=re.search(r"<ask-(\w+)>",prompt)[1]
            if '"permission":"edit"' in prompt and "User answered:" not in prompt and member["id"]=="one":
                return f'I looked around.\n<ask-{token}>[{{"question":"create calc.py","permission":"edit"}}]</ask-{token}>'
            if access=="edit":
                (Path(folder)/("calc.py" if member["id"]=="one" else member["id"]+".py")).write_text("x=1\n","utf8")
                return "Wrote it"
            for word in ("COMPLETE","APPROVED","READY"):
                if f"single word {word}" in prompt:
                    return word
            return "The text of calc.py"
        with mock.patch.object(runner,"run",reply), mock.patch.object(activity,"WAIT",wait):
            key=self.engine.create(dict(dict(text="Write calc.py",members=["one"],folder=str(self.project)),**more))
            def pending():
                return self.store.pending(key,1)
            end=time.time()+10
            while not pending() and key in self.engine.running and time.time()<end: time.sleep(.02)
            if wait<1:
                while key in self.engine.running: time.sleep(.02)
            if pending():
                q=pending()[0]
                self.assertEqual(q["body"][0]["permission"],"edit")
                # Words alone, or an answer without a button, never widen the access.
                self.assertRaises(engine.Refused,turns.answer,self.engine,key,dict(id=q["id"],answers=["Yes, go ahead and change files"]))
                self.assertFalse(self.store.task(key)["setup"]["edit"])
                turns.answer(self.engine,key,dict(id=q["id"],answers=[note],grant=grant))
            end=time.time()+15
            while key in self.engine.running and time.time()<end: time.sleep(.02)
        return key,calls

    def test_leave_to_change_files_on_request(self):
        """Only the button gives it. It works while the step waits and after a pause, stays in the conversation, and a no isn't asked twice."""
        self.connect(self.editor("one"),self.editor("two"))
        for wait in (60,.1):
            with self.subTest(wait=wait):
                key,calls=self.leave(True,wait)
                task=self.store.task(key)
                self.assertEqual((task["status"],[c[1] for c in calls]),("done",["read","edit"]))
                self.assertTrue(task["setup"]["edit"] and self.store.plan(key,1)["edit"])
                self.assertNotIn(engine.READ_RULE,calls[1][2])
                self.assertIn("The user added: use tabs",calls[1][2])
                self.assertTrue((self.project/"calc.py").exists())
                self.assertEqual([f["name"] for f in files.rows(self.store,key)],["calc.py"])
                (self.project/"calc.py").unlink()
        key,calls=self.leave(False,mode="review",members=["one","two"])
        self.assertEqual((self.store.task(key)["status"],{c[1] for c in calls}),("done",{"read"}))
        self.assertEqual(sum('"permission":"edit"' in c[2] for c in calls),1)
        self.assertIn(engine.READ_REVIEW,calls[-1][2])
        self.assertFalse(self.store.task(key)["setup"]["edit"] or (self.project/"calc.py").exists())

    def test_permission_note_sent_once_in_original_language(self):
        from core import turns
        self.connect(self.editor("one"))
        note = '只看 "calc.py"\n保留缩进'
        for grant in (True, False):
            with self.subTest(grant=grant):
                key, calls = self.leave(grant, note=note)
                prompt = calls[1][2]
                self.assertEqual(prompt.count("保留缩进"), 1)
                reply, = json.loads(prompt.split("User answered: ")[1].splitlines()[0])
                self.assertEqual(reply, (turns.YES if grant else turns.NO) + " The user added: " + note)
                self.assertEqual(turns.asked(self.store, key)[0]["body"][0]["note"], note)

    def metered_answers(self, reports, grant=None):
        """One message, one fresh model invocation per answer to a question."""
        from core import turns
        self.connect(self.editor("one"))
        calls = []
        def reply(member, prompt, folder, access, *args, **kwargs):
            watch = member["_watch"]
            events = reports[len(calls)]
            calls.append(access)
            watch.reset(tool="codex")
            for usage in events:
                watch.take("codex", {"usage": usage})
            if len(calls) == len(reports):
                return "done"
            question = dict(question="Next?")
            if grant is not None:
                question["permission"] = "edit"
            return f'<ask-{watch.code}>{json.dumps([question])}</ask-{watch.code}>'
        with mock.patch.object(runner, "run", reply):
            key = self.engine.create(dict(text="test", members=["one"], folder=str(self.project)))
            for _ in reports[1:]:
                end = time.monotonic() + 5
                while not self.store.pending(key, 1) and time.monotonic() < end:
                    time.sleep(.01)
                question, = self.store.pending(key, 1)
                turns.answer(self.engine, key, dict(id=question["id"], answers=["yes"], grant=grant))
            task, _ = self.wait(key)
        self.assertEqual(task["status"], "done")
        self.assertEqual(len(calls), len(reports))
        stats, = turns.details(self.engine, key)["stats"].values()
        return stats["tokens"]

    def test_permission_answers_count_each_invocation_once(self):
        from core import quota
        for grant in (True, False):
            with self.subTest(grant=grant):
                tokens = self.metered_answers([
                    [dict(total_tokens=40), dict(input_tokens=90, cached_input_tokens=60, output_tokens=10, total_tokens=100)],
                    [dict(input_tokens=180, cached_input_tokens=120, output_tokens=20, total_tokens=200)]], grant)
                self.assertEqual(tokens, dict(input_tokens=270, cached_input_tokens=180, output_tokens=30, total_tokens=300))
        totals = quota.Tracker(self.store).view()["members"][0]["totals"]
        self.assertEqual((totals["replies"], totals["measured"], totals["tokens"]), (2, 2, 600))

    def test_a_running_task_is_not_sent_again_for_each_word(self):
        from core import turns
        self.connect(self.editor("one"))
        go, seen = threading.Event(), []
        def reply(member, *args, **kwargs):
            seen.append(member["_watch"])
            go.wait(10)
            return "done"
        with mock.patch.object(runner, "run", reply):
            key = self.engine.create(dict(text="test", members=["one"]))
            end = time.monotonic() + 5
            while not seen and time.monotonic() < end:
                time.sleep(.01)
            try:
                before = turns.details(self.engine, key)
                seen[0].write(0, "half a sentence ")
                seen[0].begin("Read")
                self.assertEqual(turns.details(self.engine, key), before)
                now, = turns.live(self.engine, key).values()
                self.assertEqual((now["state"], now["tool"], "half a" in now["text"]), ("tool", "Read", True))
            finally:
                go.set()
            self.wait(key)

    def test_totals_include_cached_input_whoever_reports_it(self):
        from core import store
        apart = dict(input_tokens=200, output_tokens=20, thinking_tokens=9, cache_read_tokens=600, total_tokens=220)
        for usage, total in ((apart, 820), ({k: v for k, v in apart.items() if k != "total_tokens"}, 820), (dict(apart, cache_read_tokens=0), 220),
                             (dict(apart, total_tokens=820), 820),
                             (dict(input_tokens=90, cached_input_tokens=60, output_tokens=10), 100),
                             (dict(input_tokens=4, cache_creation_input_tokens=30, cache_read_input_tokens=60, output_tokens=6), 100),
                             (dict(prompt_tokens=90, completion_tokens=10, total_tokens=100, prompt_cache_hit_tokens=60), 100)):
            watch = activity.Watch()
            for _ in range(2):  # The last report counts, not the sum.
                watch.usage(dict(usage=usage))
            self.assertEqual(watch.tokens["total_tokens"], total, usage)
        watch.usage(dict(usage=dict(prompt_tokens=90, completion_tokens=10, prompt_tokens_details=dict(cached_tokens=60))))
        self.assertEqual((watch.tokens["cached_input_tokens"], watch.tokens["total_tokens"]), (60, 100))
        # Replies from before are corrected once, and nobody else's.
        rows = {1: apart, 2: dict(input_tokens=90, cached_input_tokens=60, output_tokens=10, total_tokens=100), 3: {}}
        for key, tokens in rows.items():
            self.store.write("insert into calls(id,task,turn,slot,details) values(?,?,?,?,?)", key, "t", 1, "a", json.dumps(dict(tokens=tokens)))
        for _ in range(2):
            again = store.Store()
            saved = {r["id"]: json.loads(r["details"])["tokens"] for r in again.rows("select id,details from calls")}
            again.close()
            self.assertEqual(saved, {**rows, 1: dict(apart, total_tokens=820)})

    def test_follow_up_questions_sum_independent_reports(self):
        tokens = self.metered_answers([[dict(prompt_tokens=n, completion_tokens=2)] for n in (7, 10, 14)])
        self.assertEqual(tokens, dict(prompt_tokens=31, completion_tokens=6, total_tokens=37))

    def test_missing_usage_never_looks_like_a_complete_total(self):
        from core import quota
        for reports in (([dict(total_tokens=100)], []), ([], [dict(total_tokens=100)])):
            with self.subTest(reports=reports):
                tokens = self.metered_answers(reports)
                self.assertNotIn("total_tokens", tokens)
                self.assertEqual(tokens.get("reported_tokens"), 100)
        totals = quota.Tracker(self.store).view()["members"][0]["totals"]
        self.assertEqual((totals["replies"], totals["measured"], totals["tokens"]), (2, 0, 200))
        self.assertEqual(activity.token_totals([{}, {}]), {})
        self.assertEqual(activity.token_totals([{"total_tokens": 0}, {}]), {"reported_tokens": 0})

    def test_settled_questions_stay_in_the_conversation(self):
        """One line per question, at the answer it belongs to. Branches keep it, and the next assistant knows what the user said."""
        from core import actions, turns
        self.connect(self.editor("one"),self.editor("two"))
        prompts=[]
        def reply(member,prompt,*args,**kw):
            prompts.append((member["id"],prompt))
            token=re.search(r"<ask-(\w+)>",prompt)[1]
            return "Take the red one" if "User answered:" in prompt or "RED" in prompt else f'<ask-{token}>[{{"question":"Which color?","options":["RED","blue"]}}]</ask-{token}>'
        def wait(key,ready):
            end=time.time()+10
            while not ready() and time.time()<end: time.sleep(.02)
        with mock.patch.object(runner,"run",reply):
            key=self.engine.create(dict(text="Pick",mode="compare",members=["one","two"]))
            wait(key,lambda:len(self.store.pending(key,1))==2)  # Both ask at the same time.
            self.assertEqual(turns.asked(self.store,key),[])
            first,second=self.store.pending(key,1)
            turns.answer(self.engine,key,dict(id=first["id"],answers=["RED"]))
            wait(key,lambda:any(m["role"]=="answer" and m["status"]=="done" for m in self.store.messages(key)))
            self.assertEqual([q["id"] for q in self.store.pending(key,1)],[second["id"]])  # The other one still waits.
            turns.answer(self.engine,key,dict(id=second["id"],answers=["my own words"]))
            wait(key,lambda:key not in self.engine.running)
            rows={m["id"]:m for m in self.store.messages(key)}
            seen=turns.details(self.engine,key)["asked"]
            self.assertEqual({rows[q["message"]]["who"]:q["reply"] for q in seen},{first["who"]:["RED"],second["who"]:["my own words"]})
            branch=actions.act(self.engine,key,dict(action="fork",source=max(rows)))["id"]
            self.assertEqual(sorted(q["reply"][0] for q in turns.asked(self.store,branch)),["RED","my own words"])
            self.engine.reply(key,dict(text="Go on",mode="solo",members=["one"]))
            wait(key,lambda:key not in self.engine.running)
        self.assertIn("[Asked the user: Which color? The user answered: RED]",prompts[-1][1])
        # Leave for one assistant isn't handed to the next one as leave.
        key,calls=self.leave(True,mode="review",members=["one","two"])
        self.assertNotIn(turns.YES,calls[-1][2])
        self.assertIn("The user allowed it for that work",calls[-1][2])

    def test_leave_in_other_ways_of_working(self):
        """Without a folder the task's own one is used. Step by step goes on with it. In a workflow only the step that asked gets it."""
        self.connect(self.editor("one"),self.editor("two"),self.editor("three"))
        key,calls=self.leave(True,folder="")
        self.assertTrue(self.store.task(key)["setup"]["workspace"] and (files.workspace(key)/"calc.py").exists())
        key,calls=self.leave(True,mode="review",members=["one","two"],milestones=True,rounds=3)
        self.assertEqual([c[:2] for c in calls],[("one","read"),("one","edit"),("two","read")])
        self.assertIn("Open the changed files",calls[-1][2])
        step=lambda who:dict(who=who,task="do it",model="",effort="",edit=False)
        key,calls=self.leave(True,mode="custom",members=[],steps=[step("one"),step("two")])
        self.assertEqual([s["edit"] for s in self.store.task(key)["setup"]["steps"]],[True,False])
        self.assertEqual([c[:2] for c in calls],[("one","read"),("one","edit"),("two","read")])
        # The first check asks for the workers, who then use copies. The project stays as it is.
        before=sorted(x.name for x in self.project.iterdir())
        key,calls=self.leave(True,mode="parallel",members=["one","two","three"])
        self.assertEqual([c[:2] for c in calls[:2]]+sorted(c[:2] for c in calls[2:4])+[c[:2] for c in calls[4:]],
                         [("one","read"),("one","read"),("three","edit"),("two","edit"),("one","read")])
        self.assertIn(engine.COPY_TEAM,calls[1][2])
        self.assertEqual({f["name"] for f in self.store.changes(key)["body"]["files"]},{"two.py","three.py"})
        self.assertEqual(sorted(x.name for x in self.project.iterdir()),before)

    def test_nobody_asks_where_it_cannot_be_given(self):
        """Without the file change test there is nothing to give. Leave out of Compare isn't handed on either."""
        locked=base.cli("one")
        self.connect(locked,self.editor("two"))
        for more in (dict(),dict(mode="discuss",members=["one","two"])):
            with self.subTest(more):
                key,calls=self.leave(True,**more)
                self.assertFalse(any('"permission":"edit"' in c[2] for c in calls if c[0]=="one") or self.store.task(key)["setup"]["edit"])

    def asking(self, askers, grants, **more):
        """Everyone in askers wants leave. grants says what the user presses for whom. Returns the task and all calls (who, access, prompt, folder)."""
        from core import turns
        calls=[]
        def reply(member,prompt,folder,access,*args,**kw):
            who=member["id"]; calls.append((who,access,prompt,folder))
            token=re.search(r"<ask-(\w+)>",prompt)[1]
            if access=="edit":
                (Path(folder)/"calc.py").write_text(f"by='{who}'\n","utf8"); (Path(folder)/(who+".txt")).write_text(who,"utf8")
            elif who in askers and '"permission":"edit"' in prompt and "User answered:" not in prompt:
                return f'<ask-{token}>[{{"question":"write calc.py","permission":"edit"}}]</ask-{token}>'
            for word in ("COMPLETE","APPROVED","READY"):
                if f"single word {word}" in prompt: return word
            return who+(" wrote it" if access=="edit" else " as text")
        with mock.patch.object(runner,"run",reply), mock.patch.object(activity,"WAIT",more.pop("wait",60)):
            start=more.pop("start",None) or (lambda: self.engine.create(dict(dict(text="Write calc.py",folder=str(self.project)),**more)))
            key=start(); turn=self.store.turn(key); left=dict(grants); end=time.time()+20
            while time.time()<end:
                rows=self.store.pending(key,turn)
                if key not in self.engine.running and not rows: break
                if key not in self.engine.running or len(rows)==len(left):
                    for q in sorted(rows,key=lambda q:q["who"]):
                        turns.answer(self.engine,key,dict(id=q["id"],answers=[""],grant=left.pop(q["who"]),confirm=True))
                time.sleep(.02)
            self.assertFalse(left)
        return key,calls

    def test_leave_while_comparing(self):
        """Each one gets a copy. The project stays as it is until the user picks, and the leave ends with the message."""
        from core import copies, turns
        self.connect(self.editor("one"),self.editor("two"),self.editor("three"))
        before=sorted(x.name for x in self.project.iterdir())
        for wait in (60,.1):  # While they wait, and after a pause
            with self.subTest(wait=wait):
                key,calls=self.asking(["one","two","three"],dict(one=True,two=True,three=False),wait=wait,mode="compare",members=["one","two","three"],summary="three")
                task,row=self.store.task(key),self.store.changes(key)
                self.assertEqual((task["status"],task["setup"]["edit"]),("needs_you",False))
                self.assertEqual(sorted(x.name for x in self.project.iterdir()),before)
                self.assertEqual({f["name"]:sorted(f["versions"]) for f in row["body"]["files"]},{"calc.py":["one","two"],"one.txt":["one"],"two.txt":["two"]})
                seen=copies.view(row["body"])
                self.assertTrue(seen["several"] and all(f["collide"] and not f["conflicts"] for f in seen["files"]))  # Never merged, never taken without a choice
                edits=[c for c in calls if c[1]=="edit"]
                self.assertEqual(sorted(c[0] for c in edits),["one","two"])
                self.assertTrue(all("your own copy of the project" in c[2] and engine.READ_RULE not in c[2] for c in edits))
                last=calls[-1]  # The conclusion sees both versions and can't ask for more.
                self.assertTrue(last[1]=="read" and ".versions" in last[2] and '"permission":"edit"' not in last[2])
                self.assertFalse((files.directory("tasks",key,"parallel","1")/"one").exists())
                self.assertEqual({q["body"][0]["scope"] for q in turns.asked(self.store,key)},{"copy"})
        self.engine.use(key,row["id"],{"calc.py":"two","two.txt":"two"},dict(rejected=["one.txt"]))
        self.assertEqual((self.project/"calc.py").read_text("utf8"),"by='two'\n")
        self.assertEqual(self.store.task(key)["status"],"done")
        # The next message starts read-only again.
        key,calls=self.asking([],{},start=lambda:self.engine.reply(key,dict(text="Go on",mode="compare",members=["one","two"],folder=str(self.project))) or key)
        self.assertEqual({c[1] for c in calls},{"read"})
        self.assertFalse(self.store.plan(key,2).get("grants"))

    def test_leave_for_one_while_comparing(self):
        """One version doesn't clash with anything. Without a folder everyone has a place of their own anyway."""
        from core import copies
        self.connect(self.editor("one"),self.editor("two"))
        key,calls=self.asking(["one"],dict(one=True),mode="compare",members=["one","two"])
        self.assertFalse(any(f["collide"] for f in copies.view(self.store.changes(key)["body"])["files"]))
        self.assertFalse((self.project/"calc.py").exists())
        key,calls=self.asking(["one","two"],dict(one=True,two=True),mode="compare",members=["one","two"],folder="")
        self.assertEqual((self.store.task(key)["status"],self.store.changes(key)),("done",None))
        self.assertEqual(len({c[3] for c in calls if c[1]=="edit"}),2)
        self.assertEqual(sorted(f["name"] for f in files.rows(self.store,key)),["calc.py","calc.py","one.txt","two.txt"])

    def test_leave_in_discussions_reviews_and_quotes(self):
        """One after the other, so they work in the folder itself. Leave is for one assistant in one role."""
        from core import actions
        self.connect(self.editor("one"),self.editor("two"),self.editor("three"))
        key,calls=self.asking(["one"],dict(one=True),mode="discuss",members=["one","two"],rounds=2)
        self.assertEqual([c[:2] for c in calls],[("one","read"),("one","edit"),("two","read"),("one","edit"),("two","read")])
        self.assertTrue((self.project/"calc.py").exists())
        self.assertFalse(self.store.task(key)["setup"]["edit"])
        key,calls=self.asking(["two"],dict(two=True),mode="review",members=["one","two"])
        self.assertEqual([c[:2] for c in calls],[("one","read"),("two","read"),("two","edit")])
        self.assertIn(activity.ASK_REVIEW,calls[1][2])
        self.assertIn("leave fixes to the one who did the work",calls[2][2])
        source=self.store.messages(key)[1]["id"]
        key,calls=self.asking(["three"],dict(three=True),start=lambda:actions.act(self.engine,key,dict(action="reply",source=source,targets=["three"],text="Save it"))["id"])
        self.assertEqual([c[:2] for c in calls],[("three","read"),("three","edit")])
        self.assertFalse(self.store.task(key)["setup"]["edit"])
        # Two workers of a read-only parallel task: each one asks, only one gets it.
        for name in ("calc.py","two.txt","three.txt"): (self.project/name).unlink(missing_ok=True)
        key,calls=self.asking(["two","three"],dict(two=True,three=False),mode="parallel",members=["one","two","three"])
        self.assertEqual({f["name"] for f in self.store.changes(key)["body"]["files"]},{"calc.py","two.txt"})
        self.assertFalse((self.project/"calc.py").exists() or self.store.task(key)["setup"]["edit"])

    def test_leave_blocks_other_tasks_and_ends_with_the_assistant(self):
        """Another task in the folder has to finish first. After a stop, going on needs a yes, and someone else has to ask again."""
        from core import turns
        self.connect(self.editor("one"),self.editor("two"),self.editor("three"))
        def reply(member,prompt,folder,access,*args,**kw):
            token=re.search(r"<ask-(\w+)>",prompt)[1]
            if access=="edit": raise runner.RunError("broken")
            return "text" if member["id"]!="one" else f'<ask-{token}>[{{"question":"write","permission":"edit"}}]</ask-{token}>'
        with mock.patch.object(runner,"run",reply):
            key=self.engine.create(dict(text="x",mode="compare",members=["one","two"],folder=str(self.project)))
            end=time.time()+10
            while not self.store.pending(key,1) and time.time()<end: time.sleep(.02)
            q=self.store.pending(key,1)[0]
            self.engine.running["0"*12]=dict(setup=dict(self.engine.running[key]["setup"]),stop=threading.Event())
            self.assertRaises(engine.Refused,turns.answer,self.engine,key,dict(id=q["id"],answers=[""],grant=True))
            self.assertFalse(self.engine.running[key]["setup"].get("grants"))
            self.engine.running.pop("0"*12)
            turns.answer(self.engine,key,dict(id=q["id"],answers=[""],grant=True))
            while key in self.engine.running and time.time()<end: time.sleep(.02)
        self.assertTrue(turns.details(self.engine,key)["grant"])
        slot=turns.details(self.engine,key)["unfinished"][0]["slot"]
        seen=[]
        with mock.patch.object(runner,"run",lambda member,prompt,folder,access,*a,**k:seen.append((member["id"],access)) or "text"):
            self.assertRaises(engine.Refused,turns.resume,self.engine,key,dict(replace={slot:"three"}))
            turns.resume(self.engine,key,dict(replace={slot:"three"},confirm=True))
            while key in self.engine.running and time.time()<end: time.sleep(.02)
        self.assertEqual(seen,[("three","read")])

    def test_leave_lasts_through_a_long_step(self):
        """A step can take several rounds. Leave from the first one still counts in the next."""
        self.connect(self.editor("one"))
        seen=[]
        def reply(member,prompt,folder,access,*args,**kw):
            seen.append(access); token=re.search(r"<ask-(\w+)>",prompt)[1]
            if len(seen)==1: return f'<ask-{token}>[{{"question":"write","permission":"edit"}}]</ask-{token}>'
            return "part one" if len(seen)==2 else "done"
        from core import pace, turns
        first=[True]
        def more(text,token):
            again=text=="part one" and first and first.pop()
            return text,bool(again)
        with mock.patch.object(runner,"run",reply), mock.patch.object(pace,"more",more):
            key=self.engine.create(dict(text="x",members=["one"],folder=str(self.project)))
            end=time.time()+10
            while not self.store.pending(key,1) and time.time()<end: time.sleep(.02)
            turns.answer(self.engine,key,dict(id=self.store.pending(key,1)[0]["id"],answers=[""],grant=True))
            while key in self.engine.running and time.time()<end: time.sleep(.02)
        self.assertEqual(seen,["read","edit","edit"])

    def test_access_switched_while_running(self):
        """The choice next to the folder counts from the next step on. Another task in the same folder still blocks it."""
        from core import turns
        self.connect(self.editor("one"),self.editor("two"))
        go,seen=threading.Event(),[]
        def reply(member,prompt,folder,access,*args,**kw):
            seen.append((member["id"],access))
            if len(seen)==1: go.wait(10)
            return ("CONTINUE" if len(seen)==2 else "COMPLETE") if member["id"]=="two" else "work"
        with mock.patch.object(runner,"run",reply):
            key=self.engine.create(dict(text="x",mode="review",members=["one","two"],milestones=True,rounds=3,folder=str(self.project)))
            while not seen: time.sleep(.02)
            other=dict(setup=dict(self.engine.running[key]["setup"]),stop=threading.Event())
            self.engine.running["0"*12]=other
            self.assertRaises(engine.Refused,turns.switch,self.engine,key,dict(edit=True))
            self.assertFalse(self.engine.running[key]["setup"]["edit"])
            self.engine.running.pop("0"*12)
            turns.switch(self.engine,key,dict(edit=True))
            go.set()
            while key in self.engine.running: time.sleep(.02)
        self.assertEqual(seen,[("one","read"),("two","read"),("one","edit"),("two","read")])
        self.assertTrue(self.store.task(key)["setup"]["edit"])
        self.assertRaises(engine.Refused,turns.switch,self.engine,key,dict(edit=False))  # Finished. The next message carries it.

    def test_a_substitutes_permission_stays_with_the_substitute(self):
        from core import turns
        self.connect(*(self.editor(name) for name in ("one", "two", "three")))
        def fail_first(member, *args, **kwargs):
            if member["id"] == "one":
                raise runner.RunError("interrupted")
            return "ok"
        with mock.patch.object(runner, "run", fail_first):
            task, _ = self.go(mode="discuss", members=["one", "two"], rounds=2, folder=str(self.project))
        key = task["id"]
        def take_over():
            turns.resume(self.engine, key, dict(replace={"one:answer:1": "three"}))
            return key
        _, calls = self.asking(["three"], dict(three=True), start=take_over)
        self.assertEqual([c[:2] for c in calls], [("three","read"), ("three","edit"), ("one","read")])

    def test_switching_to_read_only_ends_every_leave(self):
        from core import turns
        self.connect(self.editor("one"), self.editor("two"))
        plan = self.engine.setup(dict(mode="review", members=["one", "two"], folder=str(self.project), milestones=True, rounds=3))
        turns.give(plan, "two:review:1", "two")
        self.store.begin("t", plan, "x", "x")
        self.store.write("insert or replace into plans values(?,?,?)", "t", 1, json.dumps(plan))
        self.store.set_task("t", "stopped")
        self.assertTrue(turns.allowed(self.store.plan("t", 1), "two:review:2", "two"))
        turns.switch(self.engine, "t", dict(edit=False))
        self.assertFalse(turns.allowed(self.store.plan("t", 1), "two:review:2", "two"))

    def test_unfinished_changes_are_not_passed_on_to_a_substitute(self):
        from core import turns
        self.connect(*(self.editor(name) for name in ("one", "two", "three")))
        def half(member, prompt, folder, access, *args, **kwargs):
            token = re.search(r"<ask-(\w+)>", prompt)[1]
            if member["id"] != "one":
                return "only words"
            if access != "edit":
                return f'<ask-{token}>[{{"question":"create calc.py","permission":"edit"}}]</ask-{token}>'
            (Path(folder) / "calc.py").write_text("half", "utf8")
            raise runner.RunError("interrupted")
        with mock.patch.object(runner, "run", half):
            key = self.engine.create(dict(text="x", mode="compare", members=["one", "two"], folder=str(self.project)))
            end = time.time() + 10
            while not self.store.pending(key, 1) and time.time() < end:
                time.sleep(.02)
            turns.answer(self.engine, key, dict(id=self.store.pending(key, 1)[0]["id"], answers=[""], grant=True))
            self.wait(key)
            self.assertEqual(self.store.changes(key)["body"]["failed"], ["one"])
            turns.resume(self.engine, key, dict(replace={"one:answer:1": "three"}, confirm=True))
            task, rows = self.wait(key)
        self.assertEqual((task["status"], rows[-1]["who"], self.store.plan(key, 1)["copies"]), ("done", "three", []))
        body = self.store.changes(key)["body"]  # Still marked as unfinished, and still under the first name
        self.assertEqual((body["failed"], [list(f["versions"]) for f in body["files"]]), (["one"], [["one"]]))

    def test_a_substitute_reviewer_without_files_is_named(self):
        from core import turns
        self.connect(self.editor("one"), base.cli("two"), dict(id="web", name="Web", kind="api", style="openai-chat", base_url="http://127.0.0.1:9/v1", models=["m"]))
        def reply(member, *args, **kwargs):
            if member["id"] == "two":
                raise runner.RunError("interrupted")
            return "APPROVED" if member["id"] == "web" else "ok"
        with mock.patch.object(runner, "run", reply):
            task, _ = self.go(mode="review", members=["one", "two"], folder=str(self.project), edit=True, milestones=False)
            turns.resume(self.engine, task["id"], dict(replace={"two:review:1": "web"}, confirm=True))
            task, _ = self.wait(task["id"])
        self.assertEqual(task["status"], "needs_you")
        self.assertIn("Web approved the text but can't open", task["note"])

    def test_an_old_window_cannot_change_access_or_resume_a_later_turn(self):
        from core import turns
        self.connect(self.editor("one"), self.editor("two"))
        with mock.patch.object(runner, "run", return_value="ok"):
            task, _ = self.go(members=["one"], folder=str(self.project))
        key = task["id"]
        with mock.patch.object(runner, "run", side_effect=runner.RunError("interrupted")):
            self.engine.reply(key, dict(text="next", members=["two"]))
            self.wait(key)
            with self.assertRaises(engine.Refused):
                turns.switch(self.engine, key, dict(turn=1, edit=True))
            self.assertFalse(self.store.plan(key, 2)["edit"])
            with self.assertRaises(engine.Refused):
                turns.resume(self.engine, key, dict(turn=1))

    def test_read_only_applies_to_the_next_call_after_a_question(self):
        from core import turns
        self.connect(self.editor("one"))
        calls = []
        def ask(member, prompt, folder, access, *args, **kwargs):
            calls.append((access, prompt))
            token = re.search(r"<ask-(\w+)>", prompt)[1]
            return "done" if len(calls) > 1 else f'<ask-{token}>[{{"question":"Which file?"}}]</ask-{token}>'
        with mock.patch.object(runner, "run", ask):
            key = self.engine.create(dict(text="edit", members=["one"], edit=True, folder=str(self.project)))
            end = time.time() + 10
            while not self.store.pending(key, 1) and time.time() < end:
                time.sleep(.02)
            turns.switch(self.engine, key, dict(edit=False))
            turns.answer(self.engine, key, dict(id=self.store.pending(key, 1)[0]["id"], answers=["yes"]))
            self.wait(key)
        self.assertEqual([a for a, _ in calls], ["edit", "read"])
        self.assertIn(engine.READ_RULE, calls[-1][1])

    def test_queued_messages_follow_the_access_of_the_conversation(self):
        """Turning access off and on again, or giving leave with the button, must not end with a queued message that takes it away."""
        from core import turns
        self.connect(self.editor("one"), self.editor("two"))
        for start, queued, expected in ((True, True, "edit"), (False, False, "edit"), (True, False, "read")):
            with self.subTest(start=start, queued=queued):
                calls, gate = [], threading.Event()
                def reply(member, prompt, folder, access, *args, **kw):
                    calls.append(access)
                    token = re.search(r"<ask-(\w+)>", prompt)[1]
                    if not start and len(calls) == 1:
                        return f'<ask-{token}>[{{"question":"write","permission":"edit"}}]</ask-{token}>'
                    if start and len(calls) == 1:
                        gate.wait(10)
                    return "done"
                def until(ready):
                    end = time.time() + 10
                    while not ready() and time.time() < end: time.sleep(.02)
                    self.assertTrue(ready())
                with mock.patch.object(runner, "run", reply):
                    key = self.engine.create(dict(text="x", members=["one"], edit=start, folder=str(self.project)))
                    until(lambda: calls if start else self.store.pending(key, 1))
                    other = expected == "read"  # A message for someone else keeps what the user chose for it.
                    self.engine.queue(key, dict(turn=1, text="next", members=["two" if other else "one"], edit=queued, base_edit=start))
                    if start:
                        for edit in (False, True):
                            turns.switch(self.engine, key, dict(turn=1, edit=edit))
                        gate.set()
                    else:
                        turns.answer(self.engine, key, dict(id=self.store.pending(key, 1)[0]["id"], answers=[""], grant=True))
                    until(lambda: self.store.turn(key) == 2 and key not in self.engine.running)
                self.assertEqual(calls[-1], expected)
                self.assertEqual(self.store.task(key)["setup"]["edit"], expected == "edit")

    def test_read_only_reaches_queued_work_and_rejects_stale_edit_requests(self):
        from core import turns
        self.connect(self.editor("one"))
        started, finish, calls = threading.Event(), threading.Event(), []
        def hold(member, prompt, folder, access, *args, **kwargs):
            calls.append(access)
            started.set()
            finish.wait(10)
            return "done"
        with mock.patch.object(runner, "run", hold):
            key = self.engine.create(dict(text="edit", members=["one"], edit=True, folder=str(self.project)))
            body = dict(turn=1, text="next", edit=True, base_edit=True)
            try:
                self.assertTrue(started.wait(5))
                self.engine.queue(key, body)
                turns.switch(self.engine, key, dict(turn=1, edit=False))
                with self.subTest("second window"):
                    with self.assertRaises(engine.Refused):
                        self.engine.queue(key, dict(body, text="late"))
            finally:
                finish.set()
                end = time.monotonic() + 10
                while time.monotonic() < end:
                    with self.engine.lock:
                        if key not in self.engine.running:
                            break
                    time.sleep(.02)
            self.assertEqual(calls, ["edit", "read"])
            self.assertFalse(self.store.task(key)["setup"]["edit"])
            self.assertEqual(self.engine.queued(key), [])
            with self.assertRaises(engine.Refused):
                self.engine.reply(key, dict(body, turn=2))
            with self.assertRaises(engine.Refused):
                self.engine.reply(key, dict(body, base_edit=False))
            self.engine.reply(key, dict(body, turn=2, base_edit=False))
            self.wait(key)
            self.assertEqual(calls[-1], "edit")

    def test_revoking_access_keeps_the_folder_busy_until_the_writer_returns(self):
        from core import turns
        self.connect(self.editor("one"))
        writing, finish = threading.Event(), threading.Event()
        def hold(*args, **kwargs):
            writing.set()
            finish.wait(10)
            return "done"
        data = dict(text="edit", members=["one"], edit=True, folder=str(self.project))
        with mock.patch.object(runner, "run", hold):
            key = self.engine.create(data)
            try:
                self.assertTrue(writing.wait(5))
                turns.switch(self.engine, key, dict(edit=False))
                with self.assertRaises(engine.Refused):
                    self.engine.create(dict(data, edit=False))
            finally:
                finish.set()
                self.wait(key)

    def test_grant_rechecks_the_folder_and_accepts_an_empty_note_list(self):
        from core import turns
        self.connect(self.editor("one"))
        def ask(member, prompt, folder, access, *args, **kwargs):
            token = re.search(r"<ask-(\w+)>", prompt)[1]
            if access == "edit":
                return "done"
            return f'<ask-{token}>[{{"question":"write","permission":"edit"}}]</ask-{token}>'
        with mock.patch.object(runner, "run", ask):
            key = self.engine.create(dict(text="edit", members=["one"], folder=str(self.project)))
            end = time.time() + 10
            while not self.store.pending(key, 1) and time.time() < end:
                time.sleep(.02)
            q = self.store.pending(key, 1)[0]
            answer = dict(id=q["id"], answers=[""], grant=True)
            saved = self.project.with_name("original")
            self.project.rename(saved)
            self.project.mkdir()
            with self.assertRaises(engine.Refused):
                turns.answer(self.engine, key, answer)
            self.project.rmdir()
            saved.rename(self.project)
            turns.answer(self.engine, key, dict(answer, answers=[]))
            self.assertEqual(self.wait(key)[0]["status"], "done")

    def test_daily_model_lists(self):
        """Read once a day. What changed waits until the user has seen it."""
        from core import models, server
        member=self.connect(base.cli("one")) or config.members()[0][0]
        lists=[{"a":dict(name="A",efforts=["low"]),"b":dict(name="B")},{"a":dict(name="A",efforts=["low","high"]),"c":dict(name="C")}]
        turn=[0]
        with mock.patch.object(models,"tool",lambda m:"codex"), mock.patch.object(config,"program",lambda x:"x"), \
             mock.patch.object(models,"from_codex",lambda *a:lists[turn[0]]):
            hub=mock.Mock(listing=threading.Lock(),store=self.store)
            hub.listable=lambda:server.Hub.listable(hub); hub.refresh_models=lambda d:server.Hub.refresh_models(hub,d)
            def day():
                out=server.Hub.daily_models(hub)["started"]
                time.sleep(.05)
                end=time.time()+5
                while (hub.listing.locked() or out and not models.saved()["daily"]) and time.time()<end: time.sleep(.02)
                return out
            self.assertTrue(day())
            self.assertFalse(day())
            self.assertIsNone(models.news(member))  # The first list is no news.
            models.change("default","one",["b",""]); models.change("daily","day","2000-01-01"); turn[0]=1
            self.assertTrue(server.Hub.daily_models(hub)["started"])
            end=time.time()+5
            while models.saved()["daily"]["day"]=="2000-01-01" and time.time()<end: time.sleep(.02)
            news=models.news(member)
            self.assertEqual((news["added"],news["gone"],[x["name"] for x in news["efforts"]]),(["C"],["B"],["A"]))
            models.seen(["one"])
            self.assertIsNone(models.news(member))
            models.change("daily","day","2000-01-01")
            with mock.patch.object(models,"from_codex",side_effect=runner.RunError("offline")):
                server.Hub.daily_models(hub); time.sleep(.3)
            self.assertEqual(models.saved()["daily"]["day"],"2000-01-01")  # Tried again at the next opening

    def test_deleting_for_good(self):
        """The trash keeps a task for ten days. After that, or when asked, nothing of it is left, and branches keep their files."""
        import os, stat
        from core import actions
        self.connect(base.cli("one"))
        def filled():
            t,rows=self.go(members=["one"],folder=str(self.project))
            key,last=t["id"],rows[-1]["id"]
            files.record(self.store,"shared.txt","added",io.BytesIO(b"shared"),6,key,last)
            self.store.write("insert into notes(task,kind,at,who,body,upto) values(?,?,?,?,?,0)",key,"card",1,"user","PRIVATE-WORDS")
            work=files.workspace(key)
            (work/"made.txt").write_text("x","utf8")
            (work/"locked.txt").write_text("x","utf8")
            os.chmod(work/"locked.txt",stat.S_IREAD)
            return key,last
        def left(key):
            tables=[r["name"] for r in self.store.rows("select name from sqlite_master where type='table'")]
            return [n for n in tables if any("task"==c["name"] for c in self.store.rows(f"pragma table_info({n})")) and self.store.rows(f"select 1 from {n} where task=?",key)]
        (self.project/"mine.txt").write_text("mine","utf8")
        key,last=filled()
        branch=actions.act(self.engine,key,dict(action="fork",source=last))["id"]
        asset=self.store.rows("select id from assets where task=?",key)[0]["id"]
        self.assertRaises(engine.Refused,self.engine.purge,key)  # Not in the trash
        self.engine.delete(key)
        self.engine.expire()
        self.assertTrue(left(key))  # Ten days aren't over.
        self.engine.purge(key)
        self.assertEqual((left(key),self.store.rows("select 1 from tasks where id=?",key),self.store.rows("select * from leftovers")),([],[],[]))
        self.assertFalse((config.LOCAL/"tasks"/key).exists())
        self.assertEqual((self.project/"mine.txt").read_text("utf8"),"mine")
        self.assertRaises(engine.Refused,self.engine.purge,key)
        # The branch still opens its file. When the branch goes too, the file goes with it.
        row=files.rows(self.store,branch)
        self.assertEqual([(r["id"],files.location(r).read_bytes()) for r in row],[(asset,b"shared")])
        self.assertIsNone(self.store.task(branch)["parent"])
        self.engine.delete(branch)
        self.engine.expire(time.time()+9.9*86400)
        self.assertTrue(files.rows(self.store,branch))
        self.engine.expire(time.time()+10.1*86400)
        self.assertFalse((config.LOCAL/"files"/asset).exists())
        self.assertEqual(left(branch),[])
        for page in config.LOCAL.glob("hub.db*"):
            self.assertNotIn(b"PRIVATE-WORDS",page.read_bytes())
        # Pieces that an older version left in unused parts of the file are gone as well.
        self.store.db.execute("pragma secure_delete=off")
        self.store.write("insert into notes(task,kind,at,who,body,upto) values('x','card',1,'user',?,0)","OLD-REMAINS"*50)
        self.store.write("delete from notes where task='x'")
        self.assertIn(b"OLD-REMAINS",(config.LOCAL/"hub.db").read_bytes())
        self.store.write("pragma user_version=0")
        self.engine.expire()
        self.assertNotIn(b"OLD-REMAINS",(config.LOCAL/"hub.db").read_bytes())
        # A folder that can't be removed now is tried again. Nothing outside the two places is ever removed.
        key,_=filled()
        self.engine.delete(key)
        with mock.patch.object(files.shutil,"rmtree"):
            self.engine.purge(key)
        self.assertEqual(len(self.store.rows("select * from leftovers")),2)
        for wrong in ("tasks","files/..","../x","tasks/../../x",str(self.project)):
            self.store.write("insert into leftovers values(?)",wrong)
        self.engine.expire()
        self.assertFalse((config.LOCAL/"tasks"/key).exists())
        self.assertTrue((config.LOCAL/"files").exists() and (self.project/"mine.txt").exists())
        self.assertEqual(len(self.store.rows("select * from leftovers")),5)

    def test_ask_for_changes(self):
        """Approve one file, turn one down, ask for changes in one. Nothing gets lost and the project waits."""
        from pathlib import Path
        from core import integration, copies
        self.connect(base.cli("one",access={"read":["ok"],"edit":["worker"]}),base.cli("two",access={"read":["ok"],"edit":["worker"]}))
        t,_=self.go(members=["one"])
        key=t["id"]
        for name in ("good","bad","both"):
            (self.project/f"{name}.txt").write_bytes(b"old")
        work=copies.Work(self.project,["one","two"])
        self.addCleanup(work.close)
        for who,name in (("two","good"),("one","bad"),("one","fix"),("one","open"),("one","both"),("two","both")):
            (work.people[who]/f"{name}.txt").write_text(f"{name} by {who}","utf8")
        pack=integration.prepare(work.changes(1))
        change=self.store.save_changes(key,1,pack)
        data=dict(id=change,member="one",confirm=True,picks={"good.txt":"two","fix.txt":"one","open.txt":"one"},
                  notes={"fix.txt":"make it shorter"},approved=["good.txt"],rejected=["bad.txt"])
        for wrong in (dict(notes={}),dict(notes={"fix.txt":" "}),dict(notes={"bad.txt":"x"}),dict(notes={"good.txt":"x"}),dict(approved=["bad.txt"]),dict(rejected=["fix.txt"]),dict(rejected=["none"]),dict(confirm=False)):
            self.assertRaises(engine.Refused,integration.rework,self.engine,key,dict(data,**wrong))
        (self.project/"unrelated.txt").write_bytes(b"the user goes on working")
        def fix(member,prompt,folder,access,*a,**kw):
            place=Path(folder)
            self.assertNotEqual(place,self.project)
            self.assertIn("fix.txt: make it shorter",prompt)
            self.assertIn("Leave the files as they are: bad.txt",prompt)
            self.assertEqual([(place/f"{x}.txt").read_text("utf8") for x in ("good","bad","both","fix","open")],["good by two","old","old","fix by one","open by one"])
            (place/"fix.txt").write_text("short","utf8")
            return "done"
        with mock.patch.object(runner,"run",fix):
            integration.rework(self.engine,key,data)
            task,rows=self.wait(key)
        self.assertEqual((task["status"],rows[-2]["text"]),("needs_you","fix.txt: make it shorter"))
        from core import turns
        with self.assertRaises(engine.Refused):
            turns.switch(self.engine, key, dict(edit=True))
        self.assertFalse(self.store.task(key)["setup"]["edit"])
        self.assertFalse((self.project/"fix.txt").exists())
        found=self.store.changes(key)
        files={r["name"]:r for r in copies.view(found["body"])["files"]}
        self.assertEqual({n:(r["kept"],r["rejected"],r["collide"],[v["who"] for v in r["versions"]]) for n,r in files.items()},{
            "good.txt":(True,False,False,["two"]),"fix.txt":(False,False,False,["one"]),"open.txt":(False,False,False,["one"]),
            "bad.txt":(False,True,False,["one"]),"both.txt":(False,False,True,["one","two"])})
        self.assertIsNone(found["body"]["approved"])
        self.assertEqual(copies.waiting(found["body"]),4)
        self.engine.use(key,found["id"],{"good.txt":"two","fix.txt":"one"},dict(rejected=["bad.txt"]))
        self.assertEqual([(self.project/f"{x}.txt").read_text("utf8") for x in ("good","fix","bad")],["good by two","short","old"])
        # Some files are in the project already. The others can still be sent back, and a file turned down before can be taken.
        data=dict(id=found["id"],member="one",confirm=True,picks={"open.txt":"one"},notes={"open.txt":"again"},rejected=["bad.txt"])
        with mock.patch.object(runner,"run",lambda m,p,folder,*a,**k: (Path(folder)/"open.txt").write_text("new","utf8") and "ok"):
            integration.rework(self.engine,key,data)
            self.wait(key)
        found=self.store.changes(key)
        self.assertEqual(sorted(r["name"] for r in found["body"]["files"]),["bad.txt","both.txt","open.txt"])
        self.engine.use(key,found["id"],{"open.txt":"one","bad.txt":"one","both.txt":"two"})
        self.assertEqual([(self.project/f"{x}.txt").read_text("utf8") for x in ("open","bad","both")],["new","bad by one","both by two"])
        self.assertEqual(self.store.task(key)["status"],"done")

    def test_an_old_review_cannot_apply_or_resubmit_superseded_changes(self):
        from core import copies, integration
        self.connect(self.editor("one"))
        task, _ = self.go(members=["one"], folder=str(self.project))
        key = task["id"]
        work = copies.Work(self.project, ["one"])
        self.addCleanup(work.close)
        target = work.people["one"] / "change.txt"
        target.write_text("old", "utf8")
        old = self.store.save_changes(key, 1, work.changes(1))
        target.write_text("new", "utf8")
        latest = self.store.save_changes(key, 2, work.changes(2))
        picks = {"change.txt": "one"}
        with self.assertRaises(engine.Refused):
            self.engine.use(key, old, picks)
        self.assertFalse((self.project / target.name).exists())
        with self.assertRaises(engine.Refused):
            integration.rework(self.engine, key, dict(id=old, member="one", confirm=True,
                               picks=picks, notes={"change.txt": "fix"}))
        self.engine.use(key, latest, picks)
        self.assertEqual((self.project / target.name).read_text("utf8"), "new")

    def test_parallel_reviewer_keeps_a_copy_even_when_workers_changed_nothing(self):
        from core import turns
        self.connect(self.editor("one"), self.editor("two"))
        def answer(member, prompt, folder, access, *args, **kwargs):
            if "single word READY" in prompt:
                return "READY"
            if member["id"] == "two":
                return "nothing to change"
            if access == "read":
                token = re.search(r"<ask-(\w+)>", prompt)[1]
                return f'<ask-{token}>[{{"question":"run checks","permission":"edit"}}]</ask-{token}>'
            (Path(folder) / "review.txt").write_text("test", "utf8")
            return "APPROVED"
        with mock.patch.object(runner, "run", answer):
            key = self.engine.create(dict(text="check", mode="parallel", members=["one","two"],
                                          folder=str(self.project), edit=True))
            end = time.time() + 10
            while not self.store.pending(key, 1) and time.time() < end:
                time.sleep(.02)
            q = self.store.pending(key, 1)[0]
            turns.answer(self.engine, key, dict(id=q["id"], answers=[""], grant=True))
            task, _ = self.wait(key)
        self.assertEqual(task["status"], "done")
        self.assertFalse((self.project / "review.txt").exists())
        self.assertEqual(q["body"][0]["scope"], "check")

    def test_parallel_review_copies_do_not_pile_up(self):
        self.connect(self.editor("one"), self.editor("two"))
        counts = []
        def answer(member, prompt, folder, access, *args, **kwargs):
            if "single word READY" in prompt:
                return "READY"
            if member["id"] == "two":
                (Path(folder) / "new.txt").write_text("new", "utf8")
                return "ready for review"
            counts.append(len(list(Path(folder).parent.glob("0-review-*"))))
            return "COMPLETE" if len(counts) == 3 else "CONTINUE"
        with mock.patch.object(runner, "run", answer):
            task, _ = self.go(mode="parallel", members=["one","two"], edit=True,
                              folder=str(self.project), milestones=True, rounds=3)
        self.assertEqual(task["status"], "needs_you")
        self.assertEqual(counts, [1, 1, 1])

    def test_A8_rounds(self):
        self.connect(base.cli("one"),base.cli("two"))
        t,rows=self.go(mode="parallel",members=["one","two"],milestones=True,rounds=2)
        self.assertEqual([m["role"] for m in rows],["task","preflight","answer","review","answer","review"])
        self.assertRaises(engine.Refused,self.engine.create,dict(text="a",mode="parallel",members=["one","two"],milestones=True,rounds=101))

    def play(self, *verdicts, **setup):
        """Run a review with these verdicts in this order. Returns the task, the roles and steps, and the prompts."""
        queue, prompts = list(verdicts), []
        def answer(member, prompt, *args, **kw):
            judge = "Start your reply with the single word" in prompt
            prompts.append((judge, prompt))
            return queue.pop(0) if judge else "work"
        with mock.patch.object(runner, "run", answer):
            task, rows = self.go(**{"mode": "review", "members": ["one", "two"], **setup})
        self.assertFalse(queue, "Every verdict was asked for")
        return task, [(m["role"], m["info"].get("step")) for m in rows[1:]], prompts

    def test_rework_final_review(self):
        self.connect(base.cli("one"), base.cli("two"))
        fix = [("answer", None), ("review", None)]
        for verdicts, reviews, status, outcome in (
                (["APPROVED"], 1, "done", None),
                (["CHANGES a", "APPROVED"], 2, "done", None),
                (["CHANGES a", "CHANGES a", "CHANGES a"], 3, "needs_you", "changes"),  # Two fixes, then the user decides.
                (["BLOCKED a", "BLOCKED a", "BLOCKED a", "BLOCKED a"], 4, "needs_you", "blocked"),  # Three tries at a serious problem
                (["CHANGES a", "BLOCKED b", "BLOCKED b", "BLOCKED b", "BLOCKED b"], 5, "needs_you", "blocked"),
                (["BLOCKED a", "BLOCKED a", "BLOCKED a", "CHANGES b"], 4, "needs_you", "changes")):
            task, rows, prompts = self.play(*verdicts)
            self.assertEqual((rows, task["status"], self.store.plan(task["id"], 1).get("outcome")), (fix * reviews, status, outcome), verdicts)
            judged = [p for judge, p in prompts if judge]
            self.assertNotIn("This work was sent back", judged[0])
            self.assertTrue(all("This work was sent back" in p for p in judged[1:]))
            # What the reviewer is told fits what happens next: serious problems go back three times, the others twice.
            serious = [sum(v.startswith("BLOCKED") for v in verdicts[:i]) for i in range(reviews)]
            for i, prompt in enumerate(judged):
                self.assertEqual("The work won't be sent back again" in prompt, serious[i] == 3, (verdicts, i))
                self.assertEqual("Only a serious problem goes back now" in prompt, i > 1 and serious[i] < 3, (verdicts, i))
                self.assertEqual("which choices the user has" in prompt, i > 1, (verdicts, i))
        self.assertRaises(engine.Refused, self.engine.create, dict(text="a", mode="review", members=["one", "two"], rounds=4))
        task, rows, _ = self.play("BLOCKED a", rounds=1)  # The user asked for one review and no fixes.
        self.assertEqual((rows, task["status"]), (fix, "needs_you"))

    def test_rework_step_by_step(self):
        self.connect(base.cli("one"), base.cli("two"))
        one, two, three = ([("answer", n), ("review", n)] for n in (1, 2, 3))
        # An open point goes back once, then moves on to the next round.
        task, rows, prompts = self.play("CHANGES a", "CHANGES a", "COMPLETE", milestones=True, rounds=5)
        self.assertEqual((rows, task["status"]), (one * 2 + two, "done"))
        self.assertIn("The next round starts with it", prompts[3][1])
        self.assertIn("Only a serious problem goes back now", prompts[3][1])
        self.assertNotIn("the user decides", prompts[3][1])
        self.assertIn("The last review left points open. Fix them first", prompts[4][1])
        # A step that passed needs no second look.
        task, rows, prompts = self.play("CONTINUE", "COMPLETE", milestones=True)
        self.assertEqual((rows, task["status"]), (one + two, "done"))
        self.assertIn("Do only the next step", prompts[2][1])
        # APPROVED for one step doesn't end the whole task.
        task, rows, _ = self.play("APPROVED", "COMPLETE", milestones=True)
        self.assertEqual(rows, one + two)
        # The last step gets two fixes, even before the round limit. Then no further round begins.
        task, rows, _ = self.play("CHANGES LAST a", "CHANGES a", "CHANGES a", milestones=True, rounds=9)  # LAST holds, even if it is left out later.
        self.assertEqual((task["status"], self.store.plan(task["id"], 1).get("outcome"), len([r for r in rows if r[0] == "review"])), ("needs_you", "changes", 3))
        task, rows, _ = self.play("CONTINUE", "CHANGES LAST a", "CHANGES LAST a", "CHANGES LAST a", milestones=True, rounds=9)
        self.assertEqual((rows, self.store.plan(task["id"], 1)["outcome"]), (one + two * 3, "changes"))
        task, rows, _ = self.play("CHANGES a", "CHANGES a", "CHANGES a", milestones=True, rounds=1)
        self.assertEqual((rows, task["status"]), (one * 3, "needs_you"))
        # A serious problem is never carried over.
        task, rows, prompts = self.play("CONTINUE", *["BLOCKED a"] * 4, milestones=True, rounds=9)
        judged = [p for judge, p in prompts if judge][1:]
        self.assertEqual(["Only a serious problem goes back now" in p for p in judged], [False, True, True, False])
        self.assertEqual(["the work stops and the user decides from your reply" in p for p in judged], [False, False, False, True])
        self.assertEqual((rows, self.store.plan(task["id"], 1)["outcome"]), (one + two * 4, "blocked"))
        task, rows, _ = self.play("CONTINUE", "CONTINUE", milestones=True, rounds=2)
        self.assertEqual((task["status"], self.store.plan(task["id"], 1).get("outcome")), ("needs_you", None))
        self.assertIn("limit of 2 rounds", task["note"])

    def test_rework_parallel(self):
        self.connect(base.cli("one"), base.cli("two"))
        told = []
        def run(*verdicts, **setup):
            queue = ["READY", *verdicts]
            told.clear()
            def reply(m, p, *a, **k):
                if "Start your reply with the single word" not in p:
                    return "work"
                told.append(p)
                return queue.pop(0)
            with mock.patch.object(runner, "run", reply):
                task, rows = self.go(mode="parallel", members=["one", "two"], **setup)
            self.assertFalse(queue)
            return task["status"], self.store.plan(task["id"], 1).get("outcome"), sum(m["role"] == "review" for m in rows)
        self.assertEqual(run(*["BLOCKED x"] * 4, milestones=True, rounds=20), ("needs_you", "blocked", 4))
        self.assertEqual(["the work stops and the user decides" in p for p in told], [False] * 4 + [True])
        self.assertFalse(any("The work won't be sent back again" in p for p in told))
        self.assertEqual(run("BLOCKED x", "CONTINUE", "BLOCKED x", "COMPLETE", milestones=True, rounds=20), ("done", None, 4))
        self.assertEqual(run(*["CHANGES LAST x"] * 3, milestones=True, rounds=20), ("needs_you", "changes", 3))
        self.assertEqual(run("CHANGES x", milestones=False), ("needs_you", "changes", 1))

    def test_rework_resume_and_accept(self):
        from core import copies, turns
        self.connect(base.cli("one"), base.cli("two"))
        queue = ["work", "CHANGES a", runner.RunError("down")]
        def answer(*a, **k):
            value = queue.pop(0)
            if isinstance(value, Exception):
                raise value
            return value
        with mock.patch.object(runner, "run", answer):
            task, rows = self.go(mode="review", members=["one", "two"])
            key = task["id"]
            self.assertEqual(task["status"], "failed")
            self.assertRaises(engine.Refused, self.engine.accept, key)
            queue[:] = ["fixed", "CHANGES a", "fixed", "CHANGES a"]  # Finished steps are kept and still count.
            turns.resume(self.engine, key, {})
            task, rows = self.wait(key)
        self.assertFalse(queue)
        self.assertEqual((task["status"], turns.details(self.engine, key)["outcome"]), ("needs_you", "changes"))
        self.engine.accept(key)
        self.assertEqual(self.store.task(key)["status"], "done")
        self.assertRaises(engine.Refused, self.engine.accept, key)
        self.assertRaises(engine.Refused, self.engine.accept, "0" * 12)
        # A task that waits for something else has no result to accept.
        other, _ = self.go(mode="solo", members=["one"])
        self.store.write("update tasks set status='needs_you' where id=?", other["id"])
        self.assertRaises(engine.Refused, self.engine.accept, other["id"])
        self.assertEqual(self.store.task(other["id"])["status"], "needs_you")
        # The files of parallel work have to be picked first.
        self.store.write("update tasks set status='needs_you' where id=?", key)
        pack = dict(files=[dict(name="a", versions=dict(two="eA==")), dict(name="b", versions=dict(two=None))], used=[])
        self.store.save_changes(key, 1, pack)
        self.assertRaises(engine.Refused, self.engine.accept, key)
        self.assertEqual(copies.waiting(pack), 1)
        self.assertEqual(copies.waiting(dict(pack, used=["a"])), 0)  # A deletion never waits for the user.
        # Turning a file down is a decision too. The change stays in the list.
        saved = self.store.save_changes(key, 1, dict(pack, folder=str(self.project), approved=True, left=[]))
        for wrong in (["none"], "a", [1]):
            self.assertRaises(engine.Refused, self.engine.use, key, saved, {}, dict(rejected=wrong))
        self.assertRaises(engine.Refused, self.engine.use, key, saved, {}, {})
        with mock.patch.object(copies, "view", return_value={}):
            self.engine.use(key, saved, {}, dict(rejected=["a"]))
        kept = self.store.changes(key)["body"]
        self.assertEqual((copies.waiting(kept), kept["files"][0]["versions"], kept["used"]), (0, dict(two="eA=="), []))
        self.assertEqual(self.store.task(key)["status"], "done")
        self.store.write("update tasks set status='needs_you' where id=?", key)
        self.engine.accept(key)  # Only a deletion is left.
        # Files alone don't end a task in which someone still waits for an answer, or a step was stopped.
        self.store.write("update tasks set status='needs_you' where id=?", key)
        self.store.write("insert into questions(task,turn,slot,who,body) values(?,?,?,?,?)", key, 1, "two:answer:2", "two", '[{"question":"a","options":[]}]')
        self.assertRaisesRegex(engine.Refused, "open question", self.engine.accept, key)
        self.store.write("delete from questions where task=?", key)
        self.store.set_task(key, "needs_you", engine.LOOPED)
        self.assertRaises(engine.Refused, self.engine.accept, key)
        # Putting the last file into the project doesn't end it either.
        saved = self.store.changes(key)
        with mock.patch.object(engine.integration, "validate"), mock.patch.object(copies, "use", lambda p, x: p.update(used=dict.fromkeys(["a", "b"], "two"))), \
                mock.patch.object(copies, "view", return_value={}):
            self.store.save_changes(key, 1, dict(pack, folder=str(self.project)), saved["id"])
            self.engine.use(key, saved["id"], {"a": "two"})
            self.assertEqual(self.store.task(key)["status"], "needs_you")
            self.store.set_task(key, "needs_you", None)
            self.engine.use(key, saved["id"], {"a": "two"})
            self.assertEqual(self.store.task(key)["status"], "done")
        # A task saved with a higher limit can still be continued.
        self.store.write("update tasks set setup=? where id=?", json.dumps(dict(task["setup"], rounds=5)), key)
        self.engine.reply(key, dict(text="go on"))
        self.assertEqual(self.wait(key)[0]["setup"]["rounds"], 3)

    def test_a_failed_step_can_be_given_up(self):
        from core import actions, copies, turns
        self.connect(base.cli("one", access={"read": ["fail"]}))
        task, rows = self.go(mode="solo", members=["one"])
        key, count = task["id"], len(rows)
        details = lambda: turns.details(self.engine, key)
        self.assertEqual((task["status"], details()["abandoned"]), ("failed", False))
        self.assertRaises(engine.Refused, actions.manage, self.engine, key, dict(abandon=True, turn=9))
        actions.manage(self.engine, key, dict(abandon=True, turn=1))
        self.assertEqual((self.store.task(key)["status"], details()["abandoned"], len(self.store.messages(key))), ("stopped", True, count))
        actions.manage(self.engine, key, dict(abandon=False, turn=1))
        self.assertEqual((details()["abandoned"], len(details()["unfinished"])), (False, 1))
        self.assertEqual([self.store.task(key)[k] for k in ("status", "note")], [task["status"], task["note"]])  # As before
        actions.manage(self.engine, key, dict(abandon=True, turn=1))
        self.connect(base.cli("one"))
        self.engine.reply(key, dict(text="something else"))  # A new message starts without it.
        self.assertEqual((self.wait(key)[0]["status"], details()["abandoned"]), ("done", False))
        self.assertRaises(engine.Refused, actions.manage, self.engine, key, dict(abandon=True, turn=2))
        # Files that wait for the user stay open for a decision.
        self.store.save_changes(key, 2, dict(files=[dict(name="a", was=None, versions=dict(one="eA=="))], used=[], approved=False))
        self.store.set_task(key, "needs_you")
        actions.manage(self.engine, key, dict(abandon=True, turn=2))
        self.assertEqual((self.store.task(key)["status"], details()["abandoned"]), ("needs_you", True))
        # After that decision nothing is left, although one worker had failed.
        saved = self.store.changes(key)
        self.store.save_changes(key, 2, dict(saved["body"], folder=str(self.project), failed=["one"], left=[], stamp=1), saved["id"])
        with mock.patch.object(copies, "view", return_value={}):
            self.engine.use(key, saved["id"], {}, dict(rejected=["a"]))
        self.assertEqual(self.store.task(key)["status"], "stopped")

    def test_only_editors_take_over_a_step_that_edits(self):
        from core import turns
        self.connect(base.cli("one", access={"read": ["ok"], "edit": ["ok"]}), base.cli("two"))
        steps = [dict(who="one", task="a"), dict(who="one", task="b", edit=True)]
        for fails, refused in ((1, False), (2, True)):
            calls = []
            def answer(*a, **k):
                calls.append(1)
                if len(calls) == fails:
                    raise runner.RunError("down")
                return "work"
            with mock.patch.object(runner, "run", answer):
                task, _ = self.go(mode="custom", steps=steps, folder=str(self.project))
                key = task["id"]
                slot = turns.details(self.engine, key)["unfinished"][0]["slot"]
                self.assertEqual((task["status"], slot), ("failed", f"one:step:{fails}"))
                swap = dict(replace={slot: "two"}, confirm=True)
                if refused:
                    self.assertRaisesRegex(engine.Refused, "hasn't passed the file change check", turns.resume, self.engine, key, swap)
                else:
                    turns.resume(self.engine, key, swap)
                    self.assertEqual(self.wait(key)[0]["status"], "done")

    def test_setup_does_not_test_a_working_connection_again(self):
        from contextlib import redirect_stdout
        import io
        from core import check
        hub = base.hub
        self.connect(base.cli("one"))
        self.members(base.cli("one"), base.cli("two"))
        def run(*args):
            with mock.patch("sys.argv", ["hub.py", *args]), mock.patch.object(check, "check", return_value=(True, "fine")) as sent, redirect_stdout(io.TextIOWrapper(io.BytesIO())):
                try:
                    hub.main()
                except SystemExit:
                    pass
            return [c.args[0]["id"] for c in sent.call_args_list]
        self.assertEqual(run("check", "--yes"), ["two"])
        self.assertEqual(run("check", "--yes", "one"), ["one"])  # By name it is tested again.
        self.assertEqual(run("check"), [])
        self.members(base.cli("one", effort_args=["--other", "{effort}"]), base.cli("two"))
        rows = {r["id"]: r for r in hub.status()["members"]}
        self.assertIn("settings changed", rows["one"]["locked_because"])
        self.assertNotIn("locked_because", rows["two"])

    def test_rework_notice(self):
        from core import notify, server, words
        self.connect(base.cli("one"), base.cli("two"))
        for verdicts, told in ((["BLOCKED a"] * 4, True), (["CHANGES a"] * 3, False)):
            task, _, _ = self.play(*verdicts)
            with mock.patch.object(notify, "publish") as sent:
                server.Hub.task_done(mock.Mock(store=self.store, port=1), "needs_you", task["id"], task["setup"])
            self.assertEqual(words.say("blocked", "|").split("|")[1] in sent.call_args.args[0]["text"], told)

    def test_repeats_are_told_from_progress(self):
        from core import activity
        def codex(command, output, code=1):
            return [dict(type="item.started", item=dict(type="command_execution", command=command)),
                    dict(type="item.completed", item=dict(type="command_execution", command=command, aggregated_output=output, exit_code=code))]
        def claude(n, name, given, output):
            return [dict(type="assistant", message=dict(content=[dict(type="tool_use", id=f"t{n}", name=name, input=given)])),
                    dict(type="user", message=dict(content=[dict(type="tool_result", tool_use_id=f"t{n}", content=output)]))]
        def agy(n, output):
            return [dict(event="step_update", step_update=dict(step_index=n, state=state, step_type="tool", tool_name="run_command",
                                                                tool_info=dict(parameters=dict(command="ls"), output=output))) for state in ("ACTIVE", "DONE")]
        def seen(events, limit=activity.REPEATS):
            w = activity.Watch(limit)
            for e in events:
                w.feed((json.dumps(e) + "\n").encode())
            return w
        many = range(40)
        progress = dict(
            commands=[e for n in many for e in codex(f"make part{n}", "ok", 0)],
            results=[e for n in many for e in codex("git status", f"{n} files")],
            waiting=[e for n in many for e in codex("sleep 30; cat log", "still running", 0)],
            background=[e for n in many for e in claude(n, "BashOutput", dict(id="1"), "still running")],
            edits=[dict(type="item.completed", item=dict(type="file_change", changes=[dict(path="a.py", kind="update")])) for n in many],
            hidden=[dict(type="item.completed", item=dict(type="tool_call", tool="exec")) for n in many],
            mixed=[e for n in many for e in codex("npm test", "1 failed") + [dict(type="item.completed", item=dict(type="file_change", changes=[]))]],
            words=[dict(event="step_update", step_update=dict(step_index=1, state="ACTIVE", step_type="agent_response", text_delta="ha")) for n in many])
        for name, events in progress.items():
            w = seen(events)
            self.assertEqual((w.loop, w.stuck), (False, None), name)
        self.assertEqual(seen(progress["commands"]).tool, "command_execution")
        # A short remark before each step is no repeat, as long as the steps go on.
        def with_words(events):
            return [x for e in events for x in ([dict(type="assistant", message=dict(content=[dict(type="text", text="On to the next one.")])), e]
                                                if e["type"] == "assistant" else [e])]
        for events in ([e for n in many for e in claude(n, "Bash", dict(command="sleep 10"), "")],
                       [e for n in many for e in claude(n, "Edit", dict(file_path=f"mod_{n}.py", old_string="x"), "ok")]):
            w = seen(with_words(events))
            self.assertEqual((w.loop, w.stuck), (False, None))
        self.assertEqual(seen(with_words([e for n in range(10) for e in claude(n, "Edit", dict(file_path="a.py", old_string="x"), "not found")])).stuck["times"], 10)
        circles = dict(
            codex=([e for n in range(10) for e in codex("npm test", f"1 failed in {n}.{n}2s")], "npm test", 10),
            claude=([e for n in range(10) for e in claude(n, "Edit", dict(file_path="a.py", old_string="x"), "not found")], "Edit · a.py", 10),
            agy=([e for n in range(10) for e in agy(n, "a.txt")], "ls", 10),
            rounds=([e for n in range(6) for e in codex("npm test", "failed") + codex("git diff", "none")], "git diff", 6),
            text=([dict(type="item.completed", item=dict(type="agent_message", text="Let me try again.")) for n in range(10)], "Let me try again.", 10))
        for name, (events, what, times) in circles.items():
            self.assertEqual(seen(events).stuck, dict(what=what, times=times), name)
            self.assertTrue(seen(events).loop, name)
            self.assertIsNone(seen(events[:-1]).stuck, name)
            self.assertIsNone(seen(events, 20).stuck, name)
        w = activity.Watch()
        w.feed(b"| 0 | 0 |\n" * 200 + b"the same row of an export\n" * 49)
        self.assertIsNone(w.stuck)
        w.feed(b"the same row of an export\n")
        self.assertEqual(w.stuck["times"], 50)
        # What the page shows never holds a key.
        with mock.patch.object(config, "redact", side_effect=lambda t: t.replace("hunter2", "[hidden]")):
            self.assertEqual(seen([e for n in range(10) for e in codex("login hunter2", "no")]).stuck["what"], "login [hidden]")

    def test_a_step_in_circles_is_paused(self):
        from core import notify, server, turns, words
        program = self.project.parent / "circles.py"
        program.write_text("""import json, sys, time
text = sys.stdin.buffer.read().decode()
if 'Try another way' in text:
    print('Found another way'); sys.exit()
open('started.txt', 'a').write('x')
for n in range(400):
    print(json.dumps(dict(type='item.completed', item=dict(type='command_execution', command='npm test', aggregated_output='failed', exit_code=1))), flush=True)
    time.sleep(.05)
print('never gets here')
""", "utf8")
        one = base.cli("one", "edit")
        self.connect(dict(one, command=[one["command"][0], str(program), "{access}"]), base.cli("two"))
        for mode, members in (("solo", ["one"]), ("compare", ["one", "two"])):
            before = time.time()
            with mock.patch.object(notify, "publish") as sent:
                task, rows = self.go(mode=mode, members=members)
                key = task["id"]
                server.Hub.task_done(mock.Mock(store=self.store, engine=self.engine, port=1), "needs_you", key, task["setup"])
            self.assertLess(time.time() - before, 15)
            self.assertEqual((task["status"], task["note"]), ("needs_you", engine.LOOPED))
            self.assertIn(words.say("stuck", "|").split("|")[1], sent.call_args.args[0]["text"])
            state = turns.details(self.engine, key)
            self.assertEqual([(s["who"], s["what"], s["times"]) for s in state["stuck"]], [("one", "npm test", 10)])
            self.assertEqual([r["status"] for r in rows if r["who"] == "two"], ["done"] * (mode == "compare"))  # The others keep their answers.
            self.assertRaises(engine.Refused, self.engine.accept, key)
            turns.resume(self.engine, key, {})
            task, rows = self.wait(key)
            self.assertEqual((task["status"], rows[-1]["text"]), ("done", "Found another way"))
            self.assertEqual(turns.details(self.engine, key)["stuck"], [])
        task, _ = self.go(members=["one"])
        self.assertRaises(engine.Refused, self.engine.stop, task["id"], 7)
        self.engine.stop(task["id"], 1)
        self.assertEqual((self.store.task(task["id"])["status"], self.store.task(task["id"])["note"]), ("stopped", None))
        turns.resume(self.engine, task["id"], {"replace": {"one:answer:1": "two"}})  # Still possible later, also with someone else.
        self.assertEqual(self.wait(task["id"])[0]["status"], "done")

    def test_rework_grades(self):
        for text, whole, wanted in (
                ("**APPROVED** fine", "APPROVED", "done"), ("APPROVED\nCHANGES a", "APPROVED", "changes"), ("It is fine", "APPROVED", "changes"),
                ("CONTINUE", "APPROVED", "changes"), ("COMPLETE", "COMPLETE", "done"), ("COMPLETE\nCONTINUE", "COMPLETE", "changes"),
                ("APPROVED? No, fix the bug first.", "APPROVED", "changes"), ("**APPROVED** ?", "APPROVED", "changes"), ("APPROVED, wait, CHANGES needed", "APPROVED", "changes"),
                ("APPROVED. No CHANGES needed", "APPROVED", "done"), ("APPROVED without CHANGES", "APPROVED", "done"), ("APPROVED. The changes work", "APPROVED", "done"),
                ("CONTINUE. The task is not COMPLETE yet", "COMPLETE", "next"), ("CONTINUE, but CHANGES a", "COMPLETE", "changes"), ("APPROVED\nfine", "COMPLETE", "next"),
                ("Continue: next", "COMPLETE", "next"), ("# BLOCKED\nAPPROVED before", "APPROVED", "blocked"), ("COMPLETELY wrong", "COMPLETE", "changes")):
            self.assertEqual(engine.grade(text, whole), wanted, text)
        for text, wanted in (("READY\nok", True), ("READY? No, STOP.", False), ("READY, no STOP needed", True), ("READY but STOP first", False), ("READY\nSTOP", False)):
            self.assertEqual(engine.first(text, "READY", "STOP"), wanted, text)
        for text, wanted in (("CHANGES LAST a", True), ("**BLOCKED** LAST", True), ("CHANGES\nthe LAST step", False), ("CHANGES LASTING", False)):
            self.assertEqual(engine.last(text), wanted, text)

    def test_B2_B3_B4(self):
        import re
        self.connect(base.cli("alice"),base.cli("bob"))
        task,_=self.go(members=["alice"],text="realhistory")
        key=task["id"]
        self.store.add_note("*","memory","user",'{"on":true,"text":"PERSONAL"}')
        calls=[]
        def answer(m,p,*a,**kw):
            calls.append(p)
            token=re.search(r"<ask-(\w+)>",p)[1]
            return f"answer\n<end-{token}/>"
        with mock.patch.object(runner,"run",answer):
            self.engine.reply(key,dict(text="anon",mode="discuss",members=["alice","bob"],anonymous=True,early=True,summary="bob",rounds=10))
            self.wait(key)
            self.assertEqual(len(calls),2)
            self.engine.reply(key,dict(text="again"))
            self.wait(key)
            self.assertEqual(len(calls),4)
            for p in calls:
                self.assertNotRegex(p,"Alice|Bob|PERSONAL|realhistory")
            self.assertIn("Member B",calls[-1])
        self.assertRaises(engine.Refused,self.engine.create,dict(text="a",mode="discuss",members=["alice","bob"],rounds=11))
        with mock.patch.object(runner,"run",return_value="answer\n<end-wrong/>") as run:
            self.go(mode="discuss",members=["alice","bob"],rounds=2,early=True)
            self.assertEqual(run.call_count,4)

    def test_B5_B7_B8(self):
        from core import actions,desktop,quota
        self.connect(base.cli("one"),base.cli("two",quota={"command":["fake"]}))
        task,rows=self.go(mode="review",draft_only=True,members=["one","two"])
        self.assertEqual(len(rows),2)
        key=task["id"]
        data=dict(action="existing",source=rows[1]["id"],targets=["two"],text="check")
        with mock.patch.object(runner,"run",side_effect=["CHANGES","fixed"]):
            actions.act(self.engine,key,data)
            self.assertEqual(self.wait(key)[1][-1]["text"],"fixed")
        with mock.patch.object(runner,"run",return_value="APPROVED") as run:
            actions.act(self.engine,key,data)
            self.wait(key)
            self.assertEqual(run.call_count,1)
        self.go(mode="review",members=["one","two"])
        report=desktop.performance(self.store)
        self.assertTrue(report["members"]["one"]["done"])
        self.assertEqual(report["pairs"][0]["passed"],0)
        self.store.write("insert into paused values(?)","two")
        self.assertRaises(engine.Refused,self.engine.create,dict(text="a",members=["two"]))
        self.assertFalse(quota.Tracker(self.store).readable())
        self.assertIn("two",desktop.performance(self.store)["members"])

    def test_B9_C5(self):
        from core import desktop
        with mock.patch.object(desktop.subprocess,"run",return_value=mock.Mock(returncode=0,stdout=b"chosen")):
            self.assertEqual(desktop.picker(),dict(folder="chosen"))
        with mock.patch.object(desktop.subprocess,"run",side_effect=OSError):
            self.assertRaises(engine.Refused,desktop.picker)
        self.connect(base.cli("one","edit"))
        t,_=self.go(members=["one"])
        row,=files.rows(self.store,t["id"])
        self.assertEqual(desktop.reveal(self.store,t["id"],row)["path"],str(files.location(row)))
        self.assertRaises(engine.Refused,desktop.reveal,self.store,t["id"],dict(id="../outside"))

    @staticmethod
    def limit(value, name="5 hours", due=3600, **more):
        """due: seconds from now until the reset"""
        from datetime import datetime,timezone
        at = datetime.fromtimestamp(time.time()+due,timezone.utc).isoformat(timespec="seconds") if due is not None else None
        return dict(name=name,kind="percent",value=value,resets_at=at,**more)

    def test_B14_B15_B16(self):
        from core import accounts,quota
        self.connect(base.cli("one",quota={"command":["fake"]}))
        now=time.time()
        self.assertFalse(accounts.stage(self.store,"one",now-180,[self.limit(20)]))
        self.assertTrue(accounts.stage(self.store,"one",now-120,[self.limit(90)]))
        self.assertEqual(self.store.newest()[0]["value"],20)
        why,=accounts.state(self.store)["pending"]["one"]["why"]
        self.assertEqual((why["kind"],why["before"],why["after"]),("jump",20,90))
        request=dict(at=now-120,member="one",reason="switch",account="work")
        self.assertRaises(engine.Refused,accounts.decide,self.store,dict(request,at=0))
        accounts.decide(self.store,request)
        self.assertEqual(self.store.newest()[0]["value"],90)
        self.assertEqual(self.store.quota(0,choices={"one":""})[0]["value"],20)
        self.store.add_reading(now-60,"auto","one",30,"failed")
        view=quota.Tracker(self.store).view(now-500,now)
        self.assertEqual({r["reason"] for r in view["events"]},{"failed","switch"})
        self.assertEqual(view["members"][0]["rows"][0]["length"],18000)
        self.assertFalse(accounts.state(self.store)["pending"])

    def test_when_a_usage_change_is_asked_about(self):
        from core import accounts
        now, L, hour, day = time.time(), self.limit, 3600, 86400
        week = lambda value, due=3*day, **more: L(value,"7 days",due,**more)  # noqa: E731
        money = lambda value, unit="USD", name="Credit": dict(name=name,kind="amount",value=value,unit=unit)  # noqa: E731
        half, night = 1800, 10*hour
        cases = [  # seconds between the readings, before, after, what it asks about
            # A limit that goes up too early
            (half,[L(60)],[L(69)],[]), (half,[L(60)],[L(70)],["jump"]), (night,[week(60)],[week(75)],["jump"]),
            (half,[L(20,due=290)],[L(100,due=5*hour)],[]), (half,[L(20,due=310)],[L(100,due=5*hour)],["jump"]),
            # A reset that moves
            (half,[week(60)],[week(57,3*day+960)],["moved"]), (half,[week(60)],[week(57,3*day+840)],[]),
            (half,[week(60)],[week(59,3*day+960)],[]), (half,[week(60)],[week(59,3*day+3660)],["moved"]), (half,[week(60)],[week(60.5,3*day+10*hour)],[]), (half,[week(60)],[week(60,5*day)],["moved"]), (half,[week(0)],[week(0,1*day)],["moved"]),
            (half,[week(60)],[week(95,5*day)],["jump"]), (half,[L(60)],[L(50,due=2.5*hour)],["moved"]), (half,[L(60)],[L(50,due=half)],["moved"]),
            # A period that hasn't begun, and a rolling one
            (half,[L(100,due=5*hour-half)],[L(98,due=5*hour-420)],[]), (half,[week(100,7*day-half)],[week(99,7*day-60)],[]),
            (half,[week(100,7*day-half)],[week(70,2*day)],["moved"]), (half,[week(100,2*day)],[week(80,5*day)],["moved"]),
            (half,[L(60,due=2*hour)],[L(55,due=2*hour+half)],[]), (half,[L(60,due=2*hour)],[L(72,due=2*hour+half)],[]),
            (half,[L(100,due=5*hour-2400)],[L(100,due=5*hour)],[]), (half,[L(100,due=5*hour-2400)],[L(99,due=5*hour)],[]), (hour,[L(100,due=3.7*hour)],[L(100,due=5*hour)],[]),
            (half,[week(100,7*day-half)],[week(60,7*day)],["drop"]), (half,[week(100,6.4*day)],[week(80,7*day)],["moved"]), (half,[week(80,2*day)],[week(20,2*day+half)],["drop"]),
            # After the planned reset
            (night,[L(20,due=-9*hour)],[L(90,due=2*hour)],[]), (night,[week(20,-hour)],[week(90,7*day-hour)],[]), (night,[week(20,-hour)],[week(90,2*day)],["moved"]), (half,[week(80,-300)],[week(20,6.5*day)],["moved"]), (half,[week(20,-300)],[week(19,-300)],[]), (half,[week(80,-300)],[week(20,-300)],["drop"]), (half,[week(80,-300)],[week(90,-300)],[]),
            (9*day,[week(20,-8*day)],[week(90,6*day)],[]), (half,[L(9,"30 days",-60)],[L(99,"30 days",28*day)],[]),
            # A limit that falls quickly. Five hours can be used up in one.
            (half,[L(95)],[L(5)],[]), (half,[week(80)],[week(49)],["drop"]), (half,[week(80)],[week(50)],[]), (night,[week(80)],[week(40)],["drop"]),
            (half,[L(90,"1 day",9*hour)],[L(50,"1 day",9*hour)],[]),
            # No reset time
            (half,[L(60,due=None)],[L(95,due=None)],[]),
            # The plan and the list of limits
            (half,[week(60,plan="plus")],[week(60,plan="pro")],["plan"]), (half,[week(60,plan="plus")],[week(60)],[]),
            (half,[week(60,complete=True)],[week(60,complete=True),L(90)],["window"]), (half,[week(60),L(90)],[week(60,complete=True)],["window"]),
            (half,[week(60)],[week(60),L(90)],[]), (half,[week(60,plan="pro",complete=True)],[week(60,plan="pro",complete=True),L(90)],[]),
            (half,[week(60),L(90)],[L(80,"30 days")],["limits"]), (half,[week(60),L(90)],[L(90)],[]),
            (half,[week(60),L(90)],[week(60),L(90,"primary")],["limits"]), (half,[week(60),money(5)],[week(60),money(5,name="Wallet")],["limits"]),
            (half,[week(60,plan="plus")],[dict(money(5),plan="free")],["plan"]),
            # Balances
            (half,[money(100)],[money(500)],[]), (half,[money(500)],[money(0)],[]), (half,[money(20,"USD ")],[money(20,"usd")],[]),
            (half,[money(20)],[money(20,"CNY")],["unit"]), (half,[money(20)],[money(20,name="Wallet")],["limits"]), (half,[week(60),money(50)],[week(59),money(20)],[])]
        for n,(gap,old,new,kinds) in enumerate(cases):
            with self.subTest(n,old=old,new=new):
                self.assertFalse(accounts.stage(self.store,f"m{n}",now-gap,old))
                self.assertEqual(accounts.stage(self.store,f"m{n}",now,new),bool(kinds))
                found = accounts.state(self.store)["pending"].get(f"m{n}",dict(why=[]))
                self.assertEqual([w["kind"] for w in found["why"]],kinds)

    def test_a_limit_without_a_reset_time(self):
        from core import accounts
        now, days = time.time(), lambda value: [self.limit(value,"7 days",None)]
        for ago,value in ((6,40),(5,20),(4,100),(3,75)):  # It may begin again once in seven days.
            self.assertFalse(accounts.stage(self.store,"one",now-ago*86400,days(value)))
        self.assertTrue(accounts.stage(self.store,"one",now,days(100)))
        self.assertEqual(accounts.state(self.store)["pending"]["one"]["why"][0]["kind"],"again")

    def test_a_reading_that_left_a_limit_out(self):
        from core import accounts
        now, week = time.time(), lambda value: self.limit(value,"7 days",3*86400)
        accounts.stage(self.store,"one",now-3000,[self.limit(60),week(50)])
        self.assertFalse(accounts.stage(self.store,"one",now-2000,[week(49)]))
        self.assertTrue(accounts.stage(self.store,"one",now-1000,[self.limit(95),week(48)]))  # Compared with the last one that had it

    def test_a_low_limit_is_told_even_on_hold(self):
        from core import quota
        self.connect(base.cli("one",quota={"command":["fake"]}))
        seen=[];tracker=quota.Tracker(self.store,lambda *a:seen.append(a[0]))
        member=tracker.readable()[0]
        for ago,value in ((60,80),(0,10)):
            with mock.patch.object(quota,"read",return_value=([self.limit(value,"7 days",3*86400)],None)):
                tracker.one(member,time.time()-ago,"auto")
        self.assertEqual((seen,len(self.store.rows("select * from pending"))),(["quota_low"],1))

    def test_a_low_limit_is_told_once_in_a_period(self):
        from core import quota
        self.connect(base.cli("one",quota={"command":["fake"]}))
        now,seen,heard=time.time(),[],[False]
        def read(at,left,due):
            tracker=quota.Tracker(self.store,lambda *a:seen.append(a[2]["left"]) or heard[0])  # A new one each time, as after a restart
            with mock.patch.object(quota,"read",return_value=([self.limit(left,"5 hours",due)],None)):
                tracker.one(tracker.readable()[0],at,"auto")
        read(now-3000,15,600)
        read(now-2900,14,600)
        self.assertEqual(seen,[15,14])  # Nobody gets these notices yet, so it stays open.
        heard[0]=None
        read(now-2800,13,600)
        read(now-2700,12,600)
        self.assertEqual(seen,[15,14,13])
        read(now+700,11,600)  # The period of this reading is over.
        self.assertEqual(seen,[15,14,13])
        read(now+800,10,9000)  # Low again in the next one
        self.assertEqual(seen,[15,14,13,10])
        read(now+900,80,9000)
        read(now+1000,9,9000)
        self.assertEqual(seen,[15,14,13,10,9])
        for n,left in enumerate((21,19,22,18)):  # The reading only goes up and down a little.
            read(now+1100+n*100,left,9000)
        self.assertEqual(seen,[15,14,13,10,9])

    def test_a_question_reaches_the_user_before_the_pause(self):
        from core import activity,server
        self.connect(base.cli("one"))
        def question(m,p,*a,**kw):
            token=re.search(r"<ask-(\w+)>",p)[1]
            return f'<ask-{token}>[{{"question":"why","options":["yes","no"]}}]</ask-{token}>'
        sent=[]
        made=mock.Mock(store=self.store,port=1,told={},engine=self.engine)
        self.engine.asked=lambda *a:server.Hub.question(made,*a)
        self.engine.notify=lambda *a:server.Hub.task_done(made,*a)
        with mock.patch.object(runner,"run",question), mock.patch.object(activity,"WAIT",0), \
                mock.patch.object(server.notify,"publish",lambda notice,told:sent.append((notice["event"],notice["text"],set(told))) or told.add("chat")):
            task,_=self.go(members=["one"])
            end=time.monotonic()+5
            while len(sent)<2 and time.monotonic()<end:
                time.sleep(.02)
        self.assertEqual([x[0] for x in sent],["needs_you"]*2)
        self.assertEqual(sent[0][1],sent[1][1])
        self.assertEqual([x[2] for x in sent],[set(),{"chat"}])  # The second one knows who has heard of it.
        self.assertEqual(made.told,{})

    def test_two_changes_get_two_questions(self):
        from core import accounts
        now, L = time.time(), self.limit
        self.connect(base.cli("one"))
        for ago,value,plan in ((500,20,"plus"),(400,90,"plus"),(300,88,None),(200,87,"pro"),(100,86,"pro")):
            accounts.stage(self.store,"one",now-ago,[L(value,**(dict(plan=plan) if plan else {}))])
        item=accounts.state(self.store)["pending"]["one"]
        self.assertEqual((item["count"],item["more"]),(4,1))
        accounts.decide(self.store,dict(member="one",at=now-400,reason="reset"))
        self.assertEqual(self.store.newest()[0]["value"],88)
        item=accounts.state(self.store)["pending"]["one"]
        self.assertEqual((item["at"],item["why"][0]["after"],item["more"]),(now-200,"pro",0))
        accounts.decide(self.store,dict(member="one",at=now-200,reason="plan"))
        self.assertEqual((self.store.newest()[0]["value"],accounts.plan_of(self.store,"one","")),(86,"pro"))
        self.assertFalse(accounts.stage(self.store,"one",now-50,[L(85,plan="pro")]))

    def test_an_adapted_reader_needs_no_second_answer(self):
        from core import accounts
        now, L = time.time(), self.limit
        self.connect(base.cli("one"))
        for ago,row in ((500,L(60)),(400,L(59,"primary")),(300,L(58,"primary")),(200,L(57)),(100,L(90))):
            accounts.stage(self.store,"one",now-ago,[row])
        self.assertTrue(accounts.state(self.store)["pending"]["one"]["form"])
        accounts.decide(self.store,dict(member="one",at=now-400,reason="form"))
        self.assertFalse(accounts.state(self.store)["pending"]["one"]["form"])
        item=accounts.state(self.store)["pending"]["one"]
        self.assertEqual(([w["kind"] for w in item["why"]],item["count"]),(["jump"],1))
        self.assertEqual([(r["name"],r["value"]) for r in self.store.rows("select * from quota order by at")],[("5 hours",60),("5 hours",57)])

    def test_an_adapted_reader_may_look_new(self):
        from core import accounts
        now, L = time.time(), self.limit
        self.connect(base.cli("one"))
        for ago,row in ((500,L(60)),(400,L(59,"primary"))):
            accounts.stage(self.store,"one",now-ago,[row])
        accounts.decide(self.store,dict(member="one",at=now-400,reason="form"))
        self.assertEqual(self.store.newest()[0]["name"],"5 hours")  # The wrong reading is gone.
        self.assertFalse(accounts.stage(self.store,"one",now-300,[L(58,"30 days")]))
        self.assertTrue(accounts.stage(self.store,"one",now-200,[L(57,"40 days")]))

    def test_a_reading_that_comes_twice(self):
        from core import accounts
        now, L = time.time(), self.limit
        self.connect(base.cli("one"))
        accounts.stage(self.store,"one",now-500,[L(20)])
        for _ in range(2):
            self.assertTrue(accounts.stage(self.store,"one",now-400,[L(90)]))
        self.assertEqual(accounts.state(self.store)["pending"]["one"]["count"],1)
        accounts.decide(self.store,dict(member="one",at=now-400,reason="reset"))
        self.assertFalse(accounts.stage(self.store,"one",now-400,[L(90)]))  # After a restart
        self.assertFalse(accounts.state(self.store)["pending"])

    def test_a_plan_name_that_was_left_out_once(self):
        from core import accounts
        now, L = time.time(), self.limit
        self.connect(base.cli("one"))
        for ago,row in ((500,L(20,plan="plus")),(400,L(90)),(300,L(88,plan="pro"))):
            accounts.stage(self.store,"one",now-ago,[row])
        self.assertEqual(accounts.state(self.store)["pending"]["one"]["more"],1)

    def test_numbers_across_a_change(self):
        from core import accounts,quota
        now, hour = time.time(), 3600
        self.connect(base.cli("one",quota={"command":["fake"]}))
        money=lambda value,unit: dict(name="Credit",kind="amount",value=value,unit=unit)  # noqa: E731
        for ago,value,plan,credit in ((9,80,"pro",(50,"USD")),(6,30,"plus",(10,"USD")),(4,29,"plus",(9,"USD")),(2,28,"plus",(8,"USD"))):
            accounts.stage(self.store,"one",now-ago*hour,[self.limit(value,"7 days",4*86400,plan=plan),money(*credit)])
        accounts.decide(self.store,dict(member="one",at=now-6*hour,reason="plan"))
        week,credit=sorted(quota.Tracker(self.store).view(now-10*hour,now)["members"][0]["rows"],key=lambda r:r["kind"]!="percent")
        self.assertEqual((week["used"]["used"],credit["used"]["used"]),(2,2))
        self.assertAlmostEqual((week["runs_out"]-now)/hour,54,delta=1)  # 2 points in 4 hours, not 72 since the period began
        self.store.add_quota("one",[money(100,"CNY")],now-60)
        view=quota.Tracker(self.store).view(now-10*hour,now)
        credit=next(r for r in view["members"][0]["rows"] if r["kind"]=="amount")
        dollars=next(r for r in view["members"][0]["rows"] if r["name"]=="Credit (USD)")
        self.assertEqual((credit["net"],credit["used"],dollars["old"],dollars.get("net"),dollars["used"]["used"]),(None,None,True,None,2))
        self.assertEqual({k:v for k,v in view["table"][0]["values"].items()},{"one/Credit":[100,None]})
        self.assertIn("one/Credit (USD)",quota.Tracker(self.store).csv(now-10*hour,now).splitlines()[0])

    def held(self, *readings, reason=None, **more):
        """Take in readings one after the other, a minute apart. With a reason, answer the first question."""
        from core import accounts
        for ago,rows in readings:
            accounts.stage(self.store,"one",self.now-ago*60,rows)
        item=accounts.state(self.store)["pending"].get("one")
        if reason:
            accounts.decide(self.store,dict(member="one",at=item["at"],reason=reason,**more))
            item=accounts.state(self.store)["pending"].get("one")
        return item

    def test_an_answer_leaves_later_changes_alone(self):
        self.now, L = time.time(), self.limit
        self.connect(base.cli("one"))
        # The reader is still wrong, and the plan has changed as well.
        item=self.held((50,[L(60,plan="plus")]),(40,[L(59,"primary",plan="plus")]),(30,[L(58,"primary",plan="pro")]),reason="form")
        self.assertIsNone(item)
        item=self.held((20,[L(57,"primary",plan="pro")]))
        self.assertEqual([w["kind"] for w in item["why"]],["plan","limits"])  # Neither of them is lost.
        # The first good reading may be odd itself.
        item=self.held((10,[L(95,plan="pro")]),reason="form")
        self.assertEqual([w["kind"] for w in item["why"]],["plan","jump"])

    def test_a_reader_that_is_still_wrong(self):
        self.now, L = time.time(), self.limit
        self.connect(base.cli("one"))
        self.held((50,[L(60)]),(40,[L(59,"primary")]),reason="form")
        self.assertTrue(self.held((30,[L(58,"primary")]))["form"])
        self.assertIsNone(self.held(reason="form"))
        self.assertIsNone(self.held((30,[L(58)])))  # The same moment, read again by the corrected reader

    def test_the_queue_after_another_account(self):
        from core import accounts
        self.now, L = time.time(), self.limit
        self.connect(base.cli("one"))
        week=lambda value: self.limit(value,"7 days",3*86400)  # noqa: E731
        item=self.held((50,[L(20,plan="plus"),week(20)]),(40,[L(90)]),(30,[L(89)]),(20,[L(88),week(95)]),reason="switch",account="work")
        self.assertIsNone(item)  # The week is compared with this account and not with the first one.
        self.assertIsNone(accounts.plan_of(self.store,"one","work"))
        self.assertIsNone(self.held((10,[L(87,plan="pro"),week(94)])))
        # Back again. The first account has another plan by now.
        self.held((5,[L(10,plan="free"),week(5)]),reason="switch",account="")
        self.assertEqual({r["reason"] for r in self.store.rows("select reason from marks where label=''")},{"switch","plan"})

    def test_what_an_answer_means_for_the_numbers(self):
        from core import quota
        self.now, week, L = time.time(), lambda value: self.limit(value,"7 days",3*86400), self.limit
        self.connect(base.cli("one",quota={"command":["fake"]}))
        rows=lambda: {r["name"]:r for r in quota.Tracker(self.store).view(self.now-9000,self.now)["members"][0]["rows"]}  # noqa: E731
        self.held((90,[L(10),week(80)]),(60,[L(100),week(75)]),reason="reset")
        self.assertEqual((rows()["7 days"]["used"]["used"],rows()["7 days"]["used"]["partial"]),(5,False))  # Only the other limit began again.
        self.held((30,[L(99),week(87)]),reason="normal")
        self.assertEqual((rows()["7 days"]["used"]["used"],rows()["7 days"]["used"]["partial"]),(5,False))

    def test_a_balance_that_was_left_out_when_the_plan_changed(self):
        from core import quota
        self.now, week = time.time(), lambda value,plan: self.limit(value,"7 days",3*86400,plan=plan)
        money=lambda value: dict(name="Credit",kind="amount",value=value,unit="USD")  # noqa: E731
        self.connect(base.cli("one",quota={"command":["fake"]}))
        self.held((90,[week(80,"plus"),money(100)]),(60,[week(70,"pro")]),reason="plan")
        self.store.add_quota("one",[week(69,"pro"),money(40)],self.now-1800)
        rows=quota.Tracker(self.store).view(self.now-9000,self.now)["members"][0]["rows"]
        self.assertEqual([(r["used"]["used"],r.get("net")) for r in rows],[(1,None),(0,None)])
        self.assertIn(None,rows[0]["points"])

    def test_a_reset_a_little_early_is_the_planned_one(self):
        from datetime import datetime,timezone
        from core import config,quota
        self.now, L = time.time(), self.limit
        self.connect(base.cli("one",quota={"command":["fake"]}))
        self.assertIsNone(self.held((30,[L(40,due=-1200)]),(24,[L(95,due=5*3600-1440)])))  # Four minutes before the planned moment
        view=quota.Tracker(self.store).view(self.now-9000,self.now)
        used=view["members"][0]["rows"][0]["used"]
        self.assertEqual((used["used"],[e["reason"] for e in view["events"] if e["reason"] in ("reset","suspected")]),(5,["reset"]))
        self.assertEqual(config.SETTINGS["quota_minutes"],10)
        # A small rise just before it isn't the reset. It would count as a whole period of use.
        at=lambda minute,value,due: dict(at=minute*60,value=value,kind="percent",resets_at=datetime.fromtimestamp(due*60,timezone.utc).isoformat())  # noqa: E731
        rows=[at(710,26.6,720),at(717,28.1,720),at(721,98,1020)]
        self.assertEqual([quota.reset_between(a,b) for a,b in zip(rows,rows[1:])],[None,720*60.0])
        self.assertEqual(quota.spent(rows,0,9e5)["used"],2)

    def test_a_small_rise_is_not_a_possible_reset(self):
        from core import quota
        def found(before,after,due="2026-12-27T20:33:00+00:00",then="2026-12-27T20:33:00+00:00"):
            row=lambda at,value,reset: dict(at=at,value=value,resets_at=reset,kind="percent")  # noqa: E731
            return quota.reset_between(row(1000,before,due),row(2800,after,then))
        later="2026-12-30T20:33:00+00:00"
        for before,after,due,then in ((26.6,28.1,later,later),(48.4,52.1,later,later),(98,99.7,later,later),(60,96,later,later),(60,64,None,None),(90,95,"2026-12-27T20:33:00+00:00",later)):
            self.assertIsNone(found(before,after,due,then),(before,after))
        self.assertEqual(found(4.8,100),"early")  # Full again, with the same reset time
        self.assertEqual(found(49.2,99.1,then=later),"early")  # Used again before the next reading
        self.assertEqual(found(20,97,None,None),"early")
        self.assertEqual(found(6.4,16.4,None,None),"early")  # Exactly ten points
        # Such a rise doesn't make the use in this period look incomplete.
        rows=[dict(at=at,value=value,resets_at=later,kind="percent") for at,value in ((1000,50),(2800,52),(4600,49))]
        self.assertEqual(quota.spent(rows,0,9000),dict(used=3,added=0,partial=False))

    def test_a_balance_only_counts_the_difference(self):
        from core import quota
        self.now, money = time.time(), lambda value: dict(name="Credit",kind="amount",value=value,unit="USD")
        self.connect(base.cli("one",quota={"command":["fake"]}))
        self.assertIsNone(self.held(*((60-n*10,[money(v)]) for n,v in enumerate((50,5,100,98)))))
        used=quota.Tracker(self.store).view(self.now-9000,self.now)["members"][0]["rows"][0]["used"]
        self.assertEqual((used["used"],used["added"]),(47,95))

    def test_a_reading_that_cannot_be_used(self):
        from core import accounts,quota
        self.connect(base.cli("one",quota={"command":["fake"]}))
        tracker=quota.Tracker(self.store); member=tracker.readable()[0]
        with mock.patch.object(quota,"read",return_value=([self.limit(5)],"2099-01-01T00:00:00+00:00")):
            tracker.one(member,time.time(),"auto")
        self.assertIn("future",tracker.latest["one"]["error"])
        with mock.patch.object(quota,"read",return_value=([self.limit(5)],None)):
            with mock.patch.object(accounts,"stage",side_effect=OSError):
                tracker.one(member,time.time(),"auto")
            self.assertTrue(tracker.latest["one"]["error"])
            tracker.one(member,time.time(),"auto")
        self.assertIsNone(tracker.latest["one"]["error"])
        self.assertEqual(len(self.store.newest()),1)

    def test_a_wrong_clock_keeps_the_history(self):
        now, day = time.time(), 86400
        self.store.add_quota("one",[self.limit(5)],now-500*day)
        self.store.add_quota("one",[self.limit(6)],now-90*day)
        for n in range(30):
            self.store.add_reading(now-n*day,"auto","one",30)
        self.store.forget_quota(now+800*day)
        self.assertEqual(len(self.store.rows("select * from quota")),2)
        self.store.forget_quota(now)
        self.assertEqual([r["value"] for r in self.store.rows("select * from quota")],[6])

    def test_later_and_paused_members_stay_quiet(self):
        from core import accounts
        now=time.time()
        self.connect(base.cli("one"),base.cli("two"),base.cli("three",quota={"skip":True}))
        for name in ("one","two","three"):
            accounts.stage(self.store,name,now-90,[self.limit(20)])
            accounts.stage(self.store,name,now-60,[self.limit(90)])
        self.assertTrue(accounts.state(self.store)["ask"])
        accounts.ask(self.store,dict(member="one",at=now-60))
        self.store.write("insert into paused values('two')")
        self.assertFalse(accounts.state(self.store)["ask"])

    def test_readings_held_by_the_first_version(self):
        from core import accounts
        now=time.time()
        self.connect(base.cli("one"))
        self.store.write("insert into pending values(?,?,?)","one",now-50,json.dumps([self.limit(90)]))
        item=accounts.state(self.store)["pending"]["one"]
        self.assertEqual((item["why"],item["rows"][0]["value"]),([],90))
        accounts.decide(self.store,dict(member="one",at=now-50,reason="normal"))
        self.assertEqual(self.store.newest()[0]["value"],90)
        for ago,value in ((40,20),(30,95),(20,94)):  # Several from before, without a word about what changed
            self.store.write("insert into pending values(?,?,?)","one",now-ago,json.dumps([self.limit(value)]))
        item=accounts.decide(self.store,dict(member="one",at=now-40,reason="normal"))["pending"]["one"]
        self.assertEqual(([w["kind"] for w in item["why"]],item["count"]),(["jump"],2))

    def test_it_asks_once_and_at_most_five_times_a_day(self):
        from core import accounts
        now=time.time()
        names=[f"m{n}" for n in range(7)]
        self.connect(*map(base.cli,names))
        for n,name in enumerate([*names,"removed"]):
            accounts.stage(self.store,name,now-90,[self.limit(20)])
            accounts.stage(self.store,name,now-(60-n if name!="removed" else 80),[self.limit(90)])
        asked=[accounts.ask(self.store) for _ in range(7)]
        self.assertEqual([x.get("member") for x in asked],[*names[:5],None,None])
        self.assertFalse(accounts.state(self.store)["ask"])
        self.assertEqual(len(accounts.state(self.store)["pending"]),8)  # The marks on the page stay.
        with mock.patch.object(accounts.time,"strftime",return_value="2099-01-01"):
            self.assertEqual(accounts.ask(self.store)["member"],"m5")

    def test_a_new_plan_is_not_use(self):
        from core import accounts,quota
        now=time.time()
        self.connect(base.cli("one",quota={"command":["fake"]}))
        for ago,value,plan in ((300,80,"pro"),(200,30,"plus"),(100,28,"plus")):
            accounts.stage(self.store,"one",now-ago,[self.limit(value,"7 days",3*86400,plan=plan)])
        accounts.decide(self.store,dict(member="one",at=now-200,reason="plan"))
        row=quota.Tracker(self.store).view(now-500,now)["members"][0]["rows"][0]
        self.assertEqual((row["used"]["used"],row["used"]["partial"]),(2,True))

    def test_what_a_reader_may_add(self):
        from core import quota
        rows=lambda **more: quota.parse(json.dumps(dict(windows=[dict(name="7 days",left_percent=5)],balances=[dict(name="Credit",amount=1,currency="USD")],**more)))[0]  # noqa: E731
        self.assertEqual((rows(plan=" Plus ",complete=True)[0]["plan"],rows(complete=True)[0]["complete"]),("plus",True))
        self.assertEqual(rows(plan="plus")[1]["plan"],"plus")  # A plan may have only a balance.
        for wrong in ("me@example.com","unknown",5,None,"x"*41):
            self.assertNotIn("plan",rows(plan=wrong)[0])

    def test_C8(self):
        self.connect(base.cli("one"),base.cli("two"))
        for prev in (False,True):
            with mock.patch.object(runner,"run",side_effect=["longanswer","ok"]) as run:
                self.go(mode="custom",steps=[dict(who="one",task="a"),dict(who="two",task="b",previous=prev)])
                self.assertEqual("longanswer" in run.call_args.args[1],prev)
        self.assertRaises(engine.Refused,self.engine.create,dict(text="x",mode="custom",steps=[dict(who="one",task="a",previous="bad")]))

    def test_project_check(self):
        from core import preflight
        from pathlib import Path
        import os
        self.connect(base.cli("writer",access={"read":["ok"],"edit":["ok"]}),base.cli("reader"))
        folder = str(self.project)
        for name in ("personal","dev/tmp","dev/output","dev/.venv/site"):
            (self.project/name).mkdir(parents=True)
        before = set(self.project.rglob("*"))
        scan = os.scandir
        def read(path):
            if Path(path).name in ("personal","site"):
                raise PermissionError()
            return scan(path)
        with mock.patch.object(os,"scandir",read), mock.patch.object(runner,"run") as run:
            with self.assertRaises(engine.Refused) as error:
                self.engine.create(dict(mode="review",members=["writer","reader"],folder=folder,edit=True,text="check"))
            self.assertEqual({Path(p["path"]).as_posix() for p in error.exception.folder_check["problems"]},
                             {"personal","dev/.venv/site"})
            run.assert_not_called()
            self.assertEqual(self.store.tasks(),[])
        self.assertEqual(before,set(self.project.rglob("*")))
        task,rows = self.go(members=["reader"],folder=folder)
        with mock.patch.object(preflight,"directories",return_value=[dict(path="dev",account="demo",reason="checkRead")]), \
                mock.patch.object(runner,"run") as run:
            self.assertRaises(engine.Refused,self.engine.reply,task["id"],dict(text="again"))
            self.assertEqual(self.store.messages(task["id"]),rows)
            run.assert_not_called()
        plan=dict(folder=folder,mode="solo",members=["api"],edit=False)
        with mock.patch.object(preflight,"directories") as scan:
            self.assertEqual(preflight.check(plan,{"api":{"kind":"api"}}),[])
            scan.assert_not_called()
        self.assertEqual(preflight.participants(dict(plan,mode="custom",steps=[dict(who="writer",edit=True),
                         dict(who="writer",edit=False),dict(who="reader",edit=False)])),{"writer":True,"reader":False})
        self.assertEqual(preflight.participants(dict(plan,mode="compare",members=["new","reader"],dropped=["reader"])),{"new":False})

    @base.unittest.skipUnless(base.os.name=="nt","Windows ACLs")
    def test_windows_folder_rights(self):
        from contextlib import nullcontext
        from core import preflight,win_access
        user="CodexSandboxOffline"
        for name in ("dev/tmp","dev/output","dev/.venv/site","personal","allowed"):
            (self.project/name).mkdir(parents=True)
        def rights(path):
            return {user: {"tmp":1,"output":1,"personal":1,"site":0}.get(path.name,7)}, "manual"
        with mock.patch.object(win_access,"sandbox",side_effect=lambda _:nullcontext(rights)):
            report=preflight.directories(self.project,True,{user:True})
            self.assertEqual({base.Path(p["path"]).name:p["reason"] for p in report},
                             {"site":"checkRead","tmp":"checkWrite","output":"checkWrite","personal":"checkWrite"})
            self.assertTrue(all(p["inheritance"]=="manual" for p in report))
            self.assertEqual(len(preflight.directories(self.project,False,{user:False})),1)
        member=config.member(json.loads((base.ROOT/"examples/members.json").read_text("utf8"))["members"][1])
        self.assertEqual(preflight.windows_account(member, False),user)
        self.assertEqual(preflight.windows_account(member, True),"CodexSandboxOnline")
        self.assertIsNone(preflight.windows_account(config.member(base.cli("codex")),False))

    def test_A2_generated_session(self):
        import uuid
        from pathlib import Path
        token=str(uuid.uuid4())
        with mock.patch.object(Path,"home",return_value=self.project):
            for tool,home in (("codex",".codex/generated_images"),("agy",".gemini/antigravity-cli/brain")):
                root=self.project/home/token
                root.mkdir(parents=True)
                (root/"sample.png").write_bytes(b"\x89PNG\r\n\x1a\nmore")
                (root/"private.svg").write_text("<svg/>")
                files.generated(self.store,tool,4,tool,"../"+token,0)
                files.generated(self.store,tool,4,tool,token,time.time()+60)
                self.assertFalse(files.rows(self.store,tool))
                files.generated(self.store,tool,4,tool,token,0)
                result,=files.rows(self.store,tool)
                self.assertTrue(result["image"])
                self.assertEqual(result["name"],"sample.png")
                self.assertFalse(files.location(result).is_relative_to(self.project))

    def test_A2_A9_program_events(self):
        from core import activity
        import uuid
        from pathlib import Path
        sid=str(uuid.uuid4())
        watch=activity.Watch()
        watch.feed(b'{"event":"step_update","step_update":{"step_type":"tool","tool_name":"file","state":"ACTIVE"}}\n')
        self.assertEqual(watch.snapshot()["tool"],"file")
        with mock.patch.object(Path,"home",return_value=self.project):
            root=self.project/".gemini"/"antigravity-cli"/"brain"/sid
            (root/"artifacts").mkdir(parents=True)
            (root/"artifacts"/"image.jpg").write_bytes(bytes.fromhex("ffd8ffdb"))
            other=self.project/"foreign.jpg"
            other.write_bytes(bytes.fromhex("ffd8ffdb"))
            body={"status":"SUCCESS","response":"![]("+other.as_uri()+")","id":"other"}
            activity.unpack(watch,"agy",json.dumps(dict(event="result",result=body)))
            files.generated(self.store,"demo",1,"agy",watch.session,0)
            self.assertFalse(files.rows(self.store,"demo"))
            for field in ["session_id","conversation_id"]:
                activity.unpack(watch,"agy",json.dumps(dict(event="result",result=dict(body,**{field:sid}))))
                self.assertEqual(watch.session,sid)
            files.generated(self.store,"demo",1,"agy",watch.session,0)
            self.assertEqual([r["name"] for r in files.rows(self.store,"demo")],["artifacts/image.jpg"])

    def test_A6_interrupted_step(self):
        from core import turns
        self.connect(base.cli("one"),base.cli("two"),base.cli("new"))
        key="current"
        plan=self.engine.setup(dict(mode="review",members=["one","two"],milestones=True,rounds=3))
        self.store.begin(key,plan,"go","title",plan=plan)
        for who,role,status in [("one","answer","done"),("two","review","running")]:
            row=self.store.add_message(key,1,who,role,status,"prior")
            self.store.write("insert into calls values(?,?,?,?,?)",row,key,1,who+":"+role+":1","{}")
        self.store.interrupted()
        self.assertRaises(engine.Refused,turns.resume,self.engine,key,dict(replace={"two:review:1":"one"}))
        with mock.patch.object(runner,"run",return_value="COMPLETE") as send:
            turns.resume(self.engine,key,dict(replace={"two:review:1":"new"}))
            task,rows=self.wait(key)
            self.assertEqual(task["status"],"done")
            self.assertEqual(send.call_count,1)
            self.assertEqual(rows[-1]["who"],"new")
            self.assertEqual(rows[-1]["info"]["reviewed"],[rows[1]["id"]])
        self.assertRaises(engine.Refused,turns.resume,self.engine,key,{})

    def test_A6_parallel(self):
        from core import turns
        from pathlib import Path
        self.connect(base.cli("judge"),*(base.cli(x,access={"read":["ok"],"edit":["worker"]}) for x in ("one","two","new")))
        seen=[]
        def run(m,p,folder,*a,**kw):
            who=m["id"]
            seen.append(who)
            if who=="judge":
                return "READY" if "single word READY" in p else "APPROVED"
            if who=="two":
                raise runner.RunError("failed")
            (Path(folder)/(who+".txt")).write_text("file")
            return "done"
        with mock.patch.object(runner,"run",run):
            t,_=self.go(mode="parallel",members=["judge","one","two"],folder=str(self.project),edit=True)
            key=t["id"]
            self.assertEqual(t["status"],"needs_you")
            turns.resume(self.engine,key,dict(replace={"two:answer:1":"new"},confirm=True))
            self.wait(key)
            self.assertEqual(seen.count("one"),1)
            by_name = {r["name"]:r["versions"] for r in self.store.changes(key)["body"]["files"]}
            self.assertIn("new",by_name["new.txt"])
            self.assertEqual({r["name"] for r in self.store.changes(key)["body"]["files"]},{"one.txt","new.txt"})
            self.assertFalse(list(self.project.iterdir()))

    def test_upgrade(self):
        import sqlite3
        from core import store
        path=self.project/"old.db"
        old=sqlite3.connect(path)
        old.executescript("""
        create table messages(id integer primary key autoincrement,task text,turn integer,who text,role text,status text,text text,error text,started real,ended real);
        create table tasks(id text primary key,title text,status text,note text,setup text,created real,updated real);
        create table quota(at real,member text,name text,kind text,value real,unit text,resets_at text);
        create table readings(id integer primary key,at real,source text,member text,every integer,error text);
        create table flows(name text primary key,body text);
        insert into tasks values('a','old','done',null,'{}',1,1);
        insert into messages values(1,'a',1,'user','task','done','keep',null,1,1);
        insert into quota values(2,'one','week','percent',40,null,null);
        insert into flows values('old','{"name":"old"}');
        """)
        old.close()
        for _ in range(2):
            db=store.Store(path)
            try:
                self.assertEqual(db.task("a")["title"],"old")
                self.assertEqual(db.messages("a")[0]["text"],"keep")
                self.assertEqual(db.quota(0)[0]["value"],40)
                self.assertEqual(db.flows(),[dict(name="old")])
            finally:
                db.close()


class LocalAPI(base.Case):
    call = base.ServerTest.call

    def setUp(self):
        super().setUp()
        import threading
        from core import server
        self.connect(base.cli("one"),base.cli("two"))
        self.server=server.Server(0)
        self.port=self.server.server_port
        threading.Thread(target=self.server.serve_forever,daemon=True).start()
        self.addCleanup(self.server.close)
        self.addCleanup(self.server.shutdown)

    def test_what_the_page_remembers_is_kept_in_local(self):
        """It must survive another port or browser, never hold the key of a run and go away with its task."""
        hub = self.server.hub
        key = hub.engine.create(dict(members=["one"], text="hello"))
        end = time.time() + 10
        while key in hub.engine.running and time.time() < end:
            time.sleep(.02)
        (config.LOCAL / ".env").write_text("TEST_KEY=value-that-is-a-key", "utf8")
        def send(values):
            return self.call("POST", "/api/page", dict(set=values))[0]
        def saved():
            return json.loads(self.call("GET", "/api/page")[1])["saved"]
        mine = {"theme": "dark", "lang": "zh", "draft-": "half a sentence", "draft-" + key: "x" * 50000, "access-" + key: "1", "fold-" + key + "-12": "0", "last": key}
        self.assertEqual(send({**mine, "key": "secret", "unsent": "[]", "draft-" + "0" * 12: "no such task", "draft-../x": "y"}), 200)
        self.assertEqual(saved(), mine)
        self.assertEqual(send({"draft-": "", "zone": "", "defaultFolder": "value-that-is-a-key"}), 200)
        self.assertEqual(saved(), {k: v for k, v in mine.items() if k != "draft-"})
        for wrong in ({"theme": 1}, {"draft-": "x" * 60001}, ["theme"], {f"fold-{key}-{n}": "1" for n in range(501)}):
            self.assertEqual(send(wrong), 400)
        self.assertEqual(self.call("GET", "/api/page", X_AI_Hub="wrong")[0], 401)
        hub.engine.delete(key)
        self.assertIn("draft-" + key, saved())  # It can still be restored.
        hub.engine.purge(key)
        self.assertEqual(saved(), {"theme": "dark", "lang": "zh"})

    def test_markdown_export_inputs_hide_keys_in_old_messages_and_questions(self):
        secret, token = "test-value-for-export", "sk-" + "x" * 24
        hub = self.server.hub
        key = hub.engine.create(dict(members=["one"], text="hello " + secret))
        end = time.time() + 10
        while key in hub.engine.running and time.time() < end:
            time.sleep(.02)
        hub.store.write("update messages set text=? where task=? and who='one'", "answer " + token, key)
        hub.store.write("insert into questions(task,turn,slot,who,body,reply,at) values(?,?,?,?,?,?,?)",
                        key, 1, "one:answer:1", "one", json.dumps([dict(question=token, options=[])]),
                        json.dumps([secret]), time.time())
        (config.LOCAL / ".env").write_text("TEST_KEY=" + secret, "utf8")
        status, body, _ = self.call("GET", "/api/tasks/" + key)
        self.assertEqual(status, 200)
        result = json.loads(body)
        self.assertEqual(result["title"], "hello [hidden]")
        self.assertEqual(result["messages"][-1]["text"], "answer [hidden]")
        self.assertTrue(result["asked"])
        self.assertFalse(any(x.encode() in body for x in (secret, token)))
        self.assertEqual(hub.store.messages(key)[-1]["text"], "answer " + token)
        hub.store.set_task(key, "failed")
        for path in ("/api/tasks", "/api/state"):
            self.assertNotIn(secret.encode(), self.call("GET", path)[1])
        hub.engine.delete(key)
        self.assertNotIn(secret.encode(), self.call("GET", "/api/trash")[1])

    def test_unchanged_polls_have_no_body_and_still_require_the_key(self):
        hub = self.server.hub
        key = hub.engine.create(dict(members=["one"], text="hello"))
        end = time.time() + 10
        while key in hub.engine.running and time.time() < end:
            time.sleep(.02)
        url = "/api/tasks/" + key
        for path in ("/api/state", "/api/tasks", url + "/live", url):
            status, body, headers = self.call("GET", path)
            self.assertEqual(status, 200)
            self.assertTrue(body and headers.get("ETag"), path)
            tag = headers["ETag"]
            self.assertEqual(self.call("GET", path, If_None_Match=tag)[:2], (304, b""))
            self.assertEqual(self.call("GET", path, If_None_Match=tag, X_AI_Hub=None)[0], 401)
        hub.store.write("update tasks set title=? where id=?", "changed", key)
        status, body, headers = self.call("GET", url, If_None_Match=tag)
        self.assertEqual((status, json.loads(body)["title"]), (200, "changed"))
        self.assertNotEqual(tag, headers["ETag"])

    def test_codex_api_opt_in_and_isolation(self):
        from core import check, models
        source = dict(id="custom_vendor", name="Example", kind="api", style="openai-chat",
                      base_url="https://api.deepseek.com/v1", key_env="CUSTOM_KEY", models=["deepseek-flash", "alternative"])
        self.connect(base.cli("one"), source)
        (config.LOCAL / ".env").write_text("CUSTOM_KEY=fake-only\nUNRELATED_KEY=private\n", "utf8")
        original = check.passed()
        hub = self.server.hub
        key = source["id"]
        def route(value):
            return self.call("POST", "/api/models/choose", dict(member=key, route=value))[0]
        def verify(edit=False):
            status, data, _ = self.call("POST", "/api/check", dict(member=key, codex=True, edit=edit))
            self.assertEqual(status, 200)
            return json.loads(data)[key]["passed"]
        def local(args, folder, env, stdin, *extra, **kwargs):
            self.assertNotIn("fake-only", str(args))
            self.assertEqual(env["CUSTOM_KEY"], "fake-only")
            self.assertNotIn("UNRELATED_KEY", env)
            self.assertIn('model_providers.hub_custom_vendor.wire_api="responses"', args)
            self.assertIn('model_providers.hub_custom_vendor.base_url="https://api.deepseek.com"', args)
            read = "read-only" in args
            if read:
                self.assertIn(b"hub-check.txt", stdin)
                self.assertNotIn(b"Part A:", stdin)
            prompt = (folder / "hub-check.txt").read_text("utf8") if read else stdin.decode()
            code = "-".join(base.re.findall(r"Part [AB]: (\w+)", prompt))
            if not read:
                self.assertIn("workspace-write", args)
                (folder / base.re.search(r"hub-test-\w+\.txt", prompt)[0]).write_text(code)
            return 0, code.encode(), b""
        self.assertEqual(route("codex"), 409)
        self.assertEqual(self.call("POST","/api/check",dict(codex=True))[0],400)
        self.assertEqual(self.call("POST","/api/check",dict(codex=True,member="one"))[0],400)
        with mock.patch.object(config,"program",return_value="codex"), mock.patch.object(runner,"execute",side_effect=local):
            self.assertTrue(verify())
            self.assertEqual(hub.engine.ready()[key]["kind"], "api")
            self.assertEqual(route("codex"), 200)
            self.assertFalse(hub.engine.ready()[key]["can_edit"])
            self.assertTrue(verify(edit=True))
            models.change("default",key,["alternative","medium"])
            worker = hub.engine.ready()[key]
            self.assertTrue(worker["can_edit"])
            self.assertFalse(worker["_read_probe"])
            args, stdin = runner.arguments(dict(worker, _watch=True), "task", self.project, "edit", "alternative", "medium")
            self.assertEqual(args.count('web_search="live"'), 1)
            for name in ("memories", "apps", "hooks", "computer_use"):  # What the user gave to Codex isn't for another provider.
                self.assertIn(f"features.{name}=false", args)
            self.assertNotIn("features.", str(worker["command"]))  # Otherwise every connection would have to be tested again.
            self.assertIn("sandbox_workspace_write.network_access=true", args)
            self.assertIn('model_reasoning_effort="medium"', args)
            self.assertEqual(stdin, b"task")
            self.assertEqual((worker["id"],models.tool(worker)),(key,"codex"))
            self.assertEqual(models.default(worker), ["alternative","medium"])
            exposed = hub.state()["members"][-1]
            self.assertEqual(exposed["kind"], "api")
            self.assertTrue(exposed["route"]["active"] and exposed["can_edit"])
            self.assertNotIn("fake-only", json.dumps(exposed))
            with mock.patch.object(hub.store, "rows", return_value=[{"body":json.dumps({"members":[key]})}]):
                self.assertEqual(route("direct"), 409)
            self.assertEqual(route("direct"), 200)
            self.assertFalse(hub.engine.ready()[key]["can_edit"])
            self.assertEqual(hub.engine.ready()[key]["kind"], "api")
        for name, entry in original.items():
            self.assertEqual(check.passed()[name],entry)
        self.assertEqual(config._json("members.json",{})["members"][-1],source)

    def test_codex_api_unsupported_or_changed(self):
        from core import check, codex_route
        source = dict(id="external",kind="api",style="openai-chat",base_url="https://example.com/v1",models=["m"])
        self.connect(source)
        api = config.member(source)
        tool = codex_route.build(api)
        self.assertIn('model_providers.hub_external.base_url="https://example.com/v1"',tool["command"])
        self.assertNotIn("env_key", str(tool["command"]))
        with mock.patch.object(runner,"run",return_value="No file tools"):
            self.assertFalse(check.check(tool)[0])
        self.assertTrue(check.state(api)["connected"])
        self.assertEqual(self.server.hub.engine.ready()["external"]["kind"],"api")
        check.save(tool,connected=True,can_edit=True)
        self.server.hub.choose(dict(member="external",route="codex"))
        self.connect(dict(source,base_url="https://different.example.com"))
        self.assertNotIn("external",self.server.hub.engine.ready())
        self.server.hub.choose(dict(member="external",route="direct"))
        self.assertFalse(self.server.hub.engine.ready()["external"]["can_edit"])

    def test_old_image_links(self):
        from pathlib import Path
        import uuid
        store=self.server.hub.store
        task="b"*12
        store.begin(task,self.server.hub.engine.setup(dict(members=["one"])),"images","demo")
        sources=[]
        with mock.patch.object(Path,"home",return_value=self.project), \
                mock.patch.object(base.models,"tool",side_effect=lambda m:{"one":"codex","two":"agy"}[m["id"]]):
            for who,folder,ext,head in [("one",".codex/generated_images","png",b"\x89PNG\r\n\x1a\n"),
                                       ("two",".gemini/antigravity-cli/brain","jpg",b"\xff\xd8\xff")]:
                root=self.project/folder/str(uuid.uuid4())
                root.mkdir(parents=True)
                file=root/("sample image."+ext)
                mid=store.add_message(task,1,who,"answer")
                file.write_bytes(head+b"test")
                old=root/("old."+ext)
                old.write_bytes(head)
                base.os.utime(old,(1,1))
                away=self.project/("other."+ext)
                away.write_bytes(head)
                link=file.as_uri() if who=="two" else file.as_posix()
                text=f"![sample]({link})\n[raw]({link})\n[old]({old.as_uri()})\n[other]({away.as_uri()})"
                store.finish(mid,text,task,who,[])
                stamp=file.stat().st_mtime
                store.write("update messages set started=?, ended=? where id=?",stamp-20,stamp+10,mid)
                sources.append(file.read_bytes())
            store.set_task(task,"done")
            path="/api/tasks/"+task
            for _ in range(2):
                result=json.loads(self.call("GET",path)[1])
                self.assertEqual(len(result["files"]),2)
                for asset,raw in zip(result["files"],sources):
                    self.assertTrue(asset["image"])
                    self.assertEqual(self.call("GET",path+"/files/"+asset["id"])[1],raw)
                file.unlink(missing_ok=True)

    def test_no_dispatch_on_denial(self):
        from core import preflight
        body=dict(text="plan",mode="review",members=["one","two"],folder=str(self.project),request_id="denial0000001")
        report=[dict(path="dev",reason="checkRead",account="sandbox",inheritance="manual")]
        with mock.patch.object(preflight,"directories",return_value=report),mock.patch.object(runner,"run") as run:
            status,raw,_=self.call("POST","/api/tasks",body)
            self.assertEqual(status,409)
            self.assertEqual(json.loads(raw)["folderCheck"]["problems"],report)
            self.assertFalse(self.server.hub.store.rows("select * from receipts"))
            self.assertFalse(self.server.hub.store.tasks())
            run.assert_not_called()

    def test_folder_consent_once(self):
        from core import preflight
        body = dict(text="plan", members=["one"], folder=str(self.project), request_id="consent000001")
        report = [dict(path="dev", reason="checkRead", account="sandbox", inheritance="manual")]
        def submit(**options):
            code, raw, _ = self.call("POST", "/api/tasks", dict(body, **options))
            return code, json.loads(raw)
        with mock.patch.object(preflight, "directories", return_value=report) as scan, \
                mock.patch.object(self.server.hub.engine, "work") as worker:
            status, reply = submit()
            self.assertEqual(status, 409)
            token = reply["folderCheck"]["challenge"]
            self.assertEqual(submit(folder_approval=True)[0], 409)
            self.assertEqual(submit(folder_approval=token, text="changed")[0], 409)
            scan.return_value = [dict(report[0], path="other")]
            self.assertEqual(submit(folder_approval=token)[0], 409)
            self.assertFalse(self.server.hub.store.tasks())
            worker.assert_not_called()
            scan.return_value = report
            status, started = submit(folder_approval=token)
            self.assertEqual(status, 201)
            self.assertEqual(submit(), (200, started))
            self.assertEqual(submit(folder_approval=token, request_id="consent000002")[0], 409)
            self.assertEqual(len(self.server.hub.store.tasks()), 1)
            self.server.hub.engine.running[started["id"]]["thread"].join(2)
            worker.assert_called_once()

    def test_branch_and_favorites(self):
        store=self.server.hub.store
        task="a"*12
        store.begin(task,self.server.hub.engine.setup(dict(members=["one"])),"start","root")
        mid=store.add_message(task,1,"one","answer","done","answer")
        store.set_task(task,"done")
        body=dict(action="fork",source=mid,request_id="branch12345678")
        path="/api/tasks/"+task+"/act"
        child=json.loads(self.call("POST",path,body)[1])["id"]
        self.assertEqual(json.loads(self.call("POST",path,body)[1])["id"],child)
        self.assertEqual(len(store.tasks()),2)
        url="/api/tasks/"+child+"/manage"
        self.assertEqual(self.call("POST",url,dict(favorite=True))[0],200)
        self.assertEqual([r["id"] for r in json.loads(self.call("GET","/api/tasks?favorite=1&q=answer")[1])],[child])
        self.assertFalse(store.task(child)["pinned"])
        self.assertEqual(self.call("POST",url,dict(favorite="false"))[0],400)
        self.assertEqual(self.call("POST",url,dict(favorite=False))[0],200)
        self.assertEqual(store.tasks(favorites=True),[])
        self.assertEqual(self.call("POST","/api/tasks/"+child+"/act",dict(action="fork",source=mid))[0],400)
        store.delete_task(task)
        self.assertEqual([t["id"] for t in store.tasks()],[child])

    def test_queue_dispatch_and_interrupt(self):
        import threading
        hub = self.server.hub
        gate = threading.Semaphore(0)
        calls = []
        def worker(member, prompt, folder, access, model, stop, effort):
            calls.append(prompt)
            while not gate.acquire(timeout=.02):
                if stop.is_set():
                    raise runner.Stopped("Stopped")
            return "answer"
        def until(test):
            limit = time.monotonic()+6
            while not test():
                self.assertLess(time.monotonic(),limit)
                time.sleep(.02)
        with mock.patch.object(runner, "run", worker):
            key = hub.engine.create(dict(text="first",members=["one"]))
            path = "/api/tasks/"+key
            def request(**data):
                return self.call("POST", path+"/queue", data)[0]
            def queue():
                return json.loads(self.call("GET", path)[1])["queue"]
            until(lambda: len(calls)==1)
            for _ in range(2):
                self.assertEqual(request(text="later",turn=1,request_id="once000000001"),200)
            self.assertEqual(request(text="next please",turn=1),200)
            self.assertEqual(request(text="cancel this",turn=1),200)
            first, second, third = queue()
            self.assertEqual(request(action="cancel",item=third["id"]),200)
            self.assertEqual(request(action="guide",item=second["id"],turn=1),200)
            self.assertEqual([x["id"] for x in queue()],[second["id"],first["id"]])
            self.assertFalse(hub.engine.running[key]["stop"].is_set())
            gate.release()
            until(lambda: len(calls)==2)
            self.assertIn("next please",calls[-1])
            self.assertEqual(request(action="send",item=first["id"],turn=1),409)
            self.assertEqual(request(action="send",item=first["id"],turn=2),200)
            until(lambda: len(calls)==3)
            self.assertEqual(request(action="send",item=first["id"],turn=3),409)
            self.assertFalse(hub.engine.running[key]["stop"].is_set())
            gate.release()
            until(lambda: key not in hub.engine.running)
            rows=hub.store.messages(key)
            self.assertEqual([m["text"] for m in rows if m["who"]=="user"],["first","next please","later"])
            self.assertEqual([m["status"] for m in rows if m["who"]!="user"],["done","stopped","done"])
            self.assertEqual(queue(),[])

    def test_queue_stop_and_retry(self):
        import threading
        hub = self.server.hub
        started = threading.Event()
        def wait_for_stop(member, prompt, folder, access, model, stop, effort):
            started.set()
            stop.wait(5)
            raise runner.Stopped("Stopped")
        with mock.patch.object(runner,"run",wait_for_stop):
            key = hub.engine.create(dict(text="first",members=["one"]))
            self.assertTrue(started.wait(5))
            asset = files.record(hub.store, "note.txt", "attachment", io.BytesIO(b"hello"),5)
            hub.engine.queue(key,dict(turn=1,text="keep",attachments=[asset["id"]]))
            job = hub.engine.running[key]
            hub.engine.stop(key,1)
            job["thread"].join(5)
        row, = hub.engine.queued(key)
        self.assertEqual(row["issue"],"paused")
        self.assertEqual(hub.store.turn(key),1)
        with mock.patch.object(hub.engine,"check_access",side_effect=engine.Refused(409,"retry")):
            self.assertRaises(engine.Refused,hub.engine.queue,key,dict(action="send",item=row["id"],turn=1))
        self.assertEqual(hub.engine.queued(key),[row])
        with mock.patch.object(runner,"run",return_value="done") as mock_run:
            hub.engine.queue(key,dict(action="send",item=row["id"],turn=1))
            with hub.engine.lock:
                job = hub.engine.running.get(key)
            if job:
                job["thread"].join(5)
            self.assertEqual(mock_run.call_count,1)
        self.assertEqual(hub.engine.queued(key),[])
        self.assertEqual(hub.store.turn(key),2)
        self.assertEqual(files.rows(hub.store,key)[0]["name"],"note.txt")

    def test_B11(self):
        body=dict(members=["one"],text="hi",request_id="abcd123456789")
        a=self.call("POST","/api/tasks",body)
        b=self.call("POST","/api/tasks",body)
        self.assertEqual(a[1],b[1])
        self.assertEqual(len(self.server.hub.store.tasks()),1)
        self.assertEqual(self.call("POST","/api/tasks",dict(body,text="other"))[0],409)
        self.assertEqual(self.call("POST","/api/tasks",dict(body,request_id="bad"))[0],400)

    def test_A1_A2_access(self):
        upload="/api/upload?name=hello.txt"
        self.assertEqual(self.call("POST",upload,{},X_AI_Hub=None)[0],403)
        self.assertEqual(self.call("POST",upload,{},Origin="https://example.com")[0],403)
        self.assertEqual(self.call("POST","/api/upload?name=..%2Fx",{})[0],400)
        asset=json.loads(self.call("POST",upload,{"name":"text"})[1])
        task=json.loads(self.call("POST","/api/tasks",dict(members=["one"],text="do",attachments=[asset["id"]]))[1])["id"]
        url="/api/tasks/"+task+"/files/"+asset["id"]
        self.assertEqual(self.call("GET",url,X_AI_Hub=None)[0],401)
        self.assertEqual(self.call("GET",url,Origin="https://example.com")[0],403)
        self.assertEqual(self.call("GET",url)[0],200)
        self.assertEqual(self.call("GET",url.replace(task,"0"*12))[0],404)
        self.assertEqual(self.call("POST","/api/discard",dict(id=asset["id"]))[0],400)

    def test_B8_C10(self):
        for n in [5,17,240,241,4,7.5,True]:
            ok=type(n) is int and 5<=n<=240
            self.assertEqual(self.call("POST","/api/quota/settings",dict(quota_minutes=n))[0],200 if ok else 409)
        for auto in [True,False,True]:
            self.assertEqual(self.call("POST","/api/quota/settings",dict(quota_auto=auto))[0],200)
        self.assertEqual(len(self.server.hub.store.rows("select * from marks where reason='off'")),1)
        for enabled in [False,True]:
            self.assertEqual(self.call("POST","/api/enable",dict(member="one",enabled=enabled))[0],200)
            self.assertEqual("one" in self.server.hub.engine.ready(),enabled)
        self.assertEqual(self.call("POST","/api/enable",dict(member="unknown",enabled=True))[0],400)
