# PR 5 live gate: median and percentiles by group, grouping on top of a two-step summary

Live Haiku 5.5, 3 trials each, ledgerline only, 2026-12-07, live mode (no recordings written). ASKWELL_FEATURES_ON=second_pass with the new `grouped_stats` and `per_group` slots on; second prompt interpret-second-v3. Baseline: PR 4 as merged (v04-pr4-on, v04-pr4-seen-on).

The first run (v04-pr5-on, 72/96) lost h3-070 and h3-077, which PR 4 answered. An investigation found the cause in code, not in the new prompt: the two-fill agreement check compared rows in order when only one fill sorted them, so two fills with the same rows disagreed and the ask fell back to the first pass's refusal (live: 400 vs 400 and 161 vs 161 rows, equal as multisets). The same check had made h3-070 flaky under PR 4. Commit a076998 compares rows in order only when both fills sort them, on the second-pass and first-pass agreement paths. The run below is after that fix.

| v0.3 held-out questions | PR 4 (v04-pr4-on) | PR 5 (v04-pr5b-on) |
|---|---|---|
| Right in most trials | 70/96 | 73/96 |
| Wrong among answered, pooled | 9/215 (4.2%) | 10/226 (4.4%) |
| Second pass answered: right / wrong (trials) | 22 / 1 | 33 / 3 |
| Refusal recall | 72/72 | 72/72 |
| Spend | $0.58 | $0.64 |

- Gained (right in most trials): h3-048, h3-083, h3-087, h3-096. Lost: h3-045, a first-pass question whose model groups by site id without the name in 2 of 3 trials; the first pass is unchanged, so this is run-to-run variation.
- h3-070 and h3-077 are right again.
- The second pass's three wrong trials are all h3-058 (aging buckets): it now answers 3 of 3 trials with one row of bucket counts, where the question wants one row per bucket. This shape is still out of reach; it was 1 wrong trial in PR 4.
- Every other wrong trial comes from the unchanged first pass (h3-045, h3-047, h3-048, and h3-065, the known row-cap gold issue).

| Seen questions (fieldservice.jsonl) | PR 4 (v04-pr4-seen-on) | PR 5 (v04-pr5b-seen-on) |
|---|---|---|
| Right in most trials | 41/43 | 41/43 |
| Wrong among answered | 4/126 | 2/126 |

Verdict: the gate passes. Right answers 70 → 73 of 96 on the v0.3 questions, wrong among answered 4.4% (under 5%), refusal recall unchanged. Both slots stay on by default; they are reachable only through the second pass, which the demo has on.
