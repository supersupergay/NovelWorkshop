"""Regression coverage for storage, pacing, reviewer delivery and final commentary."""
import copy
import hashlib
import json
from pathlib import Path
import sqlite3
import tempfile
import threading
import time
import unittest
import urllib.request
from http.server import ThreadingHTTPServer
from unittest.mock import patch

import novel
from test_support import enable_ai, open_test_snapshot
import providers
import projects
from test_workshop import review_fixture


class UpdateTests(unittest.TestCase):
    def setUp(self):
        self.temp = tempfile.TemporaryDirectory()
        self.addCleanup(self.temp.cleanup)
        self.root = Path(self.temp.name).resolve()
        self.app = novel.Workshop(self.root / 'data')
        enable_ai(self.app)

    def action(self, action, **data):
        return self.app.action('main', action, data)

    def write_and_review(self, command, **fields):
        result = self.action(command, **fields)
        try:
            self.action('review', number=fields['number'], version=result['version'])
        except novel.AppError as error:
            result['warning'] = '草稿已保存。审稿未完成。' + str(error)
        return result

    def card(self, number=1, pacing='开头略写，中段放慢，结尾收住'):
        self.action('card', number=number, title='测试章', goal='秘密章节目标', tags='', refs='', pacing=pacing)

    def final(self, number=1, body='他放下杯子，离开了房间。'):
        self.card(number)
        identifier = self.action('manual', number=number, body=body)['version']
        self.action('approve', number=number, version=identifier, override=True, notes='秘密台账')
        return identifier

    def configure_commentator(self):
        self.action('settings', role='commentator', provider='custom_chat', base='http://127.0.0.1:1234/v1', model='reader', key='')

    def test_move_preserves_versions_and_restart_and_saves_project(self):
        identifier = self.final()
        original = self.app.paths['main']
        directory = self.root / '中文目录 with spaces'
        self.action('save-directory', directory=str(directory))
        self.assertTrue(original.exists())
        self.assertEqual(self.app.paths['main'].parent, directory)
        self.assertEqual(novel.Workshop(self.root / 'data').state('main', 1)['draft']['id'], identifier)
        self.action('review_requirements', review_requirements='不要过早解释主题')
        target = Path(self.action('save-project')['path'])
        self.assertEqual(target.parent, directory)
        exported = json.loads(target.read_text())
        self.assertEqual(exported['review_requirements'], '不要过早解释主题')
        self.assertIn('pacing', exported['chapters'][0])
        imported = open_test_snapshot(self.app, exported)['project']
        self.assertEqual(self.app.state(imported)['review_requirements'], '不要过早解释主题')
        with self.assertRaisesRegex(novel.AppError, '同名'):
            self.action('save-directory', directory=str(original.parent))
        self.assertEqual(self.app.paths['main'].parent, directory)
        with self.assertRaisesRegex(novel.AppError, '绝对路径'):
            self.action('save-directory', directory='relative/path')

    def test_real_old_database_migrates_pacing_without_data_loss(self):
        path = self.root / 'legacy.sqlite3'
        with projects.connection(path) as db:
            db.executescript(novel.SCHEMA)
            db.execute("INSERT INTO chapters VALUES(1,'旧标题','','','',NULL)")
        novel.initialize(path)
        with novel.database(path) as db:
            row = novel.chapter(db, 1)
            self.assertEqual(row['pacing'], '')
            self.assertEqual(row['title'], '旧标题')
        novel.initialize(path)

    def test_pacing_and_requirements_reach_writer_reviewer_and_invalidate(self):
        self.card()
        self.action('review_requirements', review_requirements='特别检查重复解释')
        captured = []
        def model(profile, role, instructions, payload, schema):
            captured.append((role, copy.deepcopy(payload)))
            if role == 'writer':
                return {'body':'完整首段。\n\n完整末段。'}
            return review_fixture(payload['draft'])
        with patch.object(novel, 'call_model', side_effect=model):
            result = self.write_and_review('generate', number=1)
        self.assertNotIn('warning', result)
        for _, payload in captured:
            self.assertEqual(payload['context']['card']['pacing'], '开头略写，中段放慢，结尾收住')
        self.assertEqual(captured[1][1]['draft'], captured[0][1].get('unused', '完整首段。\n\n完整末段。'))
        self.assertNotIn("特别检查重复解释", json.dumps(captured[0][1], ensure_ascii=False))
        self.assertEqual(json.dumps(captured[1][1], ensure_ascii=False).count("特别检查重复解释"), 1)
        self.assertEqual(captured[1][1]['context']['review_requirements'], '特别检查重复解释')
        self.assertTrue(self.app.state('main', 1)['draft']['current_review'])
        self.action('review_requirements', review_requirements='改查人物知情')
        self.assertFalse(self.app.state('main', 1)['draft']['current_review'])
        with patch.object(novel, 'call_model', side_effect=model):
            self.action('review', number=1, version=result['version'])
        self.card(pacing='结尾加快')
        self.assertFalse(self.app.state('main', 1)['draft']['current_review'])

    def test_review_scope_follows_project_and_snapshot(self):
        self.card()
        v = self.action("manual", number=1, body="正文")["version"]
        requests = []
        def review(profile, role, system, payload, schema):
            requests.append(json.dumps([system, payload, schema], ensure_ascii=False))
            # Some servers return their old three-field response even in two-field mode.
            value = review_fixture("正文")
            value["issues"] = [dict(kind="AI 痕迹", severity="中", draft_quote="正文",
                                    source_id="", source_quote="", reason="套话", suggestion="精简")]
            return providers.parse_result(json.dumps(value), schema)

        with patch.object(novel, "call_model", side_effect=review):
            self.action("review", number=1, version=v)
            default = self.app.state("main", 1)["draft"]
            self.assertTrue(default["current_review"])
            self.assertNotRegex(requests[0], r"AI\s*痕迹|ai_style|三项")
            self.assertNotIn("ai_style", default["report"])
            self.assertFalse(default["report"]["issues"])
            self.action("review_requirements", review_requirements="检查时间线", review_ai_style=True)
            self.assertFalse(self.app.state("main", 1)["draft"]["current_review"])
            self.action("review", number=1, version=v)
            self.assertIn("ai_style", requests[1])
            self.assertIn("AI痕迹", requests[1])
            current = self.app.state("main", 1)["draft"]
            self.assertTrue(current["current_review"])
            self.assertEqual(current["report"]["issues"][0]["kind"], "AI痕迹")
            self.assertTrue(current["report"]["ai_style"])
        self.app = novel.Workshop(self.root / "data")
        self.assertTrue(self.app.state("main")["review_ai_style"])
        restored = open_test_snapshot(self.app, self.app.backup("main"))["project"]
        self.action("review_requirements", review_requirements="检查时间线", review_ai_style=False)
        self.assertFalse(self.app.state("main", 1)["draft"]["current_review"])
        self.assertTrue(self.app.state(restored, 1)["draft"]["current_review"])
        self.assertTrue(self.app.state(restored)["review_ai_style"])

    def test_review_scope_rejects_invalid_choice_and_checks_both_required_fields(self):
        with self.assertRaises(novel.AppError):
            self.action("review_requirements", review_requirements="未写入", review_ai_style="false")
        self.assertEqual(self.app.state("main")["review_requirements"], "")
        for key in ("logic", "pacing"):
            value = {"issues":[], "logic":"合理", "pacing":"平稳"}
            value[key] = ""
            with self.assertRaises(novel.AppError):
                providers.parse_result(json.dumps(value), novel.REVIEW_SCHEMA)

    def test_ledger_update_preserves_final_and_invalidates_affected_reviews(self):
        final = self.final(1)
        self.action("approve", number=1, version=final, notes="甲"*120+"旧", override=True)
        self.card(2)
        v = self.action("manual", number=2, body="次章")["version"]
        with patch.object(novel, "call_model", return_value=review_fixture("次章")):
            self.action("review", number=2, version=v)
        self.assertTrue(self.app.state("main", 2)["draft"]["current_review"])
        old = self.app.state("main", 1)
        self.action("approve", number=1, version=final, notes="甲"*120+"新", override=True,
                    expected_notes=old["draft"]["notes"], expected_canon=final)
        new = self.app.state("main", 1)
        self.assertEqual(new["draft"]["notes"], "甲"*120+"新")
        self.assertEqual(new["draft"]["body"], old["draft"]["body"])
        self.assertEqual(new["versions"], old["versions"])
        self.assertEqual(new["chapters"][0]["canon"], final)
        self.assertFalse(self.app.state("main", 2)["draft"]["current_review"])
        with self.assertRaisesRegex(novel.AppError, "其他页面"):
            self.action("approve", number=1, version=final, notes="并发改动", expected_notes=old["draft"]["notes"])
        reopened = open_test_snapshot(self.app, self.app.backup("main"))["project"]
        self.assertEqual(self.app.state(reopened, 1)["draft"]["notes"], "甲"*120+"新")
        self.assertFalse(self.app.state(reopened, 2)["draft"]["current_review"])
        self.action("manual", number=1, version=final, body="另一个窗口的新正文")
        with self.assertRaisesRegex(novel.AppError, "其他页面"):
            self.action("approve", number=1, version=final, override=True,
                        expected_latest=final, notes="不应覆盖")

    def test_unreviewed_approval_requires_no_override_and_does_not_call_model(self):
        self.card()
        v = self.action("manual", number=1, body="天亮了。")["version"]
        with patch.object(novel, "call_model") as model:
            self.action("approve", number=1, version=v, override=False, notes="清晨")
            model.assert_not_called()
        state = self.app.state("main", 1)
        self.assertTrue(state["ai_features"]["review"])
        self.assertEqual(state["chapters"][0]["canon"], v)
        self.assertIsNone(state["draft"]["report"])
        self.assertFalse(state["manual_accept"])
        self.assertEqual(len(state["versions"]), 1)

    def test_ledger_reapproval_checks_missing_issues_stale_and_concurrent_reviews(self):
        final = self.final(body="天亮了。")
        def approve(**extra):
            return self.action("approve", number=1, version=final, notes="修改后的台账", **extra)
        def read():
            return self.app.state("main", 1)["draft"]
        approve(override=False)
        before = read()
        self.assertEqual(before["notes"], "修改后的台账")
        self.assertIsNone(before["report"])
        issue = dict(kind="节奏", severity="中", draft_quote="天亮了", source_id="",
                     source_quote="", reason="转折突然", suggestion="补充过渡")
        with patch.object(novel, "call_model", return_value=review_fixture(before["body"], [issue])):
            self.action("review", number=1, version=final)
        with self.assertRaisesRegex(novel.AppError, "仍有问题"):
            approve()
        with self.assertRaisesRegex(novel.AppError, "重新核对"):
            approve(override=True, approval_token=before["approval_token"])
        with self.assertRaisesRegex(novel.AppError, "重新核对"):
            approve(override=True, expected_review=False)
        self.action("review-ai-style", review_ai_style=True)
        with self.assertRaisesRegex(novel.AppError, "仍有问题"):
            approve()
        self.assertEqual(read()["notes"], before["notes"])
        stale = read()
        approve(override=True, approval_token=stale["approval_token"])
        self.assertFalse(read()["current_review"])
        self.assertEqual(read()["report"], stale["report"])
        self.assertEqual(read()["body"], before["body"])
        with self.assertRaisesRegex(novel.AppError, "仍有问题"):
            approve()
        self.assertEqual(read()["notes"], "修改后的台账")
        self.assertEqual(read()["id"], final)
        self.assertEqual(len(self.app.state("main", 1)["versions"]), 1)

    def test_clean_ledger_update_and_report_bound_to_body(self):
        final = self.final()
        with patch.object(novel, "call_model", return_value=review_fixture("正文")):
            self.action("review", number=1, version=final)
        self.action("approve", number=1, version=final, notes="新台账")
        prior = self.app.state("main", 1)
        self.assertEqual(prior["draft"]["notes"], "新台账")
        self.assertEqual(len(prior["versions"]), 1)
        with novel.database(self.app.paths["main"]) as db:
            db.execute("UPDATE drafts SET body='不匹配的正文' WHERE id=?", (final,))
        self.assertFalse(self.app.state("main", 1)["draft"]["current_review"])
        with self.assertRaisesRegex(novel.AppError, "重新核对"):
            self.action("approve", number=1, version=final, notes="不应通过", override=True,
                        approval_token=prior["draft"]["approval_token"])
        with self.assertRaisesRegex(novel.AppError, "过期"):
            self.action("approve", number=1, version=final, notes="不应通过")

    def test_explicit_override_allows_initial_approval_after_review_expires(self):
        self.card()
        v = self.action("manual", number=1, body="街灯亮了。")["version"]
        with patch.object(novel, "call_model", return_value=review_fixture("街灯亮了。")):
            self.action("review", number=1, version=v)
        self.action("rules", rules="故事发生在冬天")
        for choice in (False, "true", 1):
            with self.assertRaisesRegex(novel.AppError, "过期"):
                self.action("approve", number=1, version=v, override=choice)
        self.assertIsNone(self.app.state("main", 1)["chapters"][0]["canon"])
        self.action("approve", number=1, version=v, override=True)
        state = self.app.state("main", 1)
        self.assertEqual(state["chapters"][0]["canon"], v)
        self.assertTrue(state["chapters"][0]["stale"])
        self.assertFalse(state["draft"]["current_review"])
        self.assertEqual(len(state["versions"]), 1)

    def test_preferences_allow_approval_without_waiving_rules(self):
        self.card()
        version = self.action("manual", number=1, body="他推开门。")["version"]
        with patch.object(novel, "call_model", return_value=review_fixture("他推开门。")):
            self.action("review", number=1, version=version)
        self.action("review_requirements", review_requirements="检查时间", review_ai_style=True)
        self.action("style", style="短句")
        self.action("approve", number=1, version=version, override=False)
        state = self.app.state("main", 1)
        self.assertTrue(state["draft"]["approved"])
        self.assertFalse(state["manual_accept"])
        self.assertFalse(state["draft"]["current_review"])
        self.assertEqual(self.action("rules", rules="冬天")["affected"], 1)
        self.assertEqual(self.action("rules", rules="冬天")["affected"], 0)
        with self.assertRaisesRegex(novel.AppError, "过期"):
            self.action("approve", number=1, version=version)

    def test_preferences_do_not_demote_final_or_mask_evidence_changes(self):
        self.card()
        body = "他推开门。"
        version = self.action("manual", number=1, body=body)["version"]
        with patch.object(novel, "call_model", return_value=review_fixture(body)):
            self.action("review", number=1, version=version)
        self.action("approve", number=1, version=version)
        for key, value in (("style", "短句"), ("review_requirements", "重点查时间线")):
            changed = self.action(key, **{key:value}, version=version)["review_changes"]
            self.assertIn("preferences", changed[version])
            self.assertNotIn("evidence", changed[version])
            state = self.app.state("main", 1)
            self.assertFalse(state["chapters"][0]["stale"])
            self.assertFalse(state["draft"]["current_review"])
            self.assertEqual(state["draft"]["review_changes"], changed[version])
            self.assertEqual(self.app.export_rows("main")[0]["body"], body)
            self.action(key, **{key:""})
        self.assertTrue(self.app.state("main", 1)["draft"]["current_review"])
        self.action("review-ai-style", review_ai_style=True)
        self.assertFalse(self.app.state("main")["chapters"][0]["stale"])
        both = self.action("rules", rules="冬天", version=version)["review_changes"][version]
        self.assertTrue(both["preferences"] and both["evidence"])
        self.assertTrue(self.app.state("main")["chapters"][0]["stale"])
        with self.assertRaisesRegex(novel.AppError, "过期"):
            self.action("approve", number=1, version=version)

    def test_internal_evidence_and_style_without_external_reference(self):
        self.card()
        self.action("review_requirements", review_requirements="", review_ai_style=True)
        text = '他先出门。他又说自己一直没有出门。'
        identifier = self.action('manual', number=1, body=text)['version']
        issues = [dict(kind=kind, severity='中', draft_quote='他先出门。', source_id=source,
                       source_quote='他又说自己一直没有出门。' if source else '', reason='具体问题', suggestion='调整')
                  for kind, source in [('内部逻辑','DRAFT'), ('AI痕迹',''), ('节奏',''), ('内部逻辑',''),
                                       ('冲突',''), ('铺垫不足',''), ('可能有意留白','')]]
        issues.append(dict(issues[2], source_id="DRAFT"))
        issues.append(dict(issues[2], draft_quote="正文里不存在"))
        with patch.object(novel, 'call_model', return_value=review_fixture(text, issues)):
            self.action('review', number=1, version=identifier)
        found = self.app.state('main', 1)['draft']['report']['issues']
        self.assertEqual([x['kind'] for x in found], ['内部逻辑','AI痕迹','节奏','内部逻辑'] + ['待核实'] * 5)
        self.assertTrue(found[0]['source_verified'])

    def test_comment_estimates_match_json_with_escapes_and_unicode(self):
        self.configure_commentator()
        self.final(1, '🌙\n他说"下雨了"。')
        self.final(2, "她点头。")
        persona = '编辑"甲"'
        self.action("commentator-persona", persona=persona)
        sizes = self.app.state("main")["comment_sizes"]
        with patch.object(novel, "call_model", return_value={"body":'来信🌙\n"雨"'}) as model:
            for end in (1, 2):
                result = self.action("comment", end_chapter=end)
                self.assertEqual(sizes[end] + len(novel.chat.encoded(persona)) - 2,
                                 novel.comment_size(model.call_args.args[3]))
            reply = '请说说\n"雨"🌙'
            for turns in (0, 1, 2, 1, 0):
                state = self.app.state("main")
                self.assertEqual(state["reply_costs"], result["reply_costs"])
                estimate = sizes[2] + state["reply_costs"][turns] + len(novel.chat.encoded(reply)) - 2
                result = self.action("comment-reply", reply=reply, history_rounds=turns,
                                     commentary_token=result["commentary_token"])
                self.assertEqual(estimate, novel.comment_size(model.call_args.args[3]))

    def test_comment_budget_preserves_letter_and_omitted_history(self):
        self.final(1, "第一章")
        self.final(2, "文" * 1700)
        def configure(limit):
            self.action("settings", role="commentator", provider="custom_chat",
                        base="http://127.0.0.1:1234/v1", model="reader", key="", input_limit=limit)
        configure(1400)
        self.assertEqual(novel.Workshop(self.root / "data").settings["commentator"]["input_limit"], 1400)
        with patch.object(novel, "call_model", return_value={"body":"来信"}) as model:
            letter = self.action("comment", end_chapter=1)
            with self.assertRaisesRegex(novel.AppError, "输入额度 1400"):
                self.action("comment", end_chapter=2)
            self.assertEqual(model.call_count, 1)
            self.assertEqual(self.app.state("main")["commentary"], letter["commentary"])
            configure(6000)
            def reply(previous, message, **options):
                return self.action("comment-reply", reply=message,
                                   commentary_token=previous["commentary_token"], **options)
            long = reply(letter, "很长" * 800)
            short = reply(long, "第二轮")
            configure(1400)
            with self.assertRaisesRegex(novel.AppError, "输入额度"):
                reply(short, "第三轮")
            self.assertEqual(model.call_count, 3)
            self.assertEqual(self.app.state("main")["commentary"], short["commentary"])
            third = reply(short, "第三轮", history_rounds=1)
            payload = model.call_args.args[3]
            self.assertEqual([c["number"] for c in payload["final_chapters"]], [1])
            self.assertEqual([m["content"] for m in payload["discussion"]], ["来信", "第二轮", "来信", "第三轮"])
            last = reply(third, "第四轮", history_rounds=0)
            self.assertEqual(len(model.call_args.args[3]["discussion"]), 2)
            self.assertEqual(len(last["commentary"]["messages"]), 8)
            self.assertEqual(last["commentary"]["messages"][:4], short["commentary"]["messages"])
            with self.assertRaises(novel.AppError):
                reply(last, "无效", history_rounds=-1)

    def test_comment_only_final_content_and_manual_gate_and_stale_persistence(self):
        self.configure_commentator()
        with patch.object(novel, 'call_model') as model:
            with self.assertRaisesRegex(novel.AppError, '第 1 章'):
                self.action('comment')
            self.card()
            with self.assertRaisesRegex(novel.AppError, '第 1 章'):
                self.action('comment')
            self.final()
            self.action('rules', rules='秘密规则')
            self.action('style', style='秘密风格')
            self.action('review_requirements', review_requirements='秘密审稿要求')
            model.assert_not_called()
        captured = []
        def model(profile, role, instructions, payload, schema):
            captured.append((role, payload))
            self.assertEqual(set(payload), {'final_chapters', 'commentator_persona'})
            encoded = json.dumps(payload, ensure_ascii=False)
            self.assertNotIn('秘密', encoded)
            return {'body':'杯子的细节很有效，但离开的动作可以再留一点停顿。'}
        with patch.object(novel, 'call_model', side_effect=model):
            self.action('comment')
        state = self.app.state('main')
        self.assertFalse(state['commentary_stale'])
        self.assertEqual(captured[0][0], 'commentator')
        self.assertIn('杯子', novel.Workshop(self.root / 'data').state('main')['commentary']['body'])
        self.action('manual', number=1, body='尚未定稿的新版本')
        self.assertFalse(self.app.state('main')['commentary_stale'])
        self.assertTrue(self.app.state('main')['can_comment'])
        with patch.object(novel, 'call_model', side_effect=model):
            self.action('comment')
        self.assertEqual(captured[0], captured[1])
        backup = self.app.backup('main')
        imported = open_test_snapshot(self.app, backup)['project']
        self.assertEqual(self.app.state(imported)['commentary']['body'], state['commentary']['body'])

    def test_comment_stops_at_gap_and_reply_keeps_selected_range(self):
        self.configure_commentator()
        self.final(1, '第一章')
        second = self.final(2, '第二章')
        self.final(4, '第四章')
        self.assertEqual(self.app.state('main')['commentary_end'], 2)
        self.card(3)
        self.assertEqual([c['commentary_ready'] for c in self.app.state('main')['chapters']],
                         [True, True, False, False])
        with patch.object(novel, 'call_model', return_value={'body':'来信'}) as model:
            for end in (0, True, 3, 4):
                with self.assertRaises(novel.AppError):
                    self.action('comment', end_chapter=end)
            model.assert_not_called()
            self.action('comment')
            self.assertEqual([c['body'] for c in model.call_args.args[3]['final_chapters']], ['第一章', '第二章'])
            letter = self.action('comment', end_chapter=1)
            self.assertEqual(letter['commentary']['end_chapter'], 1)
            self.assertEqual(len(model.call_args.args[3]['final_chapters']), 1)
            self.final(3, '第三章')
            self.assertEqual(self.app.state('main')['commentary_end'], 4)
            self.action('comment-reply', reply='讨论', commentary_token=letter['commentary_token'], end_chapter=4)
            self.assertEqual(len(model.call_args.args[3]['final_chapters']), 1)
            full = self.action('comment')
            self.action('unapprove', number=2, version=second)
            self.assertTrue(self.app.state('main')['commentary_stale'])
            with self.assertRaisesRegex(novel.AppError, '阅读范围'):
                self.action('comment-reply', reply='越界', commentary_token=full['commentary_token'])
            self.assertEqual(model.call_count, 4)

    def test_save_ledger_and_cancel_current_or_historical_final(self):
        first = self.final()
        second = self.action('manual', number=1, body='新正文')['version']
        self.action('save-notes', number=1, version=second, notes='单独保存')
        state = self.app.state('main', 1)
        self.assertEqual(state['chapters'][0]['canon'], first)
        self.assertFalse(state['draft']['approved'])
        self.assertEqual(state['draft']['notes'], '单独保存')
        with self.assertRaisesRegex(novel.AppError, '其他页面'):
            self.action('save-notes', number=1, version=second, expected_notes='', notes='过时记录')
        self.action('approve', number=1, version=second, notes='新记录')
        self.action('unapprove', number=1, version=first)
        self.assertEqual(self.app.state('main')['chapters'][0]['canon'], second)
        self.action('approve', number=1, version=first, notes='旧记录')
        self.action('save-notes', number=1, version=first, notes='修订记录')
        with self.assertRaisesRegex(novel.AppError, '其他页面'):
            self.action('unapprove', number=1, version=first, expected_canon=second)
        self.action('unapprove', number=1, version=first)
        state = self.app.state('main', 1, first)
        self.assertIsNone(state['chapters'][0]['canon'])
        self.assertFalse(state['can_comment'])
        self.assertEqual(state['draft']['notes'], '修订记录')
        self.assertFalse(state['draft']['approved'])
        self.assertEqual(len(state['versions']), 2)
        self.action('save-notes', number=1, version=first, notes='')
        imported = open_test_snapshot(self.app, self.app.backup('main'))['project']
        restored = self.app.state(imported, 1, first)['draft']
        self.assertEqual((restored['notes'], restored['notes_saved']), ('', 1))
        self.assertEqual(self.app.state(imported, 1, second)['draft']['notes'], '新记录')

    def test_book_ledger_and_ranged_export_follow_display_order_and_current_final(self):
        first = self.final(1, "一稿")
        self.action("manual", number=1, body="试读稿")
        self.card(2)
        third = self.final(3, "三稿")
        self.action("save-notes", number=3, version=third, notes="第三章记录")
        self.action("move-chapter", number=3, target=1, confirmed=True)
        state = self.app.state("main")
        entries = self.action("book-ledger")["entries"]
        self.assertEqual([(e["position"], e["number"], e["canon"], e["notes"]) for e in entries],
                         [(1, 3, third, "第三章记录"), (2, 1, first, "秘密台账")])
        self.assertTrue(all("body" not in e for e in entries))
        def rows(**kwargs):
            return [r["body"] for r in self.app.export_rows("main", **kwargs)]
        self.assertEqual(rows(start=1, end=2), ["三稿", "一稿"])
        self.assertEqual(rows(start=2, end=2, trial=True), ["试读稿"])
        with self.assertRaisesRegex(novel.AppError, "跳过"):
            rows(start=2, end=3)
        self.assertEqual(rows(start=2, end=3, omissions=state["export_omissions"]["final"]), ["一稿"])
        for bounds in ((1, None), (0, 2), (2, 1)):
            with self.assertRaisesRegex(novel.AppError, "起止章"):
                rows(start=bounds[0], end=bounds[1])
        self.action("move-chapter", number=3, target=3, confirmed=True)
        with self.assertRaisesRegex(novel.AppError, "章节顺序"):
            rows(start=1, end=2, layout=state["layout"])

    def test_export_confirms_exact_missing_chapters_for_each_scope(self):
        old = self.final(1, '旧版')
        new = self.action('manual', number=1, body='新版')['version']
        self.action('approve', number=1, version=new)
        self.action('approve', number=1, version=old)
        self.card(2)
        signatures = self.app.state('main')['export_omissions']
        with self.assertRaisesRegex(novel.AppError, '跳过'):
            self.app.export('main')
        self.assertEqual(self.app.export_rows('main', omissions=signatures['final'])[0]['body'], '旧版')
        self.assertEqual(self.app.export_rows('main', True, signatures['latest'])[0]['body'], '新版')
        self.action('manual', number=2, body='尚未定稿')
        self.assertEqual(len(self.app.export_rows('main', trial=True)), 2)
        self.card(3)
        with self.assertRaisesRegex(novel.AppError, '跳过'):
            self.app.export_rows('main', omissions=signatures['final'])

    def test_optional_commentator_can_clear_and_failure_preserves_comment(self):
        self.final()
        self.assertEqual(self.app.state('main')['settings']['commentator']['model'], '')
        self.configure_commentator()
        with patch.object(novel, 'call_model', return_value={'body':'现有评论'}):
            self.action('comment')
        with patch.object(novel, 'call_model', side_effect=novel.AppError('连接失败')):
            with self.assertRaises(novel.AppError):
                self.action('comment')
        self.assertEqual(self.app.state('main')['commentary']['body'], '现有评论')
        self.action('settings', role='commentator', provider='custom_chat', base='http://127.0.0.1:1234/v1', model='', key='')
        with self.assertRaisesRegex(novel.AppError, '配置'):
            self.action('comment')

    def test_retry_preserves_full_input_for_all_protocols(self):
        manuscript = '首段' + '文' * 20000 + '末段'
        for provider, base, protocol in [('custom_chat','http://127.0.0.1:1234/v1','chat'), ('custom_responses','http://127.0.0.1:1234/v1','responses'), ('custom_messages','http://127.0.0.1:1234/v1','messages')]:
            profile = {'provider':provider,'base':base,'model':'test','key':''}
            payload = {'draft':manuscript, 'draft_receipt':review_fixture(manuscript)['receipt']}
            for error_kind in ('broken','empty','missing_fields','truncated'):
                calls = []
                def request(url, body, headers, timeout):
                    calls.append(copy.deepcopy(body))
                    user = body['input'] if protocol == 'responses' else body['messages'][-1]['content']
                    self.assertEqual(json.loads(user)['draft'], manuscript)
                    result = review_fixture(manuscript)
                    if len(calls) == 1 and error_kind == 'missing_fields': result.pop('logic')
                    output = json.dumps(result)
                    if len(calls) == 1 and error_kind == 'broken': output = '{broken'
                    if len(calls) == 1 and error_kind == 'empty': output = ''
                    truncated = len(calls) == 1 and error_kind == 'truncated'
                    if protocol == 'chat': return {'choices':[{'finish_reason':'length' if truncated else 'stop','message':{'content':output}}]}
                    if protocol == 'responses': return {'status':'incomplete' if truncated else 'completed','output':[{'type':'message','content':[{'type':'output_text','text':output}]}]}
                    return {'stop_reason':'max_tokens' if truncated else 'end_turn','content':[{'type':'text','text':output}]}
                with patch.object(providers, 'request_json', side_effect=request):
                    result = providers.call_model(profile,'reviewer',novel.REVIEWER,payload,novel.REVIEW_SCHEMA)
                self.assertEqual(result['logic'], '逻辑评述')
                self.assertEqual(len(calls), 2)

    def test_review_failure_keeps_body_and_is_never_empty_success(self):
        self.card()
        with patch.object(novel, 'call_model', side_effect=[{'body':'正文确实存在'}, novel.AppError('格式失败')]):
            result = self.write_and_review('generate',number=1)
        self.assertIn('warning', result)
        self.assertEqual(self.app.state('main',1)['draft']['body'], '正文确实存在')
        self.assertIsNone(self.app.state('main',1)['draft']['report'])
        with patch.object(providers, 'request_json', return_value={'choices':[{'message':{'content':'请提供正文'},'finish_reason':'stop'}]}) as request:
            with self.assertRaises(novel.AppError):
                providers.call_model({'provider':'custom_chat','base':'http://127.0.0.1:1234','model':'test','key':''}, 'reviewer', novel.REVIEWER, {'draft':'正文'}, novel.REVIEW_SCHEMA)
            self.assertEqual(request.call_count, 2)

    def test_transient_review_retry_and_hard_failure_no_retry(self):
        profile = {'provider':'custom_chat','base':'http://127.0.0.1:1234/v1','model':'test','key':''}
        payload = {'draft':'正文','draft_receipt':review_fixture('正文')['receipt']}
        good = {'choices':[{'finish_reason':'stop','message':{'content':json.dumps(review_fixture('正文'))}}]}
        for message in ('连接失败或超时', 'HTTP 503。服务暂时无法完成请求。'):
            with patch.object(providers,'request_json',side_effect=[novel.AppError(message),good]) as call:
                self.assertEqual(providers.call_model(profile,'reviewer',novel.REVIEWER,payload,novel.REVIEW_SCHEMA)['logic'],'逻辑评述')
                self.assertEqual(call.call_count,2)
        for message in ('HTTP 401。密钥验证失败。','HTTP 400。请核对模型 ID。'):
            with patch.object(providers,'request_json',side_effect=novel.AppError(message)) as call:
                with self.assertRaises(novel.AppError):
                    providers.call_model(profile,'reviewer',novel.REVIEWER,payload,novel.REVIEW_SCHEMA)
                self.assertEqual(call.call_count,1)

    def test_old_project_and_workspace_import_with_new_fields_defaulted(self):
        self.final()
        content = self.app.backup('main')
        content.pop('review_requirements'); content.pop('commentary')
        for card in content['chapters']: card.pop('pacing')
        content['workspace'] = {'active':1, 'version':content['drafts'][0]['id'], 'number':'1','title':'未保存标题','goal':'','tags':'','refs':'','body':'未保存正文','notes':'','instruction':'','rules':'','style':'','override':False}
        identifier = open_test_snapshot(self.app, content)['project']
        state = self.app.state(identifier)
        self.assertEqual(state['chapters'][0]['pacing'], '')
        self.assertEqual(state['workspace']['pacing'], '')
        self.assertEqual(state['workspace']['body'], '未保存正文')

    def test_progress_remains_accessible_during_model_request(self):
        self.card()
        self.configure_commentator()
        started = threading.Event(); finish = threading.Event()
        self.final()
        server = ThreadingHTTPServer(('127.0.0.1',0),novel.handler(self.app,'test-token'))
        thread = threading.Thread(target=server.serve_forever,daemon=True);thread.start()
        self.addCleanup(server.server_close);self.addCleanup(server.shutdown)
        def model(*args, **kwargs):
            started.set();finish.wait(3)
            return {'body':'评论'}
        with patch.object(novel,'call_model',side_effect=model):
            worker = threading.Thread(target=lambda:self.action('comment'));worker.start()
            self.assertTrue(started.wait(2))
            try:
                with urllib.request.urlopen(f'http://127.0.0.1:{server.server_port}/test-token/progress?project=main',timeout=1) as response:
                    progress = json.load(response)
                self.assertEqual(progress['stage'],'commentator')
            finally:
                finish.set();worker.join()


if __name__ == '__main__':
    unittest.main()
