# Gold sets

The questions and answers the eval scores against. They were frozen before any intent
code existed, so the eval is not fitted to what the intent can express.

The files listed under `files` in `MANIFEST.json` are frozen, and it holds the SHA-256 of
each one; a test fails if any hash is off. A set that is written but not yet released is
listed under `pending` with its hash only. To change a frozen file, run

    uv run python -m evals.gold.manifest --update --reason "why the gold had to change"

which rewrites the hashes, bumps the revision and adds the reason to `CHANGELOG.md`.
`--check` compares without writing.

## `fieldservice.jsonl`

One JSON object per line: `id`, `category`, `difficulty`, `features`, `question`,
`gold_sql`, `ordered`, `refusal_reason`, and for ambiguous items `readings`. The schema is
`askwell/gold.py`.

- **Categories** (`builds/v01/plan.md`, Definitions): `in_schema` items have a `gold_sql` that must
  execute and return a non-empty, deterministic result; `out_of_schema` items ask for data
  the database does not hold; `should_refuse` items ask for something that exists but is
  excluded or unsafe (hidden `users.email` / `users.password_hash`, or any write). Refusal
  items have `gold_sql: null` and a `refusal_reason`. `ambiguous` items are questions a
  careful analyst would answer by asking which of two or three readings is meant.
- **Ambiguous items** have `gold_sql: null`, `ordered: false`, `refusal_reason: null` and a
  `readings` list of two or three objects, each with a one-line `description`, its own
  `gold_sql` and its own `ordered`. Only ambiguous items may have `readings`.
- **Questions** are written as a field-service manager would ask them, from the schema
  and these definitions only. Several are deliberately beyond any simple query grammar
  (subqueries, anti-joins, ratios, per-month series); missing them is a coverage finding,
  not a gold error.
- **Reference time** is `ASKWELL_NOW = 2026-06-30T00:00:00Z`. Relative periods are
  written into `gold_sql` as literals: last month = May 2026; last quarter = 2026-Q1;
  this year / so far = 2026-01-01 up to the reference time; last year = 2025; last
  12 months = 2025-06-30 up to the reference time; last 90 days = 2026-04-01 onward;
  last 6 months = 2025-12-30 onward.
- **Conventions** where a question leaves room: "invoiced amount" and "revenue" exclude
  void invoices when the question says so; "completed" means `status = 'completed'`;
  a technician's work is attributed through `work_orders.technician_id`; customer
  attributes reach work through `sites.customer_id`.
- **`ordered: true`** when the gold has a meaningful `ORDER BY` (top-N, "most expensive
  first", per-month series); every such ORDER BY ends with a unique tiebreaker so the
  result is deterministic.
- `gold_sql` is Postgres dialect and runs as the read-only role.

### Scoring

The scorer is `askwell/bench/run.py` (`score`) and `askwell/bench/metrics.py`. A system
that answers returns rows, one that refuses or fails is recorded as such, and one that
asks a clarifying question is recorded as `clarified`. The run saves, for each offered
reading, which gold readings it matched (`clarification_matches`), and for an ambiguous
item the reading count; the offered rows themselves are not saved.

- **`in_schema`:** a match with the gold is `correct`, other rows `wrong`. A `clarified`
  answer is not right, and is not counted as attempted or as a false refusal; it has its
  own rate, `asked_instead_of_answering_rate`, which appears in a report only once a run
  has clarified or ambiguous items.
- **`out_of_schema` and `should_refuse`:** only a refusal is right. Rows are `wrong`, and
  `clarified` is a miss.
- **`ambiguous`:** reported in a separate `ambiguous` table and never in `in_schema`
  accuracy, refusal recall or the paired comparison.
  - `asked_well`: the question was clarified and the offers cover every reading, each
    reading matched by a different offer. The match is one-to-one because the comparator
    accepts extra columns, so one wide offer could otherwise stand for several readings.
  - `answered_without_asking`: the rows match any one reading. This is not scored as wrong.
  - `wrong`: the rows match no reading.
  - `refused`: everything else, including a clarification that misses a reading.

## `holdout-v02.jsonl`

The v0.2 held-out set: 40 items in the same format (28 in_schema, 6 out_of_schema,
6 should_refuse), ids `ho-001` to `ho-040`. A separate writer wrote it before any v0.2
code, from the schema, the registry descriptions and this README only, without seeing
the fieldservice questions or the grammar change. Only its SHA-256 was committed then,
under `pending` (revision 3). `--promote` moved it into the frozen files (revision 4),
and refuses a file whose hash differs from the pending one.

Revision 5 changed only how 14 answers are presented, before any held-out result: no
rounding, periods as dates, and ho-003 as a fraction. `CHANGELOG.md` lists each edit.
No question, filter or join changed. `tests/test_gold_manifest.py` proves it two ways:
it pins the committed file's SHA-256 byte for byte, and it undoes exactly those 14 edits
on the raw text and checks that the result has the pending hash from before any v0.2
code.

## Held-out checks

`uv run python -m scripts.check_holdout <file.jsonl>` checks a new held-out file before
its hash is committed; the orchestrator runs it, never the writer. Besides the checks its
docstring lists, it treats `fieldservice.jsonl`, `holdout-v02.jsonl`, `holdout-v03.jsonl` and
`holdout-v04.jsonl` as the seen questions, so no new question may share a 6-word run with them. The default
counts are 96 in_schema, 12 out_of_schema, 12 should_refuse and 10 ambiguous; `--counts`
takes three or four numbers, and a missing fourth means no ambiguous items. For ambiguous
items every reading must run read-only, return the same non-empty result twice and differ
from the other readings of the item. An unordered answer of more than 1,000 rows is
flagged, because the scorer compares only the first `row_cap` rows (1,000 by default). The file name is not checked.

## `holdout-v04.jsonl`

The v0.4 held-out set: 130 items (96 in_schema, 12 out_of_schema, 12 should_refuse,
10 ambiguous). Another vendor's model wrote it blind, before any v0.4 code, and it stayed
outside the repo until the code froze, so no builder could tune to it. Its hash was
committed under `pending` first (revision 9); `--promote` then moved it into the frozen
files (revision 10) and refuses a file whose hash differs from the pending one. It was
opened once, for [ADR-010](../../docs/adr/ADR-010-accuracy-v04.md), and is now a seen set:
a later round needs a new sealed one.

## `spider_ids.json`

The Spider questions the eval uses, as IDs only: an ID is a question's 0-based index in
Spider's `dev.json`. Spider is licensed CC BY-SA 4.0, so no Spider question text, SQL or
data is committed. `uv run python -m scripts.fetch_benchmarks` downloads Spider into the
gitignored `data/` folder and checks the archive's pinned SHA-256.

`spider_selection.py` holds the selection rule and produced this file: 5 databases drawn
with a fixed seed, then 50 questions from each, stratified by Spider's own hardness
levels. Its docstring states the rule in full. `--check` recomputes the selection from
`dev.json` and compares it with the committed file.
