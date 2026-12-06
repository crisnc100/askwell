# Builder brief: Askwell accuracy v0.4, PR 2 (two attempts must agree; ask when they don't)

Worktree: /Users/cortega/Documents/Projects/ledgerline/ledgerline-accuracy-v04, branch accuracy-v04 (main merged in at 6aa2a01; PR 1 is on main). Read builds/v04/plan.md (this is PR 2) and evals/gold/README.md's Scoring section first. Commit on this branch; never push, never open a PR, never run reviews, other models, or live model calls (no API keys; use the repo's fake/replay model only).

## Goal (what must be true when done)
1. Behind a new feature switch `agree` (askwell/core/features.py; on by default only if the committed replay reports still reproduce byte for byte with it on; otherwise off by default and the orchestrator turns it on after the live gate): Askwell fills the intent twice, independently and in parallel, for each question.
   - Both fills validate and produce the same validated plan, or produce plans whose executed rows are identical (compare in code with the existing row comparator, same row cap): answer as today, once.
   - Both validate but the rows differ: do not answer. Return a clarification: "Which did you mean?" with both readings, each described in plain words by code (reuse whatever already renders an intent for people, e.g. the trace/explain text) and each with its own result kept server-side or in the response so the user's pick shows that reading's answer without another model call.
   - One fill refuses or fails validation after its retry and the other validates: refuse, with the refusing fill's reason (the safe choice; it costs a few right answers and is measured by the gate).
   - Both refuse: refuse as today.
   - The model never sees result rows (the brand rule: the AI fills a form; it never writes SQL and never reads the data). Only code compares rows.
2. The try page (web/) shows a clarification as two plain choices; picking one shows that reading's answer and records the pick in the ask log. Keep it visually consistent with the existing page (tokens.css, try.css); no new design language.
3. The eval path: `askwell eval` records a clarification as outcome `clarified` with each reading's rows as `clarification_rows`, which PR 1's scorer already consumes. Cost per question counts both fills.
4. Replay: recordings distinguish the two fills of one question (e.g. a fill index in the recording key) so replay is deterministic. Every committed report in evals/reports/ still reproduces exactly (`uv run python -m scripts.check_replay_report` and the report tests), with the switch as each report recorded it.
5. Docs are not your job (a context pass runs later); comments only where the code can't say why.

## Read first (what the orchestrator already knows)
- Pipeline: askwell/pipeline/graph.py (interpret -> validate -> one retry -> execute -> present), askwell/pipeline/service.py (the ask entry point), askwell/pipeline/prompt.py. Do not change the prompt text: recordings are keyed on it and the live gate compares against interpret-v4.
- Feature switches: askwell/core/features.py; config `features_off` in askwell/config.py. The eval and reports record which features ran.
- Row comparison: askwell/bench/compare.py (`results_match`); it accepts extra columns, which matters for "same rows": two plans agree only if each matches the other (both directions) — say so in a test.
- Scorer: askwell/bench/run.py `score(..., clarification_rows=...)`; metrics already handle `clarified`.
- The repo gate is ./verify.sh (ruff, format, pyright strict on askwell/core and askwell/workspace, detect-secrets, pytest zero skips with branch coverage floors, replay check, web build and Playwright with a fake model). Tests need Postgres; it runs on localhost:56432. PGTZ=UTC always.
- Fake keys/hashes in tests need `# pragma: allowlist secret`. Never write the Spider surface word "h-a-r-d" in builds/ files (a privacy scan rejects it).
- The kill switch and the $ budget guard in the gateway must count both fills.

## Off limits
- askwell/core/intent.py, validate.py, sqlbuild.py: no grammar change in this PR.
- The prompt text, evals/gold/*, committed evals/reports/* and evals/runs/* recordings, README.md, PRODUCT.md.
- Never loosen an existing test. If an existing test must change, put it in its own commit touching test files only, with a message naming each changed assertion and the behavior it still guards.

## Checks to run
`./builds/v04/pr2-check.sh` (lint, format, pyright, the pipeline/bench/e2e/cli/gateway tests, web build and Playwright), plus `PGTZ=UTC uv run python -m scripts.check_replay_report`. New tests for every rule in Goal 1 (agree, disagree -> clarify, one refuses -> refuse, both refuse, agreement in both directions, the model never receives rows), the budget counting both fills, replay keys per fill, the try page's clarification and pick (Playwright, fake model), and the eval recording `clarified` with rows.

## When to stop and come back
- If turning the switch on by default breaks a committed report's replay, leave it off by default and say so.
- If a rule above is ambiguous in a way that changes what users see or a score, stop and ask.
- New decision logic beyond these rules (a new guard, matcher or rule): propose it, don't build it.

## How to wait
Run tests and long commands in the foreground with a timeout long enough to finish. Never end a turn waiting on a background job.

## Committing
Write each commit message to builds/v04/commit-msg.txt, then run `git add -A` and `git commit -F builds/v04/commit-msg.txt`. Commit at the end of each meaningful step. Delete commit-msg.txt contents are fine to leave; it is overwritten each time.

## Report
Commits (sha + one line), tests run with results, whether `agree` is on by default and why, and the list below.

Before your last commit, list each check, guard, rule or output you added or changed. For each, name every other path that reaches the same data or state (other entry points, early returns, feature switches, other callers, the same pattern elsewhere) and the code that consumes it. Mark each: applied; not needed, with the reason; or not handled. Fix what is inside this brief's scope and report the rest. Do this once and put the list in your report.
