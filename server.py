#!/usr/bin/env python3
"""Agent progress panel: one local page with a tab per project worked on by AI coding agents.

Everything is read live and only read: <root>/docs/progress.json (stages, tasks, statuses, questions),
herdr (which agents run and what they do, optional), git, the project's tests on a clean copy of HEAD,
and whether its site answers or carries the latest commit. Serves on 127.0.0.1 only.

    python3 server.py [PORT]          # default 8791; projects from ./projects.json (or $PANEL_CONFIG)
"""
import hashlib, json, os, re, shlex, shutil, signal, ssl, subprocess, sys, tempfile, threading, time, urllib.error, urllib.request
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from urllib.parse import parse_qs, urlsplit

HERE = Path(__file__).resolve().parent
_cache = {}
_tests_gate = threading.Lock()   # one test run at a time for the whole panel: two builds side by side can take the machine
TEST_TIMEOUT = 180     # seconds a project's tests may take
_seen = {}             # agent name -> {"hash", "since", "exact"}: when its screen last changed
QUIET_MIN = 20         # minutes without a change on the screen before the panel points at an agent
PLAN_LAG = 3           # commits without a plan update before the panel points at the plan
PORT = 8791

def config_file():
    env = os.environ.get("PANEL_CONFIG")
    if env: return Path(os.path.expanduser(env))
    own = HERE / "projects.json"
    return own if own.exists() else HERE / "projects.example.json"

def projects():
    cfg = config_file()
    data = json.loads(cfg.read_text(encoding="utf-8"))
    out = {}
    for p in data.get("projects") or []:
        if not isinstance(p, dict) or not p.get("id") or not p.get("root"):
            continue  # a broken entry must not hide the other projects
        p.setdefault("title", p["id"])
        p["path"] = (cfg.parent / os.path.expanduser(p["root"])).resolve()
        out[p["id"]] = p
    return out

def cached(key, ttl, fn):
    now = time.time(); hit = _cache.get(key)
    if hit and now - hit[0] < ttl: return hit[1]
    try: val = fn()
    except Exception as e: val = {"error": str(e)[:200]}          # one broken source must not kill the panel
    _cache[key] = (now, val)
    return val

def run(cmd, cwd, timeout=20):
    return subprocess.run(cmd, cwd=cwd, capture_output=True, text=True, timeout=timeout)

def run_group(cmd, cwd, timeout):
    """Runs a project's tests as the head of their own process group and leaves nobody behind.

    Returns (exit code, output); the exit code is None when the time ran out. A test command is rarely one process
    (a wrapper starts a build tool, the tool starts compilers): on a timeout, and after a normal end too, the whole
    group is killed, not just the process we started. Otherwise every later look at the page adds another orphaned build.
    """
    # The output goes to a file, not a pipe: a pipe stays open while any straggler holds it, and we would wait for them.
    with tempfile.TemporaryFile() as log:
        proc = subprocess.Popen(cmd, cwd=cwd, stdin=subprocess.DEVNULL, stdout=log, stderr=subprocess.STDOUT, start_new_session=True)
        def kill_group(sig):
            try: os.killpg(proc.pid, sig)
            except (ProcessLookupError, PermissionError): pass
        try:
            try: code = proc.wait(timeout=timeout)
            except subprocess.TimeoutExpired:
                code = None
                kill_group(signal.SIGTERM)
                try: proc.wait(timeout=3)
                except subprocess.TimeoutExpired: pass
        finally:
            kill_group(signal.SIGKILL)      # the rest of the family, after a timeout and after a normal end alike
            try: proc.wait(timeout=10)
            except subprocess.TimeoutExpired: pass
        log.seek(0, os.SEEK_END); size = log.tell(); log.seek(max(0, size - 200_000))
        return code, log.read().decode("utf-8", "replace")

def git_info(p):
    r = p["path"]
    if not (r / ".git").exists(): return {"error": "no git"}
    log = run(["git", "log", "-n", "12", "--date=format:%d.%m %H:%M", "--format=%h\t%ad\t%s"], r).stdout
    commits = [dict(zip(("hash", "date", "subject"), l.split("\t", 2))) for l in log.splitlines() if l]
    total = run(["git", "rev-list", "--count", "HEAD"], r).stdout.strip()
    dirty = [l for l in run(["git", "status", "--porcelain"], r).stdout.splitlines() if l]
    head = run(["git", "rev-parse", "--short", "HEAD"], r).stdout.strip()
    lag = plan_lag(r)
    return {"commits": commits, "total": int(total or 0), "uncommitted": len(dirty), "head": head,
            "plan_lag": lag, "plan_stale": lag >= number(p, "plan_lag", PLAN_LAG)}

def number(p, key, default):
    v = p.get(key)
    return v if isinstance(v, (int, float)) and not isinstance(v, bool) and v > 0 else default

def plan_lag(root):
    """Commits made since docs/progress.json was last touched: work went on, the plan did not."""
    rel = "docs/progress.json"
    if not (root / rel).is_file(): return 0
    count = lambda *a: int(run(["git", "rev-list", "--count", "--no-merges", *a], root).stdout.strip() or 0)
    touched = run(["git", "log", "-1", "--format=%H", "--", rel], root).stdout.strip()
    edited = run(["git", "status", "--porcelain", "--ignored", "--", rel], root).stdout.strip()
    if edited or not touched:                               # not committed (yet, or ignored on purpose): trust the file's own time
        return count("HEAD", f"--since=@{int((root / rel).stat().st_mtime)}")
    return count(touched + "..HEAD")

def tests_info(p):
    """The project's tests on a clean copy of HEAD (agents' unfinished files must not decide the result). Once per commit."""
    cmd = p.get("tests")
    if not cmd: return None
    links = p.get("test_links") or []
    if not isinstance(links, list): links = [links]         # "node_modules" without brackets is an easy slip
    head = run(["git", "rev-parse", "HEAD"], p["path"]).stdout.strip()
    key = "tests:" + p["id"]
    same = lambda hit: hit and hit[1].get("head") == head and hit[1].get("cmd") == [cmd, links]
    if same(_cache.get(key)): return _cache[key][1]
    if not _tests_gate.acquire(blocking=False):             # a run is on (this project's or another's): say so and do not wait
        return {"head": head, "cmd": [cmd, links], "ok": False, "pending": True, "pass": 0, "fail": 0, "total": 0, "ran": time.strftime("%H:%M"),
                "tail": "waiting: tests run one at a time"}
    try:
        if same(_cache.get(key)): return _cache[key][1]
        res = {"head": head, "cmd": [cmd, links], "ok": False, "pass": 0, "fail": 0, "total": 0}
        tmp = tempfile.mkdtemp(prefix="panel-tests-")
        # Whatever happens below, the outcome is remembered for this commit: a failure that is not remembered
        # is tried again on every look at the page.
        try:
            arc = subprocess.run(["git", "archive", head], cwd=p["path"], capture_output=True, timeout=60)
            ex = subprocess.run(["tar", "-x", "-C", tmp], input=arc.stdout, capture_output=True, timeout=60) if arc.returncode == 0 else arc
            if not head or arc.returncode != 0 or ex.returncode != 0:
                res["tail"] = "could not make a clean copy of HEAD"
            else:
                link_deps(p["path"], Path(tmp), links)
                code, out = run_group(cmd, tmp, TEST_TIMEOUT)
                if code is None:
                    res["tail"] = f"did not finish in {TEST_TIMEOUT} s, stopped; next try on a new commit"
                else:
                    # Node's spec reporter prints "ℹ pass 3", its TAP reporter "# pass 3"
                    num = lambda k: int((re.findall(r"^(?:ℹ|#) %s (\d+)" % k, out, re.M) or ["0"])[-1])
                    res.update(ok=code == 0, **{"pass": num("pass")}, fail=num("fail"), total=num("tests"),
                               tail=out.strip().splitlines()[-1][:160] if out.strip() else "")
        except OSError as e:                                # its message could show the command line
            res["tail"] = f"could not start the tests ({type(e).__name__}); next try on a new commit"
        except Exception as e:
            res["tail"] = f"the test run broke ({type(e).__name__}); next try on a new commit"
        finally:
            shutil.rmtree(tmp, ignore_errors=True)
            res["ran"] = time.strftime("%H:%M")
            _cache[key] = (time.time(), res)
        return res
    finally: _tests_gate.release()

def link_deps(root, copy, links):
    """Installed dependencies are not in git, so a clean copy has none: link them (node_modules, .venv) from the
    working folder instead of installing again. Only existing folders inside the project, never over a committed file."""
    copy = copy.resolve()
    for rel in links:
        if not isinstance(rel, str): continue
        src, dst = root / rel, copy / rel
        if inside(root, rel) and src.is_dir() and src.resolve() != root and inside(copy, str(Path(rel).parent)) and not os.path.lexists(dst):
            dst.symlink_to(src.resolve(), target_is_directory=True)

def site_info(p):
    s = p.get("site")
    if not s: return None
    out = {"url": s["url"], "check": s["check"]}
    ctx = ssl.create_default_context()
    def fetch(url):
        try:
            with urllib.request.urlopen(urllib.request.Request(url, headers={"User-Agent": "panel"}), timeout=8, context=ctx) as r: return r.status, r.read()
        except urllib.error.HTTPError as e: return e.code, b""
    code, _ = fetch(s["url"])
    out["code"] = code; out["up"] = code < 500               # 401 = alive behind its login
    if s["check"] == "hash":
        same = True
        for name in s.get("files", []):
            c, live = fetch(s["url"] + name); local = p["path"] / s.get("dir", ".") / name
            same = same and c == 200 and local.exists() and hashlib.sha256(live).digest() == hashlib.sha256(local.read_bytes()).digest()
        out["deployed"] = same and bool(s.get("files"))
    elif s["check"] == "commit":
        host, path = s["deployed_file"].split(":", 1)
        if not re.fullmatch(r"[A-Za-z0-9._@-]+", host): raise ValueError("bad deployed_file host")
        r = run(["ssh", "-o", "ConnectTimeout=5", "-o", "BatchMode=yes", "--", host, "cat " + shlex.quote(path)], p["path"], timeout=15)
        dep = r.stdout.strip().split()[0] if r.returncode == 0 and r.stdout.strip() else ""
        out["deployed_commit"] = dep
        if dep and re.fullmatch(r"[0-9a-f]{7,40}", dep):
            full = run(["git", "rev-parse", "--verify", "--quiet", dep + "^{commit}"], p["path"]).stdout.strip()
            behind = run(["git", "rev-list", "--count", dep + "..HEAD"], p["path"]).stdout.strip() if full else ""
            out["behind"] = int(behind) if behind.isdigit() else None
            out["deployed"] = bool(full) and full == run(["git", "rev-parse", "HEAD"], p["path"]).stdout.strip()
    return out

def last_action(pane):
    text = run(["herdr", "agent", "read", pane, "--source", "recent-unwrapped", "--lines", "60"], HERE, timeout=8).stdout
    acts = [l.strip().lstrip("•●⏺ ").strip() for l in text.splitlines() if l.strip()[:1] in "•●⏺" and not re.match(r"[•●⏺]\s*(Working|Tip)", l.strip())]
    return acts[-1][:220] if acts else ""

def herdr_agents():
    return json.loads(run(["herdr", "agent", "list"], HERE, timeout=8).stdout)["result"]["agents"]

def note_screen(name, text, now):
    """Remember when an agent's screen last changed. Only a hash is kept, never the text."""
    h, old = hashlib.sha256(text.encode()).hexdigest(), _seen.get(name)
    if old is None: _seen[name] = {"hash": h, "since": now, "exact": False}   # quiet for at least this long
    elif old["hash"] != h: _seen[name] = {"hash": h, "since": now, "exact": True}

def watch_screens():
    """Once: look at every configured agent's screen."""
    names = {n for p in projects().values() for n in (p.get("agents") or {})}
    listed = cached("herdr", 4, herdr_agents)
    if not isinstance(listed, list): return                  # herdr did not answer: that says nothing about the agents
    live = {a.get("name"): a for a in listed if isinstance(a, dict)}
    for name in names:
        if name not in live: _seen.pop(name, None); continue
        r = run(["herdr", "agent", "read", live[name]["pane_id"], "--source", "visible"], HERE, timeout=8)
        if r.returncode == 0: note_screen(name, r.stdout, time.time())

def watch_forever(every=20):
    while True:
        try: watch_screens()
        except Exception: pass                              # no herdr, a broken config: the panel itself goes on
        time.sleep(every)

def quiet_info(p, name, status, now, someone_works=False):
    """Minutes of silence, and whether to point at it. An idle agent is fine while a colleague works or nothing is in progress."""
    seen = _seen.get(name)
    if not seen or status == "absent": return {}
    minutes = int((now - seen["since"]) // 60)
    plan = plan_info(p, None) or {}
    open_work = any(t.get("status") == "doing" for st in plan.get("stages", []) for t in st["tasks"])
    return {"quiet": minutes, "quiet_exact": seen["exact"],
            "too_quiet": minutes >= number(p, "quiet_minutes", QUIET_MIN) and (status in ("working", "blocked", "unknown") or (open_work and not someone_works))}

def agents_info(p):
    want = p.get("agents") or {}
    if not want: return []
    listed = cached("herdr", 4, herdr_agents)
    live = {a.get("name"): a for a in listed if isinstance(a, dict)} if isinstance(listed, list) else {}
    busy = any((live.get(n) or {}).get("agent_status") == "working" for n in want)
    res = []
    for name, info in want.items():
        a = live.get(name)
        state = a.get("agent_status") if a else "absent"
        res.append({**quiet_info(p, name, state, time.time(), busy), "name": name, "status": state, "role": info.get("role", ""), "model": info.get("model", ""),
                    "title": a.get("terminal_title_stripped", "") if a else "",
                    "last": cached("last:" + name, 10, lambda: last_action(a["pane_id"])) if a and a.get("agent") == "codex" else ""})
    return res

def inside(root, rel):
    """True if rel exists inside root (no absolute paths, ../ or symlinks out)."""
    path = (root / rel).resolve()
    return path.exists() and (path == root or root in path.parents)

def text(v, default=""):
    """A plan is written by agents and may hold anything. On the page a title, a name or a status is text."""
    if isinstance(v, str): return v
    return default if v is None or isinstance(v, (dict, list, bool)) else str(v)

def name(v):
    """A person or agent named in a plan: a non-empty string, spaces around it cut. Anything else names nobody."""
    return v.strip() if isinstance(v, str) else ""

def plan_info(p, site):
    f = p["path"] / "docs" / "progress.json"
    if not inside(p["path"], "docs/progress.json"): return None
    plan = json.loads(f.read_text(encoding="utf-8"))
    if not isinstance(plan, dict): return None
    plan["stages"] = [st for st in (plan.get("stages") if isinstance(plan.get("stages"), list) else []) if isinstance(st, dict)]
    for n, st in enumerate(plan["stages"]):
        st["id"], st["title"] = text(st.get("id"), f"stage-{n + 1}"), text(st.get("title")) or f"Stage {n + 1}"
        st["tasks"] = [t for t in (st.get("tasks") if isinstance(st.get("tasks"), list) else []) if isinstance(t, dict)]
    qs = plan.get("questions") if isinstance(plan.get("questions"), list) else []
    plan["questions"] = [{**q, "stage": text(q.get("stage")), "text": text(q.get("text"))} for q in qs if isinstance(q, dict)]
    for st in plan["stages"]:
        for t in st["tasks"]:
            t["title"], t["owner"], t["status"] = text(t.get("title")), text(t.get("owner")), text(t.get("status"), "todo") or "todo"
            for key in ("reviewed_by", "reviewer"):
                if name(t.get(key)): t[key] = name(t[key])
                else: t.pop(key, None)
            auto = t.get("auto") if isinstance(t.get("auto"), str) else ""
            # A task its owner put into review stays there until the reviewer decides: a file that exists or a site
            # that is deployed says the work is done, not that somebody else looked at it.
            if t["status"] != "review":
                if auto.startswith("file:") and inside(p["path"], auto[5:]): t["status"] = "done"
                elif auto == "deployed" and isinstance(site, dict) and site.get("deployed"): t["status"] = "done"
            t.pop("unreviewed", None)
            if p.get("require_review") is True and unreviewed(t): t["unreviewed"] = True
    return plan

def unreviewed(t):
    """A finished task nobody else looked at: no reviewed_by, or the owner named themselves. The human's own tasks
    are not marked: there is nobody above the human to review them. The panel only shows this, it forbids nothing."""
    by, owner = name(t.get("reviewed_by")).lower(), name(t.get("owner")).lower()
    return t.get("status") == "done" and owner != "human" and (not by or by == owner)

def status(pid):
    p = projects().get(pid)
    if not p: return None
    site = cached("site:" + pid, 60, lambda: site_info(p))
    return {"now": time.strftime("%d.%m.%Y %H:%M:%S"), "project": {k: p.get(k) for k in ("id", "title", "subtitle")},
            "plan": cached("plan:" + pid, 3, lambda: plan_info(p, site)), "agents": cached("agents:" + pid, 4, lambda: agents_info(p)),
            "git": cached("git:" + pid, 4, lambda: git_info(p)), "tests": public(cached("tests_wrap:" + pid, 10, lambda: tests_info(p))), "site": site}

def public(tests):
    """Test results without the command line (it may carry tokens or paths)."""
    return {k: v for k, v in tests.items() if k != "cmd"} if isinstance(tests, dict) else tests

def overview():
    out = []
    for pid, p in projects().items():
        try: out.append(summary(pid, p))
        except Exception:                                    # one project with a broken plan must not hide the others
            out.append({"id": pid, "title": text(p.get("title"), pid), "has_plan": False, "done": 0, "total": 0, "waiting": 0, "review": 0,
                        "unreviewed": 0, "working": 0, "uncommitted": 0, "plan_stale": False, "too_quiet": 0, "broken": True})
    return out

def summary(pid, p):
    plan = cached("plan:" + pid, 3, lambda: plan_info(p, (_cache.get("site:" + pid) or (0, None))[1]))
    stages = plan.get("stages") if isinstance(plan, dict) and isinstance(plan.get("stages"), list) else []
    tasks = [t for st in stages for t in st.get("tasks", [])]
    questions = plan.get("questions") if isinstance(plan, dict) and isinstance(plan.get("questions"), list) else []
    ag = cached("agents:" + pid, 4, lambda: agents_info(p))
    g = cached("git:" + pid, 4, lambda: git_info(p))
    return {"id": pid, "title": p["title"], "has_plan": bool(tasks), "done": sum(t.get("status") == "done" for t in tasks), "total": len(tasks),
            "waiting": sum(t.get("status") == "waiting" for t in tasks) + len(questions),
            "review": sum(t.get("status") == "review" for t in tasks), "unreviewed": sum(bool(t.get("unreviewed")) for t in tasks),
            "working": sum(a.get("status") == "working" for a in ag) if isinstance(ag, list) else 0,
            "uncommitted": g.get("uncommitted", 0) if isinstance(g, dict) else 0,
            "plan_stale": bool(g.get("plan_stale")) if isinstance(g, dict) else False,
            "too_quiet": sum(bool(a.get("too_quiet")) for a in ag) if isinstance(ag, list) else 0}

class H(BaseHTTPRequestHandler):
    def log_message(self, *a): pass
    def send(self, code, body, ctype):
        self.send_response(code); self.send_header("Content-Type", ctype); self.send_header("Cache-Control", "no-store"); self.end_headers(); self.wfile.write(body)
    def do_GET(self):
        # Only this computer's browser: a page from elsewhere could reach 127.0.0.1 by DNS rebinding.
        if self.headers.get("Host", "") not in (f"127.0.0.1:{PORT}", f"localhost:{PORT}", f"[::1]:{PORT}"):
            return self.send(403, b"forbidden host", "text/plain")
        u = urlsplit(self.path)
        own = {f"http://{h}" for h in (f"127.0.0.1:{PORT}", f"localhost:{PORT}", f"[::1]:{PORT}")}
        page = u.path in ("/", "/index.html") and self.headers.get("Sec-Fetch-Mode") == "navigate"  # following a link is fine
        site = self.headers.get("Sec-Fetch-Site", "none")
        origin = self.headers.get("Origin")
        if not page and (site not in ("none", "same-origin") or (origin is not None and origin not in own)):
            return self.send(403, b"cross-site request", "text/plain")  # other sites' pages may not read the API
        if u.path == "/api/projects": return self.send(200, json.dumps(overview(), ensure_ascii=False).encode(), "application/json; charset=utf-8")
        if u.path == "/api/status":
            s = status((parse_qs(u.query).get("p") or [""])[0])
            return self.send(200 if s else 404, json.dumps(s, ensure_ascii=False).encode(), "application/json; charset=utf-8")
        if u.path in ("/", "/index.html"): return self.send(200, (HERE / "index.html").read_bytes(), "text/html; charset=utf-8")
        self.send(404, b"not found", "text/plain")

if __name__ == "__main__":
    PORT = int(sys.argv[1]) if len(sys.argv) > 1 else 8791
    print(f"panel: http://127.0.0.1:{PORT}/  (projects from {config_file()})", flush=True)
    threading.Thread(target=watch_forever, daemon=True).start()
    ThreadingHTTPServer(("127.0.0.1", PORT), H).serve_forever()
