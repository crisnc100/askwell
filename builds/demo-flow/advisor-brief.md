# Security advisory brief: Askwell public demo — visitor-chosen hidden tables/fields

## THE ASK
Cristian wants the public Askwell demo (no login, live Haiku on the read-only fieldservice demo database, site-wide daily spend cap) to let a visitor switch registry tables and fields off, so asks use only what is visible. Show/hide only; nothing added or renamed; no visitor text reaches the model besides the question itself. Choice kept in the visitor's browser and sent with each ask.

## WHAT WE KNOW
- Plan: /Users/cortega/Documents/Projects/ledgerline/ledgerline-demo-flow/builds/demo-flow/plan.md (PR 2, "What the AI can see").
- /ask is in askwell/api.py (around :134). Workspaces already hide fields from the model (askwell/workspace/, and /api/workspace/confirm), so a reduced-registry mechanism exists for uploads.
- The model never writes SQL: it fills a typed intent; askwell/core/validate.py checks it against the registry; askwell/core/sqlbuild.py builds the SQL; a read-only engine runs it.
- Recorded answers (replay) exist for some demo questions; the plan says not to serve them when anything is hidden.

## CURRENT DIRECTION
Optional "hidden" list on /ask for the demo schema; server validates names, builds a per-request reduced registry used by prompt, validator and SQL builder; hidden table hides its links; unknown names rejected.

## DECISIONS IN PLAY
1. Does this design keep a hidden field truly unreachable (prompt, validator, SQL, related totals, has-filters, inferred links, describe text, error messages, clarification options, second pass, replay cache keys)?
2. Abuse and spend: does a per-request registry open new cost or denial-of-service paths (cache busting, large lists, many distinct registries), and what bounds are needed?
3. Anything over-built to cut, or a must-have missing.

## READ FIRST
- /Users/cortega/Documents/Projects/ledgerline/ledgerline-demo-flow/builds/demo-flow/plan.md
- /Users/cortega/Documents/Projects/ledgerline/ledgerline-demo-flow/askwell/api.py
- /Users/cortega/Documents/Projects/ledgerline/ledgerline-demo-flow/askwell/pipeline/service.py
- /Users/cortega/Documents/Projects/ledgerline/ledgerline-demo-flow/askwell/core/validate.py
- the workspace field-hiding code under /Users/cortega/Documents/Projects/ledgerline/ledgerline-demo-flow/askwell/workspace/
