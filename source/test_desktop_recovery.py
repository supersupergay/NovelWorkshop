"""Regression tests for desktop project recovery. All files live in a temporary directory."""
import json
from pathlib import Path
import sqlite3
import tempfile
import unittest
from unittest.mock import patch

import novel
import projects
import providers


class RecoveryTests(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.root = Path(tmp.name).resolve()
        self.app = novel.Workshop(self.root)
        self.act("card", number=1, title="初章", goal="", tags="", refs="")
        self.version = self.act("manual", number=1, body="原文")["version"]
        self.editor = dict(active=1, version=self.version, number="1", title="初章", goal="", tags="",
                           refs="", body="未提交的改写", notes="", instruction="", rules="", style="", override=False)

    def act(self, action, **kwargs):
        return self.app.action("main", action, kwargs)

    def test_save_reopen_and_save_again(self):
        file = Path(self.act("save-project", workspace=self.editor)["path"])
        self.app = novel.Workshop(self.root)
        self.assertTrue(self.act("import-project", path=str(file))["already_opened"])
        state = self.app.state("main", 1)
        self.assertTrue(state["workspace_dirty"])
        self.assertEqual(state["draft"]["body"], "原文")
        self.act("save-project", workspace=state["workspace"])
        self.assertEqual(json.loads(file.read_text(encoding="utf8"))["workspace"]["body"], "未提交的改写")
        self.act("manual", number=1, version=self.version, body="更新的正文")
        self.assertIsNone(novel.Workshop(self.root).state("main")["workspace"])

    def test_ledger_reapproval_keeps_unrelated_edits_and_manual_acceptance(self):
        self.act("approve", number=1, version=self.version, notes="原台账")
        self.act("save-project", workspace=dict(self.editor, notes="原台账"))
        self.act("manual-accept", enabled=True)
        self.act("approve", number=1, version=self.version, notes="新台账")
        state = novel.Workshop(self.root).state("main", 1)
        self.assertEqual(state["workspace"]["notes"], "新台账")
        self.assertEqual(state["workspace"]["body"], self.editor["body"])
        self.assertTrue(state["workspace"]["override"])
        self.assertTrue(state["manual_accept"])
        self.assertEqual(state["draft"]["body"], "原文")

    def test_manual_ledger_save_preserves_workspace_and_other_page_edits(self):
        self.act("save-project", workspace=dict(self.editor, notes="暂存台账"))
        self.act("save-notes", number=1, version=self.version, workspace_notes="暂存台账", notes="手动保存")
        state = novel.Workshop(self.root).state("main", 1)
        self.assertEqual(state["workspace"]["notes"], "手动保存")
        self.assertEqual(state["workspace"]["body"], self.editor["body"])
        self.assertFalse(state["draft"]["approved"])
        self.act("save-project", workspace=dict(self.editor, notes="另一页的修改"))
        self.act("save-notes", number=1, version=self.version, workspace_notes="手动保存", notes="更新记录")
        state = novel.Workshop(self.root).state("main", 1)
        self.assertEqual(state["workspace"]["notes"], "另一页的修改")
        self.assertEqual(state["draft"]["notes"], "更新记录")

    def test_legacy_snapshot_only_applies_to_matching_book(self):
        data = dict(self.app.backup("main"), workspace=self.editor)
        self.app.projects.save("main", data)
        self.assertEqual(novel.Workshop(self.root).state("main")["workspace"]["body"], self.editor["body"])
        self.act("manual", number=1, version=self.version, body="再改一稿")
        with novel.database(self.app.paths["main"]) as db:
            db.execute("DELETE FROM settings WHERE key='workspace_checked'")
        self.assertIsNone(novel.Workshop(self.root).state("main")["workspace"])

    def test_staged_ledger_is_version_specific_portable_and_never_canon(self):
        self.act("approve", number=1, version=self.version, notes="正式记录")
        def stage(identifier, notes):
            draft = self.app.state("main",1,identifier)["draft"]
            self.act("stage-notes", number=1, version=identifier, notes=notes,
                     expected_notes=draft["notes"], approval_token=draft["approval_token"])
        stage(self.version, "　暂存记录\n")
        later = self.act("manual", number=1, version=self.version, body="另一稿")["version"]
        self.assertIsNone(self.app.state("main",1)["draft"]["note_draft"])
        stage(later, "")
        self.app = novel.Workshop(self.root)
        first = self.app.state("main",1,self.version)["draft"]
        self.assertEqual((first["note_draft"], first["notes"]), ("　暂存记录\n", "正式记录"))
        file = Path(self.act("save-project")["path"])
        copy = self.root / "副本.novelproj"
        copy.write_bytes(file.read_bytes())
        book = self.act("import-project", path=str(copy))["project"]
        self.assertEqual(self.app.state(book,1,self.version)["draft"]["note_draft"], "　暂存记录\n")
        self.assertEqual(self.app.state(book,1,later)["draft"]["note_draft"], "")
        self.act("save-notes", number=1, version=self.version, notes="提交")
        self.assertIsNone(self.app.state("main",1,self.version)["draft"]["note_draft"])
        self.act("clean-drafts", number=1, versions=[later], confirmed=True)
        self.assertNotIn("note_drafts", self.app.backup("main"))
        self.act("save-project")

    def test_stale_card_merges_independent_changes_and_refuses_conflicts(self):
        original = dict(title="初章", goal="", tags="", refs="", pacing="")
        self.act("card", number=1, **dict(original, goal="新目标"))
        self.act("card", number=1, expected_card=original, **dict(original, title="新标题"))
        with self.assertRaisesRegex(novel.AppError, "同一字段"):
            self.act("card", number=1, expected_card=original, **dict(original, title="不同标题"))
        card = self.app.state("main")["chapters"][0]
        self.assertEqual((card["goal"], card["title"]), ("新目标", "新标题"))

    def test_removing_active_version_restores_surviving_staged_ledger(self):
        first = self.app.state("main", 1)["draft"]
        self.act("stage-notes", number=1, version=self.version, notes="首稿记录",
                 expected_notes="", approval_token=first["approval_token"])
        later = self.act("manual", number=1, version=self.version, body="另一稿")["version"]
        self.act("save-project", workspace=dict(self.editor, version=later, body="另一稿"))
        self.act("clean-drafts", number=1, versions=[later], confirmed=True)
        state = novel.Workshop(self.root).state("main", 1)
        self.assertEqual(state["workspace"]["notes"], "首稿记录")
        self.assertFalse(state["workspace_dirty"])

    def test_clean_workspace_does_not_pin_history(self):
        self.act("manual", number=1, version=self.version, body="新稿")
        self.act("save-project", workspace=dict(self.editor, body="原文"))
        self.assertFalse(novel.Workshop(self.root).state("main")["workspace_dirty"])

    def test_move_then_edit_settings_keeps_other_fields(self):
        self.act("card", number=2, title="次章", goal="", tags="", refs="")
        self.act("save-project", workspace=dict(self.editor, refs="2"))
        self.act("move-chapter", number=1, target=2, confirmed=True)
        self.act("rules", rules="新规则")
        self.act("commentator-persona", persona="新设定")
        editor = novel.Workshop(self.root).state("main")["workspace"]
        self.assertEqual((editor["number"], editor["refs"]), ("2", "1"))
        self.assertEqual((editor["rules"], editor["commentator_persona"]), ("新规则", "新设定"))
        self.assertEqual(editor["body"], self.editor["body"])

    def test_missing_database_is_not_recreated(self):
        path = self.app.paths["main"]
        path.unlink()
        with self.assertRaises(sqlite3.Error):
            self.act("save-project", workspace=self.editor)
        self.assertFalse(path.exists())
        self.assertFalse(novel.Workshop(self.root).paths)

    def test_unreadable_database_does_not_block_other_projects(self):
        other = self.act("new-project", name="书二", directory=str(self.root))["project"]
        for raw in (b"", b"invalid database"):
            self.app.paths["main"].write_bytes(raw)
            self.assertEqual(list(novel.Workshop(self.root).paths), [other])
            self.assertEqual(self.app.paths["main"].read_bytes(), raw)

    def test_utf8_limit_keeps_last_readable_file(self):
        file = Path(self.act("save-project", workspace=self.editor)["path"])
        before = file.read_bytes()
        with patch.object(projects, "MAX_PROJECT_BYTES", len(before)+2):
            with self.assertRaisesRegex(novel.AppError, "128 MiB"):
                self.act("save-project", workspace=dict(self.editor, body=self.editor["body"]+"字"))
        self.assertEqual(file.read_bytes(), before)
        self.assertFalse(list(self.root.glob(".save-*.tmp")))

    def test_failed_install_does_not_prune_backups(self):
        old = [Path(self.act("autosave", workspace=dict(self.editor, body=body))["path"]) for body in ("甲", "乙")]
        with patch("projects.os.replace", side_effect=OSError()):
            with self.assertRaises(novel.AppError):
                self.act("autosave", workspace=self.editor)
        self.assertTrue(all(p.exists() for p in old))
        self.act("autosave", workspace=self.editor)
        self.assertEqual(len(list(self.root.glob("*自动保存.novelproj"))), 2)

    def test_renaming_import_tracks_new_path_and_protects_replacement(self):
        source = self.root / "移入.novelproj"
        source.write_text(json.dumps(self.app.backup("main")), encoding="utf8")
        book = self.act("import-project", path=str(source))["project"]
        self.app.action(book, "rename-project", {"name":"新名称"})
        target = self.root / "新名称.novelproj"
        self.assertTrue(target.exists())
        self.assertFalse(source.exists())
        source.write_bytes(b"new owner")
        self.assertEqual(Path(self.app.action(book, "save-project", {})["path"]), target)
        self.assertEqual(source.read_bytes(), b"new owner")
        target.write_bytes(b"external change")
        with self.assertRaises(novel.AppError):
            self.app.action(book, "rename-project", {"name":"第三个名字"})
        self.assertEqual(target.read_bytes(), b"external change")

    def test_bad_nested_card_reports_import_error(self):
        data = self.app.backup("main")
        data["drafts"][0]["writing_basis"] = {"rules":"", "card":None, "previous":None, "versions":{}}
        with self.assertRaisesRegex(novel.AppError, "项目文件格式无效"):
            projects.validate_project(data)

    def endpoint(self, remember):
        return dict(role="writer", provider="custom_endpoint", model="test", remember=remember,
                    base="https://example.test/api?tenant=1&api%5Fkey=secret-value&version=2026", key="key-value")

    def test_query_not_remembered(self):
        args = self.endpoint(False)
        public = self.act("settings", **args)
        self.assertEqual(public["base"], "https://example.test/api?tenant=1&version=2026")
        self.assertEqual(self.app.input_profile("writer", public)["base"], args["base"])
        self.assertNotIn("secret-value", json.dumps(self.app.state("main")))
        self.assertNotIn(b"secret-value", self.app.profile_path.read_bytes())
        restarted = novel.Workshop(self.root)
        self.assertFalse(restarted.state("main")["settings"]["writer"]["configured"])
        with self.assertRaises(novel.AppError):
            providers.validate_destination(restarted.settings["writer"])

    def test_protected_query_and_key_roundtrip(self):
        # Stub the platform encryption boundary and enforce exact role/address binding.
        vault = {}
        def transform(value, binding, decrypt=False):
            if decrypt:
                return vault[value, binding]
            token = str(len(vault)).encode()
            vault[token, binding] = value
            return token
        args = self.endpoint(True)
        with patch("credentials.transform", side_effect=transform):
            self.act("settings", **args)
            self.app = novel.Workshop(self.root)
            self.assertEqual(self.app.settings["writer"]["base"], args["base"])
            self.assertEqual(self.app.settings["writer"]["key"], args["key"])
            self.assertNotIn(b"secret-value", self.app.profile_path.read_bytes())
            self.act("clear-key", role="writer")
            restarted = novel.Workshop(self.root)
            self.assertFalse(restarted.settings["writer"]["key"])
            self.assertNotIn("secret-value", restarted.settings["writer"]["base"])

    def test_legacy_query_removed_from_settings(self):
        args = self.endpoint(False)
        del args["key"], args["role"]
        with novel.database(self.app.profile_path) as db:
            db.execute("INSERT OR REPLACE INTO settings VALUES ('provider_writer',?)", (json.dumps(args),))
        restarted = novel.Workshop(self.root)
        self.assertEqual(restarted.settings["writer"]["base"], args["base"])
        with novel.database(self.app.profile_path) as db:
            self.assertNotIn("secret-value", novel.get_setting(db, "provider_writer"))
