# Rules to paste into your project's AGENTS.md / CLAUDE.md

These are the rules our agents worked by. They keep several agents busy without waiting for the human, and keep the panel honest.

- The task queue is `docs/progress.json` (format: see the panel's docs/progress-format.md). Your tasks have your name in `owner`.
- Before you start a task, set it to `doing`. When it is finished and tested, commit, set it to `done`, and take the next one at once: the first of your tasks in `todo` whose `needs` are all `done`. Do not wait for confirmation.
- If the project asks for review (`"require_review": true` in the panel's `projects.json`): do not close your own task. When it is finished and tested, commit, set it to `review` and name the agent who should check it in `reviewer`; then take your next task. A task you were named to review: read the change, run the tests, and either set it to `done` with your name in `reviewed_by`, or set it back to `doing` and say what is wrong in `questions`. Never put your own name in `reviewed_by` of your own task.
- A question that does not block you: add it to `questions`, pick a sensible default, write the default there too, and go on. A question that blocks: set the task to `blocked` and take the next task.
- No tasks left: write a short summary in `docs/handoff-<your name>.md` and stop; the coordinator will give you new ones.
- Commit every finished part right away with a clear message (what and why). Only your own files, no secrets.
- Work in your own files. If you need a change in a shared file, write it into `questions`.
