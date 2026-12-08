# Demo: see the flow in action, and choose what the AI can see

## Outcome (Cristian, 2026-12-07)
On the public demo (the fieldservice demo database, asked live on Haiku under the existing daily cap), a visitor can:
1. **See the flow in action.** After asking, a "See the flow in action" view plays the real steps of that ask, slowly and in order, each as a clean card showing exactly what passed between steps and which part of the system did it:
   question → the AI reads the question and fills the form (the intent, as filled) → code checks the form against the registry (the validator's result, any retry) → [second try, when it ran: its fills and whether they agreed] → code builds the SQL from the form → the read-only query runs → the rows and the answer.
   The current answer view stays as it is; the flow is an added way to look at the same ask.
2. **Choose what the AI can see.** A panel lists the demo registry's tables and fields. The visitor switches tables and fields off (and back on). Asks then use only what is switched on: a question about hidden data gets an honest refusal, a question about visible data gets an answer. Show/hide only (Cristian): nothing can be added or renamed, and no visitor-written text reaches the model. The choice lives in that visitor's browser and is sent with each ask; nothing is stored on the server.

Brand rule stays visible: the AI only fills a form; it never writes SQL and never sees rows.

## Design
- **Flow replay, not streaming.** The answer already carries the whole trace (intent, attempts, validation, second pass, SQL, rows). The flow view animates that returned trace step by step at a readable pace, with play/pause/step and "skip to the end", and says plainly it is a replay of what just happened. No server-sent events.
- **Where each step happened:** a short label naming the code part (for example "validator — askwell/core/validate.py") with a link to the source on GitHub, not pasted code.
- **Hiding is server-enforced.** /ask accepts an optional list of hidden tables and fields for the demo schema. The server checks every name exists, builds a reduced registry for that request only (the same way a workspace's hidden fields are reduced today), and uses it for the prompt, the validator and the SQL builder. A hidden table also hides links to it. Unknown names are rejected. Recorded (replay) answers are not served when anything is hidden.
- **Spend:** asks with hidden fields are live asks under the existing site-wide daily cap and per-ask budget; no new spend path.

## PRs (2 PRs; each stands alone)
1. **Flow view** (frontend only, plus any trace fields the page needs that the API already returns). Opus with --design; /qa-tester checks it in a browser.
2. **What the AI can see** (API parameter + reduced registry + panel). Security design reviewed by the security advisor before building; Opus builds.

## Out of scope
Editing descriptions or adding fields; saving a visitor's choice on the server; live streaming of steps; changes to the accuracy work (accuracy-v04 branch).

## Security review (Mythos, advisor-security.md, 2026-12-07) — adopted for PR 2
- ID and link columns are locked: they switch off only with their table, and the panel shows them as "used by code to connect tables". The server rejects them in the hidden list.
- A small pure function builds the reduced registry (not workspace.fields.apply): it clears categorical/allowed values/aliases on hidden fields, drops a table's label when the label field is hidden, and removes a hidden table with every relationship touching it.
- Applied at one seam: an AskTarget with the reduced registry through the existing ask_target. The shared registry is never mutated; reduced registries are never cached.
- AskRequest bounds the list (length, item length, slug pattern) and rejects duplicates, unknown names, locked fields and already-hidden fields with a 422 before any model call. Hiding only; nothing can be unhidden.
- The applied hidden list goes in the audit row and is echoed in the response; the flow view shows the server's list.
- A table that is on with every field hidden can still answer row counts; the panel says so.
- Cut: server logic against recordings (replay keys miss on their own; the page's shipped recorded answer is cleared when a switch changes), a new registry endpoint (web/src/demo-schema.json already lists fields), new spend controls (existing per-address limit, per-ask budget and daily cap apply).
- Tests: no bleed between visitors (a plain ask's system message is byte-identical after a hidden ask); each hidden non-key field is refused in every slot and absent from built SQL; each hidden table is absent from prompt and SQL.
