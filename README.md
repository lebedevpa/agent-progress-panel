# Agent progress panel

One local web page that shows how your projects are going when AI coding agents (Claude Code, Codex and others) do the work: a tab per project with the plan, what each agent is doing right now, what is waiting for you, commits, tests and whether the site is up to date.

![The panel showing this repository's own plan](docs/screenshot.png)

I run several agents per project in parallel. Reading their terminals to understand "where are we" got tiring, so the agents keep a small plan file, `docs/progress.json`, and this panel turns it into a page that refreshes every 5 seconds.

- **Plan**: stages and tasks with owner and status (`done`, `doing`, `todo`, `waiting`, `blocked`), overall percent, the current stage.
- **Waiting for you**: tasks with status `waiting` and open questions, also as a badge on the project tab.
- **Agents**: if you run agents in [herdr](https://herdr.dev), shows which are working, idle or waiting for approval, and the last action of Codex agents.
- **Git**: latest commits and uncommitted files.
- **Tests**: runs the project's test command on a clean copy of `HEAD` once per commit, so half-written files of a busy agent do not decide the result.
- **Site**: whether it answers, and whether it serves the latest version (file hash or deployed commit).

Python 3 standard library only, one file of server code, one HTML page. Listens on `127.0.0.1` only and only reads your projects.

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
      "site": {"url": "https://shop.example.com/", "check": "hash", "dir": "site", "files": ["index.html", "app.js"]},
      "agents": {"shop-claude": {"role": "backend, deploy", "model": "Claude"}, "shop-codex": {"role": "frontend", "model": "Codex"}}
    }
  ]
}
```

- `tests`: any command; with Node's test runner the panel shows "N of M", otherwise pass or fail by exit code.
- `site.check`: `up` (answers at all), `hash` (the listed files on the site are byte-identical to `dir/` in the repo), or `commit` with `"deployed_file": "host:/path/to/file-with-commit-hash"` read over ssh.
- `agents`: herdr agent names. Without herdr the panel works, the agents card just says so.

## Tests

`python3 -m unittest discover -s tests -v`

## License

MIT
