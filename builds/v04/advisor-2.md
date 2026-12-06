## 1. SCOPE VERDICT

**Over-built** — an ordered list of 14 operations is a query language the model must program, yet 18 of the 19 closable difficult questions fit one fixed order. The direction also lacks the two things that protect the result: a check that keeps wrong answers under 5%, and protection for the 62 already right.

## 2. ADVISORY

**Decision 1: what closes the difficult tier.** I classified all 27 difficult gold SQLs by the new capabilities each needs.

| New capabilities needed | Count | Questions |
|---|---|---|
| One | 6 | h3-070, 095 (share of group total); 071 (metric arithmetic); 083 (grouped percentile); 084 (top row within group); 072 ("every site has") |
| Two | 13 | h3-073, 075, 076, 077, 080, 085, 086, 087, 089, 090, 092, 094, 096 |
| Three or more, or a one-off shape | 5 | h3-074, 079, 082, 088, 091 |
| Out of reach | 3 | h3-078 (repair matched to a later repair), 081 (longest streak), 093 (pairs of parts) |

What each capability buys among the 19 closable:

| Capability | Difficult questions | Verdict |
|---|---|---|
| Keep-zero | 5, plus medium h3-037, 050, 060 | Round one |
| Metric arithmetic | 5 | Round one |
| Share of group total | 5 | Round one |
| Rank or top-n within group | 4 | Round one |
| Grouped percentile | 3 | Round one |
| Grouping on top of `per` | 3 | Round one |
| Running total | 2 | Round two |
| Previous row | 2 | Round two |
| Compare to group average | 1 | Round two |
| "Every related row has" | 1 | Round two |
| Computed buckets | 0 (medium h3-058 only) | Cut |

- **Round one makes 13 difficult questions expressible; all ten make 19.** The last four capabilities buy six questions between them.
- **Expressible ceiling:** 79/96 with round one, 85/96 with all ten.
- **Realistic on v0.3 as seen:** 72–78. This is my estimate, assuming half to two-thirds of expressible difficult questions convert; one-shot with free SQL gets only 15 of 27.
- **Realistic on a blind v0.4 of the same mix:** 68–74. ADR-008 predicted 70–82% and measured 64.6%.
- **Level with one-shot's 78 is the best case on Haiku.**

**Use fixed slots, not an ordered list.** Eighteen of the 19 follow one order: pre-aggregate (`per` or keep-zero), group and metrics, window columns, arithmetic on named columns, filter, order, limit. Only h3-076 needs a window before grouping.

- Add optional slots to the existing intent and let code own the order.
- This removes a class of wrong answers where the model picks the wrong order, such as h3-092's filter-after-share.
- It keeps "fills a form" literally true; an operator list is a program, and a careful reader will say so.
- It reuses the existing validated plan (`askwell/core/validate.py:265`) instead of replacing it.

**Decision 2: reliability, in the order I would push.**

1. **Route; do not grow the main prompt.**
   - Keep interpret-v4 unchanged as the first pass and send only its refusals to an extended-form second pass.
   - Adding `per` to the main prompt cost h3-041 (right 3 of 3 on v3, refused on v4) and was used in 0 of 299 recorded attempts (`builds/two-step/report.md:29-30`).
   - Refusal is a stable router: 92 of 96 questions had the same outcome in all three trials.
   - Recordings stay valid, the 62 cannot regress, and extra cost lands on about a third of questions.
   - The 24 refusal questions also escalate, so gate the second pass at 24/24 refusal recall.

2. **Two fills must return the same rows, compared in code.**
   - I simulated this on the v0.3 trial outcomes: wrong per run falls from 2.67 to 1.33, and wrong among answered from 4.1% to 2.2%, for one right answer lost.
   - One of the remaining 1.33 is the h3-065 row-cap artifact.
   - The sample is small (five real wrong trials), so treat this as direction, not a rate.
   - Without the rule, the difficult tier needs about 90% precision to stay under 5% at roughly 78 answered; with it, about 80%.
   - Cost doubles to about $0.0014 per question; run in parallel, latency stays near today's.

3. **Raise `max_tokens` for the second pass** (`askwell/config.py:118`, 1,024). h3-091 was cut off in every trial, and 10 of 381 calls overall (`docs/adr/ADR-008-accuracy-v03.md:234`). Longer forms will hit this more.

4. **Keep few-shot examples on the made-up schema** (`askwell/pipeline/prompt.py:26-158`): one per new slot, plus a refusal at each boundary.

5. **Try effort `medium` on the second pass** (`askwell/config.py:88`) before any plan-then-fill call. Cut the separate planning call; nothing in the repo shows it helps.

6. **Cut cross-model checking with the configured second model.** Gemma scored 23/43 against Haiku's 35/43 (`docs/adr/ADR-004-model-choice.md:261-263`), so it would dispute right answers. A check needs a peer or stronger model (question 1).

7. **Do not plan on structured output.** The API refused the current schema as too large (`ADR-004:232`), and a bigger one will not fit.

**Decision 3: clarification.**

- **Build it as the outcome of disagreement.** When the two fills differ, code renders both readings and asks. That merges Cristian's "second check" and "follow-up" ideas into one mechanism. Even fs-024, the ambiguous-date question, was wrong in only 1 of 3 trials, so disagreement would have surfaced it.
- **Cut model-flagged and validator-flagged ambiguity for now.** Every false clarification costs a right answer, and nothing measures that yet.
- **Scoring.** Add a `clarified` outcome (`askwell/bench/metrics.py:11`):
  - On an answerable question it is not right and not counted among answered, like a refusal. Report its rate with a cap fixed in advance.
  - On a refusal question it is a miss.
  - Ambiguous v0.4 questions get their own row, like refusal recall, with two or three gold readings each. Right means it asked and offered the gold readings.
  - "Right after one pick" is a secondary line, never the headline.

**Decision 4: sequence.**

1. **Setup.**
   - Fix the v0.4 writer brief and hash the set as pending; the writer never sees the slot list.
   - Add `holdout-v03.jsonl` to the seen list (`scripts/check_holdout.py:42-45`).
   - Add the `clarified` outcome and the ambiguous category to the scorer.
2. **Two-fill agreement and clarification on the current grammar.** It lowers wrong answers before coverage adds risk, and it is measurable alone.
3. **Second-pass skeleton, keep-zero, metric arithmetic, three-field computed value (h3-063).**
4. **Share of group total and rank within group.** Reuse the existing tie rule (`tied_at_cutoff`), or ties will produce wrong answers as ho-028 did.
5. **Grouped percentile and grouping on `per`.** Hand-build the percentile so SQLite and Postgres agree, as median does.
6. **Checkpoint.** Start round two only if at least half the expressible difficult questions convert on v0.3 as seen. If not, the model is the limit, not the grammar.
7. **Freeze, then run v0.4 paired.** Run main, the final code and one-shot together, with predictions written first.

Gate each PR per ADR-008 on v0.3 as seen and the CSV per-database rule.

**Templates.** They do not move right/96, because the scorer compares rows. Ship them after the freeze, with code choosing the chart from the intent shape. An AI-picked template changes the prompt and invalidates recordings for no accuracy gain.

## 3. QUESTIONS

1. **Must Askwell beat one-shot's 78, and if so may the second pass use a stronger model than Haiku?** ADR-004:134 says never step up, and Haiku is covered by plan credits. Recommended: allow one tier up for the second pass only, measured beside Haiku on v0.3 as seen before the freeze. Haiku alone likely ends level with one-shot at best.

2. **Is "the AI fills a form" the claim to defend, or is "the AI writes a checked plan" acceptable?** Recommended: the form, so fixed slots. It costs one difficult question (h3-076).

3. **Does v0.4 keep 27 difficult of 96, with ambiguous questions added on top?** Recommended: yes, keep 36/33/27 and add about 10 ambiguous as their own row. The paired run makes the gain honest under any mix, but a lighter mix after 0/27 will read as steering.

4. **Does a direct answer to an ambiguous question, using one valid reading, count toward the 5% wrong limit?** Recommended: no. Report it as "answered without asking"; only a reading outside the gold list counts as wrong.
