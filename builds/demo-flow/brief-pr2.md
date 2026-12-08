# Builder brief: Askwell demo PR 2 — "What the AI can see"

Worktree: /Users/cortega/Documents/Projects/ledgerline/ledgerline-demo-flow, branch demo-see (stacked on demo-flow, PR #27, the flow replay). Read first: builds/demo-flow/plan.md (Outcome 2, Design, and the "Security review" section, which is binding), builds/demo-flow/advisor-security.md (the review with file:line evidence), PRODUCT.md, web/src/front.ts, web/src/flow.ts, web/src/demo-schema.json, askwell/api.py (/ask), askwell/pipeline/service.py (AskTarget, ask_target), askwell/core/registry.py, the workspace field-hiding code under askwell/workspace/, askwell/workspace/limits.py. Commit at each step; never push, never open a PR, never run reviews or other models, never make live model calls.

## Goal (what must be true when done)
1. On the front page, a visitor opens a "What the AI can see" panel listing the demo database's tables and fields, switches tables and fields off and on, and asks. A question about hidden data gets an honest refusal; a question about visible data is answered. Show/hide only: nothing can be added, renamed or described, and no visitor-written text reaches the model besides the question. The choice lives in the browser and is sent with each ask; nothing is stored on the server. ID and link columns are shown locked ("used by code to connect tables") and go off only with their table. The panel says a table that is on with every field hidden can still answer row counts. Clear, visual, plain words (Cristian likes visuals; the audience is technical and non-technical alike).
2. The server enforces it, per the security review: /ask takes an optional hidden list for the demo schema; AskRequest bounds it (length about 64, item length, slug pattern) and rejects duplicates, unknown names, locked key/link fields and already-hidden fields with a 422 before any model call. A small pure function builds a new reduced registry per request (never workspace.fields.apply; never mutate or cache the shared registry): it clears categorical/allowed values/aliases on hidden fields, drops a table's label when its label field is hidden, and removes a hidden table with every relationship touching it. It is applied at one seam: an AskTarget with the reduced registry through the existing ask_target, so prompt, validator, retries, second pass, both agreement fills and clarification options all use it.
3. The applied hidden list is written to the audit row and echoed in the response. The flow replay (PR #27) shows the server's echoed list in its brief step ("the AI was not shown: …") — only when the answer carries it.
4. The recorded answer shipped in the page is cleared or marked as not matching once any switch is off.
5. With nothing hidden, /ask behaves exactly as today (same prompt bytes, same answers).

## Off limits
The accuracy work (prompts' content, intent forms, validator rules, SQL builder); /try workspace behavior; PRODUCT.md, DESIGN.md; README/docs (a context pass follows). No new spend controls, no new registry endpoint (use web/src/demo-schema.json), no server logic against recordings (the review explains why). Never loosen an existing test; any change to an existing test goes in its own test-only commit naming each changed assertion and what it still guards.

## Checks
- Python: `uv run ruff check . && uv run ruff format --check . && uv run pyright`, `PGTZ=UTC uv run pytest -q tests` (Postgres on localhost:56432 is running; set PGTZ=UTC).
- Web: `cd web && npm run build && npx playwright test`.
- New tests, at least the review's three: no bleed between visitors (a plain ask's system message is byte-identical after a hidden ask); for each non-key field hidden, an intent naming it in every slot fails validation and its column appears in no built SQL; for each table hidden, its name appears nowhere in the prompt or SQL. Plus the 422 cases, the audit/echo, the panel (switching, locked keys, the cleared recorded answer), and the replay line.
- Before your last commit: `git ls-files -z --cached --others --exclude-standard | xargs -0 uv run detect-secrets-hook --baseline .secrets.baseline`.

## Design
Use the /impeccable skill for the panel, in the existing design language. Save desktop and mobile screenshots under builds/demo-flow/screenshots/ (panel-*.png).

## When to stop and come back
If any rule here needs new decision logic beyond the security review's list (a new guard or matcher), stop and propose it.

## How to wait
Run tests and long commands in the foreground with a timeout long enough to finish; never end a turn waiting on a background job.

## Report
Commits (sha + one line), tests run with results, screenshot paths, and the list below.

Before your last commit, list each check, guard, rule or output you added or changed. For each, name every other path that reaches the same data or state (other entry points, early returns, feature switches, other callers, the same pattern elsewhere) and the code that consumes it. Mark each: applied; not needed, with the reason; or not handled. Fix what is inside this brief's scope and report the rest. Do this once and put the list in your report.
