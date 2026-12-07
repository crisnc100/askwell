# Plan: Askwell accuracy v0.4

## Outcome

Askwell answers far more real business questions correctly, while keeping its brand: the AI understands the question and fills a form; it never writes code and never reads the data. Measured honestly on a new blind held-out set.

- Target on v0.4 held-out (Haiku 5.5, the demo model): 68–74 of 96 right (v0.3: 62), wrong among answered at most 5%, refusal recall 24/24.
- Stretch, reported as its own row and never used in the demo: one model tier up on the second pass only.
- The Results page shows right / wrong / "I can't" / "asked you" by difficulty, says what the data and questions are, and links every number to its report.

## Decisions (Cristian, 2026-12-05)

- No fallback in which the AI writes SQL. Accuracy comes from a richer form.
- "The AI fills a form": fixed optional slots, with code owning the order of operations. Not an ordered list of steps.
- The 5% wrong limit applies to Askwell's answers.
- The demo stays on Haiku. The results study may show other models as their own rows.
- v0.4 held-out keeps 36 easy, 33 medium and 27 difficult realistic business questions, plus about 10 ambiguous ones scored on their own row. It is written blind and stays sealed until the code freezes. v0.3 held-out becomes "seen".
- Answering an ambiguous question with one valid reading is reported as "answered without asking", not as wrong. Only a reading outside the gold list counts as wrong.

## Design (from the advisor's two reads: advisor-1.md, advisor-2.md)

1. **Route, don't grow the main prompt.** interpret-v4 stays the first pass, unchanged, so the 62 it gets right can't regress. Only its refusals go to a second pass with the extended form. Refusal recall on the second pass is gated at 24/24.
2. **Two fills must agree.** On the second pass, two independent fills run in parallel, and code compares their rows. If they agree, Askwell answers. If they disagree, Askwell asks the user which reading they meant, rendering both readings in code.
3. **New form slots** (optional; code applies them in a fixed order: pre-aggregate, group and metrics, window columns, arithmetic on named columns, filter, order, limit):
   - Round one: keep-zero related counts and sums; metric arithmetic; share of group total; rank or top-n within group (with the existing tie rule); grouped percentile; grouping on top of `per`; three-field computed value.
   - Round two, only if round one converts at least half of the newly expressible difficult questions on v0.3-as-seen: running total, previous row, compare to group average, "every related row has".
   - Cut: computed buckets.
4. **The second pass gets more output tokens** than the current 1,024.
5. **Scorer:** a new `clarified` outcome and an `ambiguous` gold category, each with its own row; a clarify rate capped in advance.
6. **Templates (after the freeze):** charts and a short summary chosen by code from the intent's shape. The AI never sees the rows. Not part of the score.

## PRs (N PRs; each leaves main working and is gated per ADR-008 on v0.3-as-seen and the CSV per-database rule)

1. **Setup.** The v0.4 writer brief (the v0.3 procedure and mix, plus ambiguous items, realistic business wording, and a rule keeping unordered answers under the row cap). The blind writer is another vendor's model in an empty folder, and only the set's hash is committed as pending. `holdout-v03.jsonl` joins the seen list in `scripts/check_holdout.py`. The scorer gains `clarified` and `ambiguous`.
2. **Two-fill agreement and clarification on the current grammar.** This lowers wrong answers before coverage adds risk.
3. **Second-pass skeleton,** plus keep-zero, metric arithmetic and the three-field computed value.
4. **Share of group total and rank within group.**
5. **Grouped percentile and grouping on `per`.**
6. **Checkpoint:** round two only if round one converts.
7. **Freeze and measure:** run v0.4 paired (main before, final, one-shot), with predictions written first. Run Haiku, plus one tier up as its own row. ADR-010.
8. **Results page rebuild,** with the breakdown, the dataset description, and links to each report.
9. **Templates** (charts and summary).

Why N PRs: each slot group is independent behind a feature switch, leaves main working, and fits one review. The setup PR must land before any code change, so that v0.4 is sealed first.

## Spend

Live eval spend per gate is about $0.13 per trial on v0.3-as-seen. Expected total across the PRs is under $5 including v0.4 paired runs, with a cap stated in each brief.

## Out of scope

AI-written SQL of any kind; a structured-output schema change; changing `neq` semantics; outer grouping beyond what slot 3 needs; the demo model.

## Checkpoint (Cristian, 2026-12-07; advisor-3.md)
- Round one converted 7 of the 10 difficult questions it truly made expressible (3 of advisor-2's 13 turned out inexpressible). Round two is skipped: it would buy an estimated 2–3 questions with one wrong trial of headroom. Round two becomes v0.5 with its own sealed set.
- Step 6 is instead one diagnostic PR: the eval records why the second pass did not answer (the model refused, a fill was invalid, the fills disagreed, or an error), then one v0.3 gate rerun. A pattern gets at most one general fix; then freeze.
- Before the freeze: the Spider and CSV-upload per-database checks with `second_pass` on, and predictions written down.
- If blind v0.4 lands above 5% wrong among answered, it is published as measured, with the misses named; no tuning on the sealed set.
- Scoring stays strict: right values in a different layout (h3-058's one row of bucket columns) count as wrong, and the predictions name the case.
