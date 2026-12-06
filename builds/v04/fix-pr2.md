# Fix round, PR 2 (you built this branch; brief-pr2.md still applies, including its Committing section and checks)

Fix each finding below. The orchestrator already handled f1 (recordings) in 89f8167; do not touch evals/recordings.

s1 HIGH 21/100 (likelihood 3/10 x impact 7/10), askwell/pipeline/service.py:169: "With `agree` enabled, a public ask can monopolize server CPU after both SQL queries finish. The comparison tries up to 5,000 column orders. For each order, unordered results can require pairwise matching across as many as 1,000 rows." 
Goal: deciding whether the two fills agree costs at most about linear-log work in the rows, with no column-permutation search.
Suggestion (say before building if you see a problem): agreement means exactly equal results: the same column count, and the same rows as a multiset after normalizing each value the way compare.py already normalizes values (for ordered plans, the same rows in the same order). Anything else is disagreement. This is a stricter version of the existing comparison, not a new rule; do not add a work budget or timer. Leave askwell/bench/compare.py's scorer behaviour untouched (the eval needs its permutation-tolerant matching against gold).

f2 MEDIUM 35/100 (likelihood 5/10 x impact 7/10), askwell/core/features.py:35: "Excluding agree from DEFAULT makes default settings unequal to ALL. Consequently, askwell/bench/spider.py:64 skips its committed registry hash check on every default Spider evaluation."
Goal: the Spider registry hash check runs whenever the features that affect registry generation are all on, whatever `agree` is. Check every other place that compares a feature set to ALL or FEATURES (grep) and apply the same rule where `agree` does not change what that code checks.

f3 MEDIUM 21/100 (likelihood 3/10 x impact 7/10), web/src/main.ts:761: "Choice saves run concurrently while the displayed selection changes immediately. If a user switches choices before the first save finishes, the earlier request can update ask_log last, recording a different intent, SQL and choice from the displayed answer."
Goal: the ask log always ends up recording the choice the user sees last. Suggestion: serialize saves on the client (one in flight; the latest pending pick sent when it finishes), plus a Playwright test that delays the first save.

Tests for each fix. Run ./builds/v04/pr2-check.sh and PGTZ=UTC uv run python -m scripts.check_replay_report. One commit per finding, message naming its id. Never push.

Stop and come back if any fix needs new decision logic beyond these goals.

Before your last commit, list each check, guard, rule or output you added or changed. For each, name every other path that reaches the same data or state (other entry points, early returns, feature switches, other callers, the same pattern elsewhere) and the code that consumes it. Mark each: applied; not needed, with the reason; or not handled. Fix what is inside this brief's scope and report the rest. Do this once and put the list in your report.

## Round 2 (orchestrator, after your report)
1. f2: keep the check's old meaning exactly. Before this branch it ran when every feature was on. Define the set it needs as every feature except `agree` (FEATURES - {"agree"}), not a hand-picked list, so a future registry feature can't silently skip it. Adjust your test.
2. The results page: web/e2e/results.spec.ts fails on the committed evals/reports/v04-agree-on.json because web/src/results.ts drops `clarified` misses (visibleMisses). Goal: the page lists every miss in the report, clarified ones included, labelled in plain words ("asked which meaning you wanted" or similar) so a reader sees them. Do not change results.spec.ts.
Same checks (./builds/v04/pr2-check.sh must pass fully), one commit each, never push.
