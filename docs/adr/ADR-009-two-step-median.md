# ADR-009: Two-step summaries and median

## Context

A CSV can have several lines for one order. To find the median order value, Askwell
must first sum the lines for each order. To count orders with several product families,
it must first count the distinct families within each order. The other median use case
is a single statistic over source rows.

## Decision

`per` is a grouping step inside a summary. It has grouping fields, metrics and optional
`having` conditions on those metrics. Row filters and date ranges apply before grouping.
Rows with blank group keys are excluded. A `neq` filter continues to exclude rows with
a missing value in the compared field. The outer metrics can count the groups or take
the sum, average, minimum, maximum or median of a numeric metric from those groups.

Median returns a single value from source rows or from the groups made by `per`.
The builder ranks the non-null values and averages the rows at positions
`(n + 1) // 2` and `(n + 2) // 2`, using integer division. When the two positions are
the same, one row contributes. When no values remain, the result is null. SQLite and
Postgres use the same calculation.

The model writes a typed intent. The validator resolves visible registry fields and
checks the two stages. The builder keeps the groups inside a common table expression
in the read-only query. The model receives no intermediate or result rows.
`ASKWELL_FEATURES_OFF` can disable `two_step` or `median` independently. Outer grouping,
median by group or period, nested `per`, and percentiles other than median are out of scope.
The second pass later added median and percentiles by group and outer grouping over `per`; see the README's second-pass section.

## Prediction

The build brief sets the gate. Every use of `per` or `median` in the fieldservice and
CSV evaluation is checked against its gold result. The gate requires zero wrong answers
using either feature, refusal recall of 24/24, and the ADR-008 five-point CSV limit.
A request for median and a 90th percentile must refuse the whole question.

## Result

The replay audit found zero uses of `per` or `median` in 67 fieldservice attempts and
232 CSV attempts. The `interpret-v4` fieldservice replay scored 41/43 right and 1/42
wrong among answered, meeting the 5% wrong-answer floor. Refusal recall was 24/24 on
both fieldservice sets. The CSV wrong rate passed the five-point limit on every
database against `v03-csv-new`. The historical comparison with `4014aa0` still fails
for CSV `world_1`. The private CSV and synthetic fixture exercised both features.
A mixed median and 90th-percentile request refused without running SQL. See the
[build report](../../builds/two-step/report.md).
