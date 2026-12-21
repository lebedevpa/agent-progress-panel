import importlib.util
import json
import os
import shutil
import subprocess
import tempfile
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
spec = importlib.util.spec_from_file_location("panel_server", ROOT / "server.py")
server = importlib.util.module_from_spec(spec)
spec.loader.exec_module(server)


class PanelTest(unittest.TestCase):
    def setUp(self):
        self.tmp = Path(tempfile.mkdtemp())
        self.proj = self.tmp / "proj"
        (self.proj / "docs").mkdir(parents=True)
        plan = {"stages": [{"id": "s1", "title": "Stage 1. Start", "tasks": [
            {"id": "a", "title": "A", "owner": "claude", "status": "done"},
            {"id": "b", "title": "B", "owner": "codex", "status": "todo", "auto": "file:out/b.txt"},
            {"id": "c", "title": "C", "owner": "human", "status": "waiting"}]}],
            "questions": [{"stage": "s1", "text": "ok?"}]}
        (self.proj / "docs" / "progress.json").write_text(json.dumps(plan), encoding="utf-8")
        git = lambda *a: subprocess.run(["git", *a], cwd=self.proj, capture_output=True, check=True)
        git("init", "-q")
        git("-c", "user.name=t", "-c", "user.email=t@example.org", "add", "-A")
        git("-c", "user.name=t", "-c", "user.email=t@example.org", "commit", "-qm", "first")
        cfg = {"projects": [{"id": "p", "title": "P", "root": "proj"}]}
        (self.tmp / "projects.json").write_text(json.dumps(cfg), encoding="utf-8")
        os.environ["PANEL_CONFIG"] = str(self.tmp / "projects.json")
        server._cache.clear()

    def tearDown(self):
        os.environ.pop("PANEL_CONFIG", None)
        shutil.rmtree(self.tmp)

    def test_root_is_relative_to_config(self):
        self.assertEqual(server.projects()["p"]["path"], self.proj.resolve())

    def test_overview_counts(self):
        o = server.overview()[0]
        self.assertEqual((o["done"], o["total"], o["waiting"]), (1, 3, 2))  # 1 waiting task + 1 question

    def test_auto_file_marks_done(self):
        (self.proj / "out").mkdir()
        (self.proj / "out" / "b.txt").write_text("x")
        st = server.status("p")
        tasks = st["plan"]["stages"][0]["tasks"]
        self.assertEqual([t["status"] for t in tasks], ["done", "done", "waiting"])
        self.assertEqual(st["git"]["total"], 1)

    def test_example_config_is_valid(self):
        os.environ.pop("PANEL_CONFIG")
        cfg = json.loads((ROOT / "projects.example.json").read_text(encoding="utf-8"))
        self.assertTrue(cfg["projects"])
        plan = json.loads((ROOT / "docs" / "progress.json").read_text(encoding="utf-8"))
        self.assertTrue(all(t["status"] in {"done", "doing", "todo", "waiting", "blocked"} for s in plan["stages"] for t in s["tasks"]))


if __name__ == "__main__":
    unittest.main()
