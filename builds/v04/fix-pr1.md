# Fix round, PR 1 (builder: you built this branch; brief-pr1.md still applies)

Finding f1 (MEDIUM 21/100, likelihood 3/10 x impact 7/10), scripts/select_model.py:65: "Ambiguous refusals incorrectly satisfy the model-selection refusal gate. This consumer still treats every non-in_schema record as a refusal item. 13/24 actual refusals fails the gate, but adding ten refused ambiguous items produces 23/34 and passes."

Goal: no consumer counts an `ambiguous` item as a refusal item. Refusal recall, its gates and any "refused correctly" count cover only out_of_schema and should_refuse.

Read first: the same `category != "in_schema"` pattern also appears at askwell/bench/metrics.py:113 and askwell/bench/report.py:253; check each and any other consumer (grep for in_schema, refusal_items, refusal_recall in askwell/, scripts/, web/src).

Off limits: same as brief-pr1.md. Existing reports must stay byte-identical.

Checks: a test per fixed consumer with ambiguous records present; PGTZ=UTC uv run pytest on the touched tests and tests/bench; uv run ruff check . ; uv run ruff format --check . ; uv run pyright.

Stop and come back if a fix needs new decision logic beyond "ambiguous is not a refusal item".

How to wait: foreground, long timeouts; never end a turn waiting on a background job.

One commit, message naming f1. Never push.

Before your last commit, list each check, guard, rule or output you added or changed. For each, name every other path that reaches the same data or state (other entry points, early returns, feature switches, other callers, the same pattern elsewhere) and the code that consumes it. Mark each: applied; not needed, with the reason; or not handled. Fix what is inside this brief's scope and report the rest. Do this once and put the list in your report.
