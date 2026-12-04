## 1. SCOPE VERDICT

**Right-sized** — the `per` stage is the smallest thing that answers both refused questions and one PR is correct; one piece is over-built (grouped median) and the gate plus two NULL rules are under-specified.

## 2. ADVISORY

**Keep as planned (decisions 1 and 4).** Depth limited by schema, outer aggregates only over `per` aliases, two switches, one PR in three phases. Splitting buys nothing: the replay key hashes the `Intent` schema (`askwell/llm/replay.py:28-37`), so a median-only PR pays its own re-record and regression run. The two switches already give the attribution a split would.

**Changes I would push for:**

1. **Drop NULL group keys inside `per`, and say so in the Step 1 line.** SQL puts every row with a blank `order_id` into one group, which the outer count or median then treats as one order, invisibly. I ran it: the blank-key rows came back as a single group. A plain `grouped_summary` shows that row; a two-step hides it. Add a fixture line with a blank `order_id`.

2. **`neq "Cancelled"` dropping blank statuses is a trap, but do not change it here.** Blank cells load as NULL (`askwell/workspace/check.py:400`), and `status != 'Cancelled'` kept 6 of 8 rows in my run (1 cancelled, 1 blank). Changing `neq` moves every eval, so it belongs in its own PR. "The fixture covers it" (`plan.md:139`) should mean a test that pins the drop, plus a trace line that states it.

3. **Check Cristian's real file on the branch before merge, not after.** The outcome is 33,422.50 and 96, yet `plan.md:148-150` verifies them only post-merge. Items 1 and 2 are exactly what would make those numbers miss, and a local run costs under a cent with nothing committed.

4. **Rewrite both prompt examples on the made-up tickets/agents schema.** `prompt.py:26-28` requires it; the plan's example 1 uses `order_lines`. The contrast example is a near-copy of fs-020 (`evals/gold/fieldservice.jsonl:20`). It passes `tests/test_no_tuning.py` only because one word ("completed") breaks the 6-word run. It also teaches the answer to the question `plan.md:137-138` uses to measure `per` over-use. Use something like "average minutes per ticket, by team".

5. **Replace the fieldservice gate numbers with a direct audit.** 94.6% / 3.9% are three-trial pooled figures (ADR-008:223-224); the re-record is one trial of 43 questions (precedent: 41/43 right, 1/42 wrong). One flipped answer fails either threshold, and fs-024 already flips on its own. Instead:
   - list every re-recorded intent that uses `per` or `median`, across fieldservice and `v03-csv-new`;
   - judge each against its gold;
   - gate on zero wrong answers among them, refusal recall 24/24, and the ADR-008 +5-point CSV rule.
   
   This measures risk 3 directly and costs nothing.

6. **Add a "median and 90th percentile" question to the spot check; it must be refused whole.** Held-out h3-083, h3-087 and h3-096 all ask for both. Once median exists, the easy failure is answering the median and silently dropping the percentile. The validator cannot catch that; only the prompt and a check can.

7. **Use floor division in the builder.** SQLAlchemy 2.1.8 renders `(n + 1) / 2` as true division on both dialects (`/ CAST(2 AS NUMERIC)`, `/ (2 + 0.0)`); `//` gives the integer form the plan's SQL assumes. The even-count test would catch it, but it saves a debugging round.

**Cut: grouped median.** None of the three goal questions needs it, and it carries most of the SQL risk:
- The plan's left join on group keys loses the median for a NULL group with `=` (I ran it; only a null-safe join returns it).
- It must also handle label-key groups, grains, and HAVING / ORDER BY / limit-peek on the median alias (`sqlbuild.py:683-793`).
- It is the same SQL as the deferred outer grouping (a median partitioned by keys). Shipping one without the other means "median line total by dealer" answers while "median order value by dealer" refuses.

If it stays, a NULL-group-key test and a having/order-by-on-median test are mandatory; neither is in `plan.md` §6.

**Not a concern:** the Haiku transport sends no schema (`anthropic_transport.py:89-96`), so the depth claim holds. SQLite here is 3.50.4. `second_model` is not referenced outside `config.py`, so leaving gemma unmeasured is fine.

## 3. QUESTIONS

1. **Grouped median now, or later with outer grouping?** Recommended: later — ship median as one number (plain and over `per`), then do "by X" for both in one follow-up.

2. **In `per`, should rows with a blank group key be dropped or counted as one group?** Recommended: dropped, and stated in the Step 1 line — a blank `order_id` is not an order.

3. **Should "excluding cancelled" keep rows with a blank status?** Recommended: not in this PR — keep today's behaviour (blanks dropped), state it in the trace, and decide the `neq` change separately. If your 33,422.50 / 96 were computed keeping blanks, say so now, because the branch will not match them.

4. **Spend cap: $0.25 or $0.50?** Recommended: $0.50. The plan's own figures come to about $0.21, which cannot fund the one gated repeat ADR-008 requires on a failure (about $0.11). The remainder buys one trial of the v0.3 held-out set, reported as seen (about $0.13; three trials cost $0.40). That is the only set whose golds contain median and two-step questions, and the Results page still publishes its interpret-v3 numbers.
