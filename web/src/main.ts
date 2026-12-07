import "./tokens.css";
import "./try.css";
import {
  api,
  ApiError,
  type Answer,
  type Edits,
  type Field,
  type FieldEdit,
  type FieldTable,
  type Status,
  useWorkspace,
} from "./api";
import { append, clear, h, type Child } from "./dom";
import { formulaLines, tieNotes } from "./trace";

type Step = "prepare" | "upload" | "check" | "confirm" | "ask";

const STEPS: { id: Step; label: string }[] = [
  { id: "prepare", label: "Prepare" },
  { id: "upload", label: "Upload" },
  { id: "check", label: "Check" },
  { id: "confirm", label: "Confirm" },
  { id: "ask", label: "Ask" },
];

const DEFAULT_TIME_ZONE = "America/New_York";
const PRIVACY =
  "Don't upload personal data. Uploads expire after 7 days without use. Shared field values go to a third-party model.";

const app = document.getElementById("app") as HTMLElement;
let status: Status | null = null;
let step: Step = "prepare";
let edits: Edits = { fields: {} };
// Messages to show at the top of the next page drawn (an upload batch with a refusal).
let notices: string[] = [];
// Counts page draws. A page that loads data checks it is still the current draw before
// using the answer, so a slow, older load never overwrites a newer page or its edits.
let drawn = 0;

// The workspace link is "/try/#ws=<id>". A fragment never reaches the server, so the id is
// not in any access log, and Referrer-Policy keeps it from leaking to other sites.
function idFromHash(): string | null {
  const match = /(?:^#|&)ws=([0-9a-f]{32})(?:&|$)/.exec(location.hash);
  return match ? match[1] : null;
}

function workspaceLink(id: string): string {
  return `${location.origin}/try/#ws=${id}`;
}

function reachable(target: Step): boolean {
  if (target === "prepare") return true;
  if (!status) return false;
  if (target === "upload") return status.state !== "confirmed";
  if (target === "check") return status.state !== "confirmed" && status.files.length > 0;
  if (target === "confirm") return status.state !== "new";
  return status.state === "confirmed";
}

function stepFor(current: Status): Step {
  if (current.state === "confirmed") return "ask";
  if (current.state === "checked") return "confirm";
  return current.check ? "check" : "upload";
}

function go(target: Step): void {
  step = target;
  render();
}

function render(): void {
  drawn += 1;
  clear(app);
  append(app, header(), nav());
  const main = h("main", { attrs: { "data-step": step } });
  app.appendChild(main);
  for (const message of notices) main.appendChild(notice("error", message));
  notices = [];
  const pages: Record<Step, () => Promise<void> | void> = {
    prepare: () => preparePage(main),
    upload: () => uploadPage(main),
    check: () => checkPage(main),
    confirm: () => confirmPage(main),
    ask: () => askPage(main),
  };
  void Promise.resolve(pages[step]()).catch((err: unknown) => showError(main, err));
}

function header(): HTMLElement {
  return h(
    "header",
    {},
    h("p", { class: "tagline" }, "Ask questions about your own data. See the SQL behind every answer."),
  );
}

function nav(): HTMLElement {
  const list = h("ol", { class: "steps" });
  for (const item of STEPS) {
    const button = h(
      "button",
      {
        attrs: { type: "button", "aria-current": item.id === step ? "step" : "false" },
        on: { click: () => go(item.id) },
      },
      item.label,
    );
    button.disabled = !reachable(item.id);
    list.appendChild(h("li", {}, button));
  }
  return h("nav", { attrs: { "aria-label": "Steps" } }, list);
}

function notice(kind: "error" | "info" | "ok" | "refusal", ...children: Child[]): HTMLElement {
  return h("div", { class: `notice ${kind}`, attrs: { role: kind === "error" ? "alert" : "status" } }, ...children);
}

function showError(where: HTMLElement, err: unknown): void {
  const message = err instanceof ApiError ? err.message : "Something went wrong. Try again in a minute.";
  where.prepend(notice("error", message));
}

function workspaceBox(): HTMLElement | null {
  if (!status) return null;
  const expires = new Date(status.expires_at).toLocaleString();
  const link = workspaceLink(status.id);
  const remove = h(
    "button",
    {
      class: "danger",
      attrs: { type: "button" },
      on: {
        click: async () => {
          if (!confirm("Delete this workspace and every file in it? This cannot be undone.")) return;
          try {
            await api.remove_workspace();
          } catch (err) {
            showError(app.querySelector("main") as HTMLElement, err);
            return;
          }
          status = null;
          useWorkspace(null);
          history.replaceState(null, "", "/try/");
          go("prepare");
        },
      },
    },
    "Delete my data",
  );
  return h(
    "section",
    { class: "workspace" },
    h("p", {}, "Bookmark this link to come back to your workspace. Anyone with it can see your data."),
    h("p", {}, h("code", { class: "link" }, link)),
    h("p", { class: "muted" }, `Your files are deleted on ${expires} unless you use the workspace again before then.`),
    remove,
  );
}

async function preparePage(main: HTMLElement): Promise<void> {
  append(
    main,
    h("h1", {}, "Prepare your data"),
    h(
      "p",
      {},
      "Askwell reads CSV files, one table per file. Check runs every rule below and tells you the row, the column and the fix for anything it cannot read.",
    ),
    h(
      "ul",
      { class: "rules" },
      h("li", {}, "One table per CSV file, with a header row of column names. The file name becomes the table name."),
      h("li", {}, "UTF-8 text, separated by commas (not semicolons). A value with a comma or a line break goes in quotes."),
      h("li", {}, "Each table has an ID column named id, <table>_id or <table>_id without a final s (customer_id in customers.csv), with one unique value per row. A table with no ID column still loads, with its rows numbered, but no other table can link to it. A table that only links two others needs no ID."),
      h("li", {}, "A column named <name>_id links to the table <name> or <name>s (customer_id links to customers)."),
      h("li", {}, "A column named after its own table (customer_id in customers.csv) is one of its ID names, never a link."),
      h("li", {}, "Dates are YYYY-MM-DD (2025-03-04); times are YYYY-MM-DD HH:MM or YYYY-MM-DD HH:MM:SS, with no time zone."),
      h("li", {}, "Numbers are plain: 1234.50, not 1,234.50, $1234.50 or 45%."),
      h("li", {}, "A number with a leading zero, like 00123, stays text, so codes keep their zeros. A link column takes the type of the ID it points to."),
      h("li", {}, "Blank, NULL, NA, N/A and - all mean no value."),
      h("li", {}, "At most 10 files of 10 MB each, 200 columns and 1,000,000 rows per file, and 10,000 characters per value."),
    ),
    h("h2", {}, "A worked example"),
    h("p", {}, "orders.csv links each order to a customer through customer_id:"),
    exampleTable(["id", "customer_id", "order_date", "status", "shipping_cost"], [
      ["1001", "7", "2026-03-24", "paid", "9.5"],
      ["1002", "10", "2025-09-29", "shipped", "0"],
    ]),
    h("p", {}, "customers.csv has the id that customer_id points to:"),
    exampleTable(["id", "name", "city", "segment", "signup_date"], [
      ["7", "Northwind Bikes", "Riverton", "retail", "2025-02-11"],
      ["10", "Orchard Market", "Lakeside", "wholesale", "2025-06-30"],
    ]),
    h(
      "p",
      {},
      "Try it with the sample shop data: ",
      ...["customers.csv", "orders.csv", "order_items.csv", "products.csv"].flatMap((name, i) => [
        i ? ", " : "",
        h("a", { attrs: { href: `/sample/${name}`, download: name } }, name),
      ]),
      ".",
    ),
    h("p", { class: "privacy" }, PRIVACY),
    dataAndAi(),
  );
  if (status) {
    append(main, h("button", { attrs: { type: "button" }, on: { click: () => go(stepFor(status as Status)) } }, "Back to your workspace"));
    return;
  }
  const select = h("select", { attrs: { id: "time-zone" } });
  const start = h("button", { attrs: { type: "button" } }, "Start a workspace");
  append(
    main,
    h("h2", {}, "Start"),
    h("label", { attrs: { for: "time-zone" } }, "Your time zone (for questions like “last month”)"),
    select,
    start,
  );
  start.addEventListener("click", async () => {
    start.disabled = true;
    try {
      status = await api.create(select.value || DEFAULT_TIME_ZONE);
      useWorkspace(status.id);
      history.replaceState(null, "", `/try/#ws=${status.id}`);
      go("upload");
    } catch (err) {
      start.disabled = false;
      showError(main, err);
    }
  });
  const draw = drawn;
  const zones = await api.timeZones();
  if (draw !== drawn) return;
  for (const zone of zones) {
    const option = h("option", { attrs: { value: zone } }, zone);
    option.selected = zone === DEFAULT_TIME_ZONE;
    select.appendChild(option);
  }
}

// The same words as the "Your data and the AI" section of the front page (web/index.html);
// web/e2e/data-and-ai.spec.ts fails if the two drift apart.
function dataAndAi(): HTMLElement {
  const rows: [string, string][] = [
    [
      "Your question. Anything you type, there or in a description, is sent as written.",
      "Your rows, samples of them, or statistics about them.",
    ],
    [
      "Table and column names. They come from your file names and column headers.",
      "The rows of an answer. Plain code runs the query and hands them to you, not the AI.",
    ],
    [
      "Each column's type, the descriptions you wrote, how the tables link, and today's date and time zone.",
      "Columns you hide.",
    ],
    [
      "A column's list of values (an invoice's statuses, say), only if you tick “Share these values with the model”. The demo database always shares the values of its category columns.",
      "Your files. They stay on the Askwell server.",
    ],
  ];
  return h(
    "section",
    { class: "data", attrs: { id: "data", "aria-labelledby": "data-title" } },
    h("h2", { attrs: { id: "data-title" } }, "Your data and the AI"),
    h(
      "p",
      {},
      "Askwell works out what you mean from the names and descriptions of your tables and columns, and each column's type. That is all it needs, so your rows never go to the AI, whichever model is used.",
    ),
    h(
      "table",
      {},
      h("thead", {}, h("tr", {}, h("th", { attrs: { scope: "col" } }, "What goes to the AI"), h("th", { attrs: { scope: "col" } }, "What never goes"))),
      h("tbody", {}, ...rows.map(([goes, never]) => h("tr", {}, h("td", {}, goes), h("td", {}, never)))),
    ),
    h(
      "p",
      { class: "data-proof" },
      "Check it yourself. In Try your data, the Confirm step's preview shows word for word what goes to the AI with your question, plus one fixed line asking for the answer's format. If the check turns down the AI's first answer, a retry sends that answer back with the check's reasons. Plain code writes the query, never the AI, and you can ",
      h("a", { attrs: { href: "https://github.com/crisnc100/askwell" } }, "read that code"),
      ". Rows sent to the AI: ",
      h("strong", {}, "0"),
      ".",
    ),
  );
}

function exampleTable(columns: string[], rows: string[][]): HTMLElement {
  return h(
    "table",
    { class: "example" },
    h("thead", {}, h("tr", {}, ...columns.map((c) => h("th", {}, c)))),
    h("tbody", {}, ...rows.map((r) => h("tr", {}, ...r.map((v) => h("td", {}, v))))),
  );
}

function uploadPage(main: HTMLElement): void {
  const current = status as Status;
  const input = h("input", { attrs: { type: "file", id: "files", accept: ".csv,text/csv", multiple: "" } });
  const progress = h("div", { attrs: { "aria-live": "polite" } });
  input.addEventListener("change", async () => {
    const files = Array.from(input.files ?? []);
    clear(progress);
    // Every file is tried; the accepted ones are listed and the refused ones explained.
    // A limit (429) stops the batch: the rest would be refused the same way.
    for (const file of files) {
      append(progress, h("p", { class: "muted" }, `Uploading ${file.name}…`));
      try {
        status = await api.upload(file);
      } catch (err) {
        if (err instanceof ApiError && err.status === 429) {
          notices.push(err.message);
          break;
        }
        notices.push(`${file.name}: ${err instanceof ApiError ? err.message : "upload failed"}`);
      }
    }
    render();
  });
  const list = h("ul", { class: "files" });
  for (const file of current.files) {
    list.appendChild(
      h(
        "li",
        {},
        h("span", { class: "file-name" }, file.name),
        h("span", { class: "muted" }, ` ${formatBytes(file.bytes)} `),
        h(
          "button",
          {
            class: "link-button",
            attrs: { type: "button", "aria-label": `Remove ${file.name}` },
            on: {
              click: async () => {
                status = await api.remove(file.name);
                render();
              },
            },
          },
          "Remove",
        ),
      ),
    );
  }
  const check = h("button", { attrs: { type: "button" }, on: { click: () => runCheck(main, check) } }, "Check my files");
  check.disabled = current.files.length === 0;
  append(
    main,
    h("h1", {}, "Upload your files"),
    h("p", { class: "privacy" }, PRIVACY),
    h("label", { attrs: { for: "files" } }, "Choose CSV files (a file with the same name replaces the old one)"),
    input,
    progress,
    current.files.length ? list : h("p", { class: "muted" }, "No files yet."),
    check,
    workspaceBox(),
  );
}

async function runCheck(main: HTMLElement, button: HTMLButtonElement): Promise<void> {
  button.disabled = true;
  try {
    status = await api.check();
    go("check");
  } catch (err) {
    button.disabled = false;
    showError(main, err);
  }
}

function formatBytes(bytes: number): string {
  if (bytes < 1024) return `${bytes} bytes`;
  if (bytes < 1024 * 1024) return `${(bytes / 1024).toFixed(1)} KB`;
  return `${(bytes / 1024 / 1024).toFixed(1)} MB`;
}

function checkPage(main: HTMLElement): void {
  const current = status as Status;
  append(main, h("h1", {}, "Check"));
  if (!current.check) {
    const run = h("button", { attrs: { type: "button" }, on: { click: () => runCheck(main, run) } }, "Check my files");
    append(main, h("p", {}, "Check reads every file and lists anything that needs fixing."), run);
    return;
  }
  const report = current.check;
  if (report.ok) {
    append(
      main,
      notice("ok", "Every file passed and your data is loaded."),
      h("button", { attrs: { type: "button" }, on: { click: () => go("confirm") } }, "Next: confirm your fields"),
    );
  } else {
    const failing = report.files.filter((f) => !f.ok).length;
    append(
      main,
      notice(
        "error",
        `${failing} ${failing === 1 ? "file needs" : "files need"} fixing. Nothing was loaded. Fix the file, then upload it again with the same name.`,
      ),
      h("button", { attrs: { type: "button" }, on: { click: () => go("upload") } }, "Back to upload"),
    );
  }
  for (const file of report.files) {
    const card = h(
      "section",
      { class: `file-report ${file.ok ? "pass" : "fail"}`, attrs: { "data-file": file.name } },
      h(
        "h2",
        {},
        h("span", { class: "badge" }, file.ok ? "Passed" : "Needs fixing"),
        " ",
        file.name,
      ),
      h("p", { class: "muted" }, `Table ${file.table ?? "?"}: ${file.rows} rows, ${file.columns} columns.`),
    );
    if (file.problems.length) {
      const list = h("ul", { class: "problems" });
      for (const p of file.problems) {
        const where = [p.row !== null ? `Row ${p.row}` : null, p.column !== null ? `column ${p.column}` : null]
          .filter(Boolean)
          .join(", ");
        list.appendChild(
          h(
            "li",
            { class: p.level },
            h("strong", {}, p.level === "error" ? "Error" : "Warning"),
            where ? ` — ${where}: ` : " — ",
            p.message,
            ". ",
            h("span", { class: "fix" }, `Fix: ${p.fix}.`),
          ),
        );
      }
      card.appendChild(list);
      if (file.more_text) card.appendChild(h("p", { class: "muted" }, file.more_text));
    }
    main.appendChild(card);
  }
  append(main, workspaceBox());
}

async function confirmPage(main: HTMLElement): Promise<void> {
  const draw = drawn;
  const data = await api.fields();
  if (draw !== drawn) return;
  // The edits are the one source of truth: they start as the fields' current state, the
  // boxes are drawn from them, and the preview and Confirm send exactly them.
  edits = { fields: {}, labels: {} };
  for (const table of data.tables) {
    if (edits.labels) edits.labels[table.name] = table.label;
    for (const field of table.fields) {
      edits.fields[field.key] = {
        hidden: field.hidden,
        description: field.description,
        share_values: field.share_values && !field.hidden,
      };
    }
  }
  const preview = h("pre", { class: "prompt", attrs: { id: "prompt-preview", "aria-live": "polite" } });
  const warning = notice("error", "The AI won't see any columns, so it can't answer questions.");
  const button = h("button", { attrs: { type: "button" } }, "Confirm and continue");
  const dataFields = data.tables.flatMap((table) => table.fields.filter((field) => !field.is_key));
  let saving = false;
  const updateConfirm = (): void => {
    warning.hidden = dataFields.some((field) => !edits.fields[field.key].hidden);
    button.disabled = saving || !warning.hidden;
  };
  let timer: number | undefined;
  let latest = 0;
  const refresh = (): void => {
    window.clearTimeout(timer);
    timer = window.setTimeout(async () => {
      const request = ++latest;
      try {
        const result = await api.preview(edits);
        // An older request that answers late never replaces a newer preview.
        if (request === latest) preview.textContent = result.prompt;
      } catch (err) {
        if (request === latest) showError(main, err);
      }
    }, 250);
  };
  const edit = (key: string, change: Partial<FieldEdit>): void => {
    edits.fields[key] = { ...(edits.fields[key] ?? {}), ...change };
    if (change.hidden !== undefined) updateConfirm();
    refresh();
  };
  append(
    main,
    h("h1", {}, "Confirm what the model may see"),
    h(
      "p",
      {},
      "Leave “Show to AI” ticked for columns the AI may use. It sees their names, types, links and descriptions. It never sees your rows.",
    ),
    notice(
      "info",
      "To help the AI match phrases like “on hold” to your data, tick “Share these values with the model” by the relevant column. Shared values go to a third-party model.",
    ),
  );
  for (const table of data.tables) {
    const body = h("tbody");
    for (const field of table.fields) body.appendChild(fieldRow(field, edits.fields[field.key], edit));
    append(
      main,
      h("h2", {}, table.name),
      table.label_options.length ? nameColumn(table) : null,
      h(
        "table",
        { class: "fields", attrs: { "data-table": table.name } },
        h(
          "thead",
          {},
          h("tr", {}, ...["Field", "Type", "Show to AI", "Description", "Values"].map((c) => h("th", {}, c))),
        ),
        body,
      ),
    );
  }
  button.addEventListener("click", async () => {
    saving = true;
    updateConfirm();
    try {
      status = await api.confirm(edits);
      go("ask");
    } catch (err) {
      saving = false;
      updateConfirm();
      showError(main, err);
    }
  });
  updateConfirm();
  append(main, h("h2", {}, "What the model will see"), preview, warning, button, workspaceBox());
  refresh();
}

function nameColumn(table: FieldTable): HTMLElement {
  const id = `label-${table.name}`;
  const select = h("select", { attrs: { id, "data-table": table.name, "data-role": "label" } });
  for (const option of ["", ...table.label_options]) {
    const item = h("option", { attrs: { value: option } }, option || "none");
    item.selected = option === (table.label ?? "");
    select.appendChild(item);
  }
  select.addEventListener("change", () => {
    edits.labels = { ...(edits.labels ?? {}), [table.name]: select.value || null };
  });
  return h(
    "p",
    { class: "name-column" },
    h("label", { attrs: { for: id } }, "Name column "),
    select,
    h(
      "span",
      { class: "muted" },
      " Answers that group by this column count each row separately, even when two share a name, and show their IDs.",
    ),
  );
}

function fieldRow(
  field: Field,
  state: FieldEdit,
  edit: (key: string, change: Partial<FieldEdit>) => void,
): HTMLElement {
  const show = h("input", { attrs: { type: "checkbox", "aria-label": `Show to AI: ${field.key}`, "data-key": field.key, "data-role": "show" } });
  show.checked = !state.hidden;
  const description = h("input", {
    attrs: { type: "text", maxlength: "300", "aria-label": `Description of ${field.key}`, "data-key": field.key, "data-role": "description" },
  });
  description.value = state.description ?? "";
  description.addEventListener("input", () => edit(field.key, { description: description.value }));
  let share: HTMLInputElement | null = null;
  if (field.values.length) {
    share = h("input", { attrs: { type: "checkbox", "data-key": field.key, "data-role": "share" } });
    share.checked = Boolean(state.share_values);
    share.disabled = Boolean(state.hidden);
    const box = share;
    share.addEventListener("change", () => edit(field.key, { share_values: box.checked }));
  }
  show.addEventListener("change", () => {
    // A hidden field never shares its values, so hiding clears the box as well.
    if (share) {
      if (!show.checked) share.checked = false;
      share.disabled = !show.checked;
    }
    edit(field.key, show.checked ? { hidden: false } : { hidden: true, share_values: false });
  });
  const shown = field.values.slice(0, 8).join(", ") + (field.values.length > 8 ? ", …" : "");
  return h(
    "tr",
    {},
    h(
      "td",
      {},
      h("code", {}, field.name),
      field.header !== field.name ? h("div", { class: "muted" }, `from column “${field.header}”`) : null,
      field.link ? h("div", { class: "muted" }, `links to ${field.link}`) : null,
    ),
    h("td", {}, field.type),
    h("td", {}, show, field.auto_hidden ? h("div", { class: "muted" }, "hidden automatically") : null),
    h("td", {}, description),
    h(
      "td",
      {},
      share
        ? h("div", {}, h("div", { class: "field-values" }, shown), h("label", {}, share, " Share these values with the model"))
        : h("span", { class: "muted" }, "—"),
    ),
  );
}

function askPage(main: HTMLElement): void {
  const input = h("input", { attrs: { type: "text", id: "question", maxlength: "2000", placeholder: "How many orders were paid last month?" } });
  const button = h("button", { attrs: { type: "submit" } }, "Ask");
  const result = h("div", { class: "result", attrs: { "aria-live": "polite" } });
  const starters = h("div", { attrs: { id: "starters" } });
  const setBusy = (busy: boolean) => {
    button.disabled = busy;
    for (const b of starters.querySelectorAll("button")) b.disabled = busy;
  };
  const form = h(
    "form",
    {
      class: "ask",
      on: {
        submit: async (event) => {
          event.preventDefault();
          const question = input.value.trim();
          // One ask at a time, so two answers never overwrite each other.
          if (!question || button.disabled) return;
          setBusy(true);
          clear(result);
          append(result, h("p", { class: "muted" }, "Working…"));
          try {
            const answer = await api.ask(question);
            clear(result);
            showAnswer(result, answer);
          } catch (err) {
            clear(result);
            showError(result, err);
          } finally {
            setBusy(false);
          }
        },
      },
    },
    h("label", { attrs: { for: "question" } }, "Your question"),
    input,
    button,
  );
  append(main, h("h1", {}, "Ask a question"), form, starters, result, workspaceBox());
  const draw = drawn;
  void api
    .starters()
    .then(({ questions }) => {
      if (draw !== drawn || !questions.length) return;
      append(
        starters,
        h("p", { class: "muted" }, "Or try one of these, made from your own columns:"),
        h(
          "ul",
          { class: "starters" },
          ...questions.map((q) =>
            h(
              "li",
              {},
              h(
                "button",
                {
                  class: "link-button",
                  attrs: { type: "button" },
                  on: {
                    click: () => {
                      if (button.disabled) return;
                      input.value = q;
                      form.requestSubmit();
                    },
                  },
                },
                q,
              ),
            ),
          ),
        ),
      );
      // Starters that arrive while an ask is already running start disabled too.
      setBusy(button.disabled);
    })
    // Starters are a convenience; the page works without them.
    .catch(() => undefined);
}

function renderTable(
  where: HTMLElement,
  data: Pick<Answer, "columns" | "rows" | "truncated" | "tied_at_cutoff" | "tied_within_group">,
): void {
  const table = h(
    "table",
    { class: "answer" },
    h("thead", {}, h("tr", {}, ...data.columns.map((c) => h("th", {}, c)))),
    h("tbody", {}, ...data.rows.map((row) => h("tr", {}, ...row.map((v) => h("td", {}, v === null ? "" : String(v)))))),
  );
  append(where, table);
  if (data.truncated) append(where, h("p", { class: "muted" }, "Only the first rows are shown."));
  for (const note of tieNotes(data)) append(where, h("p", { class: "muted tie-note" }, note));
}

function renderTrace(
  where: HTMLElement,
  data: Pick<Answer, "intent" | "validation" | "sql" | "params">,
): void {
  const attempts = data.validation.attempts;
  const issues = attempts.length ? attempts[attempts.length - 1].issues : [];
  const formulas = formulaLines(data.intent);
  append(
    where,
    h(
      "details",
      { class: "trace" },
      h("summary", {}, "How this answer was made"),
      h("h3", {}, "What the model understood"),
      h("pre", {}, JSON.stringify(data.intent, null, 2)),
      formulas.length ? h("h3", {}, "How the numbers are built") : null,
      formulas.length ? h("ul", { class: "formulas" }, ...formulas.map((f) => h("li", {}, f))) : null,
      h("h3", {}, "Safety check"),
      issues.length
        ? h("ul", {}, ...issues.map((i) => h("li", {}, `${i.message} (${i.code})`)))
        : h("p", {}, data.validation.ok ? "Passed." : "No query was run."),
      h("h3", {}, "SQL"),
      h("pre", {}, data.sql ?? "No SQL was run."),
      data.params ? h("pre", {}, JSON.stringify(data.params, null, 2)) : null,
    ),
  );
}

function showAnswer(where: HTMLElement, answer: Answer): void {
  if (answer.clarification && answer.clarification.options.length > 0) {
    const picked = h("div", { class: "picked-answer", attrs: { "aria-live": "polite" } });
    const buttons: HTMLButtonElement[] = [];
    // Keep at most one pick save in flight so a slower earlier request cannot overwrite a
    // newer choice in ask_log; rapid switches coalesce to the latest displayed pick.
    const pickState: { saving: boolean; pending: number | null; displayed: number | null } = {
      saving: false,
      pending: null,
      displayed: null,
    };
    const flushPicks = async (traceId: string): Promise<void> => {
      if (pickState.saving) return;
      pickState.saving = true;
      try {
        while (pickState.pending !== null) {
          const choice = pickState.pending;
          pickState.pending = null;
          try {
            await api.pick(traceId, choice);
          } catch (err: unknown) {
            if (pickState.pending === null && pickState.displayed === choice && picked.isConnected) {
              showError(picked, err);
            }
          }
        }
      } finally {
        pickState.saving = false;
      }
    };
    const list = h(
      "ul",
      { class: "clarification-choices" },
      ...answer.clarification.options.map((option, index) => {
        const button = h(
          "button",
          {
            class: "choice",
            attrs: { type: "button", "aria-pressed": "false", "data-choice": String(index) },
            on: {
              click: () => {
                pickState.displayed = index;
                for (const [i, other] of buttons.entries()) {
                  other.setAttribute("aria-pressed", i === index ? "true" : "false");
                }
                clear(picked);
                renderTable(picked, option);
                renderTrace(picked, option);
                if (answer.trace_id) {
                  pickState.pending = index;
                  void flushPicks(answer.trace_id);
                }
              },
            },
          },
          option.description,
        );
        buttons.push(button);
        return h("li", {}, button);
      }),
    );
    append(
      where,
      h(
        "section",
        { class: "clarification", attrs: { "aria-label": answer.clarification.prompt } },
        h("p", { class: "clarification-prompt" }, answer.clarification.prompt),
        list,
      ),
      picked,
    );
    return;
  }
  if (answer.explanation) {
    append(
      where,
      notice("refusal", h("strong", {}, answer.explanation.message), " ", answer.explanation.suggestion),
    );
  } else {
    renderTable(where, answer);
  }
  renderTrace(where, answer);
}

async function start(): Promise<void> {
  const id = idFromHash();
  if (id) {
    useWorkspace(id);
    try {
      status = await api.status();
      step = stepFor(status);
    } catch (err) {
      useWorkspace(null);
      history.replaceState(null, "", "/try/");
      render();
      showError(app.querySelector("main") as HTMLElement, err);
      return;
    }
  }
  render();
}

// Opening a different workspace link in the same tab starts over with that workspace,
// so nothing from the previous one (its id included) carries across.
window.addEventListener("hashchange", () => location.reload());

void start();
