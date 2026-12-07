import "./flow.css";
import type { Answer } from "./api";
import { append, clear, h, type Child } from "./dom";
import { cellText, intentLines, isObject, list, readableSql } from "./form-text";
import { formulaLines, tieNotes } from "./trace";

// The flow replays an answer the API already returned. Every value it shows is read from
// that answer; nothing is asked again and nothing is filled in per question.

type Json = Record<string, unknown>;
type Lane = "you" | "ai" | "code";

export type NodeId = "limits" | "brief" | "model" | "reader" | "check" | "second" | "sql" | "run" | "answer";

interface Step {
  lane: Lane;
  node?: NodeId;
  // Parts this step also used without being their own step, such as the queries an
  // agreement check runs to compare two fills.
  uses?: NodeId[];
  title: string;
  part?: { name: string; path: string };
  body: Child[];
  // A code step can draw what the AI got at that moment: nothing.
  aside?: Child;
}

interface Pass {
  attempts: Json[];
  fills: Json[];
  ok: boolean;
  disagreed: boolean;
  clarified: boolean;
  stopped: string | null;
}

const SOURCE = "https://github.com/crisnc100/askwell/blob/main/";
const QUERY_FAILED = "the query failed";
const ROWS_SHOWN = 5;
const STEP_MS = 2600;

// What the page itself knows of the AI's brief: the demo registry it ships for the carbon copy.
export interface Brief {
  tables: number;
  columns: number;
  hidden: string[];
}

const PART = {
  limits: { name: "Limits", path: "askwell/workspace/limits.py" },
  prompt: { name: "Prompt builder", path: "askwell/pipeline/prompt.py" },
  model: { name: "Model call", path: "askwell/llm/gateway.py" },
  reader: { name: "Form reader", path: "askwell/llm/gateway.py" },
  validator: { name: "Validator", path: "askwell/core/validate.py" },
  second: { name: "Second try", path: "askwell/pipeline/service.py" },
  agree: { name: "Agreement check", path: "askwell/pipeline/service.py" },
  budget: { name: "Spending limit", path: "askwell/llm/budget.py" },
  sql: { name: "SQL builder", path: "askwell/core/sqlbuild.py" },
  executor: { name: "Read-only runner", path: "askwell/core/executor.py" },
  answer: { name: "Answer", path: "askwell/pipeline/graph.py" },
  log: { name: "Ask log", path: "askwell/core/audit.py" },
};

function source(path: string): HTMLElement {
  return h(
    "a",
    { attrs: { href: SOURCE + path, target: "_blank", rel: "noopener noreferrer" } },
    path,
    h("span", { class: "visually-hidden" }, " (source on GitHub, opens in a new tab)"),
  );
}

// The deeper bits stay folded, so each step reads as one plain sentence first.
function more(...children: Child[]): HTMLElement {
  return h("details", { class: "flow-more" }, h("summary", {}, "More detail"), h("div", { class: "flow-more-body" }, ...children));
}

function text(value: unknown): string | null {
  return typeof value === "string" && value ? value : null;
}

function readPass(value: unknown): Pass {
  const record = isObject(value) ? value : {};
  const fills = list(record.fills).filter(isObject);
  return {
    attempts: list(record.attempts).filter(isObject),
    fills: fills.length > 1 ? fills : [],
    ok: record.ok === true,
    disagreed: record.disagreed === true,
    clarified: record.clarified === true,
    stopped: text(record.stopped),
  };
}

// The API nests the passes two ways: an answer from the second try carries the first
// try under `first_pass`; a second try that did not answer sits under `second_pass`.
function passes(answer: Answer): { first: Pass; second: Pass | null } {
  const validation: Json = isObject(answer.validation) ? (answer.validation as unknown as Json) : {};
  if (isObject(validation.first_pass)) {
    return { first: readPass(validation.first_pass), second: readPass(validation) };
  }
  return {
    first: readPass(validation),
    second: isObject(validation.second_pass) ? readPass(validation.second_pass) : null,
  };
}

function issuesOf(attempt: Json): { code: string; message: string }[] {
  return list(attempt.issues)
    .filter(isObject)
    .map((issue) => ({ code: text(issue.code) ?? "", message: text(issue.message) ?? "" }));
}

function formBlock(intent: unknown): Child[] {
  const lines = intentLines(intent);
  const formulas = formulaLines(intent);
  return [
    lines.length
      ? h("dl", { class: "form-lines" }, ...lines.map(([label, value]) => h("div", {}, h("dt", {}, label), h("dd", {}, value))))
      : null,
    formulas.length ? h("p", { class: "flow-sub" }, "In words") : null,
    formulas.length ? h("ul", { class: "flow-words" }, ...formulas.map((line) => h("li", {}, line))) : null,
  ];
}

function note(...children: Child[]): HTMLElement {
  return h("p", { class: "flow-note" }, ...children);
}

function verdict(kind: "pass" | "fail" | "stop", word: string, ...rest: Child[]): HTMLElement {
  return h("p", { class: `flow-verdict is-${kind}` }, h("span", { class: "flow-mark" }, word), ...rest);
}

function attemptSteps(attempts: Json[], label: string): Step[] {
  const steps: Step[] = [];
  attempts.forEach((attempt, i) => {
    const retry = i > 0;
    const last = i === attempts.length - 1;
    const parseError = text(attempt.parse_error);
    const intent = attempt.intent;
    const unanswerable = isObject(intent) && intent.intent_type === "unanswerable";
    const sentBack = (why: string) =>
      note(last ? (retry ? "That was its one retry, so no query is built." : `No query is built from ${why}.`) : `Sent back to the AI once, with ${why === "this form" ? "these reasons" : "the reason"}.`);
    steps.push({
      lane: "ai",
      node: "model",
      title: retry ? `${label}Fills the form again` : `${label}Fills in the form`,
      part: PART.model,
      body: [
        note(retry ? "Given its last form and the check's reasons. Still no rows." : "It answers with a filled-in form, not SQL."),
        ...(isObject(intent) ? formBlock(intent) : []),
      ],
    });
    steps.push({
      lane: "code",
      node: "reader",
      title: `${label}Reads the reply into the form`,
      part: PART.reader,
      body: parseError
        ? [verdict("fail", "Doesn't fit", ` ${parseError}`), sentBack("this answer")]
        : [
            verdict("pass", "Fits"),
            note("Every field has the type the form expects."),
            isObject(intent) ? more(h("p", {}, "The form as code holds it:"), h("pre", { class: "flow-json" }, JSON.stringify(intent, null, 2))) : null,
          ],
    });
    // An answer that did not fit has nothing to check; the reader's step already says
    // what happens next.
    if (parseError) return;
    const issues = issuesOf(attempt);
    let body: Child[];
    if (issues.length) {
      body = [
        verdict("fail", "Turned down"),
        h("ul", { class: "flow-issues" }, ...issues.map((issue) => h("li", {}, issue.message, issue.code ? h("code", {}, issue.code) : null))),
        sentBack("this form"),
      ];
    } else if (unanswerable) {
      body = [verdict("stop", "Nothing to build"), note("The AI marked the question as one it can't answer safely.")];
    } else if (intent === null || intent === undefined) {
      body = [verdict("fail", "No form")];
    } else {
      body = [verdict("pass", "Passed"), note("Every table, column and value on the form is one this database may show.")];
    }
    steps.push({ lane: "code", node: "check", title: `${label}Checks the form`, part: PART.validator, body });
  });
  return steps;
}

function passSteps(pass: Pass, answer: Answer, label: string, isSecond: boolean): Step[] {
  const steps: Step[] = [];
  if (pass.fills.length) {
    pass.fills.forEach((fill, i) => {
      steps.push(...attemptSteps(list(fill.attempts).filter(isObject), `${label}Fill ${i + 1}: `));
    });
    const okFills = pass.fills.filter((fill) => fill.ok === true).length;
    const answered = isSecond ? pass.ok && answer.sql !== null : pass.ok;
    let body: Child[];
    let uses: NodeId[] | undefined;
    // Two ways the fills can differ: the second try's check refuses, and the first try's
    // asks which reading was meant. Either way code built and ran both queries.
    if (pass.disagreed || pass.clarified) {
      uses = ["sql", "run"];
      body = [
        verdict("fail", "Differed"),
        note("Code built and ran both fills' queries, and their rows differed."),
        note(pass.clarified ? "So it asks which reading you meant." : "So this try does not answer."),
      ];
    } else if (okFills < pass.fills.length) {
      body = [
        verdict("fail", "Not both"),
        note(`${okFills} of ${pass.fills.length} fills passed the check. It answers only when both do.`),
      ];
    } else if (answer.refusal === QUERY_FAILED) {
      body = [verdict("fail", "Query failed"), note("Both fills passed the check, but a query failed.")];
    } else if (answered) {
      body = [verdict("pass", "Agreed"), note(isSecond ? "Both fills returned the same rows." : "Both fills led to the same answer.")];
    } else {
      body = [verdict("fail", "Not answered")];
    }
    steps.push({ lane: "code", node: "second", uses, title: `${label}Compares the two fills`, part: PART.agree, body });
  } else {
    steps.push(...attemptSteps(pass.attempts, label));
  }
  if (pass.stopped) {
    steps.push({ lane: "code", node: "limits", title: `${label}Stops`, part: PART.budget, body: [verdict("stop", "Stopped"), note(`${pass.stopped[0].toUpperCase()}${pass.stopped.slice(1)}.`)] });
  }
  return steps;
}

function rowsTable(answer: Answer): HTMLElement {
  const shown = answer.rows.slice(0, ROWS_SHOWN);
  const numeric = answer.columns.map((_, i) => shown.every((row) => row[i] === null || typeof row[i] === "number"));
  return h(
    "div",
    { class: "rows-scroll", attrs: { tabindex: "0", role: "region", "aria-label": "Rows the query returned" } },
    h(
      "table",
      { class: "answer-rows" },
      h("thead", {}, h("tr", {}, ...answer.columns.map((c, i) => h("th", { class: numeric[i] ? "num" : "", attrs: { scope: "col" } }, c.replace("__", "."))))),
      h("tbody", {}, ...shown.map((row) => h("tr", {}, ...row.map((v, i) => h("td", { class: numeric[i] ? "num" : "" }, cellText(v)))))),
    ),
  );
}

function plural(n: number, one: string, many: string): string {
  return `${n} ${n === 1 ? one : many}`;
}

const DATE = /^\d{4}-\d{2}-\d{2}/;

// A relative range is shown with the dates code worked out only when nothing else on
// the form can have put a date in the query: no series, no two-step grouping, no other
// relative period and no date written on the form itself, and exactly one start and
// one end among the values. Otherwise a date could belong to another filter.
function dateLines(answer: Answer): string[] {
  const intent = answer.intent;
  if (!isObject(intent) || !isObject(intent.date_range)) return [];
  const range = intent.date_range;
  const relative = text(range.relative);
  if (!relative || list(intent.series).length || intent.per !== undefined) return [];
  const rest = JSON.stringify({ ...intent, date_range: undefined });
  if (/"relative"/.test(rest) || /"\d{4}-\d{2}-\d{2}/.test(rest)) return [];
  const dates = Object.values(answer.params ?? {}).filter(
    (value): value is string => typeof value === "string" && DATE.test(value),
  );
  if (dates.length !== 2 || dates[0] >= dates[1]) return [];
  const span = relative.replace(/_/g, " ").replace(/\bn\b/, String(range.n ?? "n"));
  return [`“${span}” became ${dates[0].replace("T", " ")} to ${dates[1].replace("T", " ")}`];
}

export function flowSteps(answer: Answer, brief: Brief | null = null): Step[] {
  const steps: Step[] = [{ lane: "you", title: "You ask", body: [h("p", { class: "flow-question" }, answer.question)] }];
  steps.push({
    lane: "code",
    node: "limits",
    title: "Checks the limits",
    part: PART.limits,
    body: [
      note("Within the per-visitor and spending limits, so the ask goes ahead."),
      more(
        h(
          "ul",
          { class: "flow-facts" },
          h("li", {}, "A cap on asks per hour from one address · ", source("askwell/workspace/limits.py")),
          h("li", {}, "A spending budget for each ask · ", source("askwell/llm/budget.py")),
          h("li", {}, "On the live site, a daily spending cap · ", source("askwell/llm/daily.py")),
        ),
      ),
    ],
  });
  const truncation = list((answer as unknown as Json).prompt_truncation).filter((line): line is string => typeof line === "string");
  steps.push({
    lane: "code",
    node: "brief",
    title: "Writes the AI's brief",
    part: PART.prompt,
    body: [
      note("The question, plus the names of the tables and columns it may use. No rows."),
      // The answer does not say what this ask's brief held, so the counts are the
      // published registry's, and say so.
      brief
        ? h(
            "p",
            { class: "flow-tally" },
            "The demo's published registry: ",
            h("strong", {}, String(brief.tables)), " tables, ",
            h("strong", {}, String(brief.columns)), " columns",
            brief.hidden.length ? `; ${brief.hidden.length} never shown` : "",
            ".",
          )
        : null,
      more(
        h("p", {}, "Each column also goes with its type, a short description and, for category columns, the allowed labels. The carbon copy above lists the published registry."),
        truncation.length ? h("p", {}, "This ask's brief was shortened to fit: ", truncation.join("; ")) : null,
        brief?.hidden.length ? h("p", {}, "Never shown, by the published registry: ", h("code", {}, brief.hidden.join(", "))) : null,
      ),
    ],
  });
  const { first, second } = passes(answer);
  steps.push(...passSteps(first, answer, "", false));
  if (second) {
    steps.push({
      lane: "code",
      node: "second",
      title: "Second try, with the full form",
      part: PART.second,
      body: [
        note("The first try ended without a form that passed, so code asks the AI once more with the full form, which covers more kinds of question."),
        second.fills.length ? note("This time it asks for two fills side by side, and answers only when both return the same rows.") : null,
      ],
    });
    steps.push(...passSteps(second, answer, "Second try. ", true));
  }

  const answered = answer.sql !== null && !answer.refusal;
  if (answered) {
    const readable = readableSql(answer.sql as string, answer.params);
    const links = readable.split("\n").filter((line) => /\bJOIN\b/.test(line));
    const values = Object.entries(answer.params ?? {});
    const dates = dateLines(answer);
    steps.push({
      lane: "code",
      node: "sql",
      title: "Builds the SQL",
      part: PART.sql,
      body: [
        note("Code writes the query from the checked form. The AI never writes SQL."),
        h("pre", { class: "flow-sql" }, h("code", {}, readable)),
        dates.length ? note("Dates worked out by code: ", dates.join("; "), ".") : null,
        links.length || values.length
          ? more(
              links.length ? h("p", {}, "Tables linked by code, along the links the registry allows:") : null,
              links.length ? h("ul", { class: "flow-facts" }, ...links.map((line) => h("li", {}, h("code", {}, line)))) : null,
              values.length ? h("p", {}, "The values travel separately from the query, so none can change what it does:") : null,
              values.length
                ? h("ul", { class: "flow-facts" }, ...values.map(([key, value]) => h("li", {}, h("code", {}, `${key} = ${JSON.stringify(value)}`))))
                : null,
            )
          : null,
      ],
    });
    const count = answer.rows.length;
    const extra = count - Math.min(count, ROWS_SHOWN);
    steps.push({
      lane: "code",
      node: "run",
      title: "Runs it read-only",
      part: PART.executor,
      body: [
        h("p", { class: "flow-count" }, plural(count, "row", "rows"), " came back."),
        count ? rowsTable(answer) : null,
        extra > 0 ? note(`And ${plural(extra, "more row", "more rows")}.`) : null,
        answer.truncated ? note("More rows matched than the cap allows, so only the first are kept.") : null,
        ...tieNotes(answer).map((line) => note(line)),
        more(
          h(
            "ul",
            { class: "flow-facts" },
            h("li", {}, "The database connection is read-only: it refuses any change."),
            h("li", {}, "A time limit stops a slow query."),
            h("li", {}, "Rows past the cap are never fetched."),
          ),
        ),
      ],
      aside: h(
        "div",
        { class: "flow-none" },
        h("span", { class: "flow-none-cell", attrs: { "aria-hidden": "true" } }),
        h("p", {}, "Rows sent to the AI: ", h("strong", {}, "0")),
      ),
    });
    const single = count === 1 && answer.columns.length === 1 ? cellText(answer.rows[0][0]) : null;
    steps.push({
      lane: "code",
      node: "answer",
      title: "Hands you the answer",
      part: PART.answer,
      body: [
        h("p", { class: "flow-result" }, h("span", { class: "flow-mark" }, "Checked"), " ", single ?? plural(count, "row", "rows")),
        note("The form and the SQL above show how it was made."),
        logLine(answer),
      ],
    });
  } else if (answer.clarification?.options.length) {
    steps.push({
      lane: "code",
      node: "answer",
      title: "Asks which you meant",
      part: PART.answer,
      body: [
        h("p", { class: "flow-result is-refused" }, h("span", { class: "flow-mark" }, "Which one?"), " ", answer.clarification.prompt),
        h("ul", { class: "flow-facts" }, ...answer.clarification.options.map((option) => h("li", {}, option.description))),
        note("Each reading comes with its own SQL and rows, and you pick."),
        logLine(answer),
      ],
    });
  } else {
    const reason = answer.refusal ?? "the form did not pass the check";
    const differed = second?.disagreed === true;
    steps.push({
      lane: "code",
      node: "answer",
      title: "Says it can't answer",
      part: PART.answer,
      body: [
        h("p", { class: "flow-result is-refused" }, h("span", { class: "flow-mark" }, "Not answered"), " ", `${reason[0].toUpperCase()}${reason.slice(1)}.`),
        note(
          reason === QUERY_FAILED
            ? "The form passed, but its query failed, so there are no rows to show."
            : differed
              ? "The second try's two queries ran but their rows differed, so it did not answer. It said so instead of guessing."
              : "No SQL was built and no query ran. It said so instead of guessing.",
        ),
        logLine(answer),
      ],
    });
  }
  return steps;
}

// Only an ask that carries its trace id was written to the ask log; a recorded answer
// shipped with the page was not asked here.
function logLine(answer: Answer): HTMLElement | null {
  if (!answer.trace_id) return null;
  return h(
    "p",
    { class: "flow-log" },
    "Logged as ask ", h("code", {}, answer.trace_id.slice(0, 8)),
    ": the question, the form, the SQL and the row count. Never the rows. · ",
    source(PART.log.path),
  );
}

const NODES: { id: NodeId; label: string; file: string; ai?: boolean }[] = [
  { id: "limits", label: "Checks the limits", file: "limits.py" },
  { id: "brief", label: "Writes the AI's brief", file: "prompt.py" },
  { id: "model", label: "Fills in the form", file: "the AI model", ai: true },
  { id: "reader", label: "Reads the reply", file: "gateway.py" },
  { id: "check", label: "Checks the form", file: "validate.py" },
  { id: "second", label: "Second try", file: "service.py" },
  { id: "sql", label: "Builds the SQL", file: "sqlbuild.py" },
  { id: "run", label: "Runs it read-only", file: "executor.py" },
  { id: "answer", label: "Answers, logs it", file: "audit.py" },
];

const SVG = "http://www.w3.org/2000/svg";

function svg(tag: string, attrs: Record<string, string>, label?: string): SVGElement {
  const el = document.createElementNS(SVG, tag);
  for (const [name, value] of Object.entries(attrs)) el.setAttribute(name, value);
  if (label) el.textContent = label;
  return el;
}

// The path an ask takes, drawn behind the nodes: along plain code, up to the AI and back
// down at its column, then on to the answer. Column centres are fixed fractions of the
// width and the row heights are fixed in CSS, so percentages and pixels line up.
function mapTrack(): SVGElement {
  const col = (n: number, shift = 0) => `${((n - 0.5) / NODES.length) * 100 + shift}%`;
  const ai = NODES.findIndex((node) => node.ai) + 1;
  const codeY = "138";
  const aiBottom = "68";
  const track = svg("svg", { class: "flow-map-track", "aria-hidden": "true", focusable: "false" });
  const defs = svg("defs", {});
  const marker = svg("marker", { id: "flow-arrow", viewBox: "0 0 8 8", refX: "7", refY: "4", markerWidth: "7", markerHeight: "7", orient: "auto-start-reverse" });
  marker.appendChild(svg("path", { d: "M0 0 L8 4 L0 8 z", class: "flow-map-head" }));
  defs.appendChild(marker);
  track.appendChild(defs);
  const line = (x1: string, y1: string, x2: string, y2: string, cls = "", arrow = false) =>
    track.appendChild(svg("line", { x1, y1, x2, y2, class: `flow-map-line ${cls}`, ...(arrow ? { "marker-end": "url(#flow-arrow)" } : {}) }));
  line(col(1), codeY, col(ai, -1.6), codeY);
  line(col(ai, -1.6), codeY, col(ai, -1.6), aiBottom, "is-cross", true);
  line(col(ai, 1.6), aiBottom, col(ai, 1.6), codeY, "is-cross", true);
  line(col(ai, 1.6), codeY, col(NODES.length), codeY);
  track.appendChild(svg("text", { x: col(ai, -2.4), y: "96", "text-anchor": "end", class: "flow-map-note" }, "question and names"));
  track.appendChild(svg("text", { x: col(ai, 2.4), y: "96", class: "flow-map-note" }, "a filled form"));
  track.appendChild(svg("text", { x: "99%", y: "72", "text-anchor": "end", class: "flow-map-note is-never" }, "Rows never cross this line"));
  track.appendChild(svg("text", { x: "10", y: "20", class: "flow-map-band is-ai" }, "THE AI"));
  track.appendChild(svg("text", { x: "10", y: "100", class: "flow-map-band" }, "PLAIN CODE"));
  return track;
}

function mapNodes(used: Set<NodeId>): HTMLElement {
  return h(
    "ol",
    { class: "flow-map-nodes" },
    ...NODES.map((node, i) =>
      h(
        "li",
        {
          class: `flow-map-node${node.ai ? " is-ai" : ""}${used.has(node.id) ? "" : " is-unused"}`,
          attrs: { "data-node": node.id, style: `--col: ${i + 1}` },
        },
        h("span", { class: "flow-map-label" }, node.label),
        h(
          "span",
          { class: "flow-map-file" },
          used.has(node.id) ? node.file : node.id === "second" ? "not needed" : "not reached",
        ),
        h("span", { class: "visually-hidden flow-map-state" }),
      ),
    ),
  );
}

function laneName(lane: Lane): string {
  return lane === "ai" ? "AI" : lane === "you" ? "You" : "Code";
}

function stepItem(step: Step, index: number): HTMLElement {
  const card = h(
    "div",
    { class: `flow-card lane-${step.lane}` },
    h(
      "div",
      { class: "flow-card-head" },
      h("span", { class: "flow-num" }, String(index + 1)),
      h("h3", { class: "flow-title" }, h("span", { class: "flow-who" }, laneName(step.lane)), step.title),
    ),
    step.part
      ? h(
          "p",
          { class: "flow-part" },
          `${step.part.name} · `,
          source(step.part.path),
        )
      : null,
    ...step.body,
  );
  const item = h("li", {
    class: "flow-step",
    attrs: { "data-lane": step.lane, "data-node": step.node ?? "", "data-uses": (step.uses ?? []).join(" ") },
  });
  if (step.lane === "you") {
    append(item, card);
  } else if (step.lane === "code") {
    append(item, card, h("div", { class: "flow-aside lane-ai" }, step.aside));
  } else {
    append(item, h("div", { class: "flow-aside lane-code" }), card);
  }
  return item;
}

export interface Flow {
  open(answer: Answer, label: string, brief?: Brief): void;
  close(): void;
  readonly isOpen: boolean;
}

// The view lives in #flow (index.html). Opening it builds the steps from the answer and
// plays them; with reduced motion every step is shown at once and nothing moves.
export function mountFlow(root: HTMLElement, onClose: () => void): Flow {
  const reducedMotion = window.matchMedia("(prefers-reduced-motion: reduce)");
  const heading = root.querySelector<HTMLElement>("#flow-title") as HTMLElement;
  const of = root.querySelector<HTMLElement>("#flow-of") as HTMLElement;
  const list = root.querySelector<HTMLOListElement>("#flow-steps") as HTMLOListElement;
  const position = root.querySelector<HTMLOutputElement>("#flow-position") as HTMLOutputElement;
  const announce = root.querySelector<HTMLElement>("#flow-announce") as HTMLElement;
  const play = root.querySelector<HTMLButtonElement>("#flow-play") as HTMLButtonElement;
  const next = root.querySelector<HTMLButtonElement>("#flow-next") as HTMLButtonElement;
  const all = root.querySelector<HTMLButtonElement>("#flow-all") as HTMLButtonElement;
  const close = root.querySelector<HTMLButtonElement>("#flow-close") as HTMLButtonElement;
  const controls = root.querySelector<HTMLElement>(".flow-controls") as HTMLElement;
  const dock = root.querySelector<HTMLElement>(".flow-dock") as HTMLElement;
  const map = root.querySelector<HTMLElement>("#flow-map") as HTMLElement;
  const now = root.querySelector<HTMLElement>("#flow-now") as HTMLElement;

  let items: HTMLElement[] = [];
  let titles: string[] = [];
  let shown = 0;
  let timer: number | null = null;
  let following = true;

  const stopTimer = () => {
    if (timer !== null) window.clearTimeout(timer);
    timer = null;
  };

  function syncMap(): void {
    const live = shown < items.length ? items[shown - 1]?.dataset.node : undefined;
    const part = NODES.find((node) => node.id === live);
    now.textContent = part ? `Now: ${part.label}${part.ai ? " (AI)" : ""}` : "";
    const done = new Set(
      items.slice(0, shown).flatMap((item) => [item.dataset.node, ...(item.dataset.uses ?? "").split(" ")]),
    );
    for (const node of map.querySelectorAll<HTMLElement>(".flow-map-node")) {
      const id = node.dataset.node;
      const isLive = Boolean(live) && id === live;
      const isDone = !isLive && done.has(id);
      node.classList.toggle("is-live", isLive);
      node.classList.toggle("is-done", isDone);
      if (isLive) node.setAttribute("aria-current", "step");
      else node.removeAttribute("aria-current");
      const state = node.querySelector(".flow-map-state") as HTMLElement;
      state.textContent = isLive ? ", at work now" : isDone ? ", done" : "";
    }
  }

  function sync(): void {
    syncMap();
    items.forEach((item, i) => {
      item.hidden = i >= shown;
      if (i === shown - 1 && shown < items.length) item.setAttribute("aria-current", "step");
      else item.removeAttribute("aria-current");
    });
    root.dataset.done = String(shown >= items.length);
    position.value = shown >= items.length ? `All ${items.length} steps` : `Step ${shown} of ${items.length}`;
    const playing = timer !== null;
    play.textContent = playing ? "Pause" : shown >= items.length ? "Replay" : "Play";
    next.disabled = shown >= items.length;
    all.disabled = shown >= items.length;
  }

  function reveal(count: number, speak: boolean): void {
    shown = Math.min(count, items.length);
    sync();
    if (speak && shown > 0) announce.textContent = `Step ${shown} of ${items.length}: ${titles[shown - 1]}`;
  }

  // While playing, a step revealed below the fold is brought into view, clear of the
  // sticky controls. A visitor who scrolls during play has chosen where to look, so
  // following stops until they press Play again.
  function follow(item: HTMLElement | undefined, asked = false): void {
    if (!item || (!following && !asked) || reducedMotion.matches) return;
    const bar = getComputedStyle(dock).position === "sticky" ? dock.offsetHeight : controls.offsetHeight;
    const rect = item.getBoundingClientRect();
    if (rect.top >= bar && rect.bottom <= window.innerHeight) return;
    root.style.setProperty("--flow-bar", `${bar}px`);
    const fits = rect.height <= window.innerHeight - bar;
    item.scrollIntoView({ behavior: "smooth", block: fits ? "nearest" : "start" });
  }

  const SCROLL_KEYS = new Set(["PageUp", "PageDown", "Home", "End", "ArrowUp", "ArrowDown", " "]);
  const scrolledByVisitor = () => {
    if (timer !== null) following = false;
  };
  window.addEventListener("wheel", scrolledByVisitor, { passive: true });
  window.addEventListener("touchmove", scrolledByVisitor, { passive: true });
  // Scroll keys scroll the page from any focused element, buttons and links included,
  // except where the key does that element's own job: Space presses a button or opens
  // a fold, and fields keep their keys for editing.
  window.addEventListener("keydown", (event) => {
    if (!SCROLL_KEYS.has(event.key)) return;
    const target = event.target as HTMLElement | null;
    if (target?.closest("input, textarea, select")) return;
    if (event.key === " " && target?.closest("button, summary")) return;
    scrolledByVisitor();
  });

  function tick(): void {
    timer = null;
    reveal(shown + 1, true);
    follow(items[shown - 1]);
    if (shown < items.length) timer = window.setTimeout(tick, STEP_MS);
    sync();
  }

  function startPlaying(): void {
    stopTimer();
    following = true;
    if (shown >= items.length) reveal(0, false);
    timer = window.setTimeout(tick, shown === 0 ? 0 : STEP_MS);
    sync();
  }

  play.addEventListener("click", () => {
    if (timer !== null) {
      stopTimer();
      sync();
      announce.textContent = "Paused.";
    } else {
      startPlaying();
    }
  });
  // Next step is the visitor asking for that step, so it is brought into view even if
  // they scrolled away during play.
  next.addEventListener("click", () => {
    stopTimer();
    reveal(shown + 1, true);
    follow(items[shown - 1], true);
  });
  all.addEventListener("click", () => {
    stopTimer();
    reveal(items.length, false);
    announce.textContent = `All ${items.length} steps shown.`;
  });
  close.addEventListener("click", () => {
    flow.close();
    onClose();
  });

  const flow: Flow = {
    get isOpen() {
      return !root.hidden;
    },
    open(answer: Answer, label: string, brief?: Brief) {
      stopTimer();
      const steps = flowSteps(answer, brief ?? null);
      titles = steps.map((step) => `${laneName(step.lane)}: ${step.title}`);
      items = steps.map(stepItem);
      const used = new Set(steps.flatMap((step) => [...(step.node ? [step.node] : []), ...(step.uses ?? [])]));
      clear(map);
      append(map, mapNodes(used));
      map.appendChild(mapTrack());
      clear(list);
      append(list, ...items);
      of.textContent = label;
      root.hidden = false;
      root.classList.toggle("is-still", reducedMotion.matches);
      heading.focus({ preventScroll: true });
      root.scrollIntoView({ behavior: reducedMotion.matches ? "auto" : "smooth", block: "start" });
      if (reducedMotion.matches) {
        reveal(items.length, false);
      } else {
        reveal(0, false);
        startPlaying();
      }
    },
    close() {
      stopTimer();
      root.hidden = true;
      clear(list);
      items = [];
      announce.textContent = "";
    },
  };
  return flow;
}
