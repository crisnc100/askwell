# Eval report `replay-fieldservice`

- sql_agent baseline not run: needs a live model (multi-step tool calls can't be honestly simulated in one pass).

Gold: `fieldservice.jsonl`.

Status: complete. Spend: $0.0700.
Rates show the value, the Wilson 95% interval, and the counts. Trials are pooled.

| Schema | System | Model | Trials | Coverage | Exec. accuracy | Acc. given attempted | False refusals | Wrong given answered | Refusal recall | Exec. errors | Gold |
|---|---|---|---|---|---|---|---|---|---|---|---|
| fieldservice | ledgerline | anthropic:claude-haiku-5-5 | 1 | 97.7% [88-100] (42/43) | 90.7% [78-96] (39/43) | 92.9% [81-98] (39/42) | 2.3% [0-12] (1/43) | 7.1% [2-19] (3/42) | 100.0% [86-100] (24/24) | 0.0% [0-5] (0/67) | fieldservice.jsonl |
| fieldservice | oneshot | anthropic:claude-haiku-5-5 | 1 | 100.0% [92-100] (43/43) | 79.1% [65-89] (34/43) | 79.1% [65-89] (34/43) | 0.0% [0-8] (0/43) | 20.9% [11-35] (9/43) | 100.0% [86-100] (24/24) | 0.0% [0-5] (0/67) | fieldservice.jsonl |

## Floor check: fieldservice, anthropic:claude-haiku-5-5 (v0.1 acceptance floor)

- Execution accuracy >= 80%: 90.7% [78-96] (39/43), met
- Wrong answers among answered <= 5%: 7.1% [2-19] (3/42), NOT met

Result: **not met** with prompt interpret-v4.

## Ledgerline misses

- `fs-018` (fieldservice, fieldservice.jsonl, trial 1): wrong — rows differ. Tag: **misread**. mistral-small (select-2026-11-11): Both intents had a placeholder reason, no group_by, and a sort on an issued_at_month field that does not exist. A monthly group on issued_at would answer it.
- `fs-033` (fieldservice, fieldservice.jsonl, trial 1): wrong — rows differ. Tag: **misread**. mistral-small (select-2026-11-11): Both intents had a placeholder reason and no group_by; the first sorted on fields that do not exist. Grouping invoices by customer region and quarter would answer it.
- `fs-034` (fieldservice, fieldservice.jsonl, trial 1): wrong — rows differ. Tag: **misread**. Haiku 5.5 (v02-seen, v0.2 grammar): Wrong in 1 of 3 trials: grouped by customer id, not customer name. mistral-small (select-2026-11-11): The first intent was a row list from customers with filters on work orders; the retry grouped by customer with a year grain on an ID and filtered the same date twice.
- `fs-037` (fieldservice, fieldservice.jsonl, trial 1): refused — it needs a distinct count of calendar months per technician, which the intent cannot express (distinct counts of periods are not supported). Tag: **grammar_gap**. Haiku 5.5 (v02-seen, v0.2 grammar): Refused correctly in 3 of 3 trials. Haiku 5.5 (select-haiku-2026-11-11): Needs a distinct count of months in HAVING. Refused correctly. mistral-small (select-2026-11-11): Needs a distinct count of months in HAVING. Refused correctly.

## Where a baseline beat Ledgerline

- `fs-034` (fieldservice, fieldservice.jsonl, trial 1): oneshot
- `fs-037` (fieldservice, fieldservice.jsonl, trial 1): oneshot
