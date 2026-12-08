# Advisory brief: v0.4 checkpoint (plan step 6) — start round two or freeze?

## THE ASK
Cristian wants Askwell's held-out "questions right" number higher while keeping the brand: the AI only fills a typed form, never writes SQL, never sees rows. Wrong among answered must stay at or under 5%. The plan (builds/v04/plan.md) says: "Round two, only if round one converts at least half of the newly expressible difficult questions on v0.3-as-seen: running total, previous row, compare to group average, 'every related row has'." Then step 7 freezes and measures on a sealed, never-seen v0.4 set (same mix plus ambiguous questions), Haiku plus one tier up.

## WHAT WE KNOW
- Round one (PRs 3-5, all merged and live) added second-pass slots: keep-zero, metric arithmetic, three-field computed, share of group total, rank within group, grouped median/percentile, grouping over per. Gate notes: builds/v04/gate-pr3.md .. gate-pr5.md.
- v0.3 held-out (seen during this work), Haiku 5.5, 3 trials majority: 63/96 before (v04-agree-off) -> 73/96 now (v04-pr5b-on). Wrong among answered 10/226 = 4.4% (limit 5%). Refusal recall 72/72. Seen set 41/43.
- Difficult tier (h3-070..096, 27 questions): 0 right before, 7 right now (h3-070, 075, 077, 083, 084, 087, 096). advisor-2.md said round one makes 13 expressible -> 7/13 = 54%, just over the bar. Non-difficult gains: h3-037, 050, 060, 063; lost h3-045 (first-pass noise).
- Still wrong difficult: h3-071, 072, 073, 074, 076, 078, 079, 080, 081, 082, 085, 086, 088, 089, 090, 091, 092, 093, 094, 095. Triage tags of all 23 current misses: grammar_gap 20, misread 2, gold_issue 1 (evals/triage/fieldservice.yaml).
- The second pass's wrong answers: h3-058 (aging buckets, answered in the wrong shape 3/3 — one row of counts vs one row per bucket). Other wrongs are the unchanged first pass.
- Round two would buy at most ~6 questions per advisor-2.md (running total 2, previous row 2, compare to group average 1, every related row 1).
- Each round-one PR took one build + live gate + review cycle; live gates cost ~$0.65+$0.28 each.

## CURRENT DIRECTION
Start round two as the plan allows (the bar is met), as one PR or two, with the same gate. Then freeze.

## DECISIONS IN PLAY
1. Round two now, or freeze and measure on sealed v0.4 first? (Is 7/13 a real conversion or partly fitted to seen questions; does each new slot raise wrong-answer risk near the 5% limit?)
2. If round two: which of the four capabilities are worth it, and one PR or two?
3. Should h3-058's systematic wrong shape be fixed (a refusal rule or a bucket slot) before the freeze?

## READ FIRST
- /Users/cortega/Documents/Projects/ledgerline/ledgerline-accuracy-v04/builds/v04/plan.md
- /Users/cortega/Documents/Projects/ledgerline/ledgerline-accuracy-v04/builds/v04/advisor-2.md
- /Users/cortega/Documents/Projects/ledgerline/ledgerline-accuracy-v04/builds/v04/gate-pr5.md
- /Users/cortega/Documents/Projects/ledgerline/ledgerline-accuracy-v04/evals/reports/v04-pr5b-on.md
- /Users/cortega/Documents/Projects/ledgerline/ledgerline-accuracy-v04/evals/gold/holdout-v03.jsonl (the difficult questions' gold SQL)
Do NOT open anything under /Users/cortega/Documents/Projects/ledgerline/sealed-v04/.
