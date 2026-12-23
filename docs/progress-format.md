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
        {"id": "s1-api", "title": "Login API and tests", "owner": "claude", "status": "done", "reviewed_by": "codex"},
        {"id": "s1-mail", "title": "Password reset mail", "owner": "claude", "status": "review", "reviewer": "codex"},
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

- `status`: `done`, `doing`, `todo`, `waiting` (waits for the human), `blocked`, `review`.
- `review`: the owner finished the work and it waits for another agent to check it. It is not counted as done in the percent or in a stage's count. The page shows who did it and who is expected to check: `reviewer` names that agent, without it the page says "another agent".
- `reviewed_by`: who checked the task before it became `done`. The page shows it next to the task. `reviewed_by` and `reviewer` count only as non-empty text; a number, `true`, a list or an object names nobody.
- A plan that is not shaped like this does not break the panel: a stage or task that is not an object is skipped, a title or name that is not text is shown as text or left empty, `questions` that is not a list counts as none, and one project's broken plan does not hide the other projects.
- Closed without review: when the project has `"require_review": true` in `projects.json`, a `done` task whose `reviewed_by` is empty or names its own owner gets a quiet mark "closed without review" (also for tasks finished by `auto`). Tasks owned by `human` are not marked. Without the setting nothing changes for existing plans. The mark only shows: the panel reads files and cannot stop anyone from writing `done`.
- `owner`: any name; `claude`, `codex`, `opus`, `fable`, `astra`, `human`, `agent` get a nicer label.
- `needs`: task ids that must be `done` before this one starts (`review` is not `done`).
- `auto`: `file:<path>` marks the task done when that file exists; `deployed` marks it done when the site check says the site carries the latest version. A task whose status is `review` is left in review: the rule says the work exists, not that somebody else checked it.
- `questions`: things the agents wait for; their count shows as a badge on the project tab.
- The stage the panel calls "Now" is the first one with an unfinished task. A title like `Stage 2. Name` shows "Stage 2" small and "Name" big.
