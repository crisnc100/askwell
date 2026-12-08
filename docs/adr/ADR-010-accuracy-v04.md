# ADR-010: v0.4 accuracy: a second pass with a richer form, measured on a sealed set

## Context

On v0.3's held-out set Askwell answered 62 of 96 in-schema questions right on Claude Haiku
5.5, and the one-shot baseline (the model writes SQL itself) answered 78 of 96. Most of
Askwell's misses were refusals of questions the form could not express. The goal was to
raise questions right while keeping the rule that the model fills a typed form, never
writes SQL and never sees rows, with at most 5% wrong among answered.

## Decision

- **Route, don't grow the first prompt.** The first pass (interpret-v4) is unchanged. Only
  its refusals go to a second pass with a richer form, behind `second_pass`.
- **Two fills must agree.** The second pass fills the form twice; code runs both and
  answers only when they return the same rows, compared in order when both fills sort or
  either is a date series. Otherwise the first pass's refusal stands.
- **New optional slots, applied by code in a fixed order:** zero-inclusive related totals,
  arithmetic between metrics, three-field computed values, share of a group's total, top
  N within each group, median and percentiles per group, and grouping over a two-step
  summary.
- **Checkpoint:** a second round of slots (running totals, previous row, comparison with a
  group average, "every related row") was skipped after round one converted 7 of the 10
  difficult questions it truly made expressible. It moves to v0.5 with its own sealed set.
- **Scoring:** a `clarified` outcome and an `ambiguous` category were added; the eval
  records why the second pass did not answer.

## Prediction (pre-registered)

Written in [`builds/v04/predictions.md`](../../builds/v04/predictions.md) (commit `fd7adcc`)
before the sealed set was opened. The set was written blind by another vendor's model and
opened once, at gold revision 10.

## Result

Live, Claude Haiku 5.5 unless noted, 3 trials, an item right when right in at least 2 of 3;
96 in-schema questions, 24 that should be refused and 10 ambiguous.

| Run | Right | Wrong among answered | Refusal recall | Predicted right / wrong |
|---|---|---|---|---|
| Before (main at `6aa2a01`) | 58/96 (60.4%) | 17/188 (9.0%) | 72/72 | 62–67% / 2–5% |
| Final (second pass on) | 71/96 (74.0%) | 14/223 (6.3%) | 72/72 | 67–74% / 3–6% |
| One-shot baseline | 72/96 (75.0%) | 42/256 (16.4%) | 71/72 | 74–82% / 7–12% |
| Final on Claude Sonnet 5.5, 1 trial | 69/96 (71.9%) | 4/73 (5.5%) | 24/24 | above Haiku by 3–10 / at or under Haiku's |

Reports: [before](../../evals/reports/v04-final-before.md),
[final and one-shot](../../evals/reports/v04-final-on.md),
[Sonnet](../../evals/reports/v04-final-sonnet.md). Spend $5.88 in all.

- **Held:** final's right answers (inside the range, at its top); refusal recall; one-shot
  right answers and its lower refusal recall; Sonnet's wrong rate.
- **Missed:** final's wrong among answered is 6.3%, above both the 3–6% prediction and the
  5% limit. Before scored lower and less precisely than predicted (60.4%, 9.0%). One-shot's
  wrong rate is higher than predicted (16.4%). Sonnet scored 2 points below Haiku, not
  above it, on a single trial.
- **Gain:** +13 questions right (58 → 71), more than the half to three-quarters of v0.3's
  in-sample +10 that was predicted to carry over. Askwell is level with one-shot on
  questions right, with about two-fifths of its wrong rate.
- **Deviation:** the Sonnet run used 1 trial instead of 3, because 3 would have cost about
  $14 against an $8 cap.

### The wrong answers

Fourteen wrong trials come from six questions (triage in `evals/triage/fieldservice.yaml`):

- **Layout only (5 trials).** h4-035 (3 of 3) gives the right values as percentages where
  the gold has fractions. h4-051 (2 of 3) gives the right four bucket amounts as one row of
  columns where the gold has one row per bucket, as v0.3's h3-058 did. The pre-registered
  rule counts both as wrong.
- **Silent empty answer (3 trials).** h4-091 groups by a name. The validator always groups
  a label together with its entity's key, so that entities sharing a name stay apart; here
  every group holds one record and the answer has no rows. The form cannot group by the
  name alone. Before and Sonnet failed the same way.
- **Misreads (6 trials).** h4-009 put a condition in the count instead of the filters;
  h4-025 grouped by site id without the name in 2 trials; h4-018 dropped a condition in 1.

The pre-registered rule applies: the result is published as measured.

## Consequences

- The second pass stays on in the demo; `agree` stays off.
- Found while measuring, for v0.5: the first pass is cut off at its output limit on
  difficult questions (13 trials of final's misses, 26 of before's); `as_percent` against
  a fraction gold explains every percent/fraction miss; grouping by a name alone cannot be
  expressed and returns no rows instead of a refusal; one `date_range_duplicate` false
  rejection (h4-085, before). v0.5 needs a new sealed set; v0.4's is now seen.
