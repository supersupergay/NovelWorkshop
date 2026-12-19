"""Regression coverage for editable chapter sequences, budgets and cancellable writing."""
from concurrent.futures import ThreadPoolExecutor
from contextlib import contextmanager
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from io import BytesIO
import hashlib
import json
import sqlite3
import os
from pathlib import Path
from tempfile import TemporaryDirectory
from threading import Event, Thread
import unittest
import urllib.request
from unittest.mock import patch

import novel
from test_support import enable_ai, open_test_snapshot
import providers
from exports import chapter_heading, export_document


@contextmanager
def serving(handler):
    server = ThreadingHTTPServer(("127.0.0.1", 0), handler)
    worker = Thread(target=server.serve_forever, daemon=True)
    worker.start()
    try:
        yield f"http://127.0.0.1:{server.server_port}"
    finally:
        server.shutdown()
        server.server_close()
        worker.join(5)


def event(value):
    return ("data: " + json.dumps(value, ensure_ascii=False) + "\n\n").encode()


class Workflows(unittest.TestCase):
    def setUp(self):
        tmp = TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.root = Path(tmp.name).resolve()
        self.app = novel.Workshop(self.root)
        enable_ai(self.app)

    def act(self, action, **kwargs):
        return self.app.action("main", action, kwargs)

    def card(self, number, title="章节", **extra):
        return self.act("card", number=number, title=title, goal="", tags="", refs="", **extra)["number"]

    def test_missing_chapter_and_manual_snapshot_deduplication_guards(self):
        with novel.database(self.app.paths["main"]) as db:
            for selected in (None, [1]):
                with self.assertRaisesRegex(novel.AppError, "章节已不存在"):
                    novel.chapter_store.remove(db, 999, selected)
            self.assertFalse(db.execute("SELECT * FROM deleted_chapters").fetchall())
        project = open_test_snapshot(self.app, self.app.backup("main"))["project"]
        store, content = self.app.projects, self.app.backup(project)
        target, digest = store.save(project, content)
        self.assertTrue(digest)
        _, auto_digest = store.save(project, content, automatic=True)
        self.assertIsNone(store.save(project, content, automatic=True, previous_hash=auto_digest)[0])
        self.assertEqual(store.save(project, content, previous_hash=digest)[0], target)

    def test_untitled_first_draft_and_insertion_are_atomic(self):
        first = self.card(1, title="")
        data = dict(create=True, insert=True, title="  ", goal="插入", number=1, tags="", refs="")
        with self.assertRaisesRegex(novel.AppError, "正文"):
            self.act("card", **data, body=" ")
        self.assertEqual([c["number"] for c in self.app.state("main")["chapters"]], [first])
        body = "　　开篇。\n"
        result = self.act("card", **data, body=body)
        saved = self.app.state("main", result["number"])
        self.assertEqual([(c["title"], c["position"]) for c in saved["chapters"]], [("", 1), ("", 2)])
        self.assertEqual(saved["draft"]["body"], body)
        self.assertEqual(saved["draft"]["id"], result["version"])
        restored = open_test_snapshot(self.app, self.app.backup("main"))["project"]
        self.assertEqual(self.app.state(restored, result["number"])["draft"]["body"], body)

    def test_stop_without_preview_does_not_commit_or_enable_provider_streaming(self):
        self.card(1)
        version = self.act("manual", number=1, body="原文")["version"]
        for role in ("writer", "reviewer"):
            self.act("settings", role=role, provider="custom_endpoint", base="http://127.0.0.1/model",
                     model="test", key="")
        question = dict(epoch=0, question="请讨论", number=1)
        token = self.act("chat-preview", **question)["token"]
        def paused(url, payload, *args, **kwargs):
            self.assertNotIn("stream", payload)
            started.set()
            release.wait(5)
            return {"choices":[{"message":{"content":"不应保存"}}]}
        with patch.object(providers, "request_json", side_effect=paused), ThreadPoolExecutor(1) as pool:
            for action, data in (("generate", dict(number=1)), ("review", dict(number=1, version=version)),
                                 ("chat-send", dict(**question, token=token))):
                with self.subTest(action=action):
                    started, release = Event(), Event()
                    try:
                        pending = pool.submit(self.act, action, **data, stream_id="test-cancel", preview=False)
                        self.assertTrue(started.wait(2))
                        self.act("cancel-stream", stream_id="test-cancel")
                        with self.assertRaisesRegex(novel.AppError, "已停止生成"):
                            pending.result(timeout=2)
                    finally:
                        release.set()
                    self.assertFalse(self.app.streams)
        state = self.app.state("main", 1)
        self.assertEqual(len(state["versions"]), 1)
        self.assertFalse(state["draft"]["report"])
        self.assertFalse(state["writer_chat"]["turns"])

    def test_review_only_settings_do_not_consume_writing_budget_or_invalidate_preview(self):
        self.card(1)
        self.app.settings["writer"]["input_limit"] = 4096
        version = self.act("manual", number=1, body="初稿")["version"]
        before = self.act("write-preview", number=1, operation="generate")
        self.act("review_requirements", review_requirements="审" * 4000, review_ai_style=True)
        self.act("ai-features", features=dict(writer="write", review=False, comment=False))
        cases = [("generate", {}), ("revise", dict(version=version, instruction="改稿")),
                 ("selection", dict(version=version, selection=dict(
                     kind="selection", chapter=1, version=version, start=0, text="初")))]
        with patch.object(novel, "call_model", return_value={"body": "新"}) as model:
            for op, data in cases:
                preview = self.act("write-preview", number=1, operation=op, **data)
                if op == "generate":
                    self.assertEqual(before["token"], preview["token"])
                context = preview["payload"]["context"]
                self.assertTrue({"basis", "review_requirements", "review_ai_style"}.isdisjoint(context))
                self.act(op, number=1, token=preview["token"], **data)
                self.assertEqual(model.call_args.args[3], preview["payload"])
                self.assertNotIn("review_requirements", self.app.state("main", 1)["draft"]["writing_basis"])

    def test_writing_rechecks_style_and_evidence_only(self):
        self.card(1)
        def change_settings(*args):
            with novel.database(self.app.paths["main"]) as db:
                db.executemany("INSERT OR REPLACE INTO settings VALUES (?,?)", edits.items())
            return {"body": "新稿"}
        edits = {"review_requirements": "检查节奏", "review_ai_style": "true"}
        with patch.object(novel, "call_model", side_effect=change_settings):
            self.act("generate", number=1)
            edits = {"style": "短句", "rules": "冬天"}
            with self.assertRaisesRegex(novel.AppError, "写作风格.*故事规则"):
                self.act("generate", number=1)
        self.assertEqual(len(self.app.state("main", 1)["versions"]), 1)

    def test_rare_older_source_and_dynamic_index(self):
        with novel.database(self.app.paths["main"]) as db:
            for n in range(1, 52):
                db.execute("INSERT INTO chapters(number,title,goal,tags,refs) VALUES(?,?,?,?,?)",
                           (n, "章节", "目标" * 25, "主角,铜铃" if n == 51 else "", ""))
                if n < 51:
                    draft = novel.insert_draft(db, n, "铜铃" if n == 1 else "主角" * 600)
                    db.execute("UPDATE drafts SET approved=1, notes=? WHERE id=?", ("记录" * 48, draft))
                    db.execute("UPDATE chapters SET canon=? WHERE number=?", (draft, n))
        def preview(limit):
            self.app.settings["writer"]["input_limit"] = limit
            result = self.act("write-preview", number=51, operation="generate")
            self.assertLessEqual(result["characters"], limit)
            return result["payload"]["context"]
        large, small = preview(52000), preview(6400)
        for context in (large, small):
            self.assertEqual([row["chapter"] for row in context["sources"][:2]], [50, 1])
        self.assertGreater(len(large["chapter_index"]), 20)
        self.assertLess(len(small["chapter_index"]), len(large["chapter_index"]))

    def test_exact_budget_and_explicit_sources(self):
        self.card(1)
        v = self.act("manual", number=1, body="字"*20000)["version"]
        self.act("approve", number=1, version=v, override=True, notes="")
        self.act("card", number=2, title="续章", goal="", tags="", refs="1")
        cfg = self.app.settings["writer"]
        cfg["input_limit"] = 16000
        for op in ("write-preview","generate"):
            with self.assertRaisesRegex(novel.AppError, "1 章"):
                self.act(op, number=2, operation="generate", use_chat=False)
        cfg["input_limit"] = 128000
        preview = self.act("write-preview", number=2, operation="generate", use_chat=False)
        self.assertEqual(preview["payload"]["context"]["sources"][0]["body"], "字"*20000)
        self.assertLess(preview["characters"], cfg["input_limit"])
        self.card(2)
        cfg["input_limit"] = 1800
        small = self.act("write-preview", number=2, operation="generate")
        self.assertLessEqual(small["characters"], 1800)

    def test_review_skips_only_unavailable_required_chapters(self):
        self.card(1)
        first = self.act("manual", number=1, body="可核对的定稿")["version"]
        self.act("approve", number=1, version=first, override=True, notes="")
        self.card(3)
        self.act("card", number=2, title="手写章", goal="", tags="", refs="1,3,9")
        manual = self.act("manual", number=2, body="手写正文")["version"]
        self.act("ai-features", features={"writer":"none", "review":True, "comment":False})
        issue = {"kind":"冲突", "severity":"中", "draft_quote":"手写正文", "source_id":f"C1V{first}",
                 "source_quote":"可核对的定稿", "reason":"前后有出入", "suggestion":"核对表述"}
        response = {"issues":[issue], "logic":"正常", "ai_style":"自然", "pacing":"适中", "notes":""}
        with patch("novel.call_model", return_value=response) as model:
            self.act("review", number=2, version=manual)
        context = model.call_args.args[3]["context"]
        self.assertEqual(context["card"]["refs"], "1")
        self.assertEqual([s["body"] for s in context["sources"]], ["可核对的定稿"])
        reviewed = self.app.state("main", 2)["draft"]
        self.assertTrue(reviewed["current_review"])
        self.assertEqual(reviewed["report"]["skipped_refs"], [3, 9])
        open_test_snapshot(self.app, self.app.backup("main"))
        future = self.act("manual", number=3, body="后来才定稿")["version"]
        self.act("approve", number=3, version=future, override=True, notes="")
        self.assertFalse(self.app.state("main", 2)["draft"]["current_review"])
        with self.assertRaisesRegex(novel.AppError, "仍有稿件"):
            self.act("delete-chapter", number=1, confirmed=True)
        self.act("clean-drafts", number=1, versions=[first], confirmed=True, confirmed_final=True)
        self.act("delete-chapter", number=1, confirmed=True)
        copied = open_test_snapshot(self.app, self.app.backup("main"))["project"]
        archived = self.app.state(copied, 2)["draft"]
        self.assertEqual(archived["report"]["issues"][0]["source_quote"], "可核对的定稿")
        self.assertIn(issue["source_id"], archived["unavailable_sources"])
        self.act("card", number=2, title="手写章", goal="", tags="", refs="8,9")
        with patch("novel.call_model", return_value={**response, "issues":[]}) as model:
            self.act("review", number=2, version=manual)
        self.assertEqual(model.call_args.args[3]["context"]["card"]["refs"], "")
        self.assertTrue(self.app.state("main", 2)["draft"]["current_review"])

    def test_writing_preview_reports_skipped_display_numbers_and_binds_confirmation(self):
        first = self.card(1)
        version = self.act("manual", number=first, body="尚未定稿的前章")["version"]
        self.card(2)
        self.act("card", number=2, title="续章", goal="", tags="", refs="1,9")
        self.act("move-chapter", number=2, target=4, confirmed=True)
        self.act("move-chapter", number=1, target=3, confirmed=True)
        preview = self.act("write-preview", number=2, operation="generate")
        self.assertEqual(preview["skipped_refs"], [3, 9])
        self.assertEqual(preview["payload"]["context"]["card"]["refs"], "")
        self.assertNotIn("skipped_refs", preview["payload"]["context"])

        fallback = self.act("write-preview", number=2, operation="generate", draft_fallback=True)
        self.assertEqual(fallback["skipped_refs"], [9])
        self.assertEqual(fallback["payload"]["context"]["sources"][0]["status"], "未定稿")

        self.act("card", number=2, title="续章", goal="", tags="", refs="1,8")
        with patch("novel.call_model") as model, self.assertRaisesRegex(novel.AppError, "重新查看并确认"):
            self.act("generate", number=2, token=preview["token"])
        model.assert_not_called()
        self.act("approve", number=first, version=version, override=True, notes="")
        updated = self.act("write-preview", number=2, operation="generate")
        self.assertEqual(updated["skipped_refs"], [8])
        self.assertEqual(updated["payload"]["context"]["card"]["refs"], "3")

    def test_fallback_parent_and_reordered_import(self):
        first = self.card(1)
        prior = self.act("manual", number=first, body="尚未定稿")["version"]
        second = self.card(2)
        preview = self.act("write-preview", number=second, operation="generate", draft_fallback=True)
        ctx = preview["payload"]["context"]
        self.assertEqual((ctx["sources"][0]["status"], ctx["sources"][0]["version"]), ("未定稿",prior))
        with patch("novel.call_model", return_value={"body":"新章"}):
            child = self.act("generate", number=second, draft_fallback=True, token=preview["token"])["version"]
        revision = self.act("manual", number=second, version=child, body="新章。续。")["version"]
        inserted = self.card(2, "插章", create=True, insert=True)
        self.assertNotEqual(inserted,second)
        self.act("move-chapter", number=inserted, target=1, confirmed=True)
        exported = self.app.backup("main")
        reopened = open_test_snapshot(self.app, exported)["project"]
        state = self.app.state(reopened, second, revision)
        self.assertEqual([c["number"] for c in state["chapters"]], [inserted,first,second])
        self.assertEqual(state["draft"]["parent"], child)
        diff = self.act("compare", number=second, base=child, version=revision)
        self.assertEqual("".join(t for k,t in diff["changes"] if k!="delete"), "新章。续。")
        self.act("clean-drafts",number=first,versions=[prior],confirmed=True)
        self.assertEqual(self.app.state("main",first)["versions"], [])
        self.assertEqual(self.app.state("main",second,child)["draft"]["writing_basis"]["versions"], {str(first):prior})
        self.act("delete-chapter",number=inserted,confirmed=True)
        self.act("clean-drafts",number=second,versions=[revision],confirmed=True)
        self.assertEqual(self.app.state("main",second)["draft"]["id"], child)

    def test_cleanup_relinks_adjacent_versions_and_preserves_import(self):
        self.card(1)
        parent = None
        versions = []
        for body in ("初稿", "二稿", "三稿", "四稿"):
            parent = self.act("manual", number=1, version=parent, body=body)["version"]
            versions.append(parent)
        first, second, third, last = versions
        self.act("approve", number=1, version=first, override=True, notes="")
        with self.assertRaises(novel.AppError):
            self.act("clean-drafts", number=1, versions=[second,first], confirmed=True)
        self.assertEqual(len(self.app.state("main",1)["versions"]), 4)
        self.act("clean-drafts", number=1, versions=[third,second], confirmed=True)
        imported = open_test_snapshot(self.app, self.app.backup("main"))["project"]
        state = self.app.state(imported, 1)
        self.assertEqual([(v["id"],v["parent"]) for v in state["versions"]], [(last,first),(first,None)])
        self.assertTrue(state["versions"][1]["approved"])

    def test_cleanup_current_final_leaves_history_unselected_and_can_delete_all(self):
        self.card(1)
        old = self.act("manual", number=1, body="旧正文")["version"]
        self.act("approve", number=1, version=old, override=True, notes="旧台账")
        self.card(2)
        with patch("novel.call_model", return_value={"body":"续章"}):
            child = self.act("generate", number=2)["version"]
        new = self.act("manual", number=1, version=old, body="新正文")["version"]
        self.act("approve", number=1, version=new, override=True, notes="新台账")
        with self.assertRaisesRegex(novel.AppError, "已定稿"):
            self.act("clean-drafts", number=1, versions=[old,new], confirmed=True)
        self.act("clean-drafts", number=1, versions=[new], confirmed=True, confirmed_final=True)
        state = self.app.state("main",1)
        self.assertIsNone(state["chapters"][0]["canon"])
        self.assertFalse(state["can_comment"])
        self.assertEqual(state["draft"]["id"], old)
        self.assertTrue(state["draft"]["approved"])
        self.assertEqual(state["draft"]["notes"], "旧台账")
        omissions = state["export_omissions"]["final"]
        self.assertEqual(self.app.export_rows("main", omissions=omissions), [])
        imported = open_test_snapshot(self.app, self.app.backup("main"))["project"]
        self.assertIsNone(self.app.state(imported, 1)["chapters"][0]["canon"])
        self.act("clean-drafts", number=1, versions=[old], confirmed=True, confirmed_final=True)
        state = self.app.state("main",1)
        self.assertIsNone(state["chapters"][0]["canon"])
        self.assertEqual(state["versions"], [])
        open_test_snapshot(self.app, self.app.backup("main"))
        self.assertEqual(self.app.state("main",2)["draft"]["id"], child)
        saved = self.act("manual", number=1, body="重新写作")["version"]
        self.assertGreater(saved, new)

    def test_cleanup_history_keeps_current_and_reapproval_is_explicit(self):
        self.card(1)
        first, second, third = [self.act("manual", number=1, body=body)["version"]
                                for body in ("一稿", "二稿", "三稿")]
        for version in (second, third, first):
            self.act("approve", number=1, version=version)
        with self.assertRaisesRegex(novel.AppError, "当前定稿已在其他页面变更"):
            self.act("clean-drafts", number=1, versions=[first], confirmed=True,
                     confirmed_final=True, expected_canon=third)
        self.act("clean-drafts", number=1, versions=[second], confirmed=True, confirmed_final=True)
        self.assertEqual(self.app.state("main")["chapters"][0]["canon"], first)
        self.act("clean-drafts", number=1, versions=[first], confirmed=True, confirmed_final=True)
        self.assertIsNone(self.app.state("main")["chapters"][0]["canon"])
        self.act("approve", number=1, version=third)
        self.assertEqual(self.app.state("main")["chapters"][0]["canon"], third)
        self.assertTrue(self.app.state("main")["can_comment"])

    def test_review_uses_role_limit_and_version_fallback(self):
        self.card(1)
        reference = "长" * 55000
        prior = self.act("manual",number=1,body=reference)["version"]
        self.act("card",number=2,title="续章",goal="",tags="",refs="1")
        self.app.settings["writer"]["input_limit"] = 128000
        with patch("novel.call_model", return_value={"body":"续章正文"}):
            draft = self.act("generate",number=2,draft_fallback=True)["version"]
        profile = dict(role="reviewer",provider="custom_endpoint",base="http://localhost/review",model="review")
        self.act("settings", **profile, input_limit=16000)
        with patch("novel.call_model") as model, self.assertRaisesRegex(novel.AppError, "输入额度"):
            self.act("review",number=2,version=draft)
        model.assert_not_called()
        report = {"issues":[], "logic":"完整","ai_style":"自然","pacing":"均衡","notes":""}
        for extra in ({},{"input_limit":100000}):
            self.act("settings", **profile, **extra)
            with patch("novel.call_model",return_value=dict(report)) as model:
                self.act("review",number=2,version=draft)
            ctx = model.call_args.args[3]["context"]
            self.assertEqual(ctx["sources"][0]["body"], reference)
            self.assertEqual((ctx["sources"][0]["version"],ctx["sources"][0]["status"]), (prior,"未定稿"))
        self.act("manual",number=1,version=prior,body="更新后的前章")
        self.assertFalse(self.app.state("main",2)["draft"]["current_review"])
        with patch("novel.call_model",return_value=dict(report)) as model:
            self.act("review",number=2,version=draft)
        self.assertEqual(model.call_args.args[3]["context"]["sources"][0]["body"], "更新后的前章")

    def test_stale_layout_autosave_restores_renumbered_editor(self):
        first = self.card(1)
        second = self.card(2)
        draft = self.act("manual",number=second,body="原文")["version"]
        layout = self.app.state("main")["layout"]
        workspace = dict.fromkeys(("title","goal","tags","instruction","rules","style","notes"), "")
        workspace.update(active=second, version=draft, override=False, number="2", refs="1", body="未提交")
        self.card(1,create=True,insert=True)
        with self.assertRaisesRegex(novel.AppError,"顺序"):
            self.act("manual",number=second,body="误提交",layout=layout)
        saved = self.act("autosave",layout=layout,workspace=workspace,ref_chapters={"1":first})
        reopened = open_test_snapshot(self.app, json.loads(Path(saved["path"]).read_text(encoding="utf-8")))["project"]
        restored = self.app.state(reopened,second)
        self.assertEqual((restored["workspace"]["number"],restored["workspace"]["refs"]), ("3","2"))
        self.assertEqual(restored["workspace"]["body"],"未提交")
        self.assertEqual(restored["draft"]["body"],"原文")

    def test_quote_export_and_provider_destination(self):
        self.assertTrue(novel.contains_quote("「Ａ，回家。」", '"A,回家."'))
        self.assertFalse(novel.contains_quote("「Ａ，回家。」", '"A,到家."'))
        self.assertEqual(chapter_heading(2,"第二章：渡口"),"第二章：渡口")
        self.assertIn("第 2 章 第一章手稿", chapter_heading(2,"第一章手稿"))
        body,_ = export_document("书",[{"number":1,"title":"第1章 缘起","body":"甲\n\n\n乙"}],"txt",True,True)
        self.assertIn("第1章 缘起\n\n　　甲\n\n　　乙",body.decode("utf-8-sig"))
        cfg = {"provider":"custom_endpoint","base":"https://example.com/read?token=private",
               "protocol":"responses","key":"","model":"model"}
        with patch.object(providers,"request_json",side_effect=novel.AppError("失败")) as request:
            with self.assertRaises(novel.AppError) as error:
                providers.call_model(cfg,"writer","",{},novel.WRITE_SCHEMA,test=True)
        self.assertIn("example.com/read", str(error.exception))
        self.assertNotIn("private", str(error.exception))
        self.assertNotIn("/chat/completions", str(error.exception))
        self.assertEqual(request.call_args.args[1]["max_output_tokens"],1024)

    def test_reviewer_retry_discards_partial_stream_without_losing_cancellation(self):
        good = json.dumps(dict(logic="清楚", pacing="自然", notes="", issues=[]))
        for complete in (True, False):
            stream = providers.ModelStream("review-id")
            profile = dict(provider="custom_chat", base="http://127.0.0.1:1234", model="test", key="", _stream=stream)
            responses = iter([('{"logic":', "stop" if complete else None), (good, "stop")])
            def upstream(url, payload, headers, timeout, **opts):
                self.assertNotIn("stream", payload)
                self.assertIs(opts["stream"], stream)
                text, reason = next(responses)
                data = event({"choices":[{"delta":{"content":text}, "finish_reason":reason}]})
                return {"stream_text":providers.read_events(BytesIO(data), stream, "chat")}
            with patch.object(providers, "request_json", side_effect=upstream) as request:
                result = providers.call_model(profile, "reviewer", novel.REVIEWER, {}, novel.REVIEW_SCHEMA)
                self.assertEqual(result["logic"], "清楚")
                self.assertEqual(request.call_count, 2)
            self.assertTrue(stream.events.empty())

    def test_messages_extra_delta_and_responses_refusal(self):
        def read(*items):
            return providers.read_events(BytesIO(b"".join(map(event, items))), providers.ModelStream("id"))
        text = {"type":"content_block_delta","delta":{"type":"text_delta","text":"正文"}}
        stop = {"type":"message_delta","delta":{"stop_reason":"end_turn"}}
        self.assertEqual(read(text, stop, {"type":"message_delta","delta":{"stop_reason":None}},
                              {"type":"message_stop"}), "正文")
        with self.assertRaises(novel.AppError):
            read(text, stop, {"type":"message_delta","delta":{"stop_reason":"max_tokens"}}, {"type":"message_stop"})
        for refusal in ({"type":"response.refusal.done"}, {"type":"response.refusal.delta"}):
            with self.assertRaisesRegex(novel.AppError, "拒绝"):
                read({"type":"response.output_text.delta","delta":"片段"}, refusal,
                     {"type":"response.completed","response":{"status":"completed"}})
        with self.assertRaisesRegex(novel.AppError, "拒绝"):
            read({"type":"response.output_text.delta","delta":"片段"},
                 {"type":"response.completed","response":{"status":"completed","output":[
                     {"type":"message", "content":[{"type":"refusal"}]}]}})

    def test_http_save_limits_and_stream_error_framing(self):
        self.card(1)
        body = "文" * 80000
        v = self.act("manual", number=1, body=body)["version"]
        workspace = dict(active=1, version=v, number="1", title="章节", goal="", tags="", refs="",
                         body=body, notes="", instruction="", rules="", style="", override=False,
                         chat_composer={"epoch":0, "text":"讨论", "refs":[
                             dict(kind="selection", chapter=1, version=v, start=i, text=body[i:i+70000]) for i in (0,1)]})
        with serving(novel.handler(self.app, "test")) as origin:
            def post(name, value, accept="application/json", **headers):
                request = urllib.request.Request(f"{origin}/test/action/{name}",
                    json.dumps(value, ensure_ascii=False).encode(), headers={
                        "Content-Type":"application/json", "Origin":origin, "Accept":accept, **headers})
                return urllib.request.urlopen(request, timeout=5)
            for name in ("save-project", "autosave"):
                with post(name, {"workspace":workspace}) as response:
                    saved = json.load(response)
                restored = json.loads(Path(saved["path"]).read_text(encoding="utf-8"))["workspace"]
                self.assertEqual(restored["chat_composer"], workspace["chat_composer"])
                self.assertEqual(restored["body"], body)
                with self.assertRaises(urllib.error.HTTPError) as error:
                    post(name, {}, **{"Content-Length":str(novel.MAX_ACTION_BYTES + 1)})
                self.assertEqual(error.exception.code, 413)
                error.exception.close()
            for exc, hint in [(sqlite3.OperationalError("private"), "数据库"), (RuntimeError("private"), "意外")]:
                with patch.object(self.app, "run_review", side_effect=exc):
                    with post("review", dict(number=1, version=v, stream_id="test-case"), "text/event-stream") as response:
                        self.assertEqual(response.status, 200)
                        frames = response.read().decode().strip().split("\n\n")
                    self.assertEqual(len(frames), 2)
                    self.assertTrue(all(frame.startswith("data: ") for frame in frames))
                    self.assertIn(hint, json.loads(frames[-1][6:])["error"])
                    self.assertNotIn("private", frames[-1])
                    self.assertFalse(self.app.streams)

    def test_compact_selection_roundtrip_and_changed_text_rejected(self):
        self.card(1)
        text = "🌙纸上\r\n有字"
        body = "他" + text
        v = self.act("manual", number=1, body=body)["version"]
        ref = dict(kind="selection", chapter=1, version=v, start=1, length=len(text),
                   sha256=hashlib.sha256(text.encode()).hexdigest())
        workspace = dict(active=1, version=v, number="1", title="章节", goal="", tags="", refs="",
                         body=body, notes="", instruction="", rules="", style="", override=False)
        for name in ("save-project", "autosave"):
            workspace["chat_composer"] = dict(epoch=0, text="保留", refs=[ref.copy()])
            path = Path(self.act(name, workspace=workspace)["path"])
            saved = json.loads(path.read_text(encoding="utf-8"))["workspace"]["chat_composer"]["refs"][0]
            self.assertEqual(saved, dict(kind="selection", chapter=1, version=v, start=1, text=text))
            workspace["chat_composer"]["refs"] = [dict(ref, start=0)]
            with self.assertRaisesRegex(novel.AppError, "不匹配"):
                self.act(name, workspace=workspace)
        preview = self.act("chat-preview", epoch=0, question="讨论", refs=[ref.copy()])
        self.assertEqual(preview["payload"]["references"][0]["text"], text)

    def test_chat_send_clears_only_the_matching_compact_composer(self):
        self.card(1)
        body = "月光落在窗沿"
        version = self.act("manual", number=1, body=body)["version"]
        ref = dict(kind="selection", chapter=1, version=version, start=0, length=2,
                   sha256=hashlib.sha256(body[:2].encode()).hexdigest())
        workspace = dict(active=1, version=version, number="1", title="章节", goal="", tags="", refs="",
                         body=body, notes="", instruction="", rules="", style="", override=False)
        for text in ("下一句", "讨论"):
            workspace["chat_composer"] = dict(epoch=0, text=text, refs=[ref.copy()])
            self.act("save-project", workspace=workspace)
            request = dict(epoch=0, question="讨论", refs=[ref.copy()])
            preview = self.act("chat-preview", **request)
            with patch.object(novel, "call_model", return_value=dict(reply="好的", summary="月光")):
                self.act("chat-send", **request, token=preview["token"])
            self.assertEqual(request["refs"], [ref])
            saved = self.app.state("main", 1)["workspace"]
            self.assertEqual("chat_composer" in saved, text != "讨论")

    def test_stream_finishes_for_each_protocol_and_rejects_incomplete(self):
        examples = [
            [{"choices":[{"delta":{"content":"正文"},"finish_reason":"stop"}]}],
            [{"type":"response.output_text.delta","delta":"正文"},
             {"type":"response.completed","response":{"status":"completed"}}],
            [{"type":"content_block_delta","delta":{"type":"text_delta","text":"正文"}},
             {"type":"message_delta","delta":{"stop_reason":"end_turn"}},{"type":"message_stop"}],
        ]
        for events in examples:
            with self.subTest(events=events):
                self.assertEqual(providers.read_events(BytesIO(b"".join(map(event,events))),providers.ModelStream("id")), "正文")
        with self.assertRaises(novel.AppError):
            providers.read_events(BytesIO(event({"type":"response.output_text.delta","delta":"片段"})),providers.ModelStream("id"))

    def test_done_only_chat_stream_requires_text_and_no_error(self):
        partial = event({"choices":[{"delta":{"content":"正文"},"finish_reason":None}]})
        done = b"data: [DONE]\n\n"
        def read(data, protocol):
            return providers.read_events(BytesIO(data),providers.ModelStream("id"),protocol)
        self.assertEqual(read(partial+done, "chat"), "正文")
        for data, protocol in [(partial,"chat"),(done,"chat"),(partial+done,"responses"),
                               (partial+done,"messages"),
                               (partial+event({"choices":[{"delta":{},"finish_reason":"length"}]})+done,"chat"),
                               (partial+event({"choices":[{"delta":{"refusal":"拒绝"}}]})+done,"chat"),
                               (partial+event({"error":{"message":"服务端失败"},"choices":[]})+done,"chat")]:
            with self.subTest(protocol=protocol, data=data), self.assertRaises(novel.AppError):
                read(data, protocol)

    def test_http_partial_cancel_and_other_project_save(self):
        release = Event()
        class MockModel(BaseHTTPRequestHandler):
            def log_message(self,*args):
                pass

            def do_POST(self):
                self.rfile.read(int(self.headers["Content-Length"]))
                self.send_response(200)
                self.send_header("Content-Type","text/event-stream")
                self.end_headers()
                self.wfile.write(event({"choices":[{"delta":{"content":"可复制片段"}}]}))
                self.wfile.flush()
                release.wait(8)

        token = "local-test-token"
        self.card(1)
        other = self.act("new-project",name="另一书",directory=str(self.root / "新书目录"))["project"]
        with serving(MockModel) as upstream, serving(novel.handler(self.app,token)) as origin:
            def post(name, project, body, stream=False):
                request = urllib.request.Request(f"{origin}/{token}/action/{name}?project={project}",
                    json.dumps(body).encode(),headers={"Content-Type":"application/json","Origin":origin,
                    "Accept":"text/event-stream" if stream else "application/json"})
                return urllib.request.urlopen(request,timeout=5)
            self.act("settings",role="writer",provider="custom_endpoint",base=upstream+"/generate",model="test",key="")
            try:
                with post("generate","main",{"number":1,"stream_id":"test-stream"},True) as response:
                    self.assertEqual(json.loads(response.readline()[6:]),{"started":True})
                    response.readline()
                    self.assertEqual(json.loads(response.readline()[6:]),{"delta":"可复制片段"})
                    response.readline()
                    with post("rules",other,{"rules":"独立保存"}) as reply:
                        self.assertEqual(reply.status,200)
                    with post("cancel-stream","main",{"stream_id":"test-stream"}) as reply:
                        self.assertEqual(reply.status,200)
                    self.assertIn("停止",json.loads(response.readline()[6:])["error"])
                self.assertFalse(self.app.state("main",1)["versions"])
                self.assertEqual(self.app.state(other)["rules"], "独立保存")
            finally:
                release.set()

    @unittest.skipUnless(os.name == "nt", "requires Windows filesystem aliases")
    def test_native_short_path_and_chinese_directory(self):
        import ctypes
        directory = self.root / "作家 用户名" / "project with spaces"
        directory.mkdir(parents=True)
        buffer = ctypes.create_unicode_buffer(32768)
        length = ctypes.windll.kernel32.GetShortPathNameW(str(directory), buffer, len(buffer))
        if not length or length >= len(buffer) or "~" not in buffer.value:
            self.skipTest("8.3 aliases unavailable on this volume")
        app = novel.Workshop(Path(buffer.value))
        saved = Path(app.action("main","save-project",{})["path"])
        self.assertEqual(saved.parent.resolve(), directory.resolve())
        self.assertTrue(saved.exists())

    @unittest.skipUnless(os.name == "nt", "requires Windows user DPAPI")
    def test_remember_clear_and_destination_binding(self):
        args = dict(role="writer",provider="custom_endpoint",base="https://a.example/model",
                    model="test",key="synthetic-secret",remember=True)
        self.act("settings",**args)
        self.app = novel.Workshop(self.root)
        self.assertTrue(self.app.state("main")["settings"]["writer"]["has_key"])
        self.assertNotIn("synthetic-secret", self.app.profile_path.read_bytes().decode("latin1"))
        self.assertNotIn("synthetic-secret", json.dumps(self.app.backup("main")))
        self.assertFalse(self.app.input_profile("writer",{**args,"base":"https://b.example/model","key":""})["key"])
        self.act("clear-key",role="writer")
        self.assertFalse(novel.Workshop(self.root).state("main")["settings"]["writer"]["has_key"])
