# Two-step summaries and median

## Verification

- 359 targeted core tests passed. The SQL fixture ran on SQLite and local Postgres.
- 113 targeted pipeline, workspace, CLI, documentation and no-tuning tests passed.
- The web build and 16 targeted Playwright tests passed. The demo answer shipped with
  the web page matches the final replay.
- The canonical fieldservice replay report reproduced. The branch records 67 fieldservice
  calls and ten demo calls, including dog kennels. The report's replay spend includes
  historical one-shot recordings. The live-spend total below uses the run ledger instead.
- Ruff, Ruff format, Pyright and the secret scan passed. The full suite and its coverage
  floors are for close.

## Live checks

The three workspace questions on the private CSV matched a separate calculation.
The confirmed status description supplied the exact `Cancelled` spelling from the brief.
With the default description, both filtered questions were refused for lack of a known
status value. The fixture returned the expected median and family count. Requests for
grouped median, three aggregation levels, and median plus the 90th percentile refused
with no SQL. The CSV and its workspace data stayed local.

The 67-question fieldservice recording scored 39/43 answerable questions correctly,
with 3/42 wrong among answers and 24/24 correct refusals. The legacy 5% fieldservice
wrong-answer floor was missed. No recorded attempt used `per` or `median`.

The seen v0.3 fieldservice run scored 61/96 answerable questions correctly, with
3/64 wrong among answers and 24/24 correct refusals. `h3-083`, `h3-087`, and `h3-096`
were all refused whole. No final intent used `per` or `median`.

The 200-question CSV run scored 127 right, 16 wrong, and 57 refused. The replay audit
checked 232 recorded CSV attempts and 67 recorded fieldservice attempts, including
retries. The list of attempts using `per` or `median` is empty in both sets, so neither
set contains a wrong answer using either feature.

| CSV database | v0.3 wrong among answered | v4 wrong among answered | Change |
|---|---:|---:|---:|
| `cre_Doc_Template_Mgt` | 1/44 (2.3%) | 1/46 (2.2%) | −0.1 points |
| `student_transcripts_tracking` | 9/37 (24.3%) | 8/38 (21.1%) | −3.3 points |
| `tvshow` | 3/34 (8.8%) | 4/34 (11.8%) | +2.9 points |
| `world_1` | 4/26 (15.4%) | 3/25 (12.0%) | −3.4 points |
| All four | 17/141 (12.1%) | 16/143 (11.2%) | −0.9 points |

The five-point regression limit holds against `v03-csv-new` on every database.
Against the older `v03-csv-new-before` baseline at `4014aa0`, `world_1` is still above
the historical ADR-008 limit, at 3/25 versus 0/2. Its three wrong answers use no switch
that changes their SQL. ADR-008 records the same issue at the v0.3 deploy.

The live gateway metered **$0.46751** of the **$0.50** cap, including the superseded
prompt runs and spot checks. The final CSV run accounted for $0.12445 of that total.

## Sibling checks

| Check or output | Sibling paths and consumers | Status |
|---|---|---|
| `per` requires a grouping step with metrics and disallows nesting | The typed response is shared by live Ask, record/replay, workspace Ask, and `askwell check`. The one-shot benchmark uses its own response schema. | Applied to the shared intent schema. One-shot needs no change. |
| `two_step` and `median` can be switched off independently | `Settings` supplies switches to validation, the Ask prompt, workspace Preview, workspace starters, and eval. The median-over-`per` example needs both switches. Model output still goes through the validator. | Applied. The existing starter questions need no new suggestions. |
| Median is numeric and ungrouped | Direct fields, computed values, durations, and numeric-text fields share field resolution. Grouped summaries, row lists, date series, ratios, and the inner `per` stage cannot take a median. The outer `per` alias has its own numeric check. | Applied through validator paths. |
| Two-stage shape and scope | `per` is checked before the `date_series` and `unanswerable` returns. Other intent types and outer grouping, having, order and limit are refused. The ordinary summary shape still checks `select` and the entity. | Applied. |
| Registry and alias access within `per` | Inner grouping, grains, visible fields, joined metrics, metric filters, ratios and `having` use the existing validator. Outer fields resolve only to numeric inner metric aliases. The existing label checks cover both stages. | Applied. Group keys are used internally according to the existing label-key policy. |
| Row filters, dates and blank keys | The two-step CTE uses shared row predicates and date ranges. Computed comparisons, related-row filters and joined predicates retain their existing scopes. Blank checks apply to each group expression, including grained dates and accompanying keys for label fields. Ordinary grouped summaries keep their existing treatment of blanks. | Applied to the inner grouping step. |
| `neq` and missing statuses | The filter still uses exact comparisons with the existing null behavior across summary, grouped summary, row lists, series and `per`. The trace states the effect of a blank value in a row filter, including conditions in an `any_of` where another condition may keep the row. | Applied to two-step and median traces. Ordinary searches need no SQL change. |
| One-row median and two-step SQL output | Median uses the same ranking calculation over rows and over the grouped CTE, by itself or beside other aggregates. The executor serves workspace, configured schema and eval with the existing read-only transaction, row cap and timeout. The CLI compiles the same statements. | Applied. Two-step results have no outer order or limit, so tie peeking does not apply. |
| CTE names | Base tables, regular joins, related-row filters and their joins can read a table called `per`. SQLite resolves that name case-insensitively. | Applied. The CTE takes an unused name. |
| Full refusal for unsupported combinations | The prompt and retry instructions reach workspace and configured schema asks. The schema rejects a third step. The model must refuse the whole request for mixed supported and unsupported statistics. | Applied. The trace shows the validator's specific reason. Friendlier mapping for the two new codes is not handled in the off-limits workspace Ask module. |
| Formula display | Workspace answers render `formulaLines` in “How this answer was made.” The existing ratio and series paths still use their formulas. The front-page canned answer and the Results page use separate artifacts. | Applied to the workspace trace. The display still uses the existing answer table. |
| Recordings and evidence | The prompt and schema hash is shared by the demo examples, dog kennels and fieldservice Askwell recordings. The one-shot schema and its recordings remain valid. The replay report consumes both stores. | Applied to the branch's replay checks. Spider data, CSVs and Spider recordings stay local. |
