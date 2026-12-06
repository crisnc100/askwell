## 1. SCOPE VERDICT

**Over-built** — seven grammar features reach at most 9–13 of the 34 missed questions, while the fallback, the only lever that touches the tier where the whole gap sits, is a "maybe" with no measurement planned before building it.

## 2. ADVISORY

**The gap is entirely the difficult tier.** Split `evals/reports/v03-holdout.json` by difficulty (right in most trials):

| | Easy (36) | Medium (33) | Difficult (27) |
|---|---|---|---|
| Askwell | 35 | 27 | 0 |
| One-shot | 63 of 69 combined | | 15 |
| Askwell, else one-shot when it refuses | 36 | 31 | 15 |

On easy and medium, Askwell is level with one-shot (62 against 63 of 69). Put this split on the Results page whatever else you decide; it costs nothing and is the most honest reading of 62 against 78.

**Grammar growth caps near 71/96.** I read the gold SQL for all 32 refused questions against the seven proposed features:

| Feature | Closes on its own | Verdict |
|---|---|---|
| Keep-zero count or sum of related rows | h3-037, 050, 060 | Keep |
| Arithmetic on metrics | h3-071; h3-075 with keep-zero | Keep |
| Nested computed value (`askwell/core/intent.py:45-51`) | h3-063 | Keep |
| Share of group total | h3-070, 095 | Keep |
| Computed buckets | h3-058 only, and its labels must match the gold's text exactly | Cut |
| Previous row | None; h3-076 and 086 each need more | Cut |
| First-ever | None; h3-074 and 088 each need more | Cut |

- **Ceiling:** the four kept features reach 9 questions on a set they were designed from. The other 19 difficult questions need ranks within groups, running totals, percentiles, self-joins and similar, which no listed feature covers.
- **Track record:** v0.3 predicted at least 70% and got 64.6% (`docs/adr/ADR-008-accuracy-v03.md:208`).
- **The brief is stale on v4:** a live one-trial run of interpret-v4 on the v0.3 held-out set exists at `ledgerline-two-step/evals/runs/two-step-final-fieldservice-v03-seen/` (`builds/two-step/report.md:29`). It scored 61/96 right, 3/64 wrong, 24/24 refusals, so median and two-step gained nothing.
- **Growth has a cost:** in that run h3-041, right in 3 of 3 on v3, was refused with a reason that cites the new `per` stage.

**The fallback is the only route to "much higher", and it probably breaks 5%.** Askwell's refusal is the router, so the existing one-shot recordings already simulate an unguarded fallback:

- On the 95 trials Askwell refused, one-shot was right in 58 (medium 12/14, difficult 46/81). The question-level ceiling is 82/96.
- The other 37 are wrong or errored; the report does not split them. From the totals (19 wrong, 33 errors overall), between 4 and 19 are wrong.
- That gives a blended wrong rate of 4.7% to 10.0%. Staying at or below 5% needs at most 4 wrong, the best case of the range.
- I could not measure the split: Postgres cannot start in this sandbox and Docker is denied.

**Add a Step 0 before any code ($0).** Replay the recorded one-shot answers and tabulate, for every trial Askwell refused across the fieldservice sets and Spider:

- right, wrong or error;
- whether two trials return the same rows, since "answer only when two generations agree" is the cheapest filter.

Go on the fallback only if this shows a route to at most 4 wrong among the answers one-shot would add on v0.3.

**If the fallback is built, change these parts of the plan:**

- **Positioning.** It contradicts the first claim on the site: "A model never writes the SQL" (`README.md:6`, `PRODUCT.md:20`, ADR-001's title). That is a product change, not a small architecture change.
- **The label.** "SQL checked" overstates. A registry check catches forbidden columns, not a bad join or a missed filter (`docs/adr/ADR-001-intent-not-sql.md:9-10`). Say "model-written SQL; access checked, logic not".
- **Hidden columns.** Enforce them in the engine, not by parsing. Uploaded workspaces run on SQLite, and nothing in `askwell/` sets an authorizer, so today the registry is the only barrier. Only fieldservice on Postgres has a role-level block (`README.md:230`). Use sqlglot (a new dependency) only for the single-SELECT shape.
- **Dialect.** One-shot's 78 was measured on Postgres, but the beta and every upload run SQLite (`README.md:498-499`). Measure the fallback through the `askwell_csv` path too.
- **Reporting.** Show the two tiers separately, so the intent path keeps its own 4.1%.

**Grammar and fallback overlap.** One-shot already gets 7 of the 9 grammar-reachable questions right. With a fallback, the grammar PRs add about one question to the headline; their value is moving answers into the checked tier. So decide the fallback first.

**v0.4 held-out set: right approach, three changes.**

1. Write and hash it now as pending (`evals/gold/README.md:46-50`), but do not run or read it until the code freezes. Then run main and the final code together, paired, as ADR-008 did. Reading it per PR makes it a tuning set; gate each PR on v0.3, the seen sets and the Spider rule.
2. Reuse the v0.3 brief, writer and procedure unchanged (`evals/gold/CHANGELOG.md:34-35`), with the same 96/12/12 and 36/33/27 mix. Rebalancing after seeing 0/27 on difficult would be steering the benchmark. Add one rule: an unordered answer stays under the 1,000-row cap, which is what mis-scored h3-065.
3. Add `holdout-v03.jsonl` to the overlap checker's seen list (`scripts/check_holdout.py:42-43`); it currently lists only the two older sets.

Report v0.3 as seen from now on, by the precedent at `docs/adr/ADR-008-accuracy-v03.md:46`. 120 questions is enough for the paired before/after test; it is too few to certify the fallback tier's wrong rate alone, which is why Step 0 pools every existing set.

**Targets on v0.4:**

- Grammar only: 66–71/96, wrong at most 5%, still below one-shot.
- With the fallback: 76–82/96, checked tier near 4%, blended 5–10% unless Step 0 finds a filter.

**Sequence:**

1. Step 0 replay, v0.4 commissioned and hashed, checker fix.
2. Fallback tier, if Step 0 says go.
3. Keep-zero plus metric arithmetic.
4. Nested computed plus share of group.
5. Freeze, run v0.4 before and after, write the ADR with predictions made first.

## 3. QUESTIONS

1. **Will you change "a model never writes the SQL" to "never writes the SQL for a checked answer"?** Recommended: yes, but only as a separately labelled and separately reported tier, and only if Step 0 passes. Otherwise ship the four grammar features and accept about 70.

2. **Does the 5% ceiling apply to all answers together, or to the checked tier only?** Recommended: difficult gate at 5% on the checked tier. Give the draft tier its own published rate and a ceiling fixed in advance at 10%. The headline shows both counts, such as "66 checked, 80 with drafts".

3. **Keep the v0.4 difficulty mix identical, knowing 27 difficult questions hold the number down?** Recommended: yes, identical, and report by tier. A friendlier mix would raise the number with no code change and would not survive a careful reader.

4. **May the fallback call use a stronger model than Haiku?** Recommended: not for the first measurement, so the comparison with the one-shot baseline stays same-model. Add it later as its own reported row if the difficult tier is still short.
