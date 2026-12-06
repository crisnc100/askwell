# Builder brief: Askwell accuracy v0.4, PR 3 (second pass + keep-zero, metric arithmetic, three-field computed value)

Worktree: /Users/cortega/Documents/Projects/ledgerline/ledgerline-accuracy-v04, branch accuracy-v04 (main merged in at d4ae046; PRs 1 and 2 are on main). Read first: builds/v04/plan.md (this is PR 3; "Design" items 1, 3, 4), builds/v04/advisor-2.md (the slot analysis and reliability advice), builds/v04/gate-pr2.md (why two-fill agreement is off), docs/adr/ADR-001, ADR-007, ADR-008 and ADR-009 (how earlier grammar features were added, gated and switched), README's "Intents, validation and SQL". Commit on this branch at each meaningful step; never push, never open a PR, never run reviews or other models, never make live model calls (fake/replay model only; the orchestrator runs the live gate).

## The brand rule (a firm limit)
The AI understands the question and fills a typed form. It never writes SQL or code and never sees result rows. Code validates the form against the registry and builds parameterized read-only SQL. Every new capability below is a typed, optional slot in the form whose order of operations code decides (fixed order: pre-aggregate (per / keep-zero), group and metrics, arithmetic on named metrics, filter/having, order, limit). Not an ordered list of steps the model chooses.

## Goal (what must be true when done)
1. **Second pass, routed on refusal.** interpret-v4 (askwell/pipeline/prompt.py, PROMPT_VERSION) stays the first pass, byte-for-byte unchanged. Only when the first pass ends in a refusal (after its retry) does Askwell make a second interpret call with a new prompt version that describes the extended form (the new slots below plus everything v4 has). The second pass gets more output tokens than the current 1,024 (config, e.g. 2,048). If the second pass validates, Askwell answers with it; if it refuses or fails validation after its own retry, Askwell refuses with the first pass's reason. The whole route is behind a new feature switch (e.g. `second_pass`) that is OFF by default (like `agree`), and each new slot has its own switch, so the live gate can measure each and the committed replay reports keep reproducing.
   - Refusal questions (data not held, private fields, writes) also reach the second pass, so the second prompt must keep every refusal rule of v4 and add a refusal example at each new slot's boundary.
   - Both calls count against the per-ask budget and the kill switch.
2. **Keep-zero related totals.** A per-row count or sum of related rows (a one-to-many link from the entity) that keeps entities with none, showing 0 (LEFT JOIN plus COALESCE, or a correlated pre-aggregate; your choice, safe against fan-out). Typical questions: "each customer's number of sites, including customers with none", "every part with its total units used, unused parts included", "each technician's open jobs, zero if none". Today the validator refuses these because aggregating across a one-to-many link from the parent fans out.
2b. These counts/sums must be usable as metrics in group/order/having like other metrics.
3. **Arithmetic on named metrics.** A derived value computed from two named metrics of the same query with add, subtract, multiply or divide (divide by zero gives null, never an error), e.g. "Q1 jobs minus Q4 jobs per site" using two metrics with different `where` filters, "change from Q4 to Q1 as a fraction". Usable in order_by and having. The existing ratio/as_percent feature stays as it is.
4. **Three-field computed value.** The computed-value form (intent.py `Computed`, today two fields) can nest one level: e.g. quantity * (unit_price - unit_cost). Same type checks as today; no deeper nesting.
5. Works on Postgres (fieldservice) and SQLite (uploaded workspaces), same answers on both.
6. The model still never receives rows. The Confirm/trace views that describe an intent in words (askwell/pipeline/describe.py and whatever the try page uses) describe the new slots in plain words.

## Read first (what the orchestrator already knows)
- Form: askwell/core/intent.py (Computed, Metric with `where`, PerStage, HasFilter, Intent). Validator: askwell/core/validate.py (fan-out rule, ADR-003). SQL builder: askwell/core/sqlbuild.py. Prompt: askwell/pipeline/prompt.py (few-shot examples on a made-up schema, lines ~26-158). Pipeline: askwell/pipeline/graph.py, service.py (agree, off, lives there too). Switches: askwell/core/features.py, config `features_off` / ASKWELL_FEATURES_ON.
- ADR-004: the API refused a larger structured-output schema; do not rely on structured output for the bigger form. Nested schemas are more difficult for Haiku: keep slots flat and optional, and give one short example per slot on the made-up schema.
- Earlier lesson (builds/two-step/report.md): adding `per` to the main prompt cost a question that was right before. That is why the first pass stays unchanged.
- tests/test_no_tuning.py: no run of 6 words from any gold question may appear in a prompt, registry description or alias. Write examples on the made-up schema only. The v0.3 held-out questions (evals/gold/holdout-v03.jsonl) are now a seen set; you may read them and their misses (evals/reports/v03-holdout.md, v04-agree-off.md; evals/triage/fieldservice.yaml) to understand the shapes, but never copy their wording.
- Replay: recordings are keyed on the request; the committed reports (evals/reports/replay-fieldservice.md via `uv run python -m scripts.check_replay_report`, and the report tests) must still reproduce with your switches at their defaults.
- Repo gate ./verify.sh (ruff, ruff format, pyright strict on askwell/core and askwell/workspace, detect-secrets, pytest zero skips with per-module branch coverage floors, replay, web build + Playwright with a fake model). Postgres on localhost:56432; always PGTZ=UTC. Fake keys need `# pragma: allowlist secret`. Never write the Spider difficulty word for "not easy" in builds/ files or docs (privacy scan); say "difficult".
- The `agree` path must keep working when both switches are on (two fills of the first pass; the second pass runs only after a refusal); a test for that combination.

## Off limits
- The interpret-v4 prompt text and its examples; evals/gold/*, evals/reports/*, evals/recordings/* (the orchestrator records); README.md and docs (a context pass follows); PRODUCT.md.
- No ordered operation list, no free-text expressions, no SQL fragments from the model.
- Never loosen an existing test. A change to an existing test goes in its own commit touching test files only, naming each changed assertion and the behavior it still guards.

## Checks to run
`./builds/v04/pr2-check.sh` (it covers lint, format, pyright, pipeline/bench/e2e/cli/gateway tests, web build and Playwright), plus `PGTZ=UTC uv run pytest -q tests/core tests/workspace tests/test_no_tuning.py` and `PGTZ=UTC uv run python -m scripts.check_replay_report`. New tests: each slot validates, refuses what it should (wrong types, fan-out it can't make safe, hidden fields, nesting deeper than one level), builds the expected SQL and returns the same rows on Postgres and SQLite; the second-pass route (first refuses -> second answers; second refuses -> first's reason; switch off -> exactly today's behavior; budget counts both calls); one end-to-end test per slot through the fake model.

## When to stop and come back
- If a slot cannot be made safe against fan-out or hidden-field leaks without a rule this brief doesn't give, stop and propose it.
- If the second-pass routing needs a decision this brief doesn't cover (e.g. which reason to show, whether a partial answer is allowed), ask.
- Any new decision logic (a new guard, matcher or rule) beyond these slots: propose it, don't build it.

## How to wait
Run tests and long commands in the foreground with a timeout long enough to finish. Never end a turn waiting on a background job.

## Report
Commits (sha + one line), tests run with results, the switch names and defaults, the new prompt version name, and the list below.

Before your last commit, list each check, guard, rule or output you added or changed. For each, name every other path that reaches the same data or state (other entry points, early returns, feature switches, other callers, the same pattern elsewhere) and the code that consumes it. Mark each: applied; not needed, with the reason; or not handled. Fix what is inside this brief's scope and report the rest. Do this once and put the list in your report.
