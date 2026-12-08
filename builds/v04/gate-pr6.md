# PR 6 live gate: why the second pass did not answer

Live Haiku 5.5, 3 trials each, ledgerline only, 2026-12-07, live mode. ASKWELL_FEATURES_ON=second_pass; no change to what Askwell answers. This run's records carry the new `second_pass_reason`, `second_pass_fills` and `second_pass_issue_codes`.

| | PR 5 (v04-pr5b-on) | PR 6 (v04-pr6-on) |
|---|---|---|
| v0.3 right in most trials | 73/96 | 73/96 |
| Wrong among answered, pooled | 10/226 (4.4%) | 7/224 (3.1%) |
| Refusal recall | 72/72 | 72/72 |
| Seen questions right (fieldservice.jsonl) | 41/43 | 43/43 |
| Seen wrong among answered | 2/126 | 2/129 |

## Second-pass non-answers, both runs (trials)

| In-schema question? | Reason | Fills | Trials | Questions |
|---|---|---|---|---|
| no (refusal items) | model refused | both refused | 144 | the 72 refusal items, correctly |
| yes | model refused | both refused | 52 | h3-072, 073, 074, 076, 078-082, 085, 086, 088, ... |
| yes | fills disagreed | both valid | 5 | h3-041, 071, 095 |
| yes | model refused | one refused, one valid | 5 | h3-058, 083, 084, 090 |
| yes | fill invalid | one invalid (calc_ref), one valid | 1 | h3-071 |
| yes | model refused | one invalid, one refused | 1 | h3-094 |

## Reading
- The second pass's non-answers are dominated by the model refusing both fills on questions the form cannot express (advisor-3.md found h3-080, 092 and 094 inexpressible; the rest of that list needs round-two capabilities). That is the refusal working, not a leak.
- The split cases (one fill valid, the other refused, invalid or a different reading) are 11 trials across 7 questions. Answering on one valid fill is what PR 3's one-fill run showed raises wrong answers (6.6%), so it stays a refusal.
- No generic defect like PR 5's ordering bug shows up. Per the checkpoint (plan.md), no prompt iteration on seen questions: freeze next.
