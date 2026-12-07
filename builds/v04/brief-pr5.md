# Builder brief: Askwell accuracy v0.4, PR 5 (median and percentiles by group; grouping on top of a two-step summary)

Worktree: /Users/cortega/Documents/Projects/ledgerline/ledgerline-accuracy-v04, branch accuracy-v04 (main merged in at 6ff3d3c; PRs 1-4 are on main). Read first: builds/v04/plan.md (this is PR 5), builds/v04/advisor-2.md (slot analysis), builds/v04/gate-pr4.md, docs/adr/ADR-009-two-step-median.md (how `per` and median work, and what it left out of scope), README's "Intents, validation and SQL" section (second pass, its slots and switches as they are now). Stay inside the boundaries below; stop when the goals and checks are met. Commit at each meaningful step; never push, never open a PR, never run reviews or other models, never make live model calls (fake/replay model only; the orchestrator runs the live gate).

## The brand rule (a firm limit)
The AI understands the question and fills a typed form. It never writes SQL or code and never sees result rows. New capabilities are typed, optional slots in the second-pass form (askwell/core/intent.py). The first-pass form (intent_v4.py) and the interpret-v4 prompt stay frozen. Code owns the order of operations.

## Goal (what must be true when done)
1. **Median and percentiles by group.** A grouped summary (or a date series, if it falls out naturally) can carry a median or a percentile metric per group: "median invoice amount by region", "the 90th percentile of job duration per technician", "the 25th and 75th percentile of order value by segment". Percentile is one typed metric with a fixed percentile parameter between 0 and 100 exclusive. It uses one deterministic definition that gives identical answers on Postgres and SQLite: choose the nearest-rank or linear-interpolation rule that matches what Postgres's `percentile_cont` returns, build it by hand on both engines as median already is, and state the rule in a docstring. Median stays the existing definition, with `percentile 50` returning exactly what median returns; write a test for that. Behind a switch, e.g. `grouped_stats`, on by default and reachable only through the second pass.
2. **Grouping on top of a two-step summary.** A `per` stage followed by outer grouping: "average number of jobs per site, by region", "median order value per customer segment", where orders are first summed from their lines. The outer metrics are the ones ADR-009 allows (count of groups, sum/avg/min/max/median of a per-metric), plus percentile from goal 1. The outer group fields must be fixed on each per-group, such as a field of the entity the per groups by. Refuse grouping by something that varies inside a per-group, because it would split or double-count groups. Behind a switch, e.g. `per_group`, on by default and reachable only through the second pass.
3. Both work with filters and date ranges as today, with blank group keys excluded as ADR-009 says, and they are safe against fan-out. They refuse what they can't make safe: nested `per`, ordering or a limit on the inner stage, or a percentile of a percentile.
4. **The second prompt** moves to interpret-second-v3, with one short example per new capability on the made-up schema and one refusal at each boundary. Do not copy wording from any gold question (tests/test_no_tuning.py).
5. Plain-words descriptions cover the new capabilities: askwell/pipeline/describe.py, web/src/front.ts, web/src/trace.ts.
6. With `second_pass` off, behavior is exactly today's, and the committed replay report reproduces.

## Read first (what the orchestrator already knows)
- PR 3 and PR 4 added keep-zero related totals, calc, three-field computed values, share and rank_within, second-pass routing with two-fill agreement (`second_agree`), SECOND_PASS_SLOTS and REGISTRY_FEATURES in features.py, and binary-collation tie-breaks for keyless tables. New switches go in SECOND_PASS_SLOTS, not REGISTRY_FEATURES; tests/bench/test_registry_features.py checks this.
- The median builder and the per CTE are in askwell/core/sqlbuild.py (`_median`, the per stage), and the per checks are in askwell/core/validate.py (`per_misuse` refuses outer grouping today).
- You may study seen questions for their shapes but never copy their wording: evals/gold/holdout-v03.jsonl, the misses in evals/reports/v04-pr4-on.md, and evals/triage/fieldservice.yaml.
- Checks: ./builds/v04/pr2-check.sh; `PGTZ=UTC uv run pytest -q tests/core tests/workspace tests/test_no_tuning.py`; `PGTZ=UTC uv run python -m scripts.check_replay_report`; and before your last commit `git ls-files -z --cached --others --exclude-standard | xargs -0 uv run detect-secrets-hook --baseline .secrets.baseline`. Mark any pinned hash in a test with `# pragma: allowlist nextline secret`. Postgres runs on localhost:56432; always set PGTZ=UTC. Never write the Spider difficulty word for "not easy" (h-a-r-d) or "harder" in builds/ or docs.

## Off limits
- interpret-v4 and intent_v4.py; evals/gold, evals/reports, evals/recordings, evals/triage; README.md and docs (a context pass follows); PRODUCT.md.
- No ordered step list, no free-text expressions, no SQL from the model.
- Never loosen an existing test. Any change to an existing test goes in its own test-only commit that names each changed assertion and what it still guards.
- Do not refactor code outside what these two capabilities need.

## Checks
Run the commands above. New tests:
- each capability validates and refuses what it should;
- it builds SQL that returns the same rows on Postgres and SQLite, including empty groups, one-row groups, nulls and even counts;
- percentile 50 equals median;
- one end-to-end test per capability through the fake model, with two agreeing fills;
- the second-prompt version and the checkpoint keys.

## When to stop and come back
If the percentile definition can't be made identical on both engines, or outer grouping needs a rule this brief doesn't give, stop and propose it. Any new decision logic beyond these capabilities: propose it, don't build it.

## How to wait
Run tests and long commands in the foreground, with a timeout long enough to finish. Never end a turn waiting on a background job.

## Report
Commits (sha and one line each), the tests run with their results, the switch names and defaults, the new prompt version, the percentile rule you chose, and the list below.

Before your last commit, list each check, guard, rule or output you added or changed. For each, name every other path that reaches the same data or state (other entry points, early returns, feature switches, other callers, the same pattern elsewhere) and the code that consumes it. Mark each: applied; not needed, with the reason; or not handled. Fix what is inside this brief's scope and report the rest. Do this once and put the list in your report.
