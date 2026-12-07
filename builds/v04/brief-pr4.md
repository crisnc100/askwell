# Builder brief: Askwell accuracy v0.4, PR 4 (share of a group's total; top N within each group)

Worktree: /Users/cortega/Documents/Projects/ledgerline/ledgerline-accuracy-v04, branch accuracy-v04 (main merged in at d7d24da; PRs 1-3 are on main). Read first: builds/v04/plan.md (this is PR 4), builds/v04/advisor-2.md (slot analysis), builds/v04/gate-pr3.md (how the second pass and its two-fill agreement performed), README's "Intents, validation and SQL" section (the second pass, slots and switches as they are now), docs/adr/ADR-008 and ADR-009. Commit at each meaningful step; never push, never open a PR, never run reviews or other models, never make live model calls (fake/replay model only; the orchestrator runs the live gate).

## The brand rule (a firm limit)
The AI understands the question and fills a typed form. It never writes SQL or code and never sees result rows. Every new capability is a typed, optional slot in the second-pass form (askwell/core/intent.py; the first-pass form in intent_v4.py and the interpret-v4 prompt stay frozen). Code owns the order of operations: pre-aggregate, group and metrics, window columns (the new slots), arithmetic on named metrics, filter/having, order, limit.

## Goal (what must be true when done)
1. **Share of a group's total.** A per-row value that is a metric divided by the same metric summed over a coarser group (or over all rows), e.g. "each customer's share of its segment's revenue", "each region's share of all completed jobs", "each technician's fraction of their team's hours". Returns a fraction (0-1); the existing as_percent convention decides percentage display only if the existing ratio rules already allow it. Divide by zero gives null. Behind its own switch (e.g. `share`), on by default, effective only through the second pass.
2. **Top N within each group.** Keep the first N rows per group by a metric or field, ordered, e.g. "the top 3 customers by revenue in each region", "each technician's most recent job", "the best-selling part in each category". Ties at the cutoff follow the existing tie rule (find how the top-N/limit path handles ties today, e.g. `tied_at_cutoff`, and apply the same behavior within each group: never an arbitrary pick among tied rows). Behind its own switch (e.g. `rank_within`), on by default, effective only through the second pass.
3. Both slots use window functions or equivalent SQL that gives identical answers on Postgres and SQLite, safe against fan-out, and compose with filters, metric arithmetic (calc) and keep-zero totals where it makes sense; refuse combinations you can't make safe.
4. **The second prompt** (interpret-second-v1 → bump to interpret-second-v2) describes the two new slots with one short example each on the made-up schema, plus a refusal example at each boundary. Also, a neutral fix: the gate showed the second pass grouping by an id without the entity's name (the made-up example groups agents by "id" because they have no name field). Give the made-up entities a name field and make the examples group and return by name where a name exists. Do not copy wording from any gold question (tests/test_no_tuning.py).
5. Plain-words descriptions (askwell/pipeline/describe.py, web/src/front.ts, web/src/trace.ts) cover the new slots.
6. With `second_pass` off, behavior is exactly today's; the committed replay report reproduces.

## Read first (what the orchestrator already knows)
- PR 3 added: Metric.related (keep-zero), agg "calc", ComputedPart; second-pass routing and `second_agree` (two fills must return the same rows and column count) in askwell/pipeline/service.py; REGISTRY_FEATURES in features.py (new switches that don't change registry generation must not be added to it; the test in tests/bench/test_registry_features.py checks that).
- Eval checkpoint keys list the second-pass switches and the second prompt version; bumping the version changes keys, which is intended.
- Seen questions you may study for shapes (never copy wording): evals/gold/holdout-v03.jsonl, misses in evals/reports/v04-pass2a-on.md and evals/triage/fieldservice.yaml.
- Repo gate ./verify.sh; use ./builds/v04/pr2-check.sh plus `PGTZ=UTC uv run pytest -q tests/core tests/workspace tests/test_no_tuning.py` and `PGTZ=UTC uv run python -m scripts.check_replay_report`. Postgres on localhost:56432; always PGTZ=UTC. Mark pinned hashes in tests with `# pragma: allowlist nextline secret` (CI's detect-secrets fails otherwise; run `git ls-files -z --cached --others --exclude-standard | xargs -0 uv run detect-secrets-hook --baseline .secrets.baseline` before your last commit). Never write the Spider difficulty word for "not easy" (h-a-r-d) or "harder" in builds/ or docs.

## Off limits
- interpret-v4 and intent_v4.py; evals/gold, evals/reports, evals/recordings, evals/triage; README.md and docs (a context pass follows); PRODUCT.md.
- No ordered step list, no free-text expressions, no SQL from the model.
- Never loosen an existing test; changes to existing tests go in their own test-only commits naming each changed assertion and what it still guards.

## Checks
The commands above. New tests: each slot validates, refuses what it should (hidden fields, unsafe fan-out, nesting it can't support), builds SQL that returns the same rows on Postgres and SQLite, handles ties within each group by the existing rule, divides by zero to null; one end-to-end test per slot through the fake model; the second-pass prompt version and keys.

## When to stop and come back
If a slot needs a rule this brief doesn't give (e.g. how ties should behave if the existing rule doesn't translate to groups), stop and propose it. New decision logic beyond these slots: propose it, don't build it.

## How to wait
Foreground, timeouts long enough to finish; never end a turn waiting on a background job.

## Report
Commits (sha + one line), tests run with results, switch names and defaults, the new prompt version, and the list below.

Before your last commit, list each check, guard, rule or output you added or changed. For each, name every other path that reaches the same data or state (other entry points, early returns, feature switches, other callers, the same pattern elsewhere) and the code that consumes it. Mark each: applied; not needed, with the reason; or not handled. Fix what is inside this brief's scope and report the rest. Do this once and put the list in your report.
