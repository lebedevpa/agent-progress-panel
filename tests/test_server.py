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

    def test_auto_file_cannot_point_outside(self):
        plan = json.loads((self.proj / "docs" / "progress.json").read_text(encoding="utf-8"))
        plan["stages"][0]["tasks"][1]["auto"] = "file:../projects.json"  # exists, but outside the project
        (self.proj / "docs" / "progress.json").write_text(json.dumps(plan), encoding="utf-8")
        tasks = server.status("p")["plan"]["stages"][0]["tasks"]
        self.assertEqual(tasks[1]["status"], "todo")

    def test_broken_entries_and_null_questions(self):
        cfg = {"projects": [{"title": "no id"}, {"id": "p", "root": "proj"}]}
        (self.tmp / "projects.json").write_text(json.dumps(cfg), encoding="utf-8")
        plan = json.loads((self.proj / "docs" / "progress.json").read_text(encoding="utf-8"))
        plan["questions"] = None
        (self.proj / "docs" / "progress.json").write_text(json.dumps(plan), encoding="utf-8")
        o = server.overview()
        self.assertEqual([x["id"] for x in o], ["p"])
        self.assertEqual(o[0]["waiting"], 1)

    def commit(self, msg, *files):
        for f in files:
            (self.proj / f).parent.mkdir(parents=True, exist_ok=True)
            with open(self.proj / f, "a", encoding="utf-8") as h:
                h.write(" ")
        subprocess.run(["git", "add", "-A"], cwd=self.proj, check=True, capture_output=True)
        subprocess.run(["git", "-c", "user.name=t", "-c", "user.email=t@example.org", "commit", "-qm", msg, "--allow-empty"],
                       cwd=self.proj, check=True, capture_output=True)

    def test_plan_lag_counts_commits_since_the_plan_changed(self):
        self.assertEqual(server.plan_lag(self.proj), 0)
        for i in range(3):
            self.commit(f"work {i}", "code.txt")
        g = server.git_info(server.projects()["p"])
        self.assertEqual((g["plan_lag"], g["plan_stale"]), (3, True))
        plan = self.proj / "docs" / "progress.json"
        with open(plan, "a", encoding="utf-8") as h:
            h.write("\n")  # edited, not committed yet: up to date
        os.utime(plan, (2_000_000_000, 2_000_000_000))
        self.assertEqual(server.plan_lag(self.proj), 0)
        os.utime(plan, (1, 1))
        self.assertEqual(server.plan_lag(self.proj), 4)
        self.commit("plan updated", "docs/progress.json")
        self.assertEqual(server.plan_lag(self.proj), 0)

    def test_quiet_agent(self):
        p = server.projects()["p"]
        server._seen.clear()
        server.note_screen("x", "a", 1000)
        self.assertEqual(server.quiet_info(p, "x", "working", 1000 + 60 * 30), {"quiet": 30, "quiet_exact": False, "too_quiet": True})
        server.note_screen("x", "a", 2000)  # same screen
        self.assertEqual(server._seen["x"]["since"], 1000)
        server.note_screen("x", "b", 3000)
        self.assertEqual(server.quiet_info(p, "x", "working", 3000 + 60 * 5), {"quiet": 5, "quiet_exact": True, "too_quiet": False})
        late = 3000 + 60 * 60
        self.assertFalse(server.quiet_info(p, "x", "idle", late)["too_quiet"])  # nothing in progress: may rest
        f = self.proj / "docs" / "progress.json"
        f.write_text(f.read_text(encoding="utf-8").replace('"todo"', '"doing"'), encoding="utf-8")
        self.assertTrue(server.quiet_info(p, "x", "idle", late)["too_quiet"])   # a task is in progress and nobody works
        self.assertFalse(server.quiet_info(p, "x", "idle", late, someone_works=True)["too_quiet"])

    def test_dependencies_are_linked_not_copied_and_survive(self):
        dep = self.proj / "node_modules" / "dep"
        dep.mkdir(parents=True)
        (dep / "index.js").write_text("x")
        (self.proj / ".gitignore").write_text("node_modules\n")
        self.commit("ignore")
        (self.tmp / "secret").mkdir()
        look = "import os,sys; sys.exit(0 if os.path.exists('node_modules/dep/index.js') and not os.path.lexists('secret') else 1)"
        p = {**server.projects()["p"], "tests": ["python3", "-c", look]}
        self.assertFalse(server.tests_info(p)["ok"])
        res = server.tests_info({**p, "test_links": ["node_modules", "../secret", "/etc", ".", "docs", 5]})
        self.assertTrue(res["ok"])
        self.assertTrue(server.tests_info({**p, "test_links": "node_modules"})["ok"])
        self.assertTrue((dep / "index.js").exists())                                    # cleaning up removed the link only
        self.assertTrue((self.proj / "docs" / "progress.json").exists())
        self.assertNotIn("cmd", server.public(res))


if __name__ == "__main__":
    unittest.main()
