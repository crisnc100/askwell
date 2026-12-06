# Builder brief: Askwell accuracy v0.4, PR 1 (setup)

Worktree: /Users/cortega/Documents/Projects/ledgerline/ledgerline-accuracy-v04, branch accuracy-v04 (off main 1d726fa). Read builds/v04/plan.md first; this is its PR 1. Commit on this branch; never push, never open a PR, never run reviews or other models.

## Goal (what must be true when done)
1. The gold format and scorer understand two new things, so a later held-out set can measure them honestly:
   - an `ambiguous` gold category: a question with 2–3 valid readings, each with its own `gold_sql` and `ordered`, and a one-line description of the reading. Its top-level `gold_sql` is null.
   - a `clarified` outcome: Askwell asked the user to pick between readings instead of answering. A clarified record carries the candidate readings' result rows (or enough to compare them with gold), so the scorer can judge whether the question offered the right readings.
2. Scoring rules (decided by Cristian; implement exactly):
   - in_schema item: `clarified` is neither right nor answered (like a refusal for accuracy and the wrong-rate), and gets its own reported rate ("asked instead of answering").
   - out_of_schema / should_refuse item: `clarified` is a miss (not a correct refusal).
   - ambiguous item, reported on its own row, never mixed into the 96-question accuracy: "asked well" when it clarified and every gold reading matches one offered candidate; "answered without asking" when it answered and the rows match any one gold reading (this is NOT wrong); "wrong" when it answered and matches no reading (this counts toward the wrong-among-answered rate for the ambiguous row); "refused" otherwise.
   - Every existing number for existing reports must come out byte-identical: existing reports contain no clarified or ambiguous rows. The committed replay report must still reproduce (./verify.sh's replay step).
3. `scripts/check_holdout.py` treats `holdout-v03.jsonl` as seen (add to SEEN) and validates ambiguous items: each reading's gold_sql runs read-only and returns non-empty, deterministic rows; the readings of one item return different rows from each other; the same tie and row-cap rules as in_schema. Its default counts gain the ambiguous category (10), and it accepts a file name other than holdout-v03 (the new set will be `holdout-v04.jsonl`, ids `h4-001`…).
4. Unordered gold answers must stay at or under the 1,000-row cap (the h3-065 lesson): check_holdout flags an item whose unordered result exceeds it.
5. A writer brief for the new blind set at `builds/v04/holdout-writer-brief.md`, adapted from `builds/v03/holdout-writer-brief.md`: same procedure, same table-use rules, same 96 in_schema (about 36 easy / 33 medium / 27 difficult) + 12 out_of_schema + 12 should_refuse, plus 10 `ambiguous` items, with the item format for them. Ids `h4-001`…, file `holdout-v04.jsonl`. Ask for realistic questions a real manager would ask, difficult ones included. Add the row-cap rule. It must NOT mention Askwell, intents, grammar, slots, refusal behaviour of any tool, or anything about what software can express; the writer sees only the brief and a read-only database. Say what makes a question ambiguous (two or more reasonable business readings that give different answers, e.g. "revenue" with or without void invoices, "last quarter" by created or completed date) and that the other 120 must not be ambiguous.
6. The generated report schema (`evals/report.schema.json` via `uv run python -m askwell.bench.report_schema --write`) and anything that reads the report (the results page under web/) accept the new fields without breaking; show nothing new on the page yet.

## Read first (what the orchestrator already knows)
- Gold format: askwell/gold.py (Category literal, `_category_shape` validator). Scorer: askwell/bench/metrics.py (`Outcome` literal, `summarise`, `_right_by_question`). Report schema generator: askwell/bench/report_schema.py; a test checks every committed report against the schema.
- Frozen gold files are pinned by evals/gold/MANIFEST.json and tests/test_gold_manifest.py. Do not change any frozen file. Do not add holdout-v04 or a pending hash; the orchestrator does that after the blind writer runs.
- The repo gate is `./verify.sh` (ruff, ruff format, pyright strict on askwell/core and askwell/workspace, detect-secrets, pytest with zero skips and branch coverage floors, replay, web build and Playwright). Run targeted pytest for what you touch, plus `uv run ruff check`, `uv run ruff format --check`, `uv run pyright`. Tests need Postgres: export PGTZ=UTC (local Postgres runs in New York time and breaks replays otherwise). The full ./verify.sh runs at close, not by you.
- Fake keys or hashes in tests need `# pragma: allowlist secret`.
- Comments: only what the code can't say (why, constraint, trap). No narration or process notes.

## Off limits
- askwell/pipeline/*, askwell/core/* (intent, validate, sqlbuild): no pipeline or grammar change in this PR; the clarify behaviour itself is PR 2.
- Any frozen gold file, MANIFEST.json, evals/reports/* committed reports (except a regenerated schema), README.md.
- Do not loosen any existing test. If an existing test must change, put that in its own commit touching test files only, with a message naming each changed assertion and what it still guards.

## Checks to run
- `PGTZ=UTC uv run pytest -q tests/<the files you touched or added>` plus tests for gold, metrics, report schema, check_holdout and the manifest.
- `uv run ruff check . && uv run ruff format --check . && uv run pyright`.
- New tests: each scoring rule above (in_schema clarified, refusal-item clarified, the four ambiguous outcomes), the byte-identical rule on a committed report, check_holdout's v03-as-seen overlap, ambiguous-item checks and row cap.

## When to stop and come back
If any scoring rule above is ambiguous in a way that changes a number, or the report/results-page shape forces a choice the plan doesn't cover, stop and report the question instead of choosing. New decision logic beyond the rules written here: propose it, don't build it.

## How to wait
Run tests and long commands in the foreground with a timeout long enough to finish. Never end a turn waiting on a background job.

## Report
Commits (sha + one line each), tests run with their results, and the list below.

Before your last commit, list each check, guard, rule or output you added or changed. For each, name every other path that reaches the same data or state (other entry points, early returns, feature switches, other callers, the same pattern elsewhere) and the code that consumes it. Mark each: applied; not needed, with the reason; or not handled. Fix what is inside this brief's scope and report the rest. Do this once and put the list in your report.

## Answers to the builder's questions (orchestrator, 2026-12-05)
1. "Asked well" needs a one-to-one match: each gold reading must match a different offered candidate. One candidate whose extra columns happen to match two gold readings counts for only one of them.
2. An in-schema `clarified` is not a refusal: it does not count toward the false-refusal rate, and it is not attempted for coverage. It appears only in its own "asked instead of answering" rate. Execution accuracy's denominator stays all in_schema items, so a clarified item is simply not right.
