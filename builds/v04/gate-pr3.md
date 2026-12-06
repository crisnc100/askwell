# PR 3 live gate: second pass on refusal, with keep-zero, metric arithmetic and three-field values

Live Haiku 5.5, 3 trials each, ledgerline only, 2026-12-05/06, run by the orchestrator in live mode (no recordings written). First pass interpret-v4 unchanged; second pass interpret-second-v1.

## v0.3 held-out questions (now seen)

| | second pass off (v04-agree-off) | one-fill second pass (v04-pass2-on) | two-fill second pass, must agree (v04-pass2a-on) |
|---|---|---|---|
| Right in most trials | 63/96 | 66/96 | 66/96 |
| Wrong among answered, pooled | 5/191 (2.6%) | 14/213 (6.6%) | 7/202 (3.5%) |
| Second pass answered: right / wrong (trials) | — | 16 / 6 | 11 / 1 |
| Refusal recall | 72/72 | 72/72 | 72/72 |
| Spend | $0.26 | $0.40 | $0.55 |

- The one-fill second pass broke the 5% limit: its wrong answers came from questions it read differently each trial (h3-058 three ways, h3-071 once) and one it read the same wrong way twice (h3-050 grouped by id without the name).
- With two fills that must return the same rows, the second pass answered 12 trials with 1 wrong (h3-058, trial 3). Gained over off: h3-037, h3-063, h3-075, all right in most trials; lost none. The other wrong trials (h3-045, h3-048, h3-065, h3-066) come from the unchanged first pass and vary run to run; h3-065 is the known row-cap gold issue.

## Seen questions (fieldservice.jsonl, 43)

| | second pass off (v04-pass2-seen-off) | two-fill second pass (v04-pass2a-seen-on) |
|---|---|---|
| Right in most trials | 40/43 | 40/43 |
| Wrong among answered | 5/127 | 6/127 |
| Second pass answered | — | 0 (refused all 74 trials it saw) |

Every seen-set wrong answer comes from the first pass in both runs (fs-024, fs-034, fs-038, fs-043). The one-fill second pass on the seen set (v04-pass2-seen-on) scored 42/43 with 3/127 wrong.

## Verdict

The gate passes with `second_agree` on: right answers up 3 on the v0.3 questions, wrong among answered 3.5% (under 5%), refusal recall unchanged, no question lost. `second_pass` stays off by default in code so the committed replay report keeps reproducing; it is turned on for the demo through the deployment's ASKWELL_FEATURES_ON. Not yet measured: the Spider and CSV-upload per-database rule of ADR-008; to be run before the freeze (PR 7).
