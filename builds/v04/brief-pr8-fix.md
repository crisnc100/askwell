# Builder brief: Askwell v0.4 PR 8 fix round (Results page)

Worktree: /Users/cortega/Documents/Projects/ledgerline/ledgerline-accuracy-v04, branch accuracy-v04. Context: builds/v04/brief-pr8.md (the original goal; read it). The page is built (commits 119db7b, 767557f, 1531bdb). A previous builder hung mid-fix: web/src/results.ts has an UNCOMMITTED partial edit (+37/-21). Read `git diff` first; keep it if it serves the goals below, otherwise discard it. Commit at each step; never push, never run reviews or other models.

## Goals
1. f1 MEDIUM 30/100 (web/src/results.ts:470): "The headline incorrectly says the SQL baseline answered a question it should refuse. Its sole refusal-recall miss, h4-059 trial 2, is an output-limit error with sql=null in the saved checkpoint. Subtracting refusal recall counts non-refusals, which can include errors rather than answers." Goal: the page never claims a system answered a should-refuse question unless the report shows it did; a miss that was an error is described as what it was, or the wording only states "turned down N of M".
2. f2 MEDIUM 15/100 (web/src/results.ts:1054): "Partial report loads produce summaries claiming complete totals. A failed v04-spider-csv-on load: the page still says no check failed and reports the largest rise as -0.3 instead of +3.9. A failed Sonnet load changes the stated cost of all three runs from $5.88 to $1.30." Goal: any summary built from several reports shows only when all its reports loaded, or says plainly a report is missing; never a confident total from partial data. Apply to every aggregate on the page (per-database, cost, anything combining reports).
3. Playwright tests for both (a failed report load via route abort; the h4-059 case). Commit 1 = code + new tests.
4. Separate test-only commit (message names each changed assertion and what it still guards): a cross-vendor check found commit 1531bdb weakened existing tests. Tighten:
   - web/e2e/results-plain.spec.ts:53: the prior wrong-rate check accepts "down from 1 in 11 before v0.3", mislabelling the v0.4 before-run; pin the exact wording.
   - results-plain.spec.ts:62: the SQL chart checks `72` alone; pin the denominator/caption.
   - results-plain.spec.ts:60: "about 1 in 6" also matches "1 in 60"; use word-bounded/exact matching.
   - results-plain.spec.ts:43: add equivalent checks for the dropped pins (refused-in-all-three count; the SQL comparison sentence), reading expected values from report JSON where possible.
   - web/e2e/results.spec.ts:31/36: the default reports fold also asserts the fieldservice section is present.

## Off limits
Eval code, reports, triage, gold, ADRs, README/docs, front page and /try. Never loosen a test. Never commit binaries. Never write the Spider difficulty word (h-a-r-d or its -er form).

## Checks
`cd web && npm run build && npx playwright test` (foreground, timeout 20 min); then `./builds/v04/pr2-check.sh` before the last commit (foreground, timeout 40 min). Never run any command in the background or end a turn waiting on one; if a command seems stuck for over 10 minutes, kill it and rerun with a narrower scope.

## When to stop
If a fix needs new decision logic beyond fixing existing wording/aggregation, stop and propose it.

## Report
Commits (sha + line), tests with results, and:
Before your last commit, list each check, guard, rule or output you added or changed. For each, name every other path that reaches the same data or state (other entry points, early returns, feature switches, other callers, the same pattern elsewhere) and the code that consumes it. Mark each: applied; not needed, with the reason; or not handled. Fix what is inside this brief's scope and report the rest. Do this once and put the list in your report.
