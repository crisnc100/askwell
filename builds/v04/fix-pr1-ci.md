# CI fix, PR 1 (you built this branch; brief-pr1.md still applies)

On GitHub (PR #21), `tests/bench/test_v04_scoring.py::test_legacy_replay_report_is_byte_identical` failed in the pull_request run and passed in the push run of the same commit 785907e. The diff: the oneshot row came out 35/43 right instead of the committed 34/43 (exec. accuracy 81.4% vs 79.1%). verify.sh's own replay step (scripts/check_replay_report.py, run outside pytest) is the gate that already checks the committed report reproduces.

Goal: no flaky test on this branch, and the byte-identical guarantee still checked.
- First find why the oneshot result can differ inside pytest (likely: other tests change the seeded database or session state, a query without a full ORDER BY, or test order). Report the cause with evidence.
- If the test can be made deterministic with a real fix to the test setup, do that. If the only cause is shared database state that verify.sh's replay step does not suffer from, remove this test (it is new on this branch) and rely on that step; say so in the commit message.
- Never loosen the comparison.

Checks: run the test file and tests/bench at least twice with PGTZ=UTC, and once with `-p randomly` style reordering if the plugin exists (otherwise run the test file alone and the whole tests/ dir). uv run ruff check . ; uv run ruff format --check . ; uv run pyright.

Stop and come back if the cause is in non-test code (a real nondeterminism in the oneshot replay).
How to wait: foreground with long timeouts.
One commit. Never push.

Before your last commit, list each check, guard, rule or output you added or changed. For each, name every other path that reaches the same data or state (other entry points, early returns, feature switches, other callers, the same pattern elsewhere) and the code that consumes it. Mark each: applied; not needed, with the reason; or not handled. Fix what is inside this brief's scope and report the rest. Do this once and put the list in your report.

## Orchestrator's answer (after your report: fs-019's recorded one-shot query ties North/South at 90 and the planner's pick depends on whether table statistics exist)
Goal: a freshly seeded database gives the same planner statistics every time, so the replay is stable on CI and locally, and the committed report (35/43) reproduces.
Suggestion: the seed step runs ANALYZE on the seeded tables at its end (every path that seeds fieldservice for the gate or tests: `askwell seed`, the pg_seeded fixture or whatever it calls). Keep the pytest assertion. Add a test that a fresh seed followed by the replay gives the committed report, or that the seed leaves statistics in place (pg_stat_user_tables / pg_class.reltuples), whichever is reliable. Don't change the recorded query or the committed report.
This is an approved change to non-test code. Say before building if you see a problem with it.
