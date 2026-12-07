# Eval report `v04-pr5b-seen-on`

- sql_agent baseline not run: needs a live model (multi-step tool calls can't be honestly simulated in one pass).

Gold: `fieldservice.jsonl`.

Status: complete. Spend: $0.2761.
Rates show the value, the Wilson 95% interval, and the counts. Trials are pooled.

| Schema | System | Model | Trials | Coverage | Exec. accuracy | Acc. given attempted | False refusals | Wrong given answered | Refusal recall | Exec. errors | Gold |
|---|---|---|---|---|---|---|---|---|---|---|---|
| fieldservice | ledgerline | anthropic:claude-haiku-5-5 | 3 | 97.7% [93-99] (126/129) | 96.1% [91-98] (124/129) | 98.4% [94-100] (124/126) | 2.3% [1-7] (3/129) | 1.6% [0-6] (2/126) | 100.0% [95-100] (72/72) | 0.0% [0-2] (0/201) | fieldservice.jsonl |

## Floor check: fieldservice, anthropic:claude-haiku-5-5 (v0.1 acceptance floor)

- Execution accuracy >= 80%: 96.1% [91-98] (124/129), met
- Wrong answers among answered <= 5%: 1.6% [0-6] (2/126), met

Result: **met** with prompt interpret-v4.

## Ledgerline misses

- `fs-034` (fieldservice, fieldservice.jsonl, trial 1): refused — no valid query after 2 attempts (fan_out, invalid_order_by, unknown_metric). Tag: **misread**. Not re-triaged for this run. The tag is carried over from earlier runs; their note does not describe this run.
- `fs-037` (fieldservice, fieldservice.jsonl, trial 1): refused — it needs a distinct count of months per technician (every month of last quarter must appear), and the intent cannot count distinct calendar periods. Tag: **grammar_gap**. Not re-triaged for this run. The tag is carried over from earlier runs; their note does not describe this run.
- `fs-034` (fieldservice, fieldservice.jsonl, trial 2): wrong — rows differ. Tag: **misread**. Not re-triaged for this run. The tag is carried over from earlier runs; their note does not describe this run.
- `fs-034` (fieldservice, fieldservice.jsonl, trial 3): wrong — rows differ. Tag: **misread**. Not re-triaged for this run. The tag is carried over from earlier runs; their note does not describe this run.
- `fs-037` (fieldservice, fieldservice.jsonl, trial 3): refused — Finding technicians with a completed work order in every month of last quarter needs a distinct count of months per technician, and the intent cannot express a distinct count of periods or the nested per-technician aggregation that would require.. Tag: **grammar_gap**. Not re-triaged for this run. The tag is carried over from earlier runs; their note does not describe this run.

## Where a baseline beat Ledgerline

None.

## Question-level accuracy

A question counts as right when it is right in more than half of its planned trials; a trial that did not finish counts as not right. The interval is over distinct questions.

| Schema | System | Model | Right | Gold |
|---|---|---|---|---|
| fieldservice | ledgerline | anthropic:claude-haiku-5-5 | 95.3% [85-99] (41/43) | fieldservice.jsonl |
