# Builder brief: Askwell v0.4 PR 8 — rebuild the Results page around the sealed v0.4 result

Worktree: /Users/cortega/Documents/Projects/ledgerline/ledgerline-accuracy-v04, branch accuracy-v04 (main merged in; PR 7 #29 is on main). Read first: builds/v04/plan.md (this is PR 8), docs/adr/ADR-010-accuracy-v04.md (the result), builds/v04/predictions.md, the reports evals/reports/v04-final-on.md / v04-final-before.md / v04-final-sonnet.md / v04-spider-new-on.md / v04-spider-csv-on.md (and their .json), README "## Results" and "## Evaluation", PRODUCT.md, DESIGN.md, web/results/index.html, web/src/results.ts, web/src/value*.ts (the cost calculator page that reads a run), web/e2e/results.spec.ts, and the tests that pin results/report content (grep tests/ and web/e2e for "v03-holdout"). Commit at each step; never push, never open a PR, never run reviews or other models, never make live model calls.

## Who reads it and what they should leave with (Cristian)
"A good results page that's actually backed by evidence, that people really want to read." Audience: technical and non-technical visitors; people are visual. A visitor should leave knowing, in plain words: how often Askwell is right, how often it is confidently wrong, what it does when it isn't sure, and how that compares with letting the AI write SQL directly — and that the numbers come from questions nobody building v0.4 had seen.

## Goal (what must be true when done)
1. The page leads with the sealed v0.4 result (Haiku 5.5, 3 trials, majority): Askwell 71/96 right, 6.3% wrong among answered (14/223); one-shot 72/96, 16.4% (42/256); before this work 58/96, 9.0%; refusal recall 72/72 vs 71/72. A clear visual comparison, not a wall of tables. The headline is honest: Askwell missed its own 5% limit and says so, next to the fact that it was pre-registered and published as measured.
2. A breakdown: what happens to the 96 questions (right / refused / wrong), the wrong answers explained in plain words by kind (5 right values in another layout, 3 silent empty answers from grouping by a name, 6 misreads — from ADR-010 and the triage), the ambiguous questions as their own small line (answered without asking), refusals of questions that should be refused, and the Sonnet row marked clearly as one trial.
3. The dataset described plainly: the fieldservice demo database (what it is), the sealed set (written blind by another vendor's model, 96 in-schema + 24 should-refuse + 10 ambiguous, opened once after predictions were committed), the earlier sets (v0.2, v0.3) now seen, and the Spider/CSV per-database checks (no database's wrong rate rose more than 5 points over v0.3; CSV world_1 +2.5).
4. Predictions against results: a compact view of builds/v04/predictions.md's ranges with the measured value marked inside/above/below each (from ADR-010).
5. Links to each report (the .md files on GitHub, crisnc100/askwell main), ADR-010 and predictions.md, so every number on the page can be traced.
6. Every number on the page is read from the committed report JSON (or ADR-010 where the report doesn't carry it, e.g. majority-of-trials counts if the JSON lacks them — prefer computing from the JSON), never typed by hand twice. If the page needs a number the reports don't carry, compute it at build time from the run JSON or stop and report.
7. The cost calculator page (web/value) moves to the v0.4 final run if it reads v03 today, unless that changes its meaning; say what you did.
8. Earlier versions stay reachable but secondary (e.g. a "history" section: v0.2, v0.3 with their links).

## Design
Use the /impeccable skill, within DESIGN.md and the existing design language; visual first, short plain sentences, technical detail small or folded. Save desktop and mobile screenshots to /private/tmp/claude-501/-Users-cortega-Documents-Garman-Homes/5fdc0200-6cbd-48c5-a9ab-2cbcc3dbce43/scratchpad/results-screenshots/ (never commit images).

## Off limits
The eval/scoring code, reports, triage, gold, ADRs, predictions; askwell/ Python except what a build-time data step strictly needs; the front page and /try; README/docs (a context pass follows). Never loosen an existing test; changes to an existing test go in their own test-only commit naming each changed assertion and what it still guards. Never commit binary files; never write the Spider difficulty word (h-a-r-d, or its "-er" form) in any committed file.

## Checks
`cd web && npm run build && npx playwright test`; `PGTZ=UTC uv run pytest -q -p no:cacheprovider tests/test_docs.py tests/bench tests/test_web_source.py` (if present); new Playwright tests: the headline numbers equal the report JSON, every report link points to an existing file, the 5% miss is stated, the Sonnet row says one trial, mobile has no sideways scroll, reduced motion works. Run `./builds/v04/pr2-check.sh` before your last commit.

## When to stop and come back
If the page needs a backend change, or a number the reports don't carry and can't be computed from the committed run data, stop and propose it.

## How to wait
Run tests and long commands in the foreground with a timeout long enough to finish; never end a turn waiting on a background job.

## Report
Commits (sha + one line), tests run with results, screenshot paths, and the list below.

Before your last commit, list each check, guard, rule or output you added or changed. For each, name every other path that reaches the same data or state (other entry points, early returns, feature switches, other callers, the same pattern elsewhere) and the code that consumes it. Mark each: applied; not needed, with the reason; or not handled. Fix what is inside this brief's scope and report the rest. Do this once and put the list in your report.
