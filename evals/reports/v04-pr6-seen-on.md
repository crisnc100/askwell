# Eval report `v04-pr6-seen-on`

- sql_agent baseline not run: needs a live model (multi-step tool calls can't be honestly simulated in one pass).

Gold: `fieldservice.jsonl`.

Status: complete. Spend: $0.2692.
Rates show the value, the Wilson 95% interval, and the counts. Trials are pooled.

| Schema | System | Model | Trials | Coverage | Exec. accuracy | Acc. given attempted | False refusals | Wrong given answered | Refusal recall | Exec. errors | Gold |
|---|---|---|---|---|---|---|---|---|---|---|---|
| fieldservice | ledgerline | anthropic:claude-haiku-5-5 | 3 | 100.0% [97-100] (129/129) | 98.4% [95-100] (127/129) | 98.4% [95-100] (127/129) | 0.0% [0-3] (0/129) | 1.6% [0-5] (2/129) | 100.0% [95-100] (72/72) | 0.0% [0-2] (0/201) | fieldservice.jsonl |

## Floor check: fieldservice, anthropic:claude-haiku-5-5 (v0.1 acceptance floor)

- Execution accuracy >= 80%: 98.4% [95-100] (127/129), met
- Wrong answers among answered <= 5%: 1.6% [0-5] (2/129), met

Result: **met** with prompt interpret-v4.

## Second pass: why it did not answer

Every ask that went to the second pass, refusal questions included.

| Schema | System | Model | Gold | Ran | Answered | Not answered, by reason |
|---|---|---|---|---|---|---|
| fieldservice | ledgerline | anthropic:claude-haiku-5-5 | fieldservice.jsonl | 75 | 3 | the model refused: 72 |

## Ledgerline misses

- `fs-024` (fieldservice, fieldservice.jsonl, trial 3): wrong — rows differ. Tag: **gold_issue**. Not re-triaged for this run. The tag is carried over from earlier runs; their note does not describe this run.
- `fs-043` (fieldservice, fieldservice.jsonl, trial 3): wrong — rows differ. Tag: **misread**. Not re-triaged for this run. The tag is carried over from earlier runs; their note does not describe this run.

## Where a baseline beat Ledgerline

None.

## Question-level accuracy

A question counts as right when it is right in more than half of its planned trials; a trial that did not finish counts as not right. The interval is over distinct questions.

| Schema | System | Model | Right | Gold |
|---|---|---|---|---|
| fieldservice | ledgerline | anthropic:claude-haiku-5-5 | 100.0% [92-100] (43/43) | fieldservice.jsonl |
