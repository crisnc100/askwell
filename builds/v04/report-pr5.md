# PR 5 builder report

Branch `accuracy-v04`, based on the merge of main at `6ff3d3c`.

`grouped_stats` and `per_group` default on as second-pass slots. `second_pass` defaults off.
The second prompt is `interpret-second-v3`. The first prompt and first-pass form retain
their existing version and schema. Grouped statistics also work as date-series metrics.

The percentile rule is the continuous percentile used by PostgreSQL's `percentile_cont`.
Sort the non-null values and interpolate linearly at zero-based position
`(n - 1) × p / 100`. Percentile 50 uses the median calculation itself, including the
average of the two middle values when the sample count is even.

## Path audit

| Check, rule or output | Other paths and consumers | Status |
| --- | --- | --- |
| The optional `Metric.percentile` parameter is numeric and strictly between 0 and 100. It belongs only to `agg: percentile`. | `SecondPassIntent` inherits the full form. Ordinary, inner, outer and date-series metrics share the type. `check_metrics` and `check_series` enforce its use and pass the value to `PlanMetric`. The first-pass parser consumes the frozen form. | Applied. |
| Feature defaults and routing require the second pass for both new capabilities. | The single and two-fill first-pass graphs use the same restricted validator. The single and two-fill second-pass graphs use the full validator and the same feature choices as the second prompt. Configured schemas and workspace asks share the service. `two_step` and `median` still control their existing aggregates. | Applied. |
| Registry generation and direct, typed intents. | `REGISTRY_FEATURES` controls registry generation and pinned hashes. Workspace starter candidates only use existing aggregate shapes. `askwell compile` takes an explicit user-provided form and uses these same shape checks. | No registry, starter or CLI routing change needed. The second-pass constraint governs model fills. |
| A percentile needs a numeric field or numeric inner metric. Median keeps its existing field checks. | Plain and series metrics use `metric_field`; `check_outer_metric` resolves aliases in the inner stage and refuses temporal results. `check_percentile`, `check_median`, and the ratio, calc and share reference checks keep unsupported combinations from reaching the SQL expressions. | Applied. |
| A `per` stage cannot nest, order or limit its groups, or produce an inner median or percentile. | `PerStage` forbids extra keys in both model forms. `check_metrics` rejects inner statistics. Grouped `per` also refuses `rank_within`; `_build_per` applies only outer having, order and limit. Its ungrouped path retains the old shape restrictions. | Applied. |
| An outer field must be determined by its inner group. | `check_per_groups` checks the grouped values and keys, including hidden keys carried for names, complete registered keys, and many-to-one paths from grouped foreign keys. Normalized values cannot establish raw key identity. `resolve` checks join direction, visibility and ambiguous paths before the proof. `_build_per` carries proven group fields under internal names and keeps one input row per inner group for outer aggregation. | Applied. A fixed relationship inferred from a filter or from current data values is outside the proof. |
| Shared filters and date ranges apply before either aggregation. Null and blank grouping keys are excluded. | `_shared_where` supplies conditions to grouped samples and ordinary aggregates. Each date series uses its own date field, conditions and period bounds. `_nonblank_groups` applies to grouped statistics and both levels of grouped `per`; the existing ordinary-group and ungrouped median paths keep their prior behavior. | Applied. |
| Percentiles interpolate in SQL, with null samples skipped and group count preserved. | The grouped, scalar and outer-`per` builders use the same sample rule; the date-series path uses the period as the partition. The per-group result can join mixed aggregates only once per partition. All-null samples yield null and empty grouped inputs yield zero rows. Median and percentile 50 use the same middle positions. The executor and row-agreement comparison consume normal typed query rows. | Applied. |
| Grouped results preserve the order of operations and result shape. | `_core` gives existing share and rank windows the grouped statistic. `_build_per` applies outer having, deterministic group order and the usual limit peek. The executor computes truncation and cutoff tie flags from the ordered rows. Date-series assembly merges its metric-specific periods as before. | Applied. |
| The second prompt teaches two forms and four refusal boundaries. | `second_system_prompt` includes the applicable examples and rules according to `grouped_stats`, `per_group`, `two_step` and `median`. Both second-fill modes and their retries use it. First-pass retry messages still use the first prompt. | Applied. |
| Requests and checkpoints distinguish the new second prompt and slots. | The second gateway request uses `interpret-second-v3`, including the existing trial suffix. `second_pass_for` and `Task.key` include the version and enabled switches only when the second pass runs. The first-pass replay consumes the same schema and prompt. | Applied. |
| Plain-language descriptions name the percentile and grouping stages. | `describe_intent` supplies clarification labels. `front.ts` shows the inner and outer operations and highlights registry columns. `trace.ts` shows the grouped formula, percentile calculation and date-series statistic. | Applied. |

## Commits

- `dbd956d` computes grouped medians and percentiles and groups the results of `per`.
- `b5074bd` teaches and explains grouped statistics in `interpret-second-v3`.
- `eea6dcb` updates the existing feature, validator, prompt and checkpoint assertions in a test-only commit.

## Verification

- `PGTZ=UTC ./builds/v04/pr2-check.sh` passed Ruff, formatting, Pyright, 562 Python tests,
  the web build and 81 Playwright tests.
- `PGTZ=UTC uv run pytest -q tests/core tests/workspace tests/test_no_tuning.py` passed
  1,115 tests, including both engines, percentile 50 equality, and prompt privacy checks.
- `PGTZ=UTC uv run python -m scripts.check_replay_report` reproduced the committed report.
- The secret scan over tracked and unignored files passed before the final commit.
