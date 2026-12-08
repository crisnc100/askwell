# v0.4 predictions, written before the sealed set is opened (2026-12-07)

The sealed v0.4 held-out set (/Users/cortega/Documents/Projects/ledgerline/sealed-v04/holdout-v04.jsonl, sha 6ecf2eec…, pending in evals/gold/MANIFEST.json revision 9) has not been opened by anyone working on v0.4. It was written blind by another vendor's model from builds/v04/holdout-writer-brief.md: the v0.3 mix, plus ambiguous questions, realistic business wording, and unordered answers kept under the row cap. It is opened once, after this file is committed, and nothing is tuned on it afterwards.

## Runs (all live, Claude Haiku 5.5 unless noted, 3 trials, majority of trials)
1. **Before:** main at 6aa2a01 (v0.3's answers plus the v0.4 scorer; no second pass).
2. **Final:** main as deployed (second_pass on, link_roles off).
3. **One-shot baseline:** the model writes SQL directly, as in v0.3's comparison.
4. **One tier up:** Final on Claude Sonnet 5.5, reported as its own row.

## Predictions (in-schema questions right in most trials; percentages because the set's size is not known before opening)
| | Right | Wrong among answered | Refusal recall |
|---|---|---|---|
| Before | 62–67% | 2–5% | ≥ 95% |
| Final (Haiku) | 67–74% (advisor-3: 67–71 of 96 at v0.3's size) | 3–6% | ≥ 95% |
| One-shot (Haiku) | 74–82% | 7–12% | lower than Askwell's |
| Final (Sonnet) | above Final on Haiku, by 3–10 points | at or under Haiku's | ≥ 95% |

- The gain from Before to Final will be smaller than on v0.3 as seen (+10): half to three-quarters of it is expected to carry over. Most of what's left is questions the form cannot express (running totals, previous row, comparisons with group averages, "every related row").
- Ambiguous questions are reported on their own line as "answered without asking" (the `agree` switch is off), not counted as right or wrong.

## Rules fixed before opening
- If Final's wrong among answered is above 5%, the result is published as measured, with the misses named; no tuning on the set (Cristian, 2026-12-07).
- Scoring stays strict: right values in a different layout (as with v0.3's h3-058, one row of bucket columns where the gold has one row per bucket) count as wrong, and are named when they occur.
- After opening, holdout-v04.jsonl joins the seen list; any later round (v0.5) needs a new sealed set.
