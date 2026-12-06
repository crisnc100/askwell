# Eval report `v04-pass2-seen-off`

- sql_agent baseline not run: needs a live model (multi-step tool calls can't be honestly simulated in one pass).

Gold: `fieldservice.jsonl`.

Status: complete. Spend: $0.1337.
Rates show the value, the Wilson 95% interval, and the counts. Trials are pooled.

| Schema | System | Model | Trials | Coverage | Exec. accuracy | Acc. given attempted | False refusals | Wrong given answered | Refusal recall | Exec. errors | Gold |
|---|---|---|---|---|---|---|---|---|---|---|---|
| fieldservice | ledgerline | anthropic:claude-haiku-5-5 | 3 | 98.4% [95-100] (127/129) | 94.6% [89-97] (122/129) | 96.1% [91-98] (122/127) | 1.6% [0-5] (2/129) | 3.9% [2-9] (5/127) | 100.0% [95-100] (72/72) | 0.0% [0-2] (0/201) | fieldservice.jsonl |

## Floor check: fieldservice, anthropic:claude-haiku-5-5 (v0.1 acceptance floor)

- Execution accuracy >= 80%: 94.6% [89-97] (122/129), met
- Wrong answers among answered <= 5%: 3.9% [2-9] (5/127), met

Result: **met** with prompt interpret-v4.

## Ledgerline misses

- `fs-034` (fieldservice, fieldservice.jsonl, trial 1): wrong — rows differ. Tag: **misread**. Not re-triaged for this run. The tag is carried over from earlier runs; their note does not describe this run.
- `fs-037` (fieldservice, fieldservice.jsonl, trial 1): refused — it needs a distinct count of calendar months per technician, which the intent cannot express. A per-technician count of months cannot be built from one grouped step, and nesting is not allowed. Tag: **grammar_gap**. Not re-triaged for this run. The tag is carried over from earlier runs; their note does not describe this run.
- `fs-038` (fieldservice, fieldservice.jsonl, trial 1): wrong — rows differ. Tag: **misread**. Not re-triaged for this run. The tag is carried over from earlier runs; their note does not describe this run.
- `fs-034` (fieldservice, fieldservice.jsonl, trial 2): wrong — rows differ. Tag: **misread**. Not re-triaged for this run. The tag is carried over from earlier runs; their note does not describe this run.
- `fs-037` (fieldservice, fieldservice.jsonl, trial 2): refused — checking that each technician has work completed in every month of the quarter needs a distinct count of months per technician, and the intent cannot count distinct periods within groups. Tag: **grammar_gap**. Not re-triaged for this run. The tag is carried over from earlier runs; their note does not describe this run.
- `fs-043` (fieldservice, fieldservice.jsonl, trial 2): wrong — rows differ. Tag: **misread**. Not re-triaged for this run. The tag is carried over from earlier runs; their note does not describe this run.
- `fs-043` (fieldservice, fieldservice.jsonl, trial 3): wrong — rows differ. Tag: **misread**. Not re-triaged for this run. The tag is carried over from earlier runs; their note does not describe this run.

## Where a baseline beat Ledgerline

None.

## Question-level accuracy

A question counts as right when it is right in more than half of its planned trials; a trial that did not finish counts as not right. The interval is over distinct questions.

| Schema | System | Model | Right | Gold |
|---|---|---|---|---|
| fieldservice | ledgerline | anthropic:claude-haiku-5-5 | 93.0% [81-98] (40/43) | fieldservice.jsonl |
