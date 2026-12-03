# Brief: Askwell, "Your data and the AI"

Worktree: /Users/cortega/Documents/Projects/ledgerline/ledgerline-data-and-ai, branch `data-and-ai`, off main 0da2f1e.

## Goal

A first-time visitor understands, in under a minute, exactly what Askwell sends to the AI and what it never sends, can check it themselves, and finds no public claim that goes further than the code. When done:

- A **"Your data and the AI"** section sits on the front page (`web/index.html`) and on the "Try your data" page (`web/try/`, rendered from `web/src/main.ts`). It has three beats, in this order:
  1. **The point:** Askwell understands what you mean from names and meaning (table and column names, types, descriptions), so it never needs your rows, whichever model is used.
  2. **How it works:** what goes to the AI (the question; table and column names, which come from your file names and headers; each column's type; descriptions you wrote; how tables link; today's date and time zone; a column's distinct values only if you tick "Share these values", and always for the built-in demo's category columns), and what never goes (rows, samples, statistics, query results, hidden columns). Anything you type is sent as written.
  3. **The proof and try it:** the confirm step's preview shows the exact message sent, the query is written by plain code you can read, and "Rows sent: 0".
- The overclaim is gone: "The AI never sees your data" (`web/index.html:28`, `PRODUCT.md:20`) becomes "never sees your rows" (never shortened back to "your data"). PRODUCT.md:20's "only from" list gains what's missing (the question, aliases, links, date and time zone).
- `README.md:156` "Your address. It is not stored." says what's true: only a keyed hash is written to disk; the raw address is held in memory for the hourly limits.
- `docs/adr/ADR-002-langgraph-boundary.md:15` names the default provider correctly (Anthropic; OpenRouter only if configured). ADRs record decisions: add a short dated note rather than rewriting history, if that's the repo's pattern.

`findings.md` in this folder is the investigator's evidence (file:line for every claim) and a suggested public paragraph with its caveats. Use it as the source of truth for every sentence of copy; don't claim anything it doesn't support. If the code has changed since 0da2f1e on a point the copy relies on, stop and report.

Less is more: one short section, plain sentences, no jargon, fitting the existing look. Follow `DESIGN.md` and the existing components; no new visual language.

## Read first

- `builds/data-and-ai/findings.md`, `PRODUCT.md`, `DESIGN.md`, `web/index.html`, `web/try/index.html`, `web/src/main.ts`.
- The site already says "Rows sent to the AI: 0" and "Every cell stays empty" (`web/index.html:94`, `:99`); those are true. Reuse rather than repeat.
- The gate is `./verify.sh` (ruff, pyright, detect-secrets, pytest with zero skips and coverage floors, the replay eval, web type check, build and Playwright with a fake model).

## Off limits

- Any Python under `askwell/` (this is copy and page work; no behaviour change). The Results and Value pages. The `.impeccable/` folder, if present.
- Don't name a model version in the copy beyond what PRODUCT.md already says.

## Checks to run

- `npm --prefix web run build`.
- `npm --prefix web run e2e` only for specs that cover the pages you touched, if they run without Docker; add or update a Playwright check that the section renders on both pages and that "never sees your data" no longer appears.
- `uv run pytest` on any test that pins page text, if one exists.

## How you work (all briefs)

- **Commit** at the end of each phase, including this build folder. Never push, never open a PR, never merge, never run reviews, grades or other models.
- **Comments and docs:** every comment tells the next reader something the code can't (why, a constraint, a trap). No narration, no section labels, no "fixed/now/previously". Docs describe how things work now. Plain short sentences, no jargon, terms defined on first use. Don't add, move or delete directive comments (`# type: ignore`, lint directives).
- **Existing tests:** never loosen one to make code pass. Any change to an existing test goes in its own commit touching test files only, with a message naming each changed assertion and the behaviour it still guards.
- **Order, not timing:** when a test must prove an order (refuse before work, delete before answer), prove it directly (patch the function and count calls). A timing bound is only a loose cost check; host speeds differ.
- **zsh does not word-split** `$F`. List files literally or use `bash -c`.
- **No Docker, no full suite** on this Mac. Run only the targeted tests below. The full suite runs at close, elsewhere.
- **How to wait:** run tests and long commands in the foreground with a timeout long enough to finish. Never end a turn waiting on a background job.
- **When to stop and come back:** if a fix or feature needs new decision logic not described in this brief or the plan (a new guard, matcher or rule, not a correction to existing logic), stop and propose it instead of building it. Putting an existing check on a sibling path is not new decision logic. If you see a problem with any approach labelled "suggestion", say so before building.
- **Report:** what you built, the commits, the tests you ran and their results (pass counts), and anything not done.

Before your last commit, list each check, guard, rule or output you added or changed. For each, name every other path that reaches the same data or state (other entry points, early returns, feature switches, other callers, the same pattern elsewhere) and the code that consumes it. Mark each: applied; not needed, with the reason; or not handled. Fix what is inside this brief's scope and report the rest. Do this once and put the list in your report.
