"""Desktop session regression tests with the Win32 window replaced by a callback."""
import ctypes
import json
from pathlib import Path
import tempfile
import unittest
from unittest.mock import Mock, patch
from urllib.request import urlopen

import desktop
import novel


class DesktopTests(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.root = Path(tmp.name) / "中文 用户"
        self.app = novel.Workshop(self.root)
        self.project = self.app.action("main", "new-project", {
            "name": "第二本", "directory": str(self.root / "稿件")
        })["project"]

    def run_session(self, callback):
        host = Mock()
        host.RunWorkshop.side_effect = callback
        with patch.object(ctypes, "WinDLL", return_value=host, create=True), \
                patch("sys.argv", ["workshop", "--data-dir", str(self.root)]):
            novel.main(window=desktop.run_window)
        host.RunWorkshop.assert_called_once()

    def test_close_restart_and_manual_switch(self):
        def close(url, profile, icon, placement, check):
            bounds = ctypes.cast(placement, ctypes.POINTER(desktop.Placement)).contents
            self.assertEqual(bounds.right, 0)
            bounds.left, bounds.top, bounds.right, bounds.bottom = -1400, 120, -100, 980
            bounds.maximized = 1
            self.assertEqual(check(json.dumps({"confirm":True, "project":"main", "reasons":["正文","定稿台账"]})), 1)
            self.assertIn("正文", bounds.close_message)
            self.assertIn("定稿台账", bounds.close_message)
            self.assertEqual(check('{"confirm":true,"project":"main"}'), 1)
            self.assertEqual(bounds.close_message, "")
            self.assertEqual(check(json.dumps({"confirm": False, "project": self.project,
                "chapter": 3, "version": 912, "inspector": 315, "letter": 710, "discussion": 295, "stream": False, "body": "私有稿件"})), 0)
            return 0

        def reopen(url, profile, icon, placement, check):
            bounds = ctypes.cast(placement, ctypes.POINTER(desktop.Placement)).contents
            self.assertEqual((bounds.left, bounds.top, bounds.right, bounds.bottom, bounds.maximized),
                             (-1400, 120, -100, 980, 1))
            with urlopen(url + "state?project=main&resume=1", timeout=3) as response:
                state = json.load(response)
            self.assertEqual(state["project_id"], self.project)
            self.assertEqual(state["desktop"], {"project": self.project, "chapter": 3,
                                               "inspector": 315, "letter": 710, "discussion": 295, "stream": False})
            with urlopen(url + "state?project=main", timeout=3) as response:
                self.assertEqual(json.load(response)["project_id"], "main")
            return 0

        self.run_session(close)
        self.app.action(self.project, "rename-project", {"name": "已改名"})
        self.run_session(reopen)
        with novel.database(self.app.profile_path) as db:
            self.assertNotIn("body", json.loads(novel.get_setting(db, "desktop_session")))

    def test_unavailable_project_does_not_create_blank_database(self):
        path = self.app.paths[self.project]
        copy = path.with_suffix(".offline")
        path.rename(copy)
        restarted = novel.Workshop(self.root)
        self.assertNotIn(self.project, restarted.paths)
        self.assertFalse(path.exists())
        self.assertEqual([p["id"] for p in restarted.state("main")["projects"]], ["main"])
        copy.rename(path)
        self.assertIn(self.project, novel.Workshop(self.root).paths)

    def test_invalid_session_and_empty_catalog(self):
        self.app.action(self.project, "delete-project", {"confirm_name": "第二本"})
        self.app.action("main", "delete-project", {"confirm_name": "我的小说"})
        self.app.action("", "theme", {"night": True})
        with novel.database(self.app.profile_path) as db:
            db.execute("INSERT INTO settings VALUES ('desktop_session', 'broken')")
        session, bounds = desktop.read_session(self.app.profile_path)
        self.assertEqual(session, {})
        self.assertEqual(bounds.right, 0)
        self.assertEqual(desktop.Placement.restore([30, 10, -10, 1000, 1]).maximized, 0)
        self.assertTrue(novel.Workshop(self.root).state("")["night_mode"])
