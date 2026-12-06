# Eval report `v04-pass2-seen-on`

- sql_agent baseline not run: needs a live model (multi-step tool calls can't be honestly simulated in one pass).

Gold: `fieldservice.jsonl`.

Status: complete. Spend: $0.1838.
Rates show the value, the Wilson 95% interval, and the counts. Trials are pooled.

| Schema | System | Model | Trials | Coverage | Exec. accuracy | Acc. given attempted | False refusals | Wrong given answered | Refusal recall | Exec. errors | Gold |
|---|---|---|---|---|---|---|---|---|---|---|---|
| fieldservice | ledgerline | anthropic:claude-haiku-5-5 | 3 | 98.4% [95-100] (127/129) | 96.1% [91-98] (124/129) | 97.6% [93-99] (124/127) | 1.6% [0-5] (2/129) | 2.4% [1-7] (3/127) | 100.0% [95-100] (72/72) | 0.0% [0-2] (0/201) | fieldservice.jsonl |

## Floor check: fieldservice, anthropic:claude-haiku-5-5 (v0.1 acceptance floor)

- Execution accuracy >= 80%: 96.1% [91-98] (124/129), met
- Wrong answers among answered <= 5%: 2.4% [1-7] (3/127), met

Result: **met** with prompt interpret-v4.

## Ledgerline misses

- `fs-034` (fieldservice, fieldservice.jsonl, trial 1): wrong — rows differ. Tag: **misread**. Not re-triaged for this run. The tag is carried over from earlier runs; their note does not describe this run.
- `fs-037` (fieldservice, fieldservice.jsonl, trial 1): refused — it needs a count of distinct months per technician, checked against every month of last quarter. Counting distinct periods per group is not expressible, and nesting the per-technician month groups would go beyond the two-step aggregation the intent supports.. Tag: **grammar_gap**. Not re-triaged for this run. The tag is carried over from earlier runs; their note does not describe this run.
- `fs-043` (fieldservice, fieldservice.jsonl, trial 1): wrong — rows differ. Tag: **misread**. Not re-triaged for this run. The tag is carried over from earlier runs; their note does not describe this run.
- `fs-024` (fieldservice, fieldservice.jsonl, trial 2): wrong — rows differ. Tag: **gold_issue**. Not re-triaged for this run. The tag is carried over from earlier runs; their note does not describe this run.
- `fs-037` (fieldservice, fieldservice.jsonl, trial 2): refused — it needs a count of distinct calendar months per technician (to confirm all three months of last quarter are covered), and a distinct count of periods is not expressible in this intent. Tag: **grammar_gap**. Not re-triaged for this run. The tag is carried over from earlier runs; their note does not describe this run.

## Where a baseline beat Ledgerline

None.

## Question-level accuracy

A question counts as right when it is right in more than half of its planned trials; a trial that did not finish counts as not right. The interval is over distinct questions.

| Schema | System | Model | Right | Gold |
|---|---|---|---|---|
| fieldservice | ledgerline | anthropic:claude-haiku-5-5 | 97.7% [88-100] (42/43) | fieldservice.jsonl |
