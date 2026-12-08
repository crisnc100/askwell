# Builder brief: Askwell accuracy v0.4, PR 6 (record why the second pass did not answer)

Worktree: /Users/cortega/Documents/Projects/ledgerline/ledgerline-accuracy-v04, branch accuracy-v04 (main merged in; PRs 1-5 are on main). Read first: builds/v04/plan.md (its "Checkpoint" section is this PR), builds/v04/advisor-3.md (why), builds/v04/gate-pr5.md. Commit at each step; never push, never open a PR, never run reviews or other models, never make live model calls.

## Goal (what must be true when done)
1. For every ask that went to the second pass and did not answer, the eval record says why, as one of a small fixed set: the model refused (both fills unanswerable, or one), a fill failed validation (with its issue codes), the two fills disagreed, the query errored, or the budget stopped it. Today askwell/bench/systems.py:113-114 collapses all of these to "refused"; the service already knows the reason (askwell/pipeline/service.py around :753-757 and :799).
2. The eval report shows these reasons: per run, a count of second-pass non-answers by reason, and per missed question the reason next to the first pass's refusal text (which today is the only text shown and misleads readers into thinking the second pass said it).
3. No change to what Askwell answers, refuses or asks: same intents, same SQL, same results, same audit rows. With `second_pass` off, the committed replay report reproduces byte for byte (`scripts.check_replay_report`). Reports rebuilt from old runs that lack the new field still render (show the reason as unknown).

## Read first (what the orchestrator knows)
- The two-fill agreement rule and its fix a076998 (rows compared in order only when both fills sort); `second_agree`; SECOND_PASS_SLOTS in askwell/core/features.py.
- Report building and the results page read evals/reports/*.json; web/e2e/results.spec.ts and tests/bench check reports and their privacy (no gold SQL or row values leak; never write the Spider difficulty word h-a-r-d or "harder").
- Results page triage rule: a report's first miss must be mentioned in evals/triage (tests). Don't touch evals/triage, evals/gold, evals/recordings, or the committed reports in evals/reports (the orchestrator regenerates reports after the gate).
- Checks: ./builds/v04/pr2-check.sh; `PGTZ=UTC uv run pytest -q tests/core tests/workspace tests/test_no_tuning.py tests/bench`; `PGTZ=UTC uv run python -m scripts.check_replay_report`; before your last commit `git ls-files -z --cached --others --exclude-standard | xargs -0 uv run detect-secrets-hook --baseline .secrets.baseline`. Postgres on localhost:56432; always PGTZ=UTC.

## Off limits
Prompts, intent forms, validator, SQL builder, the agreement rule; README/docs (a context pass follows); PRODUCT.md. Never loosen an existing test; changes to an existing test go in their own test-only commit naming each changed assertion and what it still guards.

## Checks
The commands above, plus new tests: each reason is recorded for a fake-model second pass that ends that way; the report counts them; an old run without the field still builds a report.

## When to stop and come back
If recording a reason needs a change to what the service returns to the API or UI (beyond the eval detail), stop and propose it.

## How to wait
Run tests and long commands in the foreground with a timeout long enough to finish; never end a turn waiting on a background job.

## Report
Commits (sha + one line), tests run and results, the reason names, and the list below.

Before your last commit, list each check, guard, rule or output you added or changed. For each, name every other path that reaches the same data or state (other entry points, early returns, feature switches, other callers, the same pattern elsewhere) and the code that consumes it. Mark each: applied; not needed, with the reason; or not handled. Fix what is inside this brief's scope and report the rest. Do this once and put the list in your report.
