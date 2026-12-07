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
