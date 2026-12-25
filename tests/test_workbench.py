"""Synthetic local-only tests for the public board."""
import importlib.util
import json
import sys
import tempfile
import unittest
from datetime import datetime, timedelta, timezone
from pathlib import Path
from unittest.mock import patch

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))
import canvas_ddl as engine
spec = importlib.util.spec_from_file_location("board_server", ROOT / "local-web" / "server.py")
web = importlib.util.module_from_spec(spec)
spec.loader.exec_module(web)

class WorkbenchTests(unittest.TestCase):
    def setUp(self):
        self.temp = tempfile.TemporaryDirectory()
        self.addCleanup(self.temp.cleanup)
        self.root = Path(self.temp.name)
        self.board = web.Board(self.root)

    def test_manual_lifecycle(self):
        self.board.save_manual({"action":"save","name":"Synthetic rehearsal","course":"Demo","due_at":"2030-02-02T12:00"})
        item = self.board.state()["tasks"][0]
        self.assertEqual(item["source"], "manual")
        self.assertTrue(item["due_at"].endswith("+08:00"))
        self.board.save_manual({"action":"toggle","id":item["id"]})
        self.assertTrue(self.board.state()["tasks"][0]["submitted"])
        self.board.save_manual({"action":"save","id":item["id"],"name":"Updated demo","course":"Demo"})
        self.assertEqual(self.board.state()["tasks"][0]["name"], "Updated demo")
        self.board.save_manual({"action":"delete","id":item["id"]})
        self.assertEqual(self.board.state()["tasks"], [])

    def test_sync_to_board(self):
        now = datetime.now(timezone.utc)
        def fake(url):
            if "/assignments?" in url:
                value = [{"name":"Demo handout","due_at":(now+timedelta(days=2)).isoformat(),"description":"<p>Demo</p>"},
                         {"name":"No due"},{"name":"Finished","submission":{"workflow_state":"submitted"}}]
            elif "/courses?" in url:
                value = [{"id":1,"name":"Synthetic course"}]
            else:
                value = []
            return 200, {}, json.dumps(value).encode()
        with patch.object(engine, "WORKSPACE", self.root):
            engine.collect(fake)
        rows = self.board.state()["tasks"]
        self.assertEqual({r["name"] for r in rows}, {"Demo handout","No due","Finished"})
        self.assertEqual(next(r for r in rows if r["name"]=="Demo handout")["body"], "Demo")
        self.assertTrue(next(r for r in rows if r["name"]=="Finished")["submitted"])

    def test_no_snapshot_overwrite_on_expired_login(self):
        p = self.root / "canvas_ddl.json"
        p.write_text('{"assignments":[]}', encoding="utf-8")
        with patch.object(engine, "WORKSPACE", self.root), self.assertRaises(engine.SignInRequired):
            engine.collect(lambda u:(401,{},b""))
        self.assertEqual(p.read_text(), '{"assignments":[]}')

    def test_only_canvas_https_api(self):
        engine._check_url("https://canvas.tongji.edu.cn/api/v1/courses")
        for url in ["http://canvas.tongji.edu.cn/api/v1/courses", "https://example.org/api/v1/courses"]:
            with self.assertRaises(engine.CanvasError):
                engine._check_url(url)

    def test_saved_appearance(self):
        self.board.save_appearance({"colors":{"Accent":"#0000ff"}})
        self.assertEqual(self.board.appearance()["colors"]["Accent"].lower(),"#0000ff")
