## 1. SCOPE VERDICT

**Over-built** — round two adds four new slots for about 2–3 questions, while the slots already shipped lose 11 of 21 trials on questions they can express, for a reason the eval does not record.

## 2. ADVISORY

**Decision 1: do not start round two; do one small diagnostic PR, then freeze.**

- **The bar is met, and more clearly than 7/13 suggests.** I hand-wrote intents for the six unconverted "expressible" questions and ran them through `validate`. Three are not expressible in the shipped form:
  - h3-080 needs a dense-rank column; `rank_within` only keeps the top N, and there is no rank metric.
  - h3-092 needs one share minus another; the validator refuses a calc on a share (`calc_ref`).
  - h3-094 needs a related total inside `per` (`related_misuse`), and its "fraction of jobs with parts" column has no form.
  - So the true figure is 7 of 10 (70%).
- **The same discount applies to round two.** `advisor-2.md` counted capabilities, not compositions, and overcounted round one by 3 of 13.
  - Its "at most 6" is really 5: h3-076 needs a window before grouping, which the fixed order rules out (`advisor-2.md:38`, `:102`).
  - Each of the five needs a second new thing beyond the slot. For example, h3-086 needs a hidden leading month, and h3-073 needs a filter against a window column.
  - My estimate is 2–3 on v0.3-as-seen, and fewer blind.
- **The bigger loss is in what already shipped.** Seven expressible questions were answered in only 10 of 21 trials:

  | Question | Trials answered (of 3) |
  |---|---|
  | h3-070, 075, 083, 084 | 2 each |
  | h3-071, 095 | 1 each |
  | h3-090 | 0 |

  - h3-090 is expressible: my intent validates and matches gold on a scratch SQLite copy of the seed. Postgres was unreachable from my sandbox, so that is not a Postgres check.
  - The demo asks once, not best of three, so a user sees "I can't" on these about half the time.
- **Nobody can say why those trials were lost.** The service knows whether a fill refused, was invalid, or the two fills disagreed (`askwell/pipeline/service.py:753-757`, `:799`). The eval writes all three as `"refused"` (`askwell/bench/systems.py:113-114`), and the report prints the first pass's reason.
  - PR 5's false-disagreement bug cost two questions and was found only by investigation (`gate-pr5.md:5`).
  - **Push for:** record the second pass's non-answer reason in the eval detail, with no behaviour change, and re-run the v0.3 gate once (about $0.64).
  - If disagreement dominates, fix it generically, as `a076998` did. If the model is refusing, allow at most one prompt iteration, then freeze.
- **"Freeze and measure first" is not a hedge.** Once v0.4 is opened it is seen, so a later round two could not be measured blind without a new sealed set. Treat round two as v0.5 with its own set, decided by where v0.4's misses fall.
- **Second-pass precision is only known in-sample.** The 33 right / 3 wrong trials come from the same 96 questions that drove the PR 4 prompt change and the agreement fix. On the seen set the second pass answered 0 of 74 trials (`gate-pr3.md:26`), so there is no independent read.
- **Wrong-answer headroom is one trial.** At 10/226, an 11th wrong trial still passes (4.9%) and a 12th fails (5.3%). Three of the ten are h3-065, the row-cap gold issue that v0.4's writer rule removes (`brief-pr1.md:15`).

**Decision 2: if you overrule and build round two.**

- Make it one PR.
- First hand-write the five target intents as an expressibility test, as `tests/bench/test_expressible_v03.py` did for Spider. Round one skipped this for the difficult tier, which is how 3 of 13 turned out inexpressible.

**Decision 3: leave h3-058 alone; neither a refusal rule nor a bucket slot.**

- **Its numbers are right.** I re-ran the three recorded intents on the scratch SQLite copy. Each returns the gold's four buckets exactly, as one row of eight columns instead of four rows of three:

  | Bucket | Count | Amount |
  |---|---|---|
  | 1–30 | 47 | 107,872.20 |
  | 31–60 | 22 | 73,998.85 |
  | 61–90 | 21 | 37,749.34 |
  | over 90 | 495 | 1,149,467.47 |

- A refusal rule would turn a numerically correct answer into "I can't" to satisfy the scorer, by editing the prompt against one seen question. The bucket slot was cut in the plan and nothing here reverses that.
- **Fix the record instead.** The triage note in `evals/triage/fieldservice.yaml:459` still says "refused in 2 of 3 trials, wrong in 1" and tags it `grammar_gap`. It should say: right values, pivoted layout, 3 of 3.

**Missing before the freeze.**

- **The second pass has never been measured off the fieldservice schema.** The plan gates every PR on the CSV per-database rule (`plan.md:32`). `gate-pr3.md` defers the Spider and CSV runs to "before the freeze", and `evals/runs` holds no v0.4 Spider or CSV run. Run it with `second_pass` on before freezing.
- **Predictions for ADR-010.** My estimate for blind v0.4 is 67–71 of 96. The unchanged first pass scored 62–63 blind on v0.3, and I assume half to three-quarters of the in-sample +10 carries over.

I changed no repo files; the scratch database lives in the temp directory.

## 3. QUESTIONS

1. **Is a couple more questions on v0.3-as-seen worth four unmeasured slots, with one wrong trial of headroom there?** Recommended: no. Do the diagnostic PR and the Spider/CSV gate, freeze, and make round two v0.5 with its own sealed set.

2. **If blind v0.4 lands above 5% wrong, is that a published result or a blocker?** Recommended: publish it as measured, with the miss named. The set can only be opened once, so the rule should be written down with the predictions before unsealing.

3. **Should a pivoted answer with the right values (the h3-058 case) keep counting as wrong on v0.4?** Recommended: yes, keep the scorer strict and name the case in the predictions. The alternative is a pre-registered "right values, different layout" row, which adds a scoring rule for roughly one question in 96.
