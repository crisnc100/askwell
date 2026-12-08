# Builder brief: Askwell demo PR 1 — "See the flow in action"

Worktree: /Users/cortega/Documents/Projects/ledgerline/ledgerline-demo-flow, branch demo-flow (off main 0f9ae82). Read first: builds/demo-flow/plan.md (this is PR 1), PRODUCT.md (voice and brand), README "Try it" and "Your data", web/src/front.ts (the front page that asks the demo database), web/src/trace.ts (plain-words descriptions of an intent), web/src/main.ts (the /try pages), web/src/api.ts (the Answer type), web/src/*.css and tokens.css (the existing design language). Commit at each step; never push, never open a PR, never run reviews or other models, never make live model calls.

## Goal (what must be true when done)
1. Wherever the demo shows an answer to a live or recorded ask on the front page (and the /try ask page, if it shares the component cheaply), a "See the flow in action" control opens a view that replays the real steps of that ask, in order, slowly:
   question → the AI reads it and fills the form (show the intent as filled, readable, plus the trace.ts plain-words line) → code checks the form against the registry (pass, or the issues and the retry) → the second try, only when it ran (its fills and whether they agreed) → code builds the SQL from the form (the SQL) → the read-only query runs (row count, the rows or the first few) → the answer, or the refusal with its reason.
   Every value shown comes from the answer the API already returned; nothing is invented or fixed per question in the code. If a field the view needs is missing from the API response, stop and report which (see below).
2. Each step card names the part of the system that did it, in plain words plus the source path (e.g. "Validator · askwell/core/validate.py"), linking to that file on GitHub (repo crisnc100/askwell, main).
3. Pacing: steps appear one after another at a readable pace with play/pause, step forward, and "show all". It says plainly that this replays what just happened. Respects prefers-reduced-motion (no animation, all steps shown). Keyboard and screen-reader usable.
4. The brand line is visible in the view: the AI only fills the form; code checks it, builds the SQL and runs it; the AI never sees the rows. Make that visible in the design itself (e.g. which steps are "AI" and which are "code").
5. The current answer view is unchanged apart from the added control.

## Design
Use the /impeccable skill to design it within the existing design language (tokens.css); this is the main visual part of the task. Clean, calm, readable; not a dashboard.

## Off limits
API and Python code (no backend change in this PR); the accuracy work; PRODUCT.md; README/docs (a context pass follows). Never loosen an existing test; any change to one goes in its own test-only commit naming each changed assertion.

## Checks
`cd web && npm run build`; new Playwright tests (web/e2e/) for: the control opens the view, steps play in order, pause/step/show-all, reduced motion shows all, a refusal ask and a second-pass ask render their steps, links point to the right files; then the existing `npx playwright test`. Also `./builds/v04/pr2-check.sh` does not exist on this branch: run `uv run pytest -q tests/test_docs.py` and the web build + Playwright suite. Use recorded answers (web/src/recorded-answer.json and fixtures) — no live calls.

## When to stop and come back
If the view needs data the API doesn't return, or a backend change, stop and propose it.

## How to wait
Run tests and long commands in the foreground with a timeout long enough to finish; never end a turn waiting on a background job.

## Report
Commits (sha + one line), tests run and results, screenshots' paths of the view (desktop and mobile width) saved under builds/demo-flow/, and the list below.

Before your last commit, list each check, guard, rule or output you added or changed. For each, name every other path that reaches the same data or state (other entry points, early returns, feature switches, other callers, the same pattern elsewhere) and the code that consumes it. Mark each: applied; not needed, with the reason; or not handled. Fix what is inside this brief's scope and report the rest. Do this once and put the list in your report.
