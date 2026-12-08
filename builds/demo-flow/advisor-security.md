Finished checking; here is the advisory. One caveat up front: I could not execute the validator experiments (the sandbox blocked `uv` from building an environment, and no installed Python has the dependencies), so everything below rests on reading the code, not on a run.

## 1. SCOPE VERDICT

**Right-sized, with one under-specified rule:** the design is the correct, small one, but "reduced the same way a workspace's hidden fields are reduced" (`plan.md:15`) does not make a hidden key or link column unreachable, and that is the one thing that would break the claim on screen.

## 2. ADVISORY

**Push for**

- **Lock key and link columns; they go off only with their table.** Today a hidden field is only blocked where the model names it (`askwell/core/validate.py:502`). Code still joins through a hidden link column (`askwell/pipeline/prompt.py:388-389`, `validate.py:1085-1096`) and still groups and orders by a hidden key (`validate.py:2026-2028`). A visitor who hides `work_orders.site_id` would see `site_id` in the flow view's SQL. The server should reject the 14 key/link fields in the hidden list (8 primary keys, 6 link columns, of 53 fields). With those locked, every remaining field reference passes through `resolve()`, so metrics, filters, has-filters, related totals, computed values, order-by and series are all covered.

- **Do not call `workspace.fields.apply` on the demo registry.** It marks the registry confirmed and rebuilds `categorical`/`allowed_values` from uploaded-file info (`askwell/workspace/fields.py:190-201`). With no such info, it would strip the allowed values from all 13 categorical demo fields and change the prompt for visible fields. Write one small pure function instead (hidden tables, hidden fields in, new registry out).

- **That function must do three things a naive flag flip misses.**
  - Clear `categorical`, `allowed_values` and `value_aliases` on a hidden field, or the registry raises (`askwell/core/registry.py:74`) and the visitor gets a 500.
  - Drop the table's `label` when the label field is hidden (`registry.py:106`); the same 500 otherwise. Four demo tables have a label a visitor could hide.
  - Hide a table by deleting the entity and every relationship touching it, since no table-hiding mechanism exists today. Paths through it then fail honestly (hide `sites` and work orders cannot reach customers).

- **Apply the reduction at one seam.** Build an `AskTarget` with the reduced registry and call the existing `ask_target` (`askwell/pipeline/service.py:402`). Prompt, validator, retry, second pass, both agreement fills and clarification options all read `target.registry` (`service.py:463`, `:571-584`, `:604`), so nothing needs threading through `_ask`.

- **Never mutate or cache the shared registry.** `AskService._registries` holds one registry for all visitors (`service.py:334`), and frozen pydantic models still have mutable dicts. Build new dicts per request and do not memoise reduced registries; building 8 tables is trivial, and a cache keyed by visitor choice is the only new memory-exhaustion path.

- **Bound the parameter in `AskRequest`.** Cap the list length (about 64), cap item length, require a slug pattern, and reject duplicates, unknown names, locked key fields and the two already-hidden fields (`users.email`, `users.password_hash`) with a 422 before any model call. The list can only add hiding, never unhide.

- **Three tests carry the risk.**
  - After an ask with hidden items, a plain ask's system message is byte-identical to before (no bleed between visitors).
  - For each non-key field, hidden, an intent naming it in every slot fails and its column appears in no built SQL.
  - For each table, hidden, its name appears nowhere in the prompt or SQL.

**Missing**

- **Record the applied hidden list.** Put it in the audit row's validation JSON and echo it in the response. Otherwise a refusal in the ask log cannot be explained later, and the flow view would show the browser's idea of what was hidden instead of the server's.

**Cut**

- **Server-side "don't serve recordings when hidden" logic.** In live mode the gateway never reads the recording store (`askwell/llm/gateway.py:182-213`). In replay mode the key hashes the full messages (`askwell/llm/replay.py:29-48`), and any accepted hidden set removes a prompt line, so it misses on its own. The only recorded answer a live visitor sees is the one shipped in the page (`web/src/front.ts:559-562`); the frontend should clear or mark it stale when a switch changes.
- **A new registry endpoint for the panel.** `web/src/demo-schema.json` already lists shown and hidden fields per table and `tests/test_front_demo_schema.py` covers it.
- **Any new spend control.** A reduced registry only shortens the prompt; the 30 asks per hour per address (`askwell/workspace/limits.py:30`), the per-ask budget and the daily cap already apply to `/ask` (`askwell/api.py:136`).
- **Hiding validator messages from the visitor.** "x is hidden" reaches the model only after it named the field, and the visitor chose the hiding; it is the demo's best moment in the flow view.

## 3. QUESTIONS

1. **Should ID and link columns be switchable on their own?** Recommended: no — show them locked in the panel ("used by code to connect tables") and switch them with their table. The alternative, where hiding a link column cuts the link, is a nice demo but touches joins, has-filters, label grouping and tie-breaking, which is several times the build and test surface.

2. **When a visitor hides every field of a table but leaves the table on, may "how many parts are there?" still answer?** Recommended: yes — the table is on and counting rows reads no field; say so in the panel copy.
