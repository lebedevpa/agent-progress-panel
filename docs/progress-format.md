# docs/progress.json

The panel reads one file per project: `<project root>/docs/progress.json`. Agents keep it current; the panel only reads it.

```json
{
  "updated": "2026-12-21",
  "stages": [
    {
      "id": "s1",
      "title": "Stage 1. Login page",
      "tasks": [
        {"id": "s1-api", "title": "Login API and tests", "owner": "claude", "status": "done"},
        {"id": "s1-ui", "title": "Login form", "owner": "codex", "status": "doing", "needs": ["s1-api"],
         "brief": "What exactly to build, for the agent who takes the task."},
        {"id": "s1-copy", "title": "Texts on the page", "owner": "human", "status": "waiting"},
        {"id": "s1-shot", "title": "Screenshot in docs", "owner": "claude", "status": "todo", "auto": "file:docs/login.png"}
      ]
    }
  ],
  "questions": [
    {"stage": "s1", "text": "Email login only, or also Google?"}
  ]
}
```

- `status`: `done`, `doing`, `todo`, `waiting` (waits for the human), `blocked`.
- `owner`: any name; `claude`, `codex`, `opus`, `fable`, `astra`, `human`, `agent` get a nicer label.
- `needs`: task ids that must be `done` before this one starts.
- `auto`: `file:<path>` marks the task done when that file exists; `deployed` marks it done when the site check says the site carries the latest version.
- `questions`: things the agents wait for; their count shows as a badge on the project tab.
- The stage the panel calls "Now" is the first one with an unfinished task. A title like `Stage 2. Name` shows "Stage 2" small and "Name" big.
