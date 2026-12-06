# PR 2 live gate: two attempts must agree (`agree`)

v0.3 held-out questions (now seen), live Haiku 5.5, interpret-v4, 3 trials each, ledgerline only, run 2026-12-05 by the orchestrator. Reports: evals/reports/v04-agree-off.md, evals/reports/v04-agree-on.md. Their recordings are not committed: both runs wrote to the one shared recordings file, where the later run's entries replace the earlier's, so committing them would have changed answers other reports replay.

| | agree off | agree on |
|---|---|---|
| Right in most trials | 63/96 | 56/96 |
| Wrong among answered, pooled | 5/191 (2.6%) | 5/171 (2.9%) |
| Asked instead of answering (trials) | 0 | 19 (12 questions) |
| Refusal recall | 72/72 | 72/72 |
| Spend | $0.26 | $0.51 |

Question by question (majority of 3): 56 right in both, 32 refused in both. agree turned 5 right answers into a clarifying question, 1 into a refusal and 1 into a wrong answer; it removed the wrong answer on h3-046 only. Both remaining wrong questions (h3-048, h3-065) are wrong in both runs: the two attempts agree on the same misreading, so agreement cannot catch them. h3-065 is the known row-cap gold issue.

Verdict: the gate fails. `agree` stays off by default. The clarify path (try page choices, pick endpoint, eval scoring) ships switched off; its measured cost and benefit are this note. Wrong answers are already under the 5% limit without it, so the next PRs aim at coverage.
