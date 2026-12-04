# Advisory brief: Askwell two-step questions + median

THE ASK: Cristian tested Askwell (natural-language questions over uploaded CSVs; typed intent → validator → code-built read-only SQL; rows never go to the model) with a dealer purchase-order CSV. Two common questions were refused because the intent supports one aggregation level: "median sales order value excluding cancelled lines" (expected $33,422.50: sum per order, then median) and "how many orders contain more than one distinct product family excluding cancelled" (expected 96). He wants these answerable ("median is a good feature"). Portfolio product with a public no-login demo; safety design must hold.

WHAT WE KNOW: The planner wrote /Users/cortega/Documents/Projects/ledgerline/ledgerline-two-step/builds/two-step/plan.md: `median` aggregate, an optional `per` stage {group_by, metrics, having} under summary, outer count/sum/avg/min/max/median over per aliases, depth hard-limited by schema; median via ROW_NUMBER windows on SQLite and Postgres; CTE inside existing read-only path; re-record all Askwell recordings (~$0.08) + v03 regression (~$0.11) + spot check; cap $0.25; one PR, three phases; feature switches; ADR-009. A parallel PR (confirm-clarity) touches web/src/main.ts, askwell/workspace/fields.py, ask.py; the plan avoids them.

CURRENT DIRECTION: Build the plan as written, recommendations accepted: no outer grouping now, median in summary and grouped_summary, switches two_step and median, $0.25 cap, synthetic fixture, one PR in three phases, ADR-009.

DECISIONS IN PLAY:
1. Is the intent extension the right size (too much? too little — e.g. should "per X" without outer agg reuse grouped_summary only)?
2. Median SQL approach and NULL handling (neq "Cancelled" dropping NULL status rows: correct or a trap?).
3. Risk of the model over-using `per` for one-step questions, and whether the re-record/eval gate is enough to catch regressions.
4. One PR vs split (median alone first, then per)?

READ FIRST: the plan above; askwell/core/intent.py; the validator and SQL builder under askwell/core; askwell/llm/replay.py; docs/adr/ADR-004-model-choice.md; docs/adr/ADR-008*.
