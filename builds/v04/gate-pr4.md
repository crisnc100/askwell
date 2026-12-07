# PR 4 live gate: share of a group's total, top N within each group, names in the second prompt

Live Haiku 5.5, 3 trials each, ledgerline only, 2026-12-07, live mode (no recordings written). ASKWELL_FEATURES_ON=second_pass with the new `share` and `rank_within` slots on; second prompt interpret-second-v2. Baseline: PR 3 as merged (v04-pass2a-on, v04-pass2a-seen-on).

| v0.3 held-out questions | PR 3 (v04-pass2a-on) | PR 4 (v04-pr4-on) |
|---|---|---|
| Right in most trials | 66/96 | 70/96 |
| Wrong among answered, pooled | 7/202 (3.5%) | 9/215 (4.2%) |
| Second pass answered: right / wrong (trials) | 11 / 1 | 22 / 1 |
| Refusal recall | 72/72 | 72/72 |
| Spend | $0.55 | $0.58 |

- Gained (right in most trials): h3-050, h3-060, h3-070, h3-077, h3-084. Lost: h3-048, a first-pass question whose model groups by technician id without the name in some trials (wrong in 2 trials here, 1 in PR 3's run); the first pass is unchanged, so this is run-to-run variation.
- The second pass's one wrong answer is h3-058 again (aging buckets, a shape the form cannot express). Every other wrong trial comes from the unchanged first pass (h3-038, h3-044, h3-047, h3-048, and h3-065, the known row-cap gold issue).

| Seen questions (fieldservice.jsonl) | PR 3 (v04-pass2a-seen-on) | PR 4 (v04-pr4-seen-on) |
|---|---|---|
| Right in most trials | 40/43 | 41/43 |
| Wrong among answered | 6/127 | 4/126 |

Verdict: the gate passes. Right answers 66 → 70 of 96 on the v0.3 questions, wrong among answered 4.2% (under 5%), refusal recall unchanged. Both slots stay on by default; they are reachable only through the second pass, which the demo has on.
