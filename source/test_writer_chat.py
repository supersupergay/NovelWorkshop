"""Writer chat contracts at the same action entry points as the browser."""
import copy
import json
import tempfile
import threading
import unittest
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path
from unittest.mock import patch

import novel
from test_support import enable_ai, open_test_snapshot
import projects


class WriterChatTests(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.directory = Path(tmp.name)
        self.app = novel.Workshop(self.directory)
        enable_ai(self.app)
        self.answer = dict(reply="可以先留一个动作。", summary="备选动作，尚未决定。")
        self.calls = []
        model = patch.object(novel, "call_model", side_effect=self.model)
        model.start()
        self.addCleanup(model.stop)

    def model(self, profile, role, system, payload, schema):
        if "question" in payload:
            self.assertEqual(set(schema["properties"]), {"reply", "summary"})
        self.calls.append((profile["model"], system, copy.deepcopy(payload)))
        return self.answer.copy() if "question" in payload else {"body": "她推了推钥匙盘。"}

    def act(self, name, **data):
        return self.app.action("main", name, data)

    def card(self, n, refs=""):
        self.act("card", number=n, title=f"章 {n}", goal="本章只作铺垫", pacing="", tags="钥匙", refs=refs)

    def manuscript(self, n, body):
        return self.act("manual", number=n, body=body)["version"]

    def test_version_cleanup_preserves_chat_and_restorable_workspace(self):
        self.card(1)
        draft = self.manuscript(1, "待清理的内容。")
        ref = {"kind": "draft", "chapter": 1, "version": draft}
        original = self.send("讨论这份稿件。", 1, draft, [ref])
        workspace = dict.fromkeys(("title", "goal", "tags", "refs", "notes", "instruction", "rules", "style"), "")
        workspace.update(active=1, version=draft, override=False, number="1", body="待清理的内容。",
                         chat_composer={"epoch": 0, "text": "下一条问题。", "refs": [ref]})
        saved = Path(self.act("autosave", workspace=workspace)["path"])
        restored = open_test_snapshot(self.app, json.loads(saved.read_text(encoding="utf-8")))["project"]
        self.app.action(restored, "clean-drafts", {"number":1, "versions":[draft], "confirmed":True})
        snapshot = self.app.backup(restored)
        self.assertEqual(snapshot["writer_chat"]["turns"], [{**original, "refs": []}])
        editor = self.app.state(restored, 1)["workspace"]
        self.assertIsNone(editor["version"])
        self.assertEqual(editor["body"], "")
        self.assertEqual(editor["chat_composer"], {"epoch": 0, "text": "下一条问题。", "refs": []})
        request = {"epoch":0, "number":1, "question":"继续讨论。"}
        preview = self.app.action(restored, "chat-preview", request)
        result = self.app.action(restored, "chat-send", {**request, "token":preview["token"]})
        self.assertEqual(len(result["turns"]), 2)

    def test_delete_quoted_empty_chapter_and_reuse_display_number(self):
        self.card(1)
        self.card(2, refs="1")
        ref = {"kind":"card", "chapter":1}
        old = self.send("记下本章设想", 1, refs=[ref])
        workspace = dict.fromkeys(("title", "goal", "tags", "notes", "instruction", "rules", "style"), "")
        workspace.update(active=2, version=None, override=False, number="2", refs="1", body="未保存的段落",
                         chat_composer={"epoch":0, "text":"草拟的问题", "refs":[ref]})
        saved = self.act("save-project", workspace=workspace)
        imported = open_test_snapshot(self.app, json.loads(Path(saved["path"]).read_text(encoding="utf-8")))["project"]
        old_layout = self.app.state(imported)["layout"]
        self.app.action(imported, "delete-chapter", {"number":1, "confirmed":True})
        recovered = self.app.action(imported, "autosave", {
            "layout":old_layout, "workspace":{**workspace, "active":1, "number":"1"},
            "ref_chapters":{"1":1}})
        editor = json.loads(Path(recovered["path"]).read_text(encoding="utf-8"))["workspace"]
        self.assertIsNone(editor["active"])
        self.assertEqual((editor["body"], editor["refs"], editor["chat_composer"]["refs"]), ("未保存的段落", "", []))
        current = self.app.state(imported)
        self.assertEqual(current["chapters"][0]["refs"], "")
        self.assertEqual(current["workspace"]["refs"], "")
        self.assertEqual(current["workspace"]["body"], "未保存的段落")
        self.assertEqual(current["workspace"]["chat_composer"]["refs"], [])
        self.assertEqual(current["writer_chat"]["turns"][0], old)
        again = open_test_snapshot(self.app, self.app.backup(imported))["project"]
        new = self.app.action(again, "card", {"number":1, "create":True, "title":"新章", "tags":"", "goal":""})
        self.assertNotEqual(new["number"], 1)
        preview = self.app.action(again, "chat-preview", {"epoch":0, "question":"继续", "number":new["number"]})
        turn = preview["payload"]["discussion"][0]
        self.assertTrue(turn["chapter_deleted"])
        self.assertIsNone(turn["references"][0]["chapter"])
        self.assertEqual(turn["references"][0]["text"], old["refs"][0]["text"])
        self.assertIn("已删除章节", turn["references"][0]["label"])

    def send(self, question, number=None, version=None, refs=None):
        data = dict(epoch=self.app.state("main")["writer_chat"]["epoch"], question=question,
                    number=number, version=version, refs=refs or [])
        preview = self.act("chat-preview", **data)
        return self.act("chat-send", token=preview["token"], **data)["turns"][-1]

    def test_personalization_is_project_scoped_and_only_used_in_chat(self):
        self.card(3)
        old = self.manuscript(3, "原稿。")
        request = dict(epoch=0, question="讨论离席", number=3)
        first = self.act("chat-preview", **request)
        style = "先给结论，每次只提两个备选。"
        self.act("chat-style", style=style)
        with self.assertRaisesRegex(novel.AppError, "已变化"):
            self.act("chat-send", token=first["token"], **request)
        self.send("讨论离席", 3)
        self.assertEqual(self.calls[-1][2]["chat_style"], style)
        for op in ("generate", "revise", "selection"):
            data = dict(number=3, use_chat=True)
            if op != "generate":
                data.update(version=old, instruction="只铺垫")
            if op == "selection":
                data["selection"] = dict(kind="selection", chapter=3, version=old, start=0, text="原稿。")
            route = "write-preview" if op == "generate" else "revision-preview"
            preview = self.act(route, operation=op, **data)
            self.assertNotIn(style, json.dumps(preview, ensure_ascii=False))
            self.act(op, token=preview["token"], **data)
            self.assertEqual(self.calls[-1][2], preview["payload"])
        self.act("chat-clear", confirmed=True, epoch=0)
        self.assertEqual(novel.Workshop(self.directory).state("main")["chat_style"], style)
        snapshot = self.app.backup("main")
        restored = open_test_snapshot(self.app, snapshot)["project"]
        self.assertEqual(self.app.state(restored)["chat_style"], style)
        del snapshot["chat_style"]
        legacy = open_test_snapshot(self.app, snapshot)["project"]
        self.assertEqual(self.app.state(legacy)["chat_style"], "")
        self.act("chat-style", style="")
        self.assertNotIn("chat_style", self.act("chat-preview", **{**request, "epoch":1})["payload"])

    def test_writer_modes_change_the_model_prompt_and_block_disabled_actions(self):
        self.act("ai-features", features=novel.DEFAULT_AI_FEATURES)
        with self.assertRaisesRegex(novel.AppError, "已关闭"):
            self.send("想正式改写。")
        enable_ai(self.app)
        self.send("想正式改写。")
        self.assertIn("当前环境包含 AI 写作", self.calls[-1][1])
        request = dict(epoch=0, question="想正式写下一章。")
        preview = self.act("chat-preview", **request)
        features = {"writer":"chat", "review":False, "comment":False}
        self.act("ai-features", features=features)
        with self.assertRaisesRegex(novel.AppError, "已变化"):
            self.act("chat-send", token=preview["token"], **request)
        self.send(request["question"])
        self.assertIn("当前环境仅允许 AI 聊天", self.calls[-1][1])
        self.assertNotIn("在正文栏发起", self.calls[-1][1])
        self.assertEqual(novel.Workshop(self.directory).state("main")["ai_features"], features)
        calls = len(self.calls)
        for action in ("generate", "write-preview", "revise", "selection", "revision-preview", "review",
                       "comment", "comment-reply"):
            with self.subTest(action=action), self.assertRaisesRegex(novel.AppError, "已关闭"):
                self.act(action, number=1)
        self.act("ai-features", features={**features, "writer":"none"})
        for action, data in (("chat-preview", request), ("chat-send", request),
                             ("test-provider", {"role":"writer"}), ("list-models", {"role":"reviewer"})):
            with self.subTest(action=action), self.assertRaisesRegex(novel.AppError, "已关闭"):
                self.act(action, **data)
        self.assertEqual(len(self.calls), calls)
        self.assertEqual(len(self.app.state("main")["writer_chat"]["turns"]), 2)

    def test_blank_chat_and_explicit_old_drafts_and_card(self):
        self.send("还没建章节，讨论视角。")
        refs = []
        for n in (3, 12):
            self.card(n)
            old = self.manuscript(n, f"旧稿 {n}")
            self.manuscript(n, f"新稿 {n}")
            refs.append(dict(kind="draft", chapter=n, version=old))
        refs.append(dict(kind="card", chapter=12))
        turn = self.send("对照这两份旧稿", 3, refs=refs)
        received = self.calls[-1][2]
        self.assertEqual([ref["text"] for ref in received["references"][:2]], ["旧稿 3", "旧稿 12"])
        self.assertEqual(json.loads(received["references"][2]["text"])["number"], 12)
        self.assertEqual(self.app.state("main", 12)["writer_chat"]["turns"][-1], turn)
        with self.assertRaises(novel.AppError):
            self.send("错误的版本归属", refs=[{**refs[0], "chapter":12}])

    def test_discussion_and_trial_then_confirm_local_revision_of_historical_base(self):
        self.card(12)
        self.send("决定在十二章才揭晓钥匙去向。", 12)
        self.card(3)
        original = "🌙门外。\n\n她停下。\n\n她停下。\n\n雨停。"
        old = self.manuscript(3, original)
        latest = self.manuscript(3, "另一份草稿")
        start = original.rindex("她停下。")
        selected = dict(kind="selection", chapter=3, version=old, start=start, text="她停下。")
        decision = dict(kind="message", turn=1, side="question")
        trial = self.send("先试写两句", 3, old, [selected, decision])
        self.assertIsNone(trial["plan"])
        self.assertEqual(self.app.state("main", 3)["draft"]["id"], latest)
        turn = self.send("正式改写刚才的选段", 3, old, [decision])
        self.assertIsNone(turn["plan"])
        data = dict(number=3, epoch=0, version=old, selection=selected,
                    instruction="只改所选的第二处，十二章才揭晓。", refs=[decision])
        preview = self.act("write-preview", operation="selection", **data)
        payload = preview["payload"]
        self.assertEqual(payload["previous_draft"], original)
        self.assertIn("决定在十二章", payload["context"]["references"][0]["text"])
        self.assertEqual(self.app.state("main", 3)["draft"]["id"], latest)
        with patch.object(novel, "write_body", side_effect=novel.AppError("创作助手超时")):
            with self.assertRaises(novel.AppError):
                self.act("selection", token=preview["token"], **data)
        self.assertEqual(self.app.state("main", 3)["draft"]["id"], latest)
        result = self.act("selection", token=preview["token"], **data)
        self.assertEqual(self.calls[-1][2], payload)
        self.assertIn("不提前揭晓", self.calls[-1][1])
        self.assertEqual(self.app.state("main", 3)["draft"]["body"],
                         original[:start] + "她推了推钥匙盘。" + original[start+4:])
        self.assertEqual(self.app.state("main", 3, old)["draft"]["body"], original)
        self.assertGreater(result["version"], latest)
        with self.assertRaises(novel.AppError):
            self.act("selection", token=preview["token"], **data)
        projects.validate_project(self.app.backup("main"))

    def test_multiple_selections_one_request_one_version_preserving_gaps(self):
        self.card(3)
        original = "🌙她停下。\r\n　她停下。门外，她停下。\n雨停。 "
        old = self.manuscript(3, original)
        latest = self.manuscript(3, "后来写的稿件")
        def ref(start, text):
            return dict(kind="selection", chapter=3, version=old, start=start, text=text)
        ranges = [ref(original.index("雨"), "雨停。"), ref(original.rindex("她"), "她停下。"),
                  ref(1, "她停下。")]
        data = dict(number=3, version=old, selections=ranges)
        preview = self.act("revision-preview", operation="selection", **data)
        items = preview["payload"]["context"]["replacement_ranges"]
        self.assertEqual([part["start"] for part in items], [1, original.rindex("她"), original.index("雨")])
        self.assertEqual([part["id"] for part in items], ["1", "2", "3"])
        with self.assertRaisesRegex(novel.AppError, "已变化"):
            self.act("selection", token=preview["token"], **dict(data, selections=ranges[:2]))
        edits = [{"id":"3", "text":"雨歇了。"}, {"id":"1", "text":"　她收住脚。"}, {"id":"2", "text":""}]
        with patch.object(novel, "call_model", return_value={"edits":edits}) as model:
            result = self.act("selection", token=preview["token"], **data)
            model.assert_called_once()
            self.assertEqual(model.call_args.args[3], preview["payload"])
            self.assertEqual(model.call_args.args[4], novel.EDITS_SCHEMA)
        state = self.app.state("main", 3)
        self.assertEqual(state["draft"]["body"], "🌙　她收住脚。\r\n　她停下。门外，她停下。\n雨歇了。 ")
        self.assertGreater(result["version"], latest)
        self.assertEqual(len(state["versions"]), 3)
        self.assertEqual(self.app.state("main", 3, old)["draft"]["body"], original)
        projects.validate_project(self.app.backup("main"))

    def test_invalid_or_unchanged_selection_batch_never_writes(self):
        self.card(1)
        version = self.manuscript(1, "甲乙丙丁")
        first = dict(kind="selection", chapter=1, version=version, start=0, text="甲乙")
        second = dict(first, start=3, text="丁")
        data = dict(number=1, version=version, selections=[first, second])
        for invalid in ([], [first, first], [first, dict(second, start=1, text="乙丙")],
                        [first, dict(second, text="丙")], [first, dict(second, version=version+1)],
                        [first, dict(second, chapter=2)]):
            with self.subTest(invalid=invalid), self.assertRaises(novel.AppError):
                self.act("selection", **dict(data, selections=invalid))
        self.assertFalse(self.calls)
        edit = {"id":"1", "text":"修改"}
        for edits in ([edit], [edit, edit], [edit, {"id":"3", "text":""}],
                      [edit, {"id":"2", "text":"  "}], [edit, {"id":"2", "text":"字"*80000}]):
            with patch.object(novel, "call_model", return_value={"edits":edits}), self.assertRaises(novel.AppError):
                self.act("selection", **data)
        with patch.object(novel, "call_model", return_value={"edits":[{"id":"1","text":""}, {"id":"2","text":"丁"}]}):
            self.assertTrue(self.act("selection", **data)["unchanged"])
        with patch.object(novel, "call_model", return_value={"body":"甲乙"}):
            self.assertTrue(self.act("selection", number=1, version=version, selection=first)["unchanged"])
        state = self.app.state("main", 1)
        self.assertEqual(len(state["versions"]), 1)
        self.assertEqual(state["draft"]["body"], "甲乙丙丁")

    def test_card_reference_uses_display_numbers_after_insert(self):
        self.card(1)
        self.card(2, refs="1")
        self.act("card", number=1, create=True, insert=True, title="插章", goal="", tags="", refs="")
        ref = dict(kind="card", chapter=2)
        data = dict(epoch=0, number=2, refs=[ref])
        chat = self.act("chat-preview", question="查看章节卡", **data)["payload"]
        writer = self.act("write-preview", operation="generate", **data)["payload"]["context"]
        for payload in (chat, writer):
            shown = payload["references"][0]
            card = json.loads(shown["text"])
            self.assertEqual((shown["chapter"], card["number"], card["refs"]), (3, 3, "2"))
        self.assertEqual(self.app.state("main")["chapters"][-1]["refs"], "1")
        sent = self.send("谈谈这一章", 2, refs=[ref])
        self.assertEqual(json.loads(sent["refs"][0]["text"])["number"], 3)
        self.act("move-chapter", number=2, target=1, confirmed=True)
        self.act("card", number=2, title="修改后标题", goal="", tags="", refs="1")
        history = self.app.state("main")["writer_chat"]["turns"][0]["refs"][0]
        preview = self.act("chat-preview", number=2, question="继续", epoch=0)["payload"]
        for shown in (history, preview["discussion"][0]["references"][0]):
            card = json.loads(shown["text"])
            self.assertEqual((card["number"], card["refs"], card["title"]), (1, "3", "章 2"))
        stored = self.app.backup("main")["writer_chat"]["turns"][0]["refs"][0]
        self.assertEqual(json.loads(stored["text"])["number"], 2)

    def test_unchanged_revision_keeps_workspace_and_staged_notes(self):
        self.card(1)
        version = self.manuscript(1, "原文")
        editor = dict(active=1, version=version, number="1", title="章 1", goal="本章只作铺垫",
                      tags="钥匙", refs="", body="原文", notes="暂存", instruction="润色",
                      rules="", style="", override=False, next_plan={"title":"计划", "goal":""})
        self.act("save-project", workspace=editor)
        for refs in ([("原文",0)], [("原",0), ("文",1)]):
            selection = [dict(kind="selection", chapter=1, version=version, text=t, start=p) for t,p in refs]
            result = {"body":"原文"} if len(refs)==1 else {"edits":[{"id":"1","text":""},{"id":"2","text":""}]}
            with patch.object(novel, "call_model", return_value=result):
                self.assertTrue(self.act("selection", number=1, version=version, selections=selection)["unchanged"])
            restored = novel.Workshop(self.directory).state("main",1)
            self.assertEqual(restored["workspace"]["next_plan"]["title"], "计划")
            self.assertEqual(restored["workspace"]["notes"], "暂存")
            self.assertEqual(len(restored["versions"]), 1)

    def test_stale_composer_does_not_block_manuscript_snapshots(self):
        self.card(1)
        version = self.manuscript(1, "原文")
        self.act("chat-clear", epoch=0, confirmed=True)
        for op in ("save-project", "autosave"):
            editor = dict(active=1, version=version, number="1", title="章 1", goal="未提交目标",
                          tags="钥匙", refs="", body="未提交正文", notes="", instruction="",
                          rules="", style="", override=False, chat_composer={"epoch":0,"text":"待发",
                          "refs":[{"kind":"message","turn":1,"side":"reply"}]})
            result = self.act(op, workspace=editor)
            saved = json.loads(Path(result["path"]).read_text(encoding="utf-8"))["workspace"]
            self.assertEqual(saved["body"], "未提交正文")
            self.assertEqual(saved["chat_composer"], {"epoch":1,"text":"待发","refs":[]})
            self.assertIn("过期引用", result["notice"])

    def test_future_chapter_number_is_not_a_pinned_or_keyword_hit(self):
        self.card(1)
        self.send("第六章埋伏笔", 1)
        for _ in range(4):
            self.send("天气", 1)
        self.card(6)
        self.card(8)
        snapshot = self.app.backup("main")
        self.assertEqual(snapshot["writer_chat"]["turns"][0]["mentioned_ids"], [])
        restored = open_test_snapshot(self.app, snapshot)["project"]
        for question in ("第6章", "第六章", "第 6 章"):
            preview = self.app.action(restored, "chat-preview", dict(epoch=0, number=8, question=question))
            self.assertEqual([item["turn"] for item in preview["payload"]["discussion"]], [2, 3, 4, 5])

    def test_mentions_in_question_summary_and_references_survive_renumbering(self):
        for n in (3, 6, 8):
            self.card(n)
        self.send("第六章埋伏笔", 3)
        self.answer["summary"] = "第六章回收"
        self.send("纸条", 3)
        self.answer["summary"] = "下雨"
        self.send("看这里", 3, refs=[{"kind":"card", "chapter":6}])
        for i in range(4):
            self.send("天气", 3)
        def history(position, project="main"):
            preview = self.app.action(project, "chat-preview", dict(epoch=0, number=8, question=f"第{position}章那条线怎么接？"))
            return [item["turn"] for item in preview["payload"]["discussion"]]
        self.assertEqual(history(6)[:3], [1, 2, 3])
        saved = self.app.backup("main")
        for turn in saved["writer_chat"]["turns"]:
            turn.pop("mentioned_ids", None)
        legacy = open_test_snapshot(self.app, saved)["project"]
        self.assertEqual(history(6, legacy)[:3], [1, 2, 3])
        self.act("move-chapter", number=6, target=5, confirmed=True)
        self.assertEqual(history(5)[:3], [1, 2, 3])
        self.assertEqual(history(6), [4, 5, 6, 7])
        projects.validate_project(self.app.backup("main"))

    def test_author_generates_using_named_chapter_from_older_history(self):
        self.card(3)
        self.card(12)
        self.send("最终决定让她留下钥匙。", 12)
        for i in range(5):
            self.send(f"讨论离席姿态 {i}", 3)
        turn = self.send("参考第十二章的讨论，正式生成第三章", 3)
        self.assertIsNone(turn["plan"])
        self.assertFalse(self.app.state("main", 3)["versions"])
        data = dict(epoch=0, number=3, instruction="照应第十二章，暂时只写动作。")
        preview = self.act("write-preview", operation="generate", **data)
        self.assertTrue(any(row["turn"] == 1 for row in preview["payload"]["context"]["discussion"]))
        self.app.settings["writer"]["model"] = "另一创作助手"
        with self.assertRaisesRegex(novel.AppError, "模型已变化"):
            self.act("generate", token=preview["token"], **data)
        refreshed = self.act("write-preview", operation="generate", **data)
        self.act("generate", token=refreshed["token"], **data)
        self.assertEqual(len(self.app.state("main", 3)["versions"]), 1)

    def test_legacy_chat_suggestion_roundtrips_without_a_writing_action(self):
        self.card(3)
        old = self.manuscript(3, "旧稿")
        self.send("正式改这份底稿", 3, old)
        snapshot = self.app.backup("main")
        snapshot["writer_chat"]["turns"][0]["plan"] = {
            "operation":"revise", "number":3, "version":old, "latest":old,
            "instruction":"改此处", "selection":None}
        restored = open_test_snapshot(self.app, snapshot)["project"]
        self.assertEqual(self.app.backup(restored)["writer_chat"], snapshot["writer_chat"])
        for action in ("chat-write", "write-preview"):
            with self.assertRaises(novel.AppError):
                self.app.action(restored, action, dict(epoch=0, number=3, turn=1))
        self.assertEqual(len(self.app.state(restored, 3)["versions"]), 1)
        with self.assertRaises(novel.AppError):
            self.send("坏选段", 3, old, [dict(kind="selection", chapter=3, version=old, start=1, text="旧")])
        data = dict(number=3, version=old, instruction="仅根据作者填写的指令修改")
        confirm = self.act("write-preview", operation="revise", **data)
        self.manuscript(3, "期间新增版本")
        with self.assertRaises(novel.AppError):
            self.act("revise", token=confirm["token"], **data)

    def test_budget_prioritizes_explicit_words_and_preserves_canon_when_disabled(self):
        self.card(1)
        first = self.manuscript(1, "定稿里的钥匙。")
        self.act("approve", number=1, version=first, override=True, notes="留在门口")
        self.card(3, "1")
        self.send("钥匙不在盘里。", 3)
        self.answer["reply"] = "候选动作。" * 400
        for i in range(8):
            self.send(f"备选 {i}", 3)
        self.app.settings["writer"]["input_limit"] = 4500
        data = dict(number=3, operation="generate", epoch=0, refs=[dict(kind="message", turn=1, side="question")])
        preview = self.act("write-preview", **data)
        context = preview["payload"]["context"]
        self.assertLessEqual(preview["characters"], 4500)
        self.assertEqual(context["references"][0]["text"], "钥匙不在盘里。")
        self.assertTrue(any("summary" in row for row in context["discussion"]))
        long_draft = self.manuscript(3, "很长" * 3000)
        data["refs"] = [dict(kind="draft", chapter=3, version=long_draft)]
        with self.assertRaisesRegex(novel.AppError, "预计输入.*超过"):
            self.act("write-preview", **data)
        off = self.act("write-preview", **data, use_chat=False)["payload"]["context"]
        self.assertNotIn("discussion", off)
        self.assertEqual(off["sources"], context["sources"])
        self.assertEqual(off["sources"][0]["version"], first)

    def test_model_switch_roundtrip_manual_autosave_and_legacy(self):
        self.card(3)
        version = self.manuscript(3, "指定的旧稿")
        self.send("对照这版", 3, version, [dict(kind="draft", chapter=3, version=version)])
        self.act("settings", role="writer", provider="custom_chat", base="http://127.0.0.1:1234",
                 model="新创作助手", key="", input_limit=12000)
        self.send("继续上个问题", 3)
        model, _, payload = self.calls[-1]
        self.assertEqual(model, "新创作助手")
        self.assertEqual(payload["discussion"][0]["references"][0]["text"], "指定的旧稿")
        expected = self.app.state("main")["writer_chat"]
        self.assertEqual(novel.Workshop(self.directory).state("main")["writer_chat"], expected)
        for action in ("save-project", "autosave"):
            path = self.act(action)["path"]
            saved = json.loads(Path(path).read_text(encoding="utf-8"))
            project = open_test_snapshot(self.app, saved)["project"]
            self.assertEqual(self.app.state(project)["writer_chat"], expected)
        del saved["writer_chat"]
        legacy = open_test_snapshot(self.app, saved)["project"]
        self.assertEqual(self.app.state(legacy)["writer_chat"]["turns"], [])

    def test_clear_discards_inflight_and_failure_is_retryable(self):
        self.card(3)
        old = self.manuscript(3, "留下这版")
        self.send("已经保存的决定", 3)
        data = dict(epoch=0, number=3, question="慢请求")
        token = self.act("chat-preview", **data)["token"]
        entered, release = threading.Event(), threading.Event()

        def slow(*args):
            entered.set()
            release.wait(5)
            return self.answer

        with ThreadPoolExecutor(1) as pool, patch.object(novel, "call_model", side_effect=slow):
            future = pool.submit(self.act, "chat-send", token=token, **data)
            try:
                self.assertTrue(entered.wait(3))
                self.act("chat-clear", confirmed=True, epoch=0)
            finally:
                release.set()
            with self.assertRaises(novel.AppError):
                future.result(timeout=3)
        self.assertEqual(self.app.state("main")["writer_chat"], {"epoch":1, "turns":[]})
        self.assertEqual(self.app.state("main", 3)["draft"]["id"], old)
        with patch.object(novel, "call_model", side_effect=novel.AppError("连接失败")):
            with self.assertRaisesRegex(novel.AppError, "连接失败"):
                self.send("保留待发内容", 3)
        self.assertFalse(self.app.state("main")["writer_chat"]["turns"])
        self.send("保留待发内容", 3)
        self.assertFalse(self.calls[-1][2]["discussion"])


if __name__ == "__main__":
    unittest.main()
