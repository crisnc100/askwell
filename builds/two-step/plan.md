# Two-step questions and median: plan

Goal (Cristian, 2026-12-04): answer "median order value", "orders with more than one
product family" and "median line total" on an uploaded CSV, with the safety design
unchanged: typed intent, registry validator, code-built parameterized read-only SQL,
no rows to the model, one retry, hidden fields never usable.

## 1. Intent extension (`askwell/core/intent.py`)

- `Aggregate` gains `"median"`.
- `Intent` gains `per: PerStage | None`. `PerStage` has no `per` field, and `_Strict` forbids
  extra keys, so a third level cannot be written at all.

```json
{"intent_type": "summary", "entity": "order_lines",
 "filters": [{"field": "order_status", "op": "neq", "value": "Cancelled"}],
 "per": {"group_by": [{"field": "order_id"}],
         "metrics": [{"agg": "sum", "field": "line_total_usd", "alias": "order_value"}],
         "having": []},
 "metrics": [{"agg": "median", "field": "order_value", "alias": "median_order_value"}]}
```

Example 2 uses `per.metrics` `[{"agg": "count_distinct", "field": "product_family", "alias": "families"}]`,
`per.having` `[{"metric": "families", "op": "gt", "value": 1}]`, and outer `[{"agg": "count", "alias": "orders"}]`.
`per.group_by` reuses `GroupBy`, so grains work too ("average monthly sales").

Schema transport: Haiku gets JSON text with no structured output (ADR-004:241, the
schema was already too large for Anthropic's compiled grammar), so the extra depth costs
the default model nothing. `per → metrics → where → condition` is as deep as
`series → metric`, which OpenRouter models already accept. Only gemma (second model) uses
`json_schema`, and it is not re-measured here.

## 2. Validator (`askwell/core/validate.py`)

New `PlanPer(group_by, metrics, having)` on `QueryPlan`. Rules:
- `per` only with `intent_type: "summary"`. No outer `group_by`, `having`, `order_by`, `limit`.
- `per.group_by` and `per.metrics` resolve through the existing paths (visible fields,
  reachable joins, aggregation fits the type, `hidden_field`, `not_aggregatable`).
- `per.having` names only `per.metrics` aliases. Top-level `having` is refused when `per` is set.
- No median inside `per` for now.
- Outer metrics: `count` with no field (the number of groups), or `sum|avg|min|max|median`
  whose `field` is a `per` numeric metric alias. No `where`, `distinct` or ratio on outer metrics.
- Filters and `date_range` apply to rows before grouping.
- Median: numeric fields only (including `computed`/`days_between`). Not `distinct`, not inside
  a ratio, and no `where`. Allowed in `summary` and `grouped_summary`.
- Errors reuse existing codes where they fit (so `ask.py`'s plain refusals still map).
  New codes: `per_misuse` and `median_misuse`.
- Feature switches `two_step` and `median` in `features.py` follow the ADR-008 convention.
  With a switch off, the prompt drops its text and the validator refuses.

## 3. SQL (`askwell/core/sqlbuild.py`)

Two-step is a CTE `per` built by the existing grouped path (WHERE, GROUP BY,
HAVING, all values bound as parameters), then `SELECT <outer agg> FROM per`.

Median, one shape on SQLite (3.50, has window functions) and Postgres:
```sql
ranked AS (SELECT v, ROW_NUMBER() OVER (PARTITION BY g ORDER BY v) AS rn,
                  COUNT(*) OVER (PARTITION BY g) AS n FROM src WHERE v IS NOT NULL)
SELECT g, AVG(CAST(v AS FLOAT)) FROM ranked WHERE rn IN ((n + 1) / 2, (n + 2) / 2) GROUP BY g
```
Integer division picks one middle row when `n` is odd and two when it is even, so the even
rule (mean of the two middle values) holds on both engines. Zero rows give NULL. The same
shape is used on Postgres, not `percentile_cont`, so both engines agree by construction.
Beside other metrics, the median CTE is left-joined to the grouped query on the group keys.
Everything stays inside the existing read-only transaction, timeout and row cap
(`executor.py`). The intermediate rows never leave the database.

## 4. "How this answer was made"

`web/src/trace.ts` `formulaLines` gains two lines:
- "Step 1: for each order_id, order_value = sum of line_total_usd, keeping groups where families > 1"
- "Step 2: median of order_value across those groups (the average of the two middle values when the count is even)"

A plain median gets the step-2 wording only. The answer table is unchanged.
`main.ts` is not touched.

## 5. Prompt, recordings, evals

`prompt.py` gets one bullet each for `per` and median, two worked examples (example 1, and a
contrast: "average labor time per job, by job type" stays one-step), and the `_ALWAYS_OUT`
list keeps window functions and percentiles other than the median. The prompt says that
anything deeper than two steps is unanswerable. `PROMPT_VERSION` becomes `interpret-v4`.

The replay key hashes messages and the `Intent` schema (`llm/replay.py:28`), so every
Askwell recording goes stale. One-shot recordings do not (separate prompt and schema).

Re-record (orchestrator, live Haiku):
- fieldservice: about $0.07, from the precedent `rerecord-v3-fieldservice`;
- demo/interpret cases, including dog_kennels: about $0.01.

Then `check_replay_report --write`.

## 6. Tests

- `tests/core/test_two_step.py`, on both engines (`tests/core/dual.py`), with a synthetic
  12-line, 5-order fixture whose answers are worked by hand:
  - example 1 with an even order count (mean of two middle values) and an odd variant;
  - example 2;
  - median line total, also grouped;
  - NULLs ignored; zero rows return NULL;
  - cancelled lines excluded.
- Validator refusals:
  - hidden `per` key;
  - having on a non-`per` alias;
  - median of text;
  - `per` with `group_by`;
  - nested `per` (schema error, so it is refused);
  - each feature switch off.
- Injection: a `per` alias carrying SQL stays a bound label (`test_injection.py` pattern).
- Web: `formulaLines` cases.
- Live spot check: Cristian's three questions, the "more than one" variant and a depth-3
  question ("median across dealers of each dealer's average order value") on the fixture
  CSV through the workspace path. Under 20 calls, under $0.02.
- Regression: re-run `v03-csv-new` once (precedent $0.11). Gate: per ADR-008, CSV wrong rate
  no more than +5 points, refusal recall 24/24, fieldservice not below 94.6%/3.9%.

Total live budget: $0.25 cap.

## 7. PRs

One PR: the intent, validator, builder, prompt, trace and recordings only work together,
since `verify.sh`'s replay step fails until the re-record lands. It is built in three
committed phases:
1. median;
2. the `per` stage;
3. the prompt, trace, re-record and docs.

Overlap with confirm-clarity: none. That PR touches `main.ts`, `workspace/fields.py` and
`workspace/ask.py`; this one touches `trace.ts` only on the web side and leaves `ask.py`
alone. New issue codes fall to the general refusal text. Mapping them to friendlier text
is a follow-up after confirm-clarity merges.

## 8. Risks and Cristian's decisions

Risks:
- The model reaches for `per` on one-step "per X" wording (fs-020, fs-036), which would
  turn right answers wrong. The contrast example and the fieldservice re-record measure it.
- `neq "Cancelled"` drops NULL statuses (existing SQL semantics). The fixture covers it.
- Tests need Postgres (zero skips), so the full suite at close needs Docker.

Decisions (recommended answer first):
1. **Outer grouping** ("median order value by dealer", h3-087): leave it out now, and say so
   in the prompt. It is the next step if wanted.
2. **Median scope:** `summary` and `grouped_summary` (not summary only).
3. **Feature switches** `two_step`, `median`: yes, as ADR-008 requires of new grammar.
4. **Live spend:** $0.25 cap for the re-record, the CSV regression run and the spot check.
5. **Cristian's real CSV** (33,422.50 / 96): not committed. The builder uses the synthetic
   fixture, and Cristian checks his file locally after the merge, or sends a scrubbed copy
   to commit.
6. **One PR**, not median first: two PRs would re-record twice for little review gain.
7. **ADR-009** records the shape, the median SQL and the gate result.
