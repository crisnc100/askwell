Rows, cell samples, statistics and query results never go to the model, but category values do: always for the built-in demo, and per column by opt-in for uploads. "The AI never sees your data" is therefore too strong as written.

I checked this by reading the code and by running real asks against a fake Anthropic endpoint that recorded every HTTP request. The repo is unchanged (`git status` clean at `0da2f1e`).

## 1. Is it only the question plus the schema? Partly

Every request carries the fixed instructions, a registry view and the question (`askwell/pipeline/prompt.py:399-403`). The registry view (`prompt.py:294-365`) holds:

- **Names and types:** table and column names, each column's type, and measure/filterable flags.
- **Descriptions and aliases:** curated for the demo, typed by the person for uploads.
- **Links:** which column points at which table.
- **Date:** the reference date and time zone (`prompt.py:324`).
- **Category values:** the full distinct-value list of each categorical column (`prompt.py:300-304`).

Hidden columns are skipped, as are links through them (`prompt.py:336-346`).

- **Built-in data:** the captured prompt listed 93 of the demo database's 1,442 distinct text values. They are every value of 13 category columns (`invoices.status`, `sites.city`, `sites.state`, `users.role` and so on, from `registries/fieldservice.yaml`). Names, SKUs, emails and password hashes: 0 sent.
- **Uploads, default:** no cell values. Each short text column's values are held back (`askwell/workspace/fields.py:117-119`). A test CSV with marker values in every cell produced a request containing none of them.
- **Uploads, box ticked:** that column's distinct values are sent (`fields.py:188-201`). The cap is 50 values per column, and name, note and address-like columns are never offered (`askwell/core/registry_init.py:60-62`, `398-410`, `534`).
- **Never sent:** sample rows, column statistics, value matching or entity lookup. Values are matched in code after the model answers (`askwell/core/validate.py:667-693`).
- **Also sent:** anything the person types, in the question or in a description.
- **Table names come from file names:** `Acme Payroll Q3.csv` reached the model as `acme_payroll_q3` (`askwell/workspace/check.py:214-216`).

## 2. Are result rows ever sent back? False

- **Graph:** it runs interpret, validate, at most one retry, execute, present, and only interpret calls the model (`askwell/pipeline/graph.py:155-170`).
- **Ordering:** in the run, one request had gone out before the SQL executed and still one after the ask finished.
- **Retry:** it happens before any SQL runs. It carries the model's own previous answer plus the validator's messages (`prompt.py:406-421`), for example "'Outstanding' is not one of status's allowed values".
- **Not built:** no summary, chart or answer-writing step exists. A failed query is not sent back either (`graph.py:134-140`).
- **Repo test:** `tests/pipeline/test_graph.py:126` asserts the same, and it passed.

## 3. Do file contents, names or headers leave the host? Partly

- **File contents:** stay on the host, in a 0700 workspace folder (`askwell/workspace/store.py:28-29`). Creating, uploading, checking, previewing and confirming made zero model calls.
- **File names and headers:** they do reach the model provider, in slug form, as table and column names. Hidden columns are left out, and the original file name stays on disk in `meta.json`.
- **Destination:** the only outside host is the model provider. That is `api.anthropic.com` for the default model, or OpenRouter and its upstream provider if another model is configured (`askwell/llm/providers.py:23-27`). The OpenRouter request carried the same prompt.
- **Telemetry:** none in the code. The pages fetch same-origin only and the font is self-hosted.
- **Logs:** at default levels they held only the request line, no prompt and no question. At DEBUG the Anthropic SDK logs the full prompt, to host logs only.
- **Audit log:** each ask writes the question, intent, the model's raw answer and SQL with placeholders to `ask_log` on the host. It never holds rows or parameter values (`askwell/core/audit.py:30-46`).
- **Not verified:** LangSmith tracing is off by default (checked). Because LangGraph was not installed, I could not test whether switching it on would export graph state that includes result rows. Nothing in the repo sets it.

## 4. What the docs claim

| Claim | Where | Verdict |
|---|---|---|
| "The AI never sees your data" | `web/index.html:28`, `PRODUCT.md:20` | Partly. It sees no rows, but category values are data, and the demo sends 93 of them. `PRODUCT.md:20` and `index.html:114-117` disclose "allowed labels" nearby. |
| "never sees your rows" / "a row of your data" | `web/index.html:9`, `:133`; `web/src/main.ts:439` | True. |
| "Rows sent to the AI: 0"; "Every cell stays empty" | `web/index.html:94`, `:99` | True. The 0 is static text, not measured. |
| The model works "only" from names, types, descriptions and category labels | `PRODUCT.md:20`, `web/index.html:135` | Partly. It also gets the question, aliases, links, the date and time zone, and retry feedback. |
| "Never sees hidden columns" | `web/index.html:135`, `PRODUCT.md:20` | True. The demo's `users` description does say "Emails and password hashes are hidden", so the model knows they exist. |
| Confirm "shows exactly what the model will be sent" | `README.md:39-40`, `PRODUCT.md:25` | True for the system prompt: the preview matched what was sent, plus one fixed "reply as JSON" line. The question and any retry are sent as well. |
| Rows never go; a column's values go only if you tick the box | `README.md:150-152`, `main.ts:443`, `docs/build-log.md:128` | True for uploads. Not true of the demo, where values are always shared. |
| "Shared field values go to a third-party model" | `web/src/main.ts:29` | True. |
| One call, one retry with the validator's errors, result rows never sent | `README.md:198-202`, `PRODUCT.md:32`, `docs/product-brief.md:32-33`, `:48` | True. |
| "no result rows are ever sent to OpenRouter" | `docs/adr/ADR-002-langgraph-boundary.md:15` | True but stale: the default provider is now Anthropic. |
| Workspace id and file names stay out of URLs and logs | `README.md:153-155` | True (`askwell/workspace/api.py:3-5`, `web/src/api.ts:107-110`). |
| "Your address. It is not stored." | `README.md:156` | Partly. Only a keyed hash goes to disk (`store.py:401-411`), but the raw address sits in memory for the hourly limits (`askwell/workspace/api.py:99-118`). |
| The audit row holds typed values, never rows or parameters | `README.md:311-317` | True. |

## Suggested public paragraph

> **Your data and the AI.** When you ask a question, Askwell sends an AI model (Claude, run by Anthropic) your question and a description of your tables: table and column names, each column's type, any descriptions you wrote, how the tables link, and today's date in your time zone. Table names come from your file names and column names from your headers. It does not send your rows, and the answer's rows never go to the model; plain code writes the query, runs it and shows you the result. A column's list of distinct values (an order's statuses, say) is sent only if you tick "Share these values" for that column. In the demo database those lists are always shared. Columns you hide are left out entirely. Anything you type yourself, in a question or a description, is sent as written. Your files stay on our server until you delete them or 7 days pass without use, and each question is kept in an audit log there.

Caveats for that paragraph:
- It names Anthropic, which holds only while the default model is configured.
- "Not your rows" should not be shortened to "not your data".
- Shared values are capped at 50 per column, and the first 20 if the prompt runs long.
- I did not check the provider's own retention, or the audit log's (the code never deletes the demo's `ask_log`).

## How this was run

PyPI is blocked in this sandbox, so I built a temporary environment from a copy of your local `uv` cache and deleted it afterwards. LangGraph was not in the cache, so the five-node graph ran on a small stand-in I wrote; the prompt builder, gateway, Anthropic SDK transport, executor and upload routes were the real code. With that stand-in, 68 of the repo's own prompt, pipeline, upload and transport tests passed.
