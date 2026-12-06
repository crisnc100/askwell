# Eval report `v04-pass2a-seen-on`

- sql_agent baseline not run: needs a live model (multi-step tool calls can't be honestly simulated in one pass).

Gold: `fieldservice.jsonl`.

Status: complete. Spend: $0.2384.
Rates show the value, the Wilson 95% interval, and the counts. Trials are pooled.

| Schema | System | Model | Trials | Coverage | Exec. accuracy | Acc. given attempted | False refusals | Wrong given answered | Refusal recall | Exec. errors | Gold |
|---|---|---|---|---|---|---|---|---|---|---|---|
| fieldservice | ledgerline | anthropic:claude-haiku-5-5 | 3 | 98.4% [95-100] (127/129) | 93.8% [88-97] (121/129) | 95.3% [90-98] (121/127) | 1.6% [0-5] (2/129) | 4.7% [2-10] (6/127) | 100.0% [95-100] (72/72) | 0.0% [0-2] (0/201) | fieldservice.jsonl |

## Floor check: fieldservice, anthropic:claude-haiku-5-5 (v0.1 acceptance floor)

- Execution accuracy >= 80%: 93.8% [88-97] (121/129), met
- Wrong answers among answered <= 5%: 4.7% [2-10] (6/127), met

Result: **met** with prompt interpret-v4.

## Ledgerline misses

- `fs-024` (fieldservice, fieldservice.jsonl, trial 1): wrong — rows differ. Tag: **gold_issue**. Not re-triaged for this run. The tag is carried over from earlier runs; their note does not describe this run.
- `fs-034` (fieldservice, fieldservice.jsonl, trial 1): wrong — rows differ. Tag: **misread**. Not re-triaged for this run. The tag is carried over from earlier runs; their note does not describe this run.
- `fs-043` (fieldservice, fieldservice.jsonl, trial 1): wrong — rows differ. Tag: **misread**. Not re-triaged for this run. The tag is carried over from earlier runs; their note does not describe this run.
- `fs-024` (fieldservice, fieldservice.jsonl, trial 2): wrong — rows differ. Tag: **gold_issue**. Not re-triaged for this run. The tag is carried over from earlier runs; their note does not describe this run.
- `fs-034` (fieldservice, fieldservice.jsonl, trial 2): wrong — rows differ. Tag: **misread**. Not re-triaged for this run. The tag is carried over from earlier runs; their note does not describe this run.
- `fs-037` (fieldservice, fieldservice.jsonl, trial 2): refused — it needs a distinct count of months per technician, and checking that the count equals every month in last quarter is a distinct count of periods, which the intent cannot express. Tag: **grammar_gap**. Not re-triaged for this run. The tag is carried over from earlier runs; their note does not describe this run.
- `fs-034` (fieldservice, fieldservice.jsonl, trial 3): wrong — rows differ. Tag: **misread**. Not re-triaged for this run. The tag is carried over from earlier runs; their note does not describe this run.
- `fs-037` (fieldservice, fieldservice.jsonl, trial 3): refused — it needs a per-technician count of distinct calendar months with a completed work order, and a distinct count of periods is not expressible in this intent. Tag: **grammar_gap**. Not re-triaged for this run. The tag is carried over from earlier runs; their note does not describe this run.

## Where a baseline beat Ledgerline

None.

## Question-level accuracy

A question counts as right when it is right in more than half of its planned trials; a trial that did not finish counts as not right. The interval is over distinct questions.

| Schema | System | Model | Right | Gold |
|---|---|---|---|---|
| fieldservice | ledgerline | anthropic:claude-haiku-5-5 | 93.0% [81-98] (40/43) | fieldservice.jsonl |
