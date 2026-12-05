# Brief: Askwell, a Confirm page people get right

Worktree: /Users/cortega/Documents/Projects/ledgerline/ledgerline-confirm-clarity, branch `confirm-clarity`, off main 6971568.

## Goal (Cristian, 2026-12-04)

Cristian uploaded a CSV of fake dealer purchase orders (476 rows, 34 columns) and got no answers. Two causes, both from the Confirm page ("Confirm what the model may see", web/src/main.ts around fieldRow):
1. He ticked **Hidden** on all 34 columns, reading the "Hidden" checkbox column as "select to include". The model then saw a table with no fields, and every question came back unanswerable.
2. After un-hiding, questions that filter on a status ("on hold", "excluding cancelled") were refused because no column shared its values. "Share these values with the model" is off by default, so the model refuses to guess `order_status` values. That refusal is correct behaviour.

When this is done:
1. **"Show to AI" replaces "Hidden".** The checkbox means show, and is ticked by default for every field the draft does not hide. Fields hidden automatically (sensitive names, and so on) stay unticked with their "hidden automatically" note. The stored edit model can stay `hidden`; only the UI inverts. Keep every existing safety rule: a hidden field never shares values; auto-hidden fields keep their current rules.
2. **Status-like columns are easy to share.** For a field with values (the share box exists), show its values more prominently and make "Share these values" the clear, obvious choice. Suggestion: pre-tick share for low-cardinality category columns whose name does not look sensitive, and keep the third-party note. If pre-ticking conflicts with the privacy design (read docs and the data-and-AI section of the page, and PRODUCT.md), don't pre-tick; instead show a clear nudge. Say which you chose and why.
3. **Confirming with nothing visible is caught.** If every non-key field is hidden, the page warns before confirm: "The AI won't see any columns, so it can't answer questions." Block or require a second click; your choice, stated in the report.
4. **Refusals say the real reason.** askwell/workspace/ask.py:250 adds "Check that the data is in your files and its fields are not hidden on the Confirm page." to every unanswerable answer. Show it only when hidden fields could be the cause, for example when the entity the model named has hidden fields, or no visible fields. When the model's reason is about values it can't see (a field whose values aren't shared), suggest "Tick 'Share these values' for <field> on the Confirm page" if you can tell which field deterministically from the registry and the intent. If not, use a short generic line. Never invent a field name from free text. When the reason is an unsupported calculation (median, nested), say that this kind of question isn't supported yet; don't send people to the Confirm page.

## Read first

- web/src/main.ts (the Confirm page: fieldRow, the "What the model will see" preview), askwell/workspace/fields.py (edits, auto_hidden, share_values), askwell/workspace/ask.py (the refusal suggestion), PRODUCT.md, and docs on the workspace and data and the AI (grep docs/ for "Confirm" and "share").
- Gate: `./verify.sh` (ruff, ruff format, pyright strict on askwell/core and askwell/workspace, detect-secrets, pytest with zero skips and per-module branch coverage floors). Web e2e: web/e2e/*.spec.ts (Playwright); check package.json for the command.
- The secret scan flags fake keys and long hex strings; mark fixtures with `# pragma: allowlist secret`.

## Off limits

- The intent schema, the validator, the SQL builder and the prompt (a separate PR adds two-step questions; it runs in parallel in another worktree). The sensitive-name rules themselves. Live-answer and budget code.

## Checks to run

- `uv run pytest` on tests for askwell/workspace (fields, ask) and anything you touch, then `./verify.sh` steps for ruff, pyright and secrets.
- The web build, and the Playwright specs that cover the Confirm page and asking (find them with grep). Add or extend a spec: upload a small CSV, confirm "Show to AI" is ticked by default, the warning appears when all are unticked, and the share flow works.
- Any change to an existing test goes in its own test-only commit, naming each changed assertion and the behaviour it still guards; never loosen one.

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
