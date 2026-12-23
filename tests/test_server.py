import importlib.util
import json
import os
import shutil
import subprocess
import tempfile
import threading
import time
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

    def plan_with(self, tasks, **project):
        plan = {"stages": [{"id": "s1", "title": "Stage 1", "tasks": tasks}]}
        (self.proj / "docs" / "progress.json").write_text(json.dumps(plan), encoding="utf-8")
        cfg = {"projects": [{"id": "p", "title": "P", "root": "proj", **project}]}
        (self.tmp / "projects.json").write_text(json.dumps(cfg), encoding="utf-8")
        server._cache.clear()
        return {t["id"]: t for t in server.status("p")["plan"]["stages"][0]["tasks"]}

    REVIEW = [
        {"id": "made", "title": "Made, waits for a check", "owner": "claude", "status": "review", "reviewer": "codex"},
        {"id": "checked", "title": "Checked by another agent", "owner": "claude", "status": "done", "reviewed_by": "codex"},
        {"id": "alone", "title": "Closed by its own author", "owner": "claude", "status": "done"},
        {"id": "self", "title": "Author named as reviewer", "owner": "Claude", "status": "done", "reviewed_by": " claude "},
        {"id": "human", "title": "The human's own task", "owner": "human", "status": "done"},
        {"id": "next", "title": "Not started", "owner": "codex", "status": "todo"}]

    def test_review_is_not_done(self):
        tasks = self.plan_with(self.REVIEW)
        self.assertEqual(tasks["made"]["status"], "review")
        o = server.overview()[0]
        self.assertEqual((o["done"], o["total"], o["review"]), (4, 6, 1))    # the task in review is not among the done

    def test_old_plans_are_not_marked_unless_the_project_asks(self):
        for setting in ({}, {"require_review": False}, {"require_review": "yes"}):
            tasks = self.plan_with(self.REVIEW, **setting)
            self.assertFalse(any("unreviewed" in t for t in tasks.values()), setting)
            self.assertEqual(server.overview()[0]["unreviewed"], 0)

    def test_closed_without_review_is_marked_when_the_project_asks(self):
        tasks = self.plan_with(self.REVIEW, require_review=True)
        self.assertEqual(sorted(k for k, t in tasks.items() if t.get("unreviewed")), ["alone", "self"])
        self.assertEqual(server.overview()[0]["unreviewed"], 2)
        self.assertEqual(server.overview()[0]["done"], 4, "the mark is only a mark: the tasks still count as done")

    def test_a_plan_cannot_set_the_mark_or_clear_it_by_itself(self):
        forged = [{"id": "a", "title": "A", "owner": "claude", "status": "done", "reviewed_by": "codex", "unreviewed": True},
                  {"id": "b", "title": "B", "owner": "claude", "status": "done", "unreviewed": False}]
        self.assertNotIn("unreviewed", self.plan_with(forged)["a"])
        tasks = self.plan_with(forged, require_review=True)
        self.assertNotIn("unreviewed", tasks["a"])
        self.assertIs(tasks["b"]["unreviewed"], True)

    def test_a_task_finished_by_a_file_is_marked_too(self):
        (self.proj / "out").mkdir()
        (self.proj / "out" / "b.txt").write_text("x")
        tasks = self.plan_with([{"id": "b", "title": "B", "owner": "codex", "status": "todo", "auto": "file:out/b.txt"}], require_review=True)
        self.assertEqual((tasks["b"]["status"], tasks["b"].get("unreviewed")), ("done", True))

    def test_the_page_knows_the_new_status(self):
        page = (ROOT / "index.html").read_text(encoding="utf-8")
        for piece in ('review:  ["?", "in review"]', ".st-review", "closed without review", "waits for", "reviewed by"):
            self.assertIn(piece, page)
        # the percent counts only done
        self.assertIn('all.filter(t => t.status === "done").length', page)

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
        self.assertTrue(all(t["status"] in {"done", "doing", "todo", "waiting", "blocked", "review"} for s in plan["stages"] for t in s["tasks"]))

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

    # ---- a test run that hangs or fails must not eat the machine (21.12.2026: 263 orphaned compilers by morning)
    def alive(self, pid):
        try:
            os.kill(pid, 0)
        except ProcessLookupError:
            return False
        try:                                              # a zombie waiting to be reaped is not running
            return open(f"/proc/{pid}/stat").read().rsplit(")", 1)[1].split()[0] != "Z"
        except OSError:
            return True

    def gone(self, pid, wait=5.0):
        end = time.time() + wait
        while time.time() < end:
            if not self.alive(pid):
                return True
            time.sleep(0.05)
        return False

    def test_timeout_kills_the_whole_family_and_is_remembered(self):
        pids, runs = self.tmp / "pids", self.tmp / "runs"
        # the command starts a grandchild (as mise starts cargo, cargo starts rustc) and both go to sleep
        hang = f"echo run >> {runs}; sh -c 'echo $$ >> {pids}; exec sleep 300' & echo $$ >> {pids}; sleep 300"
        p = {**server.projects()["p"], "tests": ["sh", "-c", hang]}
        server.TEST_TIMEOUT = 1
        try:
            started = time.time()
            res = server.tests_info(p)
            self.assertLess(time.time() - started, 15)
            self.assertFalse(res["ok"])
            self.assertIn("1 s", res["tail"])
            family = [int(x) for x in pids.read_text().split()]
            self.assertEqual(len(family), 2)
            for pid in family:
                self.assertTrue(self.gone(pid), f"process {pid} outlived the timeout")
            again = server.tests_info(p)                    # same commit: the failure is remembered, nothing runs
            self.assertEqual(again, res)
            self.assertEqual(runs.read_text().count("run"), 1)
            (self.proj / "new.txt").write_text("x")
            self.commit("next")
            server.tests_info(p)                            # a new commit earns a new try
            self.assertEqual(runs.read_text().count("run"), 2)
        finally:
            server.TEST_TIMEOUT = 180

    def test_stragglers_of_a_finished_run_are_killed_too(self):
        pids = self.tmp / "pids"
        p = {**server.projects()["p"], "tests": ["sh", "-c", f"sleep 300 & echo $! > {pids}; exit 0"]}
        res = server.tests_info(p)
        self.assertTrue(res["ok"])
        self.assertTrue(self.gone(int(pids.read_text())))

    def test_any_failure_is_remembered_for_the_commit(self):
        p = {**server.projects()["p"], "tests": ["no-such-program-for-the-panel"]}
        calls = []
        real = server.run_group
        server.run_group = lambda *a, **k: (calls.append(1), real(*a, **k))[1]
        try:
            res = server.tests_info(p)
            self.assertFalse(res["ok"])
            self.assertIn("could not start", res["tail"])
            self.assertEqual(server.tests_info(p), res)
            self.assertEqual(len(calls), 1)
        finally:
            server.run_group = real

    def test_one_run_at_a_time_for_the_whole_panel(self):
        other = self.tmp / "other"
        shutil.copytree(self.proj, other)
        mark = self.tmp / "mark"
        slow = {**server.projects()["p"], "tests": ["sh", "-c", f"echo slow >> {mark}; sleep 1.5"]}
        quick = {**server.projects()["p"], "id": "q", "path": other, "tests": ["sh", "-c", f"echo quick >> {mark}"]}
        t = threading.Thread(target=server.tests_info, args=(slow,))
        t.start()
        time.sleep(0.5)
        started = time.time()
        waiting = server.tests_info(quick)
        self.assertLess(time.time() - started, 0.5)         # the page is not held up by another project's tests
        self.assertTrue(waiting["pending"])
        self.assertEqual(mark.read_text().split(), ["slow"])
        self.assertTrue(server.tests_info(slow)["pending"]) # nor is a second run of the same tests started
        t.join()
        self.assertTrue(server.tests_info(quick)["ok"])
        self.assertEqual(mark.read_text().split(), ["slow", "quick"])
        self.assertTrue(server.tests_info(slow)["ok"])
        self.assertEqual(mark.read_text().split(), ["slow", "quick"])


if __name__ == "__main__":
    unittest.main()
