# Brief: Askwell, two-step questions and median

Worktree: /Users/cortega/Documents/Projects/ledgerline/ledgerline-two-step, branch `two-step`, off main 6971568.

## Goal (Cristian, 2026-12-04)

Askwell answers common two-step business questions and median, with the safety design unchanged: typed intent, then the validator, then code-built read-only SQL; rows never go to the model. Cristian's questions, on his file (a local copy, never commit it: /private/tmp/claude-501/-Users-cortega-Documents-Garman-Homes/5fdc0200-6cbd-48c5-a9ab-2cbcc3dbce43/scratchpad/cristian-csv/synthetic_dealer_purchase_orders.csv, 476 rows, no blank order_id or order_status):
- "What is the median sales order value, excluding cancelled line items?" → 33,422.50 (I computed this from the file).
- "How many unique sales orders contain more than one distinct product family, excluding cancelled line items?" → 96 (computed).
- A plain median, for example "median line total".

## The plan

Build builds/two-step/plan.md, with the advisor's changes in builds/two-step/advisor.md. Those changes are decided, and they win over the plan where they differ:
1. **No grouped median** in this PR. Median is a single number only: plain, or over `per`. "By X" for both comes in a later PR. It stays refused, with a clear reason.
2. **Rows with a blank group key are dropped inside `per`,** and the Step 1 trace line says so. Add a fixture row with a blank key.
3. **`neq` keeps today's behaviour** (blank statuses dropped). Pin it with a test, and state it in the trace line. Don't change `neq` here.
4. **Check Cristian's file on the branch before the PR:** run his three questions locally against the CSV above. The live model is fine, at under a cent. Report the answers. Nothing from the file is committed.
5. **Rewrite both prompt examples** on the made-up tickets/agents schema (prompt.py:26-28). The contrast example must not echo fs-020 or any gold question, for example "average minutes per ticket, by team".
6. **Gate by direct audit, not pooled thresholds:**
   - list every re-recorded intent that uses `per` or `median`, across fieldservice and `v03-csv-new`;
   - judge each against its gold;
   - pass when there are zero wrong among them, refusal recall is 24/24, and the ADR-008 +5-point CSV rule holds.
7. **Spot check:** add "median and 90th percentile" (as in held-out h3-083, h3-087 and h3-096). It must be refused whole, never answered half.
8. **Use floor division** in the median builder (SQLAlchemy renders `/` as true division).
9. **Live spend cap: $0.50 total** across the re-record, the regression and the spot checks. Report the actual spend.

Keep the plan's other choices: feature switches `two_step` and `median`, one PR in three committed phases, and ADR-009.

## Read first

- builds/two-step/plan.md and builds/two-step/advisor.md.
- Gate: `./verify.sh` (ruff, format, pyright strict on askwell/core and askwell/workspace, detect-secrets, pytest with zero skips, per-module branch coverage floors). Pytest needs Postgres for some tests: use the local Postgres if available. Cristian must OK any Docker or full-suite run, so run targeted tests, and say which ones you couldn't run.
- Secret scan: mark fake keys and long hex strings with `# pragma: allowlist secret`.

## Off limits

- web/src/main.ts's Confirm page, askwell/workspace/fields.py and askwell/workspace/ask.py: the confirm-clarity PR changes those.
- The `neq` semantics, outer grouping and grouped median.

## Checks to run

- Unit tests for the intent, the validator and the SQL builder, on both dialects where the repo tests both, with hand-worked fixture numbers. The replay and eval steps after the re-record. The web build, and the trace Playwright spec if one exists.
- Any change to an existing test goes in its own test-only commit, naming each changed assertion and the behaviour it still guards.

## How you work (all briefs)

- **Commit** at the end of each phase, including this build folder. Never push, never open a PR, never merge, never run reviews, grades or other models.
- **Comments and docs:** every comment tells the next reader something the code can't (why, a constraint, a trap). No narration, no section labels, no "fixed/now/previously". Docs describe how things work now. Plain short sentences, no jargon, terms defined on first use. Don't add, move or delete directive comments (`# type: ignore`, lint directives).
- **Existing tests:** never loosen one to make code pass. Any change to an existing test goes in its own commit touching test files only, with a message naming each changed assertion and the behaviour it still guards.
- **Order, not timing:** when a test must prove an order (refuse before work, delete before answer), prove it directly (patch the function and count calls). A timing bound is only a loose cost check; host speeds differ.
- **zsh does not word-split** `$F`. List files literally or use `bash -c`.
- **No Docker, no full suite** on this Mac. Run only the targeted tests below. The full suite runs at close, elsewhere.
- **How to wait:** run tests and long commands in the foreground with a timeout long enough to finish. Never end a turn waiting on a background job.
- **When to stop and come back:** if a fix or feature needs new decision logic not described in this brief or the plan (a new guard, matcher or rule, not a correction to existing logic), stop and propose it instead of building it. Putting an existing check on a sibling path is not new decision logic. If you see a problem with any approach labelled "suggestion", say so before building.
- **Report:** what you built, the commits, the tests you ran and their results (pass counts), and anything not done.

Before your last commit, list each check, guard, rule or output you added or changed. For each, name every other path that reaches the same data or state (other entry points, early returns, feature switches, other callers, the same pattern elsewhere) and the code that consumes it. Mark each: applied; not needed, with the reason; or not handled. Fix what is inside this brief's scope and report the rest. Do this once and put the list in your report.
