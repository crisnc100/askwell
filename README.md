# askwell

Askwell answers plain-English questions about a database, and shows the SQL behind
every answer. It is built so that a wrong number is rare and easy to spot.

A model never writes the SQL. It fills in an *intent*: a small, typed form that says which
table, which numbers, which filters and which dates. Plain Python checks every part of the
intent against a *registry*, a file that lists what the database may expose. Only a valid
intent becomes SQL, and that SQL runs read-only; a rejected intent is refused with a
reason. A question the intent cannot express can still get a wrong answer, when the model
fills in a valid intent for a nearby question instead of refusing. [docs/product-brief.md](docs/product-brief.md) explains
who it is for and what it leaves out on purpose.

**Status.** v0.3 runs on your machine, and a public beta answers live questions
([Deploy the hosted beta](#deploy-the-hosted-beta)). The model is Claude
Haiku 5.5 ([ADR-004](docs/adr/ADR-004-model-choice.md)). v0.3's deploy gate failed on one
database; Cristian approved deploying anyway ([ADR-008](docs/adr/ADR-008-accuracy-v03.md)).

## Try it

You need [uv](https://docs.astral.sh/uv/), Docker, `psql` (the PostgreSQL client) and Node
with npm. No API key is needed.

```sh
uv sync
docker compose up -d                  # a demo database, filled with made-up data
(cd web && npm ci && npm run build)   # the web pages
uv run uvicorn askwell.api:create_app --factory
```

Open `http://localhost:8000/try/` and go through the five steps with the sample shop data
linked on the first step:

1. **Prepare.** Read the rules a CSV file must follow, then start a *workspace*: a private
   folder for your files. Bookmark the link it gives you.
2. **Upload** the CSV files.
3. **Check** reads every file. Each problem names the file, row, column and the fix.
   Nothing loads until every file passes.
4. **Confirm** shows exactly what the model will be sent: table and column names, types
   and your descriptions, never your rows. Untick any field to hide it.
5. **Ask** a question. With a model key you get the rows and the SQL. Without one, the page
   says that live answers need a key.

To see an answer with no key, ask the demo database one of its recorded questions:

```sh
uv run askwell ask "How many invoices are still unpaid?"
```

It prints the intent, the check, the SQL and the rows. Recorded questions are ones the
model answers; [Results](#results) has its measured accuracy.

## Results

`http://localhost:8000/results/` charts the runs. v0.4 ([ADR-010](docs/adr/ADR-010-accuracy-v04.md)):
fieldservice, sealed set, live Haiku 5.5, 3 trials, right in most:

| | Right of 96 | Wrong among answered | Refusal recall |
|---|---|---|---|
| Askwell | 71 | 14/223 (6.3%) | 72/72 |
| One-shot | 72 | 42/256 (16.4%) | 71/72 |
| No second pass | 58 | 17/188 (9.0%) | 72/72 |
| Sonnet 5.5, **1 trial** | 69 | 4/73 (5.5%) | 24/24 |

Askwell's 6.3% wrong is above the 5% limit, published as measured
([reports](evals/reports/v04-final-on.md)).

On untriaged Spider databases no wrong rate rose more than 5 points over v0.3
([registry init](evals/reports/v04-spider-new-on.md), [CSV upload](evals/reports/v04-spider-csv-on.md)).

*Held-out* questions came after the code froze; *seen* ones shaped it
([docs/failures/](docs/failures/README.md)). v0.4's set was opened once; v0.3's is now seen.

## Read more

- [docs/product-brief.md](docs/product-brief.md): the problem, who it is for, what it
  does and does not do.
- [docs/adr/](docs/adr/README.md): each design decision, with a prediction made before
  the code and the measured result.
- [docs/build-log.md](docs/build-log.md): how v0.1 was built, and what reviews caught.
- [evals/reports/](evals/reports/): the live runs and `sim-1`, run earlier on
  simulated answers.
- The sections below: each part of the system in detail.

## Setup details

The tests run `infra/postgres/roles.sql` with `psql`, and fail without it. CI uses Node 22.
The browser tests need Chromium, installed once from the repository root with
`(cd web && npm ci && npx playwright install chromium)`. `./verify.sh` runs every check
against the seeded database.

Postgres listens on `localhost:56432`. On first start it creates two roles:
`askwell_owner`, which owns the data, and `askwell_ro`, which can only read. The
defaults in `askwell/config.py` match them. To change them, copy `.env.example` to
`.env`.

Askwell was called Ledgerline before 0.2.0. For this release, the old `LEDGERLINE_`
names still work in the environment, `.env` and `.env.beta`, and in the compose files'
port and password variables. Within one place
an `ASKWELL_` name beats its `LEDGERLINE_` twin, and the environment beats `.env`
whatever the prefix. The app logs a warning naming each old name it reads. The next
release drops the old names.

A checkout from before the rename has a `.env` and a Postgres volume with the old role
and database names (`ledgerline_owner`, `ledgerline_ro`, `ledgerline`,
`ledgerline_app`). To move to the new ones:

1. Copy `.env.example` to `.env` again, or in your `.env` rename every `LEDGERLINE_` to
   `ASKWELL_` and every `ledgerline` in the URLs and passwords to `askwell`. Do this
   first: the old URLs still apply through the fallback and would point at roles the
   new volume does not have.
2. `docker compose down -v`, then `docker compose up -d`. This recreates the volume with
   the new roles and seeds it.

Until then, the old `.env` keeps the app and `askwell` commands on the old volume, but the
compose `seed` service and `./verify.sh` expect the new names.

Model calls default to replay mode, which answers only from recorded responses. A model is
called live only with `--mode record` or `--mode live`, with `ASKWELL_LLM_MODE=record`
or `live` in the environment (it sets the mode for `askwell ask` and the API when no
`--mode` is given), or by `askwell spike`. Each of those needs the key for the model's
provider: `ANTHROPIC_API_KEY` for a model named `anthropic:<id>`, `OPENROUTER_API_KEY` for
any other (the spike always uses OpenRouter).

## Your data

[Try it](#try-it) walks through the five steps at `/try/`; `/` is the front page,
with one recorded answer. Under an answer there, "See the flow in action" replays what
happened to that question step by step, read from the answer itself. "What the AI can see"
lets a visitor switch demo tables and fields off before asking; the server enforces the choice
([the API](#asking-from-the-command-line-and-the-api)). A workspace link looks like
`/try/#ws=<id>`; older `/#ws=<id>` links forward to it. To work on the pages, run
`npm run dev` in `web/` beside the server on port 8000; it proxies `/api`, `/schemas`
and `/ask` to the server. More on each:

- **Prepare.** A file needs one table, a header row, `YYYY-MM-DD` dates and plain
  numbers. A file with no ID column loads with its rows numbered, under a hidden key,
  but no other table can link to it. You pick your time zone, and the workspace lives in its own folder under
  `data/workspaces/`. Anyone with the workspace link can see your data.
- **Upload.** A file with the same name replaces the old one.
- **Check.** Up to 20 problems are listed per file.
- **Confirm.** Every field starts with "Show to AI" ticked, except fields with names that
  look sensitive (email, phone and similar): those start unticked and say they were hidden
  automatically. Unticking a field hides it and clears its "Share these values" box.
  Sharing a column's values is never ticked for you. The button is blocked, with a
  warning, while no column other than the ID and link columns is shown.
- **Refusals.** When the model finds no way to answer, the suggestion depends on why. It
  points to the Confirm page only if a hidden field could explain it. It names a column to
  share only when the question's table has exactly one shown column with values you have
  not shared. A median or a nested calculation is explained as not supported yet. The
  suggestion reads the model's stated reason, so an unusual wording can fall back to the
  general advice.
- **Ask.** The page offers three to five starter questions made from your own tables and
  columns: a count by a category, a monthly total, a top five and similar. Templates
  write them, not a model, and each is offered only if the validator and SQL builder
  accept its intent.

What stays private:

- **Your rows.** They never go to the model. A column's values (an order's statuses, for
  example) go only if you tick "Share these values with the model" on Confirm, because
  shared values leave your machine.
- **The workspace link.** Its id is a random 128-bit code after the `#`, a part of the
  link browsers never send to a server. The pages send it in a request header instead,
  so it never appears in a URL the server sees or logs. File names travel the same way.
- **Your address.** Only a keyed hash of it is written to disk, to count your workspaces.
  The address itself is kept in memory to apply the hourly limits.
- **Your files.** They expire after 7 days without use and are deleted the next time
  `uv run askwell sweep` runs (run it from cron, for example once an hour) or the
  workspace is opened. "Delete my data" removes them at once.

Limits: at most 10 files per workspace, and per file 10 MB, 200 columns, 1,000,000 rows
and 10,000 characters per value. Each address gets 3 workspaces at a time, 20 uploads, 20 checks and
30 questions an hour (questions to `/ask` count too), and at most 2 uploads running at
once. An upload must finish within 2 minutes. The hourly counts live in the
server process and start again when it restarts; the workspace count does not. All
workspaces together share 2 GB of disk. The pages show no counts. A limit shows only
when it is hit, as one plain message that says when to try again, and then nothing runs:
no model call, and no file stored. Behind a proxy that sets `X-Forwarded-For`, set `ASKWELL_TRUST_PROXY=1` so the limits
see the real address. Leave it off otherwise, or any client could claim any address.

Answers on your own data need a live model, because no answers are recorded for your
files. Set `ANTHROPIC_API_KEY` (for the default model), `ASKWELL_LLM_MODE=live` and
`ASKWELL_DAILY_SPEND_CAP_USD` (see [.env.example](.env.example)). In live mode the app
refuses to start without a daily cap. Without a key, Ask replies "Live answers need a model key;
see the README." Questions like "last month" use today's date in your workspace's time
zone.

## Asking from the command line and the API

`askwell ask` prints the whole trace as JSON: the intent, each attempt and its
validation result, the SQL with its parameters, the columns and rows, or a refusal with its
reason.
`--schema` picks a schema from `config/schemas.yaml` (default `fieldservice`).

The same pipeline is an HTTP API:

```sh
uv run uvicorn askwell.api:create_app --factory
curl -s localhost:8000/ask -H 'content-type: application/json' \
  -d '{"schema_id": "fieldservice", "question": "How many invoices are still unpaid?"}'
```

`GET /schemas` lists the schemas, and `GET /schemas/{id}/examples` lists the example
questions. They are examples the current model answers; `/results/` has its measured
accuracy. In replay mode only those examples have recorded answers; any other question
gets a 409 (the CLI exits with code 4).

`/ask` also takes an optional `hidden` list for the schemas in `config/schemas.yaml`, such as the demo (workspace asks do not take it): names of tables
(`invoices`) and fields (`invoices.status`) to keep from the model for that one ask. The
ask runs against a copy of the registry without them, so a question about a hidden name
is refused like any other question the registry cannot express. The list holds at most 64
names, each a table or `table.field` in lowercase slug form, none twice. A name that is not a
table or field, a field the registry already hides, or an ID or link column (primary keys
and both ends of every relationship, which go only with their table) gets a 422 before any
model call. A table left on with every field off can still count its rows. The response
echoes the applied list as `hidden`, and the ask's audit row records it.

Each question goes through the same steps. The model makes one call (two with `agree`, and more after a refusal with `second_pass`,
see [Intents, validation and SQL](#intents-validation-and-sql)) and returns an
intent. The validator checks it. If the intent is invalid, the model gets one retry, with
the validator's errors in the message; a second failure is a refusal. A valid intent
becomes SQL and runs read-only. The answer is built by code, not by a model, and the
result rows are never sent to the model. [ADR-002](docs/adr/ADR-002-langgraph-boundary.md)
explains why the graph (built with LangGraph) does no more than that.

Every `ask` and `/ask` writes one row to the audit log (`ask_log`, below), whether it
was answered, refused or failed. In live or record mode each ask also has its own
spending limit (`ASKWELL_ASK_BUDGET_USD`, default $0.05). A question that would go
over it is refused, and that refusal is audited too.

## The demo database

`askwell seed` drops and rebuilds *fieldservice*, a synthetic field-service business:
customers, sites, technicians, parts, work orders, invoices and back-office users. The
same seed and reference time give the same rows every time. The reference time is
`ASKWELL_NOW` (default 2026-06-30 00:00 UTC). The command prints a SHA-256 of the
content, so you can check that two databases match.

The read-only role cannot read `users.email` or `users.password_hash` at all. The
registry hides the same two fields, so they are blocked twice.

## Registries

A registry describes one database. For each *entity* (a table or view) it lists
*fields*. Each field has a type, a description, aliases and these flags:

- `filterable`: may appear in a filter.
- `aggregatable`: may be summed, averaged, or take a min or max. Any visible field can be
  counted.
- `hidden`: may not appear anywhere in an intent.
- `categorical`: has a fixed list of `allowed_values`, and a filter value must be one of
  them. Case is ignored only when that leaves exactly one match. `value_aliases` map
  other words to an allowed value.

The registry also lists *relationships*: which field on the "many" side points at which
key on the "one" side. A registry marked `draft: true` is refused unless the caller
allows drafts. A relationship with a hidden field at either end is never named to the
model, in the prompt or in the check's retry messages. `registries/fieldservice.yaml` is the curated registry for the demo
database.

To draft a registry for another database:

```sh
uv run askwell registry init <database-url> -o my.yaml [--values]
uv run askwell registry check my.yaml
```

`registry init` opens the database read-only and reads its tables, views, columns and
keys. Where no foreign key is declared, it infers a relationship from a column such as
`customer_id` that names another table's key. Fields with sensitive-looking names
(password, token, email, phone and similar) start hidden. With `--values` it reads the
data and marks a text field categorical when it has at most 50 distinct values (names,
notes and addresses are skipped). On SQLite, a DATE or DATETIME column that holds only
numbers (such as `20010203`) is typed as a number, so a calendar grain on it is refused
rather than returning nulls. The output is always `draft: true`, and the same
database gives the same file. It warns when the connecting role could write.

## Intents, validation and SQL

An intent (`askwell/core/intent.py`) has an `intent_type` (`summary`,
`grouped_summary`, `row_list`, `date_series`, or `unanswerable` with a reason), a base
`entity`, and optional `select`, `metrics`, `filters`, `having`, `group_by`, `date_range`,
`order_by` and `limit`. A field is named `entity.field`, or just `field` on the base entity.
Filters can be grouped one level deep (`any_of`, `all_of`) and can compare two columns.
A group-by on a date can take a calendar grain (`day`, `iso_week`, `month`, `quarter`,
`year`). A date range is either a start and end, or a token such as `last_quarter`;
code turns the token into dates using `ASKWELL_NOW`, never the model.

A metric can carry its own `where` conditions; it is then counted or summed only over
the rows that match. The `ratio` aggregate divides one other metric of the intent by
another (`numerator`, `denominator`), times 100 with `as_percent`; a zero denominator
gives NULL. A `date_series` takes a `grain` and 1 to 4 `series` instead of metrics: one
row per period, one column per series. Each series is a metric counted or summed by its
own date field, with its own `where`, and a `date_range` applies to each series by that
field. [ADR-007](docs/adr/ADR-007-grammar-v02.md) explains why.

Six more additions each have a switch (see `ASKWELL_FEATURES_OFF`):
- **Computed values** (`computed`): a metric, selected or filtered field can be
  `{op: multiply | subtract | add, left, right}` over two numeric fields, on the base
  entity or across many-to-one links. The second pass allows a third field (below).
- **Durations** (`durations`): `{days_between: [start, end]}` in fractional days, where
  `end` may be `now`, the reference time. It goes wherever a numeric field does.
- **Has / has none** (`has`): a filter `{has: <table>, where: [...], none: true|false}`
  keeps the rows that do (or do not) have a matching row in a table that links to the
  base, as `EXISTS` / `NOT EXISTS`. When two links point back, it names one:
  `invoices@work_order_id`.
- **Compare with an aggregate** (`vs_aggregate`): `{field, op, value: {of: avg | min |
  max}}` compares each row with that aggregate of the same base field over the rows the
  question already selects (its other filters and date range). It works only as a
  top-level filter of a `summary` or `row_list`, on a numeric field of the base entity,
  and every other filter must read the base entity alone, with no `has`; anything else
  would compare with a different set of rows, so it is refused (`vs_aggregate_scope`).
- **Median** (`median`): `{agg: median, field}` in an ungrouped `summary`. It is the
  middle value, or the average of the two middle values when the count is even; null
  values are skipped. A median with `distinct` or a metric-level `where`, and a ratio
  of a median are refused (`median_misuse`). In the second pass, `grouped_stats` (below)
  also allows a median by group or period.
- **Two steps** (`two_step`): `per: {group_by, metrics, having}` in a `summary` first
  computes one result per group, then the outer metrics sum up those groups. An outer
  metric counts the groups, or takes the sum, average, minimum, maximum or median of a
  `per` metric by its alias. Filters and the date range apply to the source rows. Rows
  with a blank group key are dropped. `per` cannot hold another `per`, and the summary
  takes no outer `group_by`, `having`, `order_by` or `limit` (`per_misuse`); the second
  pass's `per_group` (below) lifts that for a `grouped_summary`. "Median order value"
  is a `per` over orders. [ADR-009](docs/adr/ADR-009-two-step-median.md) explains why.

**Two fills must agree** (`agree`) is off by default (so is `second_pass`, below); turn it
on with `ASKWELL_FEATURES_ON=agree`. The model fills the intent twice in parallel, each with
its own retry, and both calls count against the ask's budget. If a fill is refused, so is
the ask, with that fill's reason (the first fill's when both are). If both fills validate
to the same plan, that one query runs and answers. If the plans differ, both run and
their rows are compared exactly: the same column count and the same normalized values,
as a multiset of rows (duplicate counts must match), or in order only when both plans sort or either is a `date_series`. Equal rows
are answered once. Different rows give a clarification, "Which did you mean?", with each
reading described in plain words written by code from its intent
(`askwell/pipeline/describe.py`) and its own rows. The model never sees rows. The try
page shows the two readings as buttons; picking one shows its answer and sends
`POST /ask/pick` (`/api/workspace/ask/pick` for a workspace) with the `trace_id` and the
index, which records the choice on that ask's `clarified` row in the audit log.

It stays off because it failed its gate. On the 96 in-schema questions of v0.3's set (seen
since), three live trials, it was right on 56 against 63 with it off, and wrong among answered on 5/171
against 5/191 ([off](evals/reports/v04-agree-off.md), [on](evals/reports/v04-agree-on.md)).
Both fills tend to make the same mistake, so agreement rarely catches a wrong answer and
often turns a right one into a question.

**Second pass** (`second_pass`) is also off by default in code, so the committed replay
report keeps reproducing; the demo turns it on with `ASKWELL_FEATURES_ON=second_pass`,
set in `.env.beta.example`, which the hosted beta's `.env.beta` is copied from.
It runs only after the first pass ends without a valid intent (a refusal, or no valid
intent after its retry). It does not run after a budget stop, and a query that failed
had a valid intent. The first pass is unchanged: it fills the `interpret-v4` form, and a
frozen copy of that form (`askwell/core/intent_v4.py`) keeps its replay keys the same.
The second pass asks again with `interpret-second-v3`, which describes the full form
(`askwell/core/intent.py`), with its own retry, the same budget and kill switch, and
`ASKWELL_SECOND_PASS_MAX_TOKENS` (2048) as the limit, because the full form runs longer.
An answer is converted to the full form before validation, so the validator and SQL
builder see one form.

With `second_agree` (on), the second pass fills twice in parallel and answers only when
both fills validate and their results have the same number of columns and the same
rows (integers are compared exactly, not as floats; empty results must match in width
too). Rows are compared in order only when both fills sort them or either is a
`date_series`; an unsorted fill's row order is arbitrary, so otherwise they are compared
as a multiset. Anything else leaves the first pass's reason as the refusal, and a second pass
that does not answer still counts its spend. The second pass never asks the person to
choose. When any query fails, the answer says only "the query failed": a database error
can quote a stored value or name the database's host. The server log keeps the message.

The full form adds seven slots, each with its own switch, and fixed validation rules:
- **Related totals** (`keep_zero`): a `count` or `sum` metric with `related: entity` (or
  `entity@link`) counts or sums the related rows of each base row, 0 when there are
  none. Its `field` and `where` are read from that entity. It is allowed only in a
  `summary` or `grouped_summary`, not inside `per`, and not with `distinct` (`related_misuse`).
  The totals are subqueries grouped by the link key and left-joined to the base rows, so
  base rows never multiply, and a base row with none counts 0.
- **Arithmetic on metrics** (`metric_math`): `{agg: calc, op: add | subtract | multiply |
  divide, left, right}` over the labels of two other plain metrics. A calc cannot read
  a ratio, another calc, a median or a date (`calc_shape`, `calc_ref`,
  `median_misuse`). Arithmetic is in floating point and a zero divisor gives NULL.
- **Three-field computed values** (`computed3`): one side of a `computed` may itself be
  a computed value of two fields; both sides computed is refused (`computed_type`).
- **Share of a group's total** (`share`): `{agg: share, of, within, as_percent, alias}`
  divides a count or sum metric of a `grouped_summary` by its total over the groups
  that have the same `within` fields (all groups when `within` is empty). It is a
  fraction, times 100 with `as_percent`; a total of 0 gives NULL. `of` must be a count
  or sum that is not distinct, and `within` must leave out at least one group field,
  or every share would be 1 (`share_misuse`). The total covers every group the filters
  keep, before `having`. A share can be sorted on and used in `having`, but not in a
  `calc` or a `ratio`.
- **Top rows within groups** (`rank_within`): `{within, order_by, limit}` keeps the
  first `limit` rows of each group, in `order_by` order. In a `grouped_summary`,
  `within` names some of the group fields (not all) and `order_by` names metrics or
  the other group fields, never a share; in a `row_list`, both name fields. It cannot
  be combined with `having` and does not apply to a `date_series` (`rank_misuse`). The
  top-level `order_by` and `limit` then apply to the rows it keeps.

- **Median and percentile by group** (`grouped_stats`): `{agg: percentile, field,
  percentile, alias}` takes a numeric field and a percentile strictly between 0 and
  100, one metric per requested percentile. It works in a `summary`, a `grouped_summary`
  and a `date_series`, and `median` works in a `grouped_summary` and a `date_series` too.
  Percentiles interpolate linearly between the two nearest sorted values, as Postgres's
  `percentile_cont` does, and are built by hand so SQLite and Postgres agree; 50 uses the
  median. A percentile with `distinct`, a metric-level `where`, `related`, or calc fields,
  inside `per`, or inside a ratio or calc is refused (`percentile_misuse`); with the
  switch off it is refused as `feature_off`.
- **Grouping over two steps** (`per_group`): a `grouped_summary` may take `per` and an
  outer `group_by`, so "median order value by dealer" first computes one value per
  order, then the median per dealer. Every outer group field must be fixed within each
  `per` group (a `per` group field, a key, or a field reached along a many-to-one link
  from one); otherwise it could split a group, and the question is refused
  (`per_misuse`). It takes no `rank_within`; `per` still cannot hold another `per`.
  The outer metrics may be a percentile of a `per` metric.

Both window slots (`share` and `rank_within`) are built as window functions over the grouped or listed rows, so the
`having`, the cut, the sort and the limit all run after them. A group that includes an
entity's name brings that entity's key into the window, so two things with one name stay
apart.

A top-N can cut through rows that tie on every ordering value, and the answer says so.
`tied_at_cutoff` means the list's own `limit` cut a tie; `tied_within_group` means a
`rank_within` group's cut did. Within a `rank_within` group, which tied rows are kept is
fixed, not arbitrary: ties are broken by the group columns, by the key, or by every
selected value when the table has no key, so Postgres and SQLite return the same rows. A
plain top-N list on a table with no key has no such fallback, and its flag says when
the cut fell inside a tie. The pages show one note under
the table for each flag that is set.

A link named with `@` must be one the registry shows the model: a link with a hidden
column is refused as if it did not exist. Related totals and `has` filters left-join
their many-to-one links, so a condition such as "its technician's name is empty" can
hold for a row with an empty link; a condition that needs a value still drops it.

On the 96 in-schema questions of v0.3's set (seen since), three live trials, with `second_agree` it was
right on 73 against 63 with the second pass off, and wrong among answered on 7/224
(3.1%) against 5/191 (2.6%); refusal recall stayed 72/72
([off](evals/reports/v04-agree-off.md), [on](evals/reports/v04-pr6-on.md)). The second
pass answered in 35 of the 171 trials that reached it. A single fill, without agreement, was
wrong on 14/213 (6.6%), over the 5% limit, because it read some questions differently
each trial ([report](evals/reports/v04-pass2-on.md)). On the 43 seen questions it
scored 43/43, wrong among answered on 2/129
([report](evals/reports/v04-pr6-seen-on.md)). Most of its non-answers are the model
refusing both fills on questions the form cannot express, or the 72 refusal items, which
should be refused; the eval report names the reason for each (see Evaluation). The Spider and CSV-upload per-database
rule of ADR-008 is measured in [Results](#results).

The validator (`askwell/core/validate.py`) checks an intent against the registry. It
never raises for a bad intent; it returns typed errors such as `unknown_field`,
`hidden_field`, `ambiguous_path` (two equally short join paths: refused, not guessed),
`fan_out` (an aggregate across a one-to-many join, which would double count; see
[ADR-003](docs/adr/ADR-003-fan-out-rule.md)), `ambiguous_value`, `placeholder_reason`
(a reason such as "none" in `unanswerable_reason`) and `feature_off` (an addition that is
switched off). `ErrorCode` in that file lists them
all. The second pass's slots add `calc_shape`, `calc_ref`, `related_misuse`, `share_misuse`,
`rank_misuse` and `percentile_misuse`.

The SQL builder (`askwell/core/sqlbuild.py`) writes SQLAlchemy Core. Table and column
names come only from the registry, and every value is a bound parameter. Joins follow
many-to-one relationships only, at most 3 hops from the base entity. A join used only
inside an `any_of` group is a LEFT JOIN, so it does not drop rows that match another
branch. Every sort puts NULLs last, so Postgres and SQLite return the same order.
Postgres and SQLite are supported.

The executor (`askwell/core/executor.py`) runs the query in a read-only transaction
with a timeout (5 seconds by default) and a row cap (1000 by default); the result says
when rows were cut off. SQLite files are opened read-only. Given an audit log, it writes
one row to `ask_log` for every query it runs, including one that could not connect. The
row holds the question and the intent as given, the validation outcome, the SQL with
placeholders, a SHA-256 of the bound parameters, the row count, the cost, the model and
the outcome. The question and intent can contain the values a person typed, such as a
customer name in a filter, so those values do reach the log. The row never holds the
result rows or the separate list of bound parameters. `ask_log` lives in a separate app
database that the read-only role cannot connect to.

Try it with an intent file, for example `revenue.json`:

```json
{"intent_type": "grouped_summary", "entity": "invoices",
 "metrics": [{"agg": "sum", "field": "amount", "alias": "revenue"}],
 "filters": [{"field": "status", "op": "neq", "value": "void"}],
 "group_by": [{"field": "work_orders.priority"}],
 "date_range": {"field": "issued_at", "relative": "last_quarter"},
 "order_by": [{"target": "revenue", "direction": "desc"}]}
```

```sh
uv run askwell compile --registry registries/fieldservice.yaml --intent revenue.json
```

It prints the Postgres SQL with placeholders, then the parameter values. Base the same
question on `work_orders` and sum `invoices.amount`, and it prints a `fan_out` error
instead, because a work order can have more than one invoice.

## Model gateway

`askwell/llm/` makes one call to a model and parses its answer into the requested
form. The model's configured name picks the provider: `anthropic:<model id>` (for example
`anthropic:claude-haiku-5-5`) calls the Anthropic API directly with the official SDK;
any other name is an OpenRouter model, called through LangChain with structured output.
The Anthropic API refuses the intent schema as structured output (it is too large for
its grammar), so that transport asks for the JSON as text; the same parser and
validator check it. Anthropic prices come from config (`ANTHROPIC_INPUT_USD_PER_MTOK`,
`ANTHROPIC_OUTPUT_USD_PER_MTOK`); OpenRouter reports its own. The gateway has four modes: `record`, `replay`, `live` and `export`. In replay mode a
missing recording is an error; it never falls back to a live call. Before each live
call, a budget guard checks the call's worst-case cost against what is left of the
budget, and stops when it would go over. A long eval run saves each finished item, so a
stopped run can resume and its spend still counts.
[ADR-005](docs/adr/ADR-005-replay-and-budget.md) has the details.

An answer cut off at the token limit (`ASKWELL_MAX_TOKENS`), blocked by a content
filter or refused by the model is still paid for, so it is charged and counted as
unreadable, like any answer that does not parse.

The default and second models (`ASKWELL_DEFAULT_MODEL`, `ASKWELL_SECOND_MODEL`) were
measured on the fieldservice benchmark against three gates (few unreadable answers,
near-perfect refusals, a median answer within 3 seconds). The default, Claude Haiku 5.5,
was Cristian's choice and passed them; the second is the best eligible model from
another vendor. [ADR-004](docs/adr/ADR-004-model-choice.md) has the rule and the numbers.
`askwell spike` is the earlier, smaller check of structured output; its report is in
`evals/spike/`.

## Simulated answers

Without a key, a stand-in model makes the recordings. Export mode writes every request
that has no recording to `evals/pending/`. The stand-in (here a Claude model) answers
each one as the target model would. `askwell replay import` (or `askwell eval --mode
import`) checks each JSON answer strictly against the response schema and stores it as a
recording, marked with who wrote it and which model it stands in for.
That mark reaches every result: `ask` and `/ask` return it as `provenance`, and every
eval report built from simulated answers says so on its first line.

A simulated result shows that the pipeline, the validator and the scoring work. It does
not measure the target model. [docs/rerecord.md](docs/rerecord.md) gives the full loop,
when recordings go stale, and how to record with a real key.

## Evaluation

The eval questions were written and frozen before the intent code existed: for
fieldservice, each question with its expected answer (the *gold*), and for Spider, a list
of question IDs. Spider is a public text-to-SQL
benchmark; its data is downloaded, never committed. See
[evals/gold/README.md](evals/gold/README.md) and
[ADR-006](docs/adr/ADR-006-benchmark-methodology.md).

The Results tables are v0.4 runs: first pass `interpret-v4`, second pass
`interpret-second-v3`. The committed `interpret-v4` replay covers
one trial on the seen fieldservice questions. It scored 41/43 right, with 1/42 wrong
among answered and 24/24 correct refusals, meeting the 5% wrong-answer floor.
([Replay report](evals/reports/replay-fieldservice.md))

`askwell eval` scores Askwell against a *one-shot baseline*: the same model writes
SQL directly from the schema, and that SQL runs read-only. In `--systems` and in reports,
Askwell's system id is `ledgerline`, its name when the committed reports were recorded.
The baseline's SQL must be a single SELECT, and the database driver refuses a second
statement, so it cannot leave the read-only transaction. Spider registries come from `registry init` with no edits,
and the eval stops if one no longer matches its committed hash.

With `agree` on (`ASKWELL_FEATURES_ON=agree`), the `ledgerline` and `askwell_csv` systems
ask twice, and their checkpoint keys carry `agree=1` so a run never resumes from results
made without it; with `second_pass` on they carry the second prompt version and the
second-pass switches that are on, for the same reason. A question Askwell answers with a clarification is its own outcome,
`clarified`: on an answerable question it counts in the accuracy denominator but is
neither right nor wrong nor a refusal (ambiguous questions are scored on their own row), and the Results page lists it as "asked which meaning you wanted". The Spider
registry hash check runs whenever every switch that changes registry generation
(`inferred_links`, `numeric_text`, named `REGISTRY_FEATURES` in `askwell/core/features.py`) is on;
the other switches never turn it off. In an eval record, `detail.second_pass` is `answered`,
`refused` or `failed` when a second pass ran, and absent otherwise. When it did not
answer, the record also holds `second_pass_reason` (`model_refused`, `fill_invalid`,
`fills_disagreed`, `query_failed` or `budget_stopped`) and, unless its query failed,
`second_pass_fills` (each fill's outcome: `valid`, `refused`, `invalid`, `stopped` or
`unknown`) and `second_pass_issue_codes` (the codes of its invalid fills). When fills end differently one reason wins, in the order
stopped, disagreed, refused, invalid. A report whose run used the second pass adds a
"Second pass: why it did not answer" section, counting the asks sent to it, those it
answered and its non-answers by reason, per schema, system, model and gold file. A miss
the second pass did not answer shows the first pass's refusal and the second pass's
reason; a failed query shows its error. Records made before the reason existed read as
`unknown`, except a failed second pass, which reads as `query_failed`.

`--gold <file>` scores another gold file, such as the held-out set
`evals/gold/holdout-v02.jsonl`, in place of fieldservice's default; it takes exactly one
`--schema` and is refused for Spider. Each report row names its gold file. An entry in
`evals/floors.yaml` may name a `schema` and a `gold` file, and is then checked only on
rows from that file, so a held-out run never borrows the seen set's verdict.

`--items <file>` runs only the item IDs in a JSON file (`{"ids": [...]}`), each for every
trial asked for, Spider included; `evals/v03_roles_seen.json` is the link-role gate's
list. The system `askwell_csv` asks a SQLite schema the way an uploaded workspace would:
each table exported to CSV, then the upload check, the load and the drafted registry
confirmed as drafted. A table whose file fails the check is dropped, its questions count
as refused, and the report lists it with the check's problem codes.

The live run `select-2026-11-11` compared four OpenRouter models on fieldservice
([report](evals/reports/select-2026-11-11.md)), and `select-haiku-2026-11-11` measured
Claude Haiku 5.5, the default, with v0.1 on the seen questions: 35/43 right and 2 of 37
answered wrong, 1 trial ([report](evals/reports/select-haiku-2026-11-11.md),
[ADR-004](docs/adr/ADR-004-model-choice.md)). [Results](#results) shows the v0.4 runs.
Before a key existed, the simulated run
`sim-1` ([evals/reports/sim-1.md](evals/reports/sim-1.md)) checked the pipeline and the
scoring. Every answer in it was written by claude-haiku-5-5 standing in for
`openai/gpt-oss-120b`, so those are simulated numbers, not a measurement of that model.
On fieldservice:

| Simulated, fieldservice | Askwell | one-shot |
|---|---|---|
| Execution accuracy (rows match the gold) | 76.7% (33/43) | 69.8% (30/43) |
| Wrong answers among answered | 13.2% (5/38) | 30.2% (13/43) |
| Refusal recall (refused what it should) | 100% (24/24) | 100% (24/24) |

The floor for fieldservice, the minimum v0.1 set out to reach (execution accuracy at
least 80%, wrong answers at most 5%), is **not met in v0.1**, simulated or live. The report lists every
Askwell miss with a tag for its cause;
[ADR-001](docs/adr/ADR-001-intent-not-sql.md) explains the result against its
prediction. `./verify.sh` replays the committed fieldservice recordings and checks that
they reproduce `evals/reports/replay-fieldservice.md`.

The page's last fold draws every report in `evals/reports/` from its JSON file.
`evals/report.schema.json` is the shape of that file. It is generated from
`askwell/bench/report_schema.py` (`uv run python -m askwell.bench.report_schema
--write`), and a test checks every committed report against it. The page links each
schema's triage file, `evals/triage/<schema>.yaml`, which gives every miss its cause.

`http://localhost:8000/value/` is a value calculator. You enter your own question volume,
time and costs, and it weighs the hours Askwell saves, plus any savings from findings you
estimate, against what it costs to run. It also shows the median answer time. Model
cost comes from `v04-pr6-seen-on`, at the provider's list price. The answered share comes from
`v04-final-on` (the sealed set, which it never saw), with `v04-pr6-seen-on` (questions it was tuned on) as the
other end of a range. Wrong-answer rates are shown beside it but do not enter the sum;
checking each answer is counted instead. The rates come from one benchmark schema, not your data.

## Deploy the hosted beta

The hosted beta, <https://askwell.cristianortega.dev>, is one container on one host,
behind [Caddy](https://caddyserver.com), a web server that handles HTTPS. It answers live
questions with Claude Haiku 5.5, through a beta-only Anthropic API key. It is open to
anyone, with no invite code. These controls keep it small and cheap:

- **Per-address limits.** The workspace, upload, check and question limits in
  [Your data](#your-data), the upload size limits, and the 7-day cleanup.
- **Daily cap.** All live answers together may spend at most a set amount per UTC day.
  The app refuses to start in live mode without one. Before its first model call, an
  ask reserves its whole budget (`ASKWELL_ASK_BUDGET_USD`) in one step, so overlapping
  asks can never both count on the last of the allowance and one be cut off halfway.
  When the ask ends, even on an error, the reservation becomes what its calls really
  cost. If an answer is lost after the request went out, the provider may still bill
  it, so the worst case stays charged and the call is not retried. The day's total is
  kept on disk, so a restart does not reset it. Once the cap is reached, asks get a 503, "Askwell has hit today's limit.
  Try again tomorrow.", until the next UTC day, and no model is called.
- **Kill switch.** One setting turns live answers off. Asks then get a 503, "Live answers
  are turned off right now.", and no model is called.

The image (`Dockerfile`) builds the pages, installs the app and builds the fieldservice
demo as a read-only SQLite file, so the beta needs no Postgres. It runs as an
unprivileged user, and everything it writes lives in one volume, `/data`: uploaded
workspaces, the audit log (`app.sqlite`) and the day's spend (`spend.sqlite`). Both base
images are pinned by digest, so a rebuild uses exactly the same layers.
`compose.prod.yaml` caps the app at 1 GB of memory, so a runaway request cannot take
the whole host down.

On the host:

1. Copy `.env.beta.example` to `.env.beta` and fill it in:

   | Setting | What it does |
   |---|---|
   | `ANTHROPIC_API_KEY` | The key for the default model, `anthropic:claude-haiku-5-5`. Set a spend limit on it in the Anthropic console too. |
   | `OPENROUTER_API_KEY` | Only if `ASKWELL_DEFAULT_MODEL` names an OpenRouter model. Give that key a credit limit on OpenRouter too. |
   | `ASKWELL_DAILY_SPEND_CAP_USD` | The most live answers may cost per UTC day, for example `1.00`. |
   | `ASKWELL_LIVE_ANSWERS_OFF` | `1` turns live answers off. Restart the app after changing it. |
   | `ASKWELL_FEATURES_OFF` | Features to switch off, comma-separated: `link_roles`, `inferred_links`, `numeric_text`, `computed`, `durations`, `has`, `vs_aggregate`, `median`, `two_step`, `keep_zero`, `metric_math`, `computed3`, `share`, `rank_within`, `grouped_stats`, `per_group`, `second_agree`. Off, Askwell drafts, prompts and refuses as it did before that feature. `compose.prod.yaml` sets `link_roles`, which failed its gate (ADR-008). |
   | `ASKWELL_FEATURES_ON` | Features that are off by default to switch on, comma-separated. Today that is `agree` and `second_pass`; the example sets `second_pass`, as the demo runs. A name in both this and `ASKWELL_FEATURES_OFF` stays off. |

   `compose.prod.yaml` also sets `ASKWELL_TRUST_PROXY=1`, because Caddy is the only
   client and it writes `X-Forwarded-For`. The image sets the database and data paths.
   `ASKWELL_INVITE_CODES` is no longer read. If an old `.env.beta` still sets it, the
   app starts and logs that it is ignored; delete the line.
2. If this host ran the beta as Ledgerline, move its data first. Compose names a
   project after its folder unless `-p` names it, and a volume is named
   `<project>_<volume>`, so find the real names before copying:
   - The old project: `docker volume ls --filter name=ledgerline-data` shows
     `<old project>_ledgerline-data` (`ledgerline` if it ran from `/opt/ledgerline`).
   - The new project: the name of the folder you run the new app from (`askwell` for
     `/opt/askwell`), or the `-p` name you will give `docker compose`. Run the next steps
     from that folder, and use the same name with every later `docker compose` command.

   Stop the old app (`docker compose -f compose.prod.yaml down` in its folder; `docker
   compose ls` lists running projects), then run
   `scripts/migrate_volume.sh <old project> <new project>`, for example
   `scripts/migrate_volume.sh ledgerline askwell`. It copies
   `<old project>_ledgerline-data` into `<new project>_askwell-data` once, keeping owners
   and modes, and refuses if the old volume is still in use or the new one is not empty.
   Skip it and the app starts on an empty `/data`: old uploads are then out of reach of
   the hourly sweep and "Delete my data", the audit log starts empty, and the daily spend
   cap starts again from zero.
3. Start it: `docker compose -f compose.prod.yaml up -d --build`. It starts two
   services: `app`, on `127.0.0.1:8000` so only the host can reach it, and `sweep`,
   which deletes expired workspaces once an hour.
4. Point Caddy at it. Caddy gets the HTTPS certificate on its own:

   ```
   askwell.cristianortega.dev {
       request_body {
           max_size 12MB
       }
       reverse_proxy 127.0.0.1:8000
   }
   ```

   `max_size` stops an oversized request at Caddy; the largest real request is one
   10 MB CSV.

5. Check it: `curl https://askwell.cristianortega.dev/healthz` returns
   `{"status": "ok", "mode": "live"}`. It answers 503 if the demo database cannot be read.
6. If you moved the data in step 2, delete the old volume once step 5 passes: run the
   `docker volume rm <old project>_ledgerline-data` command the script printed. Until
   then it keeps a full copy of every upload, the audit log and the day's spend, out of
   reach of the sweep and "Delete my data".

To turn live answers off in a hurry, set `ASKWELL_LIVE_ANSWERS_OFF=1` in `.env.beta`
and run `docker compose -f compose.prod.yaml up -d`. To back up or move the beta, copy
the `askwell-data` volume.

## Checks

`./verify.sh` is the one gate, locally and in CI. It runs a locked `uv sync`, ruff
(lint and format), pyright (strict on `askwell/core` and `askwell/workspace`),
detect-secrets against `.secrets.baseline`, pytest with branch coverage, per-module
coverage floors (`scripts/check_coverage.py`) and the replay check above. It then type
checks and builds the pages in `web/` and runs the browser tests (Playwright, against a
fake model). A skipped test fails the run, so a missing database shows up as a failure,
not a pass.

## Decisions

Each design decision has an ADR with a prediction committed before the result. The
index is [docs/adr/README.md](docs/adr/README.md).

## License

Apache-2.0 (see `LICENSE`). Spider is CC BY-SA 4.0 and is not part of this repository.
