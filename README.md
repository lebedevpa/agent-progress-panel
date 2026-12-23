# Agent progress panel

One local web page that shows how your projects are going when AI coding agents (Claude Code, Codex and others) do the work: a tab per project with the plan, what each agent is doing right now, what is waiting for you, commits, tests and whether the site is up to date.

![The panel showing this repository's own plan](docs/screenshot.png)

I run several agents per project in parallel. Reading their terminals to understand "where are we" got tiring, so the agents keep a small plan file, `docs/progress.json`, and this panel turns it into a page that refreshes every 5 seconds.

- **Plan**: stages and tasks with owner and status (`done`, `doing`, `todo`, `waiting`, `blocked`, `review`), overall percent, the current stage.
- **Review before done**: an agent does not close its own task. It sets `review`, another agent checks and sets `done` with its name in `reviewed_by`. A task in review is not counted as done, and neither an existing `auto` file nor a deployed site moves it out of review; with `"require_review": true` a task closed without another agent's review gets a quiet mark. The panel only reads files, so this is made visible, not enforced: nothing stops an agent from writing `done` itself.
- **Waiting for you**: tasks with status `waiting` and open questions, also as a badge on the project tab.
- **Agents**: if you run agents in [herdr](https://herdr.dev), shows which are working, idle or waiting for approval, and the last action of Codex agents.
- **Quiet agents**: how long an agent's screen has not changed. It is highlighted when the agent says it is working (or needs approval), or when a task is in progress and nobody works on it. The panel looks every 20 seconds and keeps only a hash of the screen, never the text.
- **Forgotten plan**: a mark when there are new commits but `docs/progress.json` has not been touched since. That is usually an agent that did the work and forgot to say so.
- **Git**: latest commits and uncommitted files.
- **Tests**: runs the project's test command on a clean copy of `HEAD` once per commit, so half-written files of a busy agent do not decide the result.
- **Site**: whether it answers, and whether it serves the latest version (file hash or deployed commit).

Python 3.8+ standard library only, one file of server code, one HTML page; uses `git` and `tar`, and `ssh` only for the `commit` site check. Listens on `127.0.0.1` only, answers only to `127.0.0.1`/`localhost` as the host, and only reads your projects.

**Tests run project code.** A project's `tests` command runs with your user's rights, like running it by hand. Add `tests` only for repositories you trust.

## Start

```sh
git clone https://github.com/lebedevpa/agent-progress-panel
cd agent-progress-panel
python3 server.py
```

Open http://127.0.0.1:8791/. Out of the box it shows this repository as an example. Then:

1. `cp projects.example.json projects.json` and list your projects (`root` is the project folder).
2. Add `docs/progress.json` to each project, see [the format](docs/progress-format.md). Easiest: ask the project's agent to create it from your plan.
3. Paste [the rules for agents](docs/agents-rules.md) into the project's `AGENTS.md` or `CLAUDE.md`, so they keep statuses current and take the next task without waiting.

To start it with your session, see `projects-panel.service` (systemd user service).

## projects.json

```json
{
  "projects": [
    {
      "id": "shop",
      "title": "Shop",
      "subtitle": "shop.example.com · catalogue and checkout",
      "root": "~/Projects/shop",
      "tests": ["npm", "test"],
      "test_links": ["node_modules"],
      "site": {"url": "https://shop.example.com/", "check": "hash", "dir": "site", "files": ["index.html", "app.js"]},
      "agents": {"shop-claude": {"role": "backend, deploy", "model": "Claude"}, "shop-codex": {"role": "frontend", "model": "Codex"}}
    }
  ]
}
```

- `tests`: any command as a list, run on a clean copy of the committed `HEAD`; with Node's test runner (spec or TAP output) the panel shows "N of M", otherwise pass or fail by exit code.
- Tests get 180 seconds and run one at a time for the whole panel. They run in their own process group: when the time is up, and after a normal end too, everything still in that group is killed. A process that moved itself out of the group (started its own session, the way a daemon does) is not found this way and keeps running.
- A timeout or any other failure is remembered for that commit, so a build that cannot finish in time (a cold Rust build, for example) is not started on every refresh. The memory is the running panel's own: the tests run again without a new commit after the panel is restarted, or when `tests` or `test_links` of the project change.
- `test_links`: folders that are not in git but the tests need, like `node_modules` or `.venv`. The clean copy is `git archive HEAD` in a temporary folder, deleted right after the run; these folders are linked into it from your working copy, so nothing is installed again or copied. They are the real folders: tests that write into them change your working copy, and they match its lockfile, not necessarily the one in `HEAD`.
- `require_review` (default off): mark `done` tasks whose `reviewed_by` is empty or names the task's own owner as "closed without review". Tasks owned by `human` are not marked: there is nobody above the human to review them. A task set to `review` stays in review even when its `auto` rule is met. Off, existing plans look as before.
- `plan_lag` (default 3): commits without a plan update before the panel marks the plan. `quiet_minutes` (default 20): silence before it marks an agent.
- `site.check`: `up` (answers at all), `hash` (the listed files on the site are byte-identical to `dir/` in the repo), or `commit` with `"deployed_file": "host:/path/to/file-with-commit-hash"` read over ssh.
- `agents`: herdr agent names. Without herdr the panel works, the agents card just says so.

## Tests

`python3 -m unittest discover -s tests -v`

## License

MIT
