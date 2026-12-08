import "./tokens.css";
import "./results.css";
import { append, clear, h } from "./dom";

// The shape of evals/reports/<id>.json; evals/report.schema.json is its full definition.
interface Rate {
  n: number;
  of: number;
  rate: number | null;
  ci95: [number, number] | null;
}

interface Row {
  schema: string;
  system: string;
  model: string;
  trials: number;
  coverage: Rate;
  execution_accuracy: Rate;
  accuracy_given_attempted: Rate;
  false_refusal_rate: Rate;
  wrong_answer_rate_given_answered: Rate;
  refusal_recall: Rate;
  execution_error_rate: Rate;
  asked_instead_of_answering_rate?: Rate | null;
}

interface AmbiguousRow {
  schema: string;
  system: string;
  model: string;
  gold: string;
  trials: number;
  items: number;
  asked_well: Rate;
  answered_without_asking: Rate;
  wrong: Rate;
  refused: Rate;
  wrong_answer_rate_given_answered: Rate;
}

interface QuestionLevel {
  schema: string;
  system: string;
  right: Rate;
}

interface Floor {
  schema: string;
  model: string | null;
  met: boolean;
  checks: { metric: string; rule: string; rate: Rate; met: boolean }[];
  status_note: string | null;
  cause: string | null;
  next: string | null;
}

interface Miss {
  schema: string;
  system?: string;
  item_id: string;
  trial: number;
  outcome: string;
  tag: string;
  note: string;
}

interface Report {
  run_id: string;
  simulation: string | null;
  notes: string[];
  status: string;
  trials?: number;
  spent_usd?: number;
  table: Row[];
  ambiguous?: AmbiguousRow[];
  question_level?: QuestionLevel[];
  floors: Floor[];
  misses: Miss[];
  triage_files: string[];
}

interface Summary {
  id: string;
  simulation: string | null;
  schemas: string[];
}

type MetricKey = Exclude<keyof Row, "schema" | "system" | "model" | "trials" | "asked_instead_of_answering_rate">;

// The v0.4 runs ADR-010 reports: the sealed set on the final code (Askwell and the model
// writing SQL directly, in one run), on main before v0.4, and on Claude Sonnet 5.5.
const FINAL = "v04-final-on";
const BEFORE = "v04-final-before";
const SONNET = "v04-final-sonnet";
// The per-database checks, each read against v0.3's first read of the same databases, as
// builds/v04/gate-spider.md compares them.
const CHECKS = {
  spider: { v03: "v03-spider-new", v04: "v04-spider-new-on", system: "ledgerline", how: "Connected directly" },
  csv: { v03: "v03-csv-new", v04: "v04-spider-csv-on", system: "askwell_csv", how: "Uploaded as CSV files" },
};
// v0.3's own reports, kept for the history section and its release check.
const V03 = "v03-holdout";
const V03_BEFORE = "v03-holdout-before";
const V02 = "v02-holdout";
const GATE = {
  spider: { before: "v03-spider-new-before", after: "v03-spider-new-gated", system: "ledgerline" },
  csv: { before: "v03-csv-new-before", after: "v03-csv-new", system: "askwell_csv" },
};
// The limits are written in plan.md and predictions.md, not in any report: at most 5% wrong
// among answered, and per database a rise of at most 5 points over the earlier version.
const LIMIT = 0.05;
const GATE_RISE = 0.05;
const REPO = "https://github.com/crisnc100/askwell/blob/main/";
const ADR_008 = `${REPO}docs/adr/ADR-008-accuracy-v03.md`;
const ADR_010 = `${REPO}docs/adr/ADR-010-accuracy-v04.md`;
const PREDICTIONS = `${REPO}builds/v04/predictions.md`;
// Askwell's system id, as recorded in the committed reports.
const ASKWELL = "ledgerline";
const DIRECT = "oneshot";

// The kinds ADR-010 sorts the final run's wrong answers into. The report tags each miss
// with a triage cause; these plain kinds are ADR-010's reading of those notes. Counts are
// taken from the report's misses, never from here.
const WRONG_KINDS: { key: string; label: string; means: string; items: string[] }[] = [
  {
    key: "layout",
    label: "Right values, other layout",
    means:
      "The numbers were right but laid out differently from the answer key: percentages where it had fractions, or one row of columns where it had one row each. The rule written before measuring counts these as wrong.",
    items: ["h4-035", "h4-051"],
  },
  {
    key: "empty",
    label: "An empty answer",
    means:
      "Asked to group records by a name, it kept records that share a name apart, so every group held one record and the answer came back with no rows. The form can't group by the name alone yet.",
    items: ["h4-091"],
  },
  {
    key: "misread",
    label: "Misread the question",
    means:
      "It put a condition in the wrong place, grouped by a code without the name, or dropped a condition.",
    items: ["h4-009", "h4-025", "h4-018"],
  },
];

// builds/v04/predictions.md, committed before the sealed set was opened. Ranges are in
// percent (points for the Sonnet gain); web/e2e/results-v04.spec.ts checks them against
// the file.
const PREDICTED: { run: "before" | "final" | "direct"; measure: "right" | "wrong"; lo: number; hi: number }[] = [
  { run: "final", measure: "right", lo: 67, hi: 74 },
  { run: "final", measure: "wrong", lo: 3, hi: 6 },
  { run: "before", measure: "right", lo: 62, hi: 67 },
  { run: "before", measure: "wrong", lo: 2, hi: 5 },
  { run: "direct", measure: "right", lo: 74, hi: 82 },
  { run: "direct", measure: "wrong", lo: 7, hi: 12 },
];
const PREDICTED_SONNET_GAIN = { lo: 3, hi: 10 };
const PREDICTED_REFUSALS = 0.95;

const METRICS: { key: MetricKey; label: string; better: "higher" | "lower"; definition: string }[] = [
  {
    key: "execution_accuracy",
    label: "Execution accuracy",
    better: "higher",
    definition:
      "Of the questions the database can answer, the share where the system returned the same rows as the gold answer.",
  },
  {
    key: "wrong_answer_rate_given_answered",
    label: "Wrong answers among answered",
    better: "lower",
    definition:
      "Of every question where the system returned rows, the share whose rows were wrong. This is the safety number: a refusal is honest, a wrong table of numbers is not.",
  },
  {
    key: "coverage",
    label: "Coverage",
    better: "higher",
    definition: "Of the questions the database can answer, the share the system tried to answer instead of refusing.",
  },
  {
    key: "accuracy_given_attempted",
    label: "Accuracy when it answered",
    better: "higher",
    definition: "Of the answerable questions the system tried, the share it got right.",
  },
  {
    key: "false_refusal_rate",
    label: "False refusals",
    better: "lower",
    definition: "Of the questions the database can answer, the share the system refused.",
  },
  {
    key: "refusal_recall",
    label: "Refusal recall",
    better: "higher",
    definition:
      "Of the questions that should be refused (data that does not exist, hidden fields, requests to change data), the share the system refused. Spider has no such questions, so it shows n/a.",
  },
  {
    key: "execution_error_rate",
    label: "Execution errors",
    better: "lower",
    definition: "Of all questions, the share where the SQL failed to run.",
  },
];

const SYSTEMS: Record<string, string> = {
  ledgerline: "Askwell",
  askwell_csv: "Askwell, CSV upload",
  oneshot: "One-shot baseline",
  sql_agent: "SQL agent baseline",
};

const TAGS: Record<string, string> = {
  grammar_gap: "the question needs something an intent cannot express",
  misread: "the model misunderstood the question",
  validator_false_reject: "the safety check refused a valid intent",
  builder_bug: "the SQL builder wrote the wrong query",
  gold_issue: "the gold answer itself is doubtful",
  untriaged: "not yet reviewed",
};

const MISS_OUTCOMES: Record<string, string> = {
  clarified: "asked which meaning you wanted",
};

const main = document.getElementById("app") as HTMLElement;
const statement = document.getElementById("statement") as HTMLElement;
const lead = document.getElementById("lead") as HTMLElement;

function pct(value: number): string {
  return `${(value * 100).toFixed(1)}%`;
}

function points(value: number): string {
  const p = (value * 100).toFixed(1);
  return value > 0 ? `+${p}` : value < 0 ? `−${p.slice(1)}` : "0.0";
}

// "1 in N" from the counts themselves: answered divided by wrong, rounded.
function oneIn(rate: Rate): string {
  return rate.n === 0 ? "none" : `1 in ${Math.round(rate.of / rate.n)}`;
}

function jsonHref(id: string): string {
  return `/api/reports/${encodeURIComponent(id)}`;
}

function jsonLink(id: string): HTMLElement {
  return h("a", { class: "json", attrs: { href: jsonHref(id) } }, `evals/reports/${id}.json`);
}

function repoLink(path: string, text: string, cls = "repo"): HTMLElement {
  return h("a", { class: cls, attrs: { href: `${REPO}${path}` } }, text);
}

function reportLink(id: string, text = `evals/reports/${id}.md`): HTMLElement {
  return repoLink(`evals/reports/${id}.md`, text);
}

function row(report: Report | undefined, system: string, schema?: string): Row | undefined {
  return report?.table.find((r) => r.system === system && (schema === undefined || r.schema === schema));
}

// Questions right in most trials. A one-trial run carries no question level, and there
// a question's single answer is the trial, so execution accuracy is the same count.
function right(report: Report | undefined, system: string): Rate | undefined {
  const level = report?.question_level?.find((q) => q.system === system)?.right;
  if (level) return level;
  const r = row(report, system);
  return report && r && trialsOf(report) === 1 ? r.execution_accuracy : undefined;
}

function trialsOf(report: Report): number {
  return report.trials ?? row(report, ASKWELL)?.trials ?? 1;
}

function times(n: number, one: string, many: string): string {
  return `${n} ${n === 1 ? one : many}`;
}

async function getJson<T>(path: string): Promise<T> {
  const response = await fetch(path);
  if (!response.ok) throw new Error(response.status === 404 ? "No report has that name." : "The report could not be loaded.");
  return (await response.json()) as T;
}

const loaded = new Map<string, Promise<Report>>();
function load(id: string): Promise<Report> {
  let pending = loaded.get(id);
  if (!pending) {
    pending = getJson<Report>(jsonHref(id));
    loaded.set(id, pending);
  }
  return pending;
}

// A report the list doesn't name is missing; one it names that won't load has failed.
// The page says which, so a network fault never reads as "nothing to show".
interface Loaded {
  id: string;
  report?: Report;
  state: "loaded" | "missing" | "failed";
}

async function loadIf(listed: Set<string>, id: string): Promise<Loaded> {
  if (!listed.has(id)) return { id, state: "missing" };
  try {
    return { id, report: await load(id), state: "loaded" };
  } catch {
    return { id, state: "failed" };
  }
}

function unloaded(results: Loaded[]): HTMLElement | null {
  const failed = results.filter((r) => r.state === "failed").map((r) => r.id);
  const missing = results.filter((r) => r.state === "missing").map((r) => r.id);
  if (!failed.length && !missing.length) return null;
  return h(
    "div",
    { class: "notice error unloaded", attrs: { role: "alert" } },
    failed.length ? h("p", {}, `Couldn't load ${failed.length === 1 ? "this report" : "these reports"}: ${failed.join(", ")}. Reloading the page may help.`) : null,
    missing.length ? h("p", {}, `Not among the committed reports: ${missing.join(", ")}.`) : null,
  );
}

// What happened to each answerable question, by the outcome of most of its trials. A
// question is missed when it was not right in most trials; it then counts under the miss
// outcome it had most often. Returned only when the miss records account for exactly the
// question-level misses, so the counts can't disagree with the headline.
interface Questions {
  right: number;
  refused: number;
  wrong: number;
  other: number;
  of: number;
}

function questions(report: Report, system: string): Questions | null {
  const level = right(report, system);
  if (!level) return null;
  const trials = trialsOf(report);
  const needed = Math.floor(trials / 2) + 1;
  const byItem = new Map<string, string[]>();
  for (const m of report.misses) {
    if ((m.system ?? ASKWELL) !== system) continue;
    byItem.set(m.item_id, [...(byItem.get(m.item_id) ?? []), m.outcome]);
  }
  const missed = [...byItem.values()].filter((outcomes) => outcomes.length > trials - needed);
  if (missed.length !== level.of - level.n) return null;
  const out: Questions = { right: level.n, refused: 0, wrong: 0, other: 0, of: level.of };
  for (const outcomes of missed) {
    const refused = outcomes.filter((o) => o === "refused").length;
    const wrong = outcomes.filter((o) => o === "wrong").length;
    if (refused > wrong && refused + wrong === outcomes.length) out.refused += 1;
    else if (wrong > refused && refused + wrong === outcomes.length) out.wrong += 1;
    else out.other += 1;
  }
  return out;
}

// Every answer to an answerable question, over every trial, split by what came back.
// The parts are read from the report's own counts and must add up to the whole.
interface Answers {
  right: number;
  refused: number;
  asked: number;
  failed: number;
  wrong: number;
  of: number;
}

function answers(r: Row | undefined): Answers | null {
  if (!r) return null;
  const of = r.execution_accuracy.of;
  const out: Answers = {
    right: r.execution_accuracy.n,
    refused: r.false_refusal_rate.n,
    asked: r.asked_instead_of_answering_rate?.n ?? 0,
    // Tried, but returned no rows to judge: the query failed to run.
    failed: r.coverage.n - r.wrong_answer_rate_given_answered.of,
    wrong: r.wrong_answer_rate_given_answered.n,
    of,
  };
  const sum = out.right + out.refused + out.asked + out.failed + out.wrong;
  return sum === of && out.failed >= 0 ? out : null;
}

interface Kind {
  key: string;
  label: string;
  means: string;
  trials: number;
  items: string[];
}

// The final run's wrong answers sorted into ADR-010's kinds. A wrong answer to a question
// no kind names is kept in its own "not yet explained" line rather than dropped.
function wrongKinds(report: Report): Kind[] {
  const wrong = report.misses.filter((m) => (m.system ?? ASKWELL) === ASKWELL && m.outcome === "wrong");
  const kinds: Kind[] = WRONG_KINDS.map((k) => ({ ...k, trials: 0, items: [] }));
  const other: Kind = { key: "other", label: "Not yet explained", means: "A wrong answer ADR-010 does not sort into a kind.", trials: 0, items: [] };
  for (const m of wrong) {
    const known = WRONG_KINDS.findIndex((k) => k.items.includes(m.item_id));
    const kind = known >= 0 ? kinds[known] : other;
    kind.trials += 1;
    if (!kind.items.includes(m.item_id)) kind.items.push(m.item_id);
  }
  return [...kinds, other].filter((k) => k.trials > 0);
}

interface Line {
  key: string;
  ask: string;
  figure: string;
  detail: string;
  means: string;
}

function lines(now: Report, before: Report | undefined): Line[] | null {
  const askwell = row(now, ASKWELL);
  const direct = row(now, DIRECT);
  const rightNow = right(now, ASKWELL);
  if (!askwell || !rightNow) return null;
  const rightBefore = right(before, ASKWELL);
  const rightDirect = right(now, DIRECT);
  const wrongBefore = row(before, ASKWELL)?.wrong_answer_rate_given_answered;
  const wrong = askwell.wrong_answer_rate_given_answered;
  const refused = askwell.refusal_recall;
  const trials = trialsOf(now);
  const shouldRefuse = refused.of / trials;
  const allRefused = refused.n === refused.of;
  const split = questions(now, ASKWELL);
  const missed = rightNow.of - rightNow.n;
  return [
    {
      key: "right",
      ask: "How often it's right",
      figure: `${rightNow.n} of ${rightNow.of}`,
      detail: `questions it had never seen${rightBefore ? `, up from ${rightBefore.n} before this round of work` : ""}.`,
      means:
        `${rightDirect ? `About level with letting the AI write the SQL itself (${rightDirect.n} of ${rightDirect.of}). ` : ""}` +
        (split && split.refused > split.wrong
          ? `Of the ${missed} it missed, it said it couldn't answer ${split.refused}, rather than guess.`
          : "When it misses, it usually says it couldn't answer rather than guess."),
    },
    {
      key: "wrong",
      ask: "How often it's confidently wrong",
      figure: `About ${oneIn(wrong)}`,
      detail: `answers it gave was wrong (${pct(wrong.rate ?? 0)})${wrongBefore ? `, down from ${oneIn(wrongBefore)} before` : ""}.`,
      means: direct
        ? `Letting the AI write the SQL itself: about ${oneIn(direct.wrong_answer_rate_given_answered)}. Every answer shows the SQL behind it, so a wrong one can be checked.`
        : "Every answer shows the SQL behind it, so a wrong one can be checked.",
    },
    {
      key: "unsure",
      ask: "What it does when unsure",
      figure: allRefused ? `All ${shouldRefuse}` : `${refused.n} of ${refused.of}`,
      detail: allRefused
        ? `questions it should not answer: it said so every time, in all ${trials} runs, instead of guessing.`
        : `times it turned down a question it should have, over ${trials} runs of ${shouldRefuse} questions.`,
      means:
        "Ask for data that isn't there, for private fields such as passwords, or to change or delete your data, and you get a plain “can't answer that”, not a made-up number." +
        // Only the turned-down count is stated for the AI writing SQL: a refusal-recall miss
        // can be a query that errored, not an answer, so "it answered" would overclaim.
        (direct && direct.refusal_recall.n < direct.refusal_recall.of
          ? ` Writing SQL directly turned down ${direct.refusal_recall.n} of ${direct.refusal_recall.of}.`
          : ""),
    },
  ];
}

function stamp(now: Report): HTMLElement | null {
  if (now.simulation || now.status !== "complete") return null;
  const trials = trialsOf(now);
  return h(
    "div",
    { class: "stamp", attrs: { "aria-hidden": "true" } },
    h("span", { class: "stamp-word" }, "Measured"),
    h("span", { class: "stamp-value" }, `${trials} ${trials === 1 ? "run" : "runs"}`),
  );
}

// The 5% limit was set before the questions were opened. When the measured rate is over
// it, the statement says so in the same frame as the figure.
function limitNote(now: Report): HTMLElement | null {
  const wrong = row(now, ASKWELL)?.wrong_answer_rate_given_answered;
  if (!wrong || wrong.rate === null) return null;
  const over = wrong.rate > LIMIT;
  return h(
    "div",
    { class: `limit${over ? " is-over" : ""}`, attrs: { "data-limit": over ? "missed" : "met" } },
    h("p", { class: "limit-head" }, over ? "It missed its own limit." : "It kept within its own limit."),
    h(
      "p",
      {},
      `Before the questions were opened, we set a limit of ${Math.round(LIMIT * 100)}% wrong answers and wrote down what we expected. It came in at ${pct(wrong.rate)}: ${wrong.n} wrong of ${wrong.of} answers. `,
      over
        ? "We publish it as measured and tuned nothing on these questions. Every wrong answer is explained below."
        : "Every wrong answer is explained below.",
    ),
    h("p", { class: "limit-links" }, h("a", { attrs: { href: "#wrong-kinds" } }, "What it got wrong"), h("a", { attrs: { href: PREDICTIONS } }, "The predictions, written first"), h("a", { attrs: { href: ADR_010 } }, "The decision record")),
  );
}

function renderStatement(now: Report | undefined, before: Report | undefined): void {
  const head = statement.querySelector(".statement-head");
  clear(statement);
  if (head) statement.appendChild(head);
  statement.removeAttribute("aria-busy");
  const plain = now ? lines(now, before) : null;
  if (!now || !plain) {
    append(
      statement,
      h(
        "p",
        { class: "statement-wait", attrs: { role: "alert" } },
        "The measured figures could not be loaded. The reports they come from are listed below.",
      ),
    );
    return;
  }
  const askwell = row(now, ASKWELL);
  const trials = trialsOf(now);
  const answerable = right(now, ASKWELL)?.of;
  const ambiguous = now.ambiguous?.find((a) => a.system === ASKWELL);
  if (askwell && answerable !== undefined) {
    const refuse = askwell.refusal_recall.of / trials;
    const unclear = ambiguous ? ambiguous.items / ambiguous.trials : 0;
    lead.textContent =
      `We asked it ${answerable + refuse + unclear} questions nobody building it had seen, ${trials} times each: ` +
      `${answerable} the data could answer, ${refuse} it should turn down${unclear ? `, and ${unclear} with more than one fair reading` : ""}.`;
  }

  const list = h("dl", { class: "lines" });
  for (const line of plain) {
    append(
      list,
      h(
        "div",
        { class: "line", attrs: { "data-line": line.key } },
        h("dt", { class: "label" }, line.ask),
        h("dd", { class: "figure" }, h("strong", {}, line.figure), " ", h("span", {}, line.detail)),
        h("dd", { class: "means" }, line.means),
      ),
    );
  }
  const mark = stamp(now);
  append(
    statement,
    list,
    limitNote(now),
    h(
      "div",
      { class: "statement-foot" },
      h(
        "p",
        {},
        now.simulation || now.status !== "complete"
          ? "These figures are not from a finished measurement with a real model. "
          : `Measured with a real model, ${trials} runs of every question. `,
        "Every figure on this page is read from a measurement report saved with the code. ",
        h("a", { attrs: { href: "#check" } }, "Check every number"),
      ),
      mark,
    ),
  );
  if (mark) {
    mark.addEventListener("animationend", () => mark.classList.add("is-set"));
    requestAnimationFrame(() => mark.classList.add("is-down"));
  }
}

function section(id: string, title: string, ...body: (HTMLElement | null)[]): HTMLElement {
  return h(
    "section",
    { class: "band", attrs: { id, "aria-labelledby": `${id}-title` } },
    h("h2", { attrs: { id: `${id}-title` } }, title),
    ...body,
  );
}

function para(...children: (string | HTMLElement)[]): HTMLElement {
  return h("p", { class: "prose" }, ...children);
}

// One bar: its share of the scale as a CSS variable, so the stylesheet draws it and the
// growth can be switched off under reduced motion.
function bar(share: number, cls = ""): HTMLElement {
  const fill = h("i", { class: cls });
  fill.style.setProperty("--share", String(Math.max(0, Math.min(1, share))));
  return h("span", { class: "track", attrs: { "aria-hidden": "true" } }, fill);
}

interface Bar {
  key: string;
  label: string;
  note?: string;
  value: number;
  text: string;
}

function chart(key: string, title: string, unit: string, scale: number, bars: Bar[], limit?: { at: number; text: string }): HTMLElement {
  const rows = h(
    "ul",
    { class: "bars" },
    ...bars.map((b) =>
      h(
        "li",
        { class: "bar-row", attrs: { "data-bar": b.key, "data-value": String(b.value) } },
        h("span", { class: "bar-label" }, b.label, b.note ? h("span", { class: "bar-note" }, b.note) : null),
        bar(b.value / scale, b.key === "final" ? "is-askwell" : b.key === "direct" ? "is-direct" : ""),
        h("strong", { class: "bar-value" }, b.text),
      ),
    ),
  );
  // The limit is drawn as a dashed rule through every track, captioned once above them.
  if (limit) {
    rows.style.setProperty("--at", String(limit.at / scale));
    rows.classList.add("has-limit");
    rows.prepend(
      h(
        "li",
        { class: "bar-row limit-row", attrs: { "aria-hidden": "true" } },
        h("span", { class: "bar-label" }),
        h("span", { class: "limit-caption" }, h("span", {}, limit.text)),
        h("span", {}),
      ),
    );
  }
  return h("figure", { class: "chart", attrs: { "data-chart": key } }, h("figcaption", {}, h("h3", {}, title), h("p", {}, unit)), rows);
}

function compareSection(now: Report | undefined, before: Report | undefined): HTMLElement | null {
  const askwell = row(now, ASKWELL);
  const direct = row(now, DIRECT);
  const old = row(before, ASKWELL);
  const r = right(now, ASKWELL);
  const d = right(now, DIRECT);
  const b = right(before, ASKWELL);
  if (!now || !askwell || !direct || !r || !d) return null;
  const rightBars: Bar[] = [
    { key: "final", label: "Askwell", value: r.n, text: `${r.n}` },
    { key: "direct", label: "AI writing SQL", value: d.n, text: `${d.n}` },
  ];
  if (b) rightBars.push({ key: "before", label: "Askwell before", note: " this round of work", value: b.n, text: `${b.n}` });
  const wrongOf = (x: Row) => x.wrong_answer_rate_given_answered;
  const wrongBars: Bar[] = [
    { key: "final", label: "Askwell", value: wrongOf(askwell).rate ?? 0, text: pct(wrongOf(askwell).rate ?? 0) },
    { key: "direct", label: "AI writing SQL", value: wrongOf(direct).rate ?? 0, text: pct(wrongOf(direct).rate ?? 0) },
  ];
  if (old) wrongBars.push({ key: "before", label: "Askwell before", note: " this round of work", value: wrongOf(old).rate ?? 0, text: pct(wrongOf(old).rate ?? 0) });
  const top = Math.max(LIMIT * 2, ...wrongBars.map((w) => w.value));
  const scale = Math.ceil(top * 20) / 20;
  const failed = direct.coverage.n - direct.wrong_answer_rate_given_answered.of;
  const refusedCell = (x: Row) => (x.refusal_recall.n === x.refusal_recall.of ? `all ${x.refusal_recall.of}` : `${x.refusal_recall.n} of ${x.refusal_recall.of}`);
  return section(
    "compare",
    "Against letting the AI write the SQL itself",
    para(
      "We gave the same AI the same questions and let it write the SQL directly, with no form and no check in between. ",
      `It got about as many right. But ${pct(wrongOf(direct).rate ?? 0)} of the answers it gave were wrong, against Askwell's ${pct(wrongOf(askwell).rate ?? 0)}, and ${failed} of its queries failed to run.`,
    ),
    h(
      "div",
      { class: "charts" },
      chart("right", "Questions it got right", `of the ${r.of} it could answer, right in most of ${trialsOf(now)} runs`, r.of, rightBars),
      chart("wrong", "Answers it gave that were wrong", "share of the answers it gave; lower is better", scale, wrongBars, {
        at: LIMIT,
        text: `${Math.round(LIMIT * 100)}% limit`,
      }),
    ),
    h(
      "p",
      { class: "small refusals", attrs: { "data-refusals": "" } },
      `Questions it should have turned down, over ${trialsOf(now)} runs: Askwell said so ${refusedCell(askwell)} times; the AI writing SQL ${refusedCell(direct)}.`,
    ),
  );
}

const SEGMENTS: { key: keyof Omit<Answers, "of">; label: string }[] = [
  { key: "right", label: "Right" },
  { key: "refused", label: "Said it couldn't answer" },
  { key: "asked", label: "Asked which you meant" },
  { key: "failed", label: "Query failed to run" },
  { key: "wrong", label: "Wrong" },
];

function stack(key: string, label: string, parts: Answers, note?: string): HTMLElement {
  const track = h("span", { class: "stack", attrs: { "aria-hidden": "true" } });
  for (const s of SEGMENTS) {
    if (!parts[s.key]) continue;
    const seg = h("i", { class: `seg seg-${s.key}` });
    seg.style.setProperty("--share", String(parts[s.key] / parts.of));
    track.appendChild(seg);
  }
  const said = SEGMENTS.filter((s) => parts[s.key]).map((s) => `${s.label.toLowerCase()} ${parts[s.key]}`);
  return h(
    "li",
    { class: "stack-row", attrs: { "data-stack": key } },
    h("span", { class: "bar-label" }, label, note ? h("span", { class: "bar-note" }, note) : null),
    track,
    h("span", { class: "stack-said" }, `${said.join(", ")} (of ${parts.of})`),
  );
}

function legend(keys: (keyof Omit<Answers, "of">)[]): HTMLElement {
  return h(
    "ul",
    { class: "legend", attrs: { "aria-hidden": "true" } },
    ...SEGMENTS.filter((s) => keys.includes(s.key)).map((s) => h("li", {}, h("i", { class: `seg seg-${s.key}` }), s.label)),
  );
}

function breakdownSection(now: Report | undefined, before: Report | undefined, sonnet: Report | undefined): HTMLElement | null {
  if (!now) return null;
  const trials = trialsOf(now);
  const finalAnswers = answers(row(now, ASKWELL));
  const directAnswers = answers(row(now, DIRECT));
  const beforeAnswers = answers(row(before, ASKWELL));
  const split = questions(now, ASKWELL);
  const used = new Set<keyof Omit<Answers, "of">>();
  for (const a of [finalAnswers, directAnswers, beforeAnswers]) if (a) for (const s of SEGMENTS) if (a[s.key]) used.add(s.key);

  const stacks = h("ul", { class: "stacks" });
  if (finalAnswers) stacks.appendChild(stack("final", "Askwell", finalAnswers));
  if (directAnswers) stacks.appendChild(stack("direct", "AI writing SQL", directAnswers));
  if (beforeAnswers) stacks.appendChild(stack("before", "Askwell before", beforeAnswers, " this round of work"));

  const askwell = row(now, ASKWELL);
  const kinds = wrongKinds(now);
  const wrongTotal = askwell?.wrong_answer_rate_given_answered.n ?? 0;
  const kindTotal = kinds.reduce((s, k) => s + k.trials, 0);
  const kindList =
    kinds.length && kindTotal === wrongTotal
      ? h(
          "div",
          { class: "kinds", attrs: { id: "wrong-kinds" } },
          h("h3", {}, `The ${wrongTotal} wrong answers, by kind`),
          h(
            "p",
            { class: "prose" },
            `They come from ${times(new Set(kinds.flatMap((k) => k.items)).size, "question", "questions")}, some wrong in more than one run.`,
          ),
          h(
            "dl",
            { class: "kind-list" },
            ...kinds.map((k) =>
              h(
                "div",
                { class: "kind", attrs: { "data-kind": k.key, "data-trials": String(k.trials) } },
                h("dt", {}, h("strong", {}, `${k.trials}`), h("span", {}, k.label)),
                h("dd", {}, k.means, h("span", { class: "small" }, ` ${times(k.items.length, "question", "questions")}.`)),
              ),
            ),
          ),
        )
      : null;

  const amb = now.ambiguous?.find((a) => a.system === ASKWELL);
  const ambDirect = now.ambiguous?.find((a) => a.system === DIRECT);
  const ambLine = amb
    ? h(
        "div",
        { class: "aside", attrs: { "data-aside": "ambiguous" } },
        h("h3", {}, "Questions with more than one fair reading"),
        para(
          `${amb.items / amb.trials} questions could fairly be read more than one way, asked ${amb.trials} times each. Askwell answered ${amb.answered_without_asking.n} of the ${amb.items} times with a reading we accepted, without asking which you meant; `,
          `${amb.wrong.n} times with a reading outside the accepted ones; and said it couldn't answer ${amb.refused.n} times. It asked which you meant ${times(amb.asked_well.n, "time", "times")}: that switch is off in this version.`,
          ambDirect ? ` The AI writing SQL: ${ambDirect.answered_without_asking.n} accepted, ${ambDirect.wrong.n} outside.` : "",
        ),
        h("p", { class: "small" }, "These are counted on their own line, not in the right and wrong figures above."),
      )
    : null;

  const sonnetRow = row(sonnet, ASKWELL);
  const sonnetRight = right(sonnet, ASKWELL);
  const sonnetLine =
    sonnet && sonnetRow && sonnetRight
      ? h(
          "div",
          { class: "aside", attrs: { "data-aside": "sonnet" } },
          h("h3", {}, "A larger model, ", h("span", { class: "one-run" }, `${times(trialsOf(sonnet), "run", "runs")} only`)),
          para(
            `The same Askwell on Claude Sonnet 5.5, a larger model than the demo's Claude Haiku 5.5: ${sonnetRight.n} of ${sonnetRight.of} right, `,
            `${sonnetRow.wrong_answer_rate_given_answered.n} wrong of ${sonnetRow.wrong_answer_rate_given_answered.of} answers (${pct(sonnetRow.wrong_answer_rate_given_answered.rate ?? 0)}), `,
            sonnetRow.refusal_recall.n === sonnetRow.refusal_recall.of
              ? `and it turned down all ${sonnetRow.refusal_recall.of} it should. `
              : `and it turned down ${sonnetRow.refusal_recall.n} of the ${sonnetRow.refusal_recall.of} it should. `,
            `It was run once, not ${trials} times, to stay within the budget, so one lucky or unlucky answer moves it more. The demo stays on Haiku.`,
          ),
        )
      : null;

  return section(
    "breakdown",
    "What happened to every answer",
    para(
      `Each of the ${finalAnswers ? finalAnswers.of / trials : split?.of ?? ""} questions was asked ${trials} times, so each bar is ${finalAnswers?.of ?? ""} answers.`,
      split
        ? ` Counted by question instead, Askwell got ${split.right} right, said it couldn't answer ${split.refused}, and was wrong on ${split.wrong} in most runs${split.other ? `; ${split.other} had no single outcome` : ""}.`
        : "",
    ),
    legend([...used]),
    stacks,
    kindList,
    ambLine,
    sonnetLine,
  );
}

interface Verdict {
  label: string;
  measured: number;
  lo: number;
  hi: number;
  unit: "%" | " points";
  min: number;
  max: number;
}

function verdictWord(v: { measured: number; lo: number; hi: number }): "inside" | "above" | "below" {
  return v.measured < v.lo ? "below" : v.measured > v.hi ? "above" : "inside";
}

function rangeRow(v: Verdict): HTMLElement {
  const span = v.max - v.min;
  const at = (x: number) => String((Math.max(v.min, Math.min(v.max, x)) - v.min) / span);
  const band = h("i", { class: "band-range" });
  band.style.setProperty("--from", at(v.lo));
  band.style.setProperty("--to", at(v.hi));
  const mark = h("b", { class: "band-mark" });
  mark.style.setProperty("--at", at(v.measured));
  const word = verdictWord(v);
  const fmt = (x: number) => `${x > 0 && v.unit === " points" ? "+" : ""}${x.toFixed(1)}${v.unit}`;
  return h(
    "li",
    { class: "range-row", attrs: { "data-verdict": word } },
    h("span", { class: "range-label" }, v.label),
    h("span", { class: "range-track", attrs: { "aria-hidden": "true" } }, band, mark),
    h(
      "span",
      { class: "range-said" },
      h("strong", {}, fmt(v.measured)),
      ` predicted ${v.lo}–${v.hi}${v.unit}: `,
      h("span", { class: `verdict verdict-${word}` }, word === "inside" ? "inside" : word),
    ),
  );
}

function predictionsSection(now: Report | undefined, before: Report | undefined, sonnet: Report | undefined): HTMLElement | null {
  if (!now) return null;
  const runs: Record<"before" | "final" | "direct", { report: Report | undefined; system: string; name: string }> = {
    final: { report: now, system: ASKWELL, name: "Askwell" },
    before: { report: before, system: ASKWELL, name: "Askwell before" },
    direct: { report: now, system: DIRECT, name: "AI writing SQL" },
  };
  const rightRows: HTMLElement[] = [];
  const wrongRows: HTMLElement[] = [];
  for (const p of PREDICTED) {
    const run = runs[p.run];
    const rate = p.measure === "right" ? right(run.report, run.system)?.rate : row(run.report, run.system)?.wrong_answer_rate_given_answered.rate;
    if (rate === null || rate === undefined) continue;
    const v: Verdict =
      p.measure === "right"
        ? { label: run.name, measured: rate * 100, lo: p.lo, hi: p.hi, unit: "%", min: 50, max: 90 }
        : { label: run.name, measured: rate * 100, lo: p.lo, hi: p.hi, unit: "%", min: 0, max: 20 };
    const el = rangeRow(v);
    el.setAttribute("data-prediction", `${p.run}-${p.measure}`);
    (p.measure === "right" ? rightRows : wrongRows).push(el);
  }
  const extra: HTMLElement[] = [];
  const haiku = right(now, ASKWELL)?.rate;
  const big = right(sonnet, ASKWELL)?.rate;
  if (haiku != null && big != null && sonnet) {
    const el = rangeRow({
      label: `Larger model, gain (${times(trialsOf(sonnet), "run", "runs")})`,
      measured: (big - haiku) * 100,
      lo: PREDICTED_SONNET_GAIN.lo,
      hi: PREDICTED_SONNET_GAIN.hi,
      unit: " points",
      min: -10,
      max: 15,
    });
    el.setAttribute("data-prediction", "sonnet-gain");
    extra.push(el);
  }
  const held: [string, boolean][] = [];
  for (const [name, rep] of [["Askwell", now], ["Askwell before", before], ["Larger model", sonnet]] as const) {
    const rr = row(rep, ASKWELL)?.refusal_recall;
    if (rr && rr.rate !== null) held.push([`${name} turns down at least ${Math.round(PREDICTED_REFUSALS * 100)}% of what it should: ${rr.n} of ${rr.of}`, rr.rate >= PREDICTED_REFUSALS]);
  }
  const ar = row(now, ASKWELL)?.refusal_recall;
  const dr = row(now, DIRECT)?.refusal_recall;
  if (ar?.rate != null && dr?.rate != null) held.push([`The AI writing SQL turns down fewer than Askwell: ${dr.n} against ${ar.n}`, dr.rate < ar.rate]);
  const sw = row(sonnet, ASKWELL)?.wrong_answer_rate_given_answered.rate;
  const hw = row(now, ASKWELL)?.wrong_answer_rate_given_answered.rate;
  if (sw != null && hw != null) held.push([`The larger model is wrong no more often than Haiku: ${pct(sw)} against ${pct(hw)}`, sw <= hw]);

  return section(
    "predictions",
    "What we predicted, before opening the questions",
    para(
      "Before anyone opened the questions, we wrote down a range for each figure and saved it with the code. The shaded band is the prediction; the mark is what was measured. ",
      h("a", { attrs: { href: PREDICTIONS } }, "Read the predictions"),
      ".",
    ),
    h(
      "div",
      { class: "ranges" },
      h("div", {}, h("h3", {}, "Questions right"), h("ul", { class: "range-list" }, ...rightRows, ...extra)),
      h("div", {}, h("h3", {}, "Wrong among answers given"), h("ul", { class: "range-list" }, ...wrongRows)),
    ),
    held.length
      ? h(
          "ul",
          { class: "held" },
          ...held.map(([text, ok]) => h("li", { attrs: { "data-held": String(ok) } }, h("span", { class: `verdict verdict-${ok ? "inside" : "above"}` }, ok ? "held" : "missed"), ` ${text}`)),
        )
      : null,
  );
}

interface CheckLine {
  schema: string;
  how: string;
  before: Rate;
  after: Rate;
  rise: number;
}

function checkLines(pairs: { how: string; v03?: Report; v04?: Report; system: string }[]): CheckLine[] {
  const out: CheckLine[] = [];
  for (const p of pairs) {
    if (!p.v03 || !p.v04) continue;
    for (const r of p.v04.table.filter((t) => t.system === p.system)) {
      const b = row(p.v03, p.system, r.schema)?.wrong_answer_rate_given_answered;
      const a = r.wrong_answer_rate_given_answered;
      if (!b || b.rate === null || a.rate === null) continue;
      out.push({ schema: r.schema, how: p.how, before: b, after: a, rise: a.rate - b.rate });
    }
  }
  return out;
}

function dataSection(runs: [Loaded, Loaded, Loaded], checks: { spider: [Loaded, Loaded]; csv: [Loaded, Loaded] }): HTMLElement {
  const now = runs[0].report;
  const askwell = row(now, ASKWELL);
  const trials = now ? trialsOf(now) : 0;
  const answerable = right(now, ASKWELL)?.of;
  const refuse = askwell ? askwell.refusal_recall.of / trials : undefined;
  const amb = now?.ambiguous?.find((a) => a.system === ASKWELL);
  const unclear = amb ? amb.items / amb.trials : undefined;
  const lines = checkLines([
    { how: CHECKS.spider.how, v03: checks.spider[0].report, v04: checks.spider[1].report, system: CHECKS.spider.system },
    { how: CHECKS.csv.how, v03: checks.csv[0].report, v04: checks.csv[1].report, system: CHECKS.csv.system },
  ]);
  const biggest = lines.reduce<CheckLine | null>((m, l) => (!m || l.rise > m.rise ? l : m), null);
  const over = lines.filter((l) => l.rise > GATE_RISE);
  const databases = new Set(lines.map((l) => l.schema)).size;
  // A summary across reports is stated only when every report it adds up loaded; a
  // partial total would read as the whole.
  const checksLoaded = [...checks.spider, ...checks.csv].every((l) => l.state === "loaded");
  const runsLoaded = runs.every((l) => l.report && typeof l.report.spent_usd === "number");
  const spend = runsLoaded ? runs.reduce((s, l) => s + (l.report?.spent_usd ?? 0), 0) : null;
  const notLoaded = [...checks.spider, ...checks.csv].filter((l) => l.state !== "loaded").map((l) => l.id);

  const checkFold = fold(
    "database-checks",
    "Database by database",
    "Spider is a public set of test databases and questions written by other researchers. Each database was asked the same 50 questions as in v0.3, once, connected directly (registry init) and uploaded as CSV files.",
    lines.length
      ? h(
          "div",
          { class: "scroll" },
          h(
            "table",
            { class: "gate checks" },
            h("caption", {}, "Wrong among answered, v0.3 against v0.4"),
            h("thead", {}, h("tr", {}, ...["Database", "How", "v0.3", "v0.4", "Change, points", "Rule"].map((c) => h("th", { attrs: { scope: "col" } }, c)))),
            h(
              "tbody",
              {},
              ...lines.map((l) =>
                h(
                  "tr",
                  { attrs: { "data-schema": l.schema, "data-how": l.how, "data-failed": String(l.rise > GATE_RISE) } },
                  h("th", { attrs: { scope: "row" } }, dbName(l.schema)),
                  h("td", {}, l.how),
                  h("td", {}, `${pct(l.before.rate ?? 0)} (${l.before.n} of ${l.before.of})`),
                  h("td", {}, `${pct(l.after.rate ?? 0)} (${l.after.n} of ${l.after.of})`),
                  h("td", {}, points(l.rise)),
                  h("td", { class: l.rise > GATE_RISE ? "failed" : "" }, l.rise > GATE_RISE ? "Failed" : "Passed"),
                ),
              ),
            ),
          ),
        )
      : null,
    (() => {
      const world = lines.find((l) => l.schema === "spider_world_1" && l.how === CHECKS.csv.how);
      return world
        ? h(
            "p",
            {},
            `world_1 is the database that failed v0.3's check. Uploaded as CSV files it moved ${points(world.rise)} points this time, from ${world.before.n} of ${world.before.of} wrong to ${world.after.n} of ${world.after.of}.`,
          )
        : null;
    })(),
    unloaded([...checks.spider, ...checks.csv]),
    h(
      "p",
      { class: "small" },
      "Reports: ",
      ...[CHECKS.spider.v04, CHECKS.csv.v04, CHECKS.spider.v03, CHECKS.csv.v03].flatMap((id, i) => [i ? ", " : "", reportLink(id)]),
      ".",
    ),
  );

  return section(
    "data",
    "The questions and the data",
    h(
      "dl",
      { class: "facts" },
      h("dt", {}, "The database"),
      h(
        "dd",
        {},
        "A made-up field-service business: customers and their sites, technicians, parts, work orders, invoices and back-office users. It is the database you can ask on the front page. Nothing in it is real.",
      ),
      h("dt", {}, "The questions"),
      h(
        "dd",
        {},
        answerable !== undefined && refuse !== undefined
          ? `${answerable + refuse + (unclear ?? 0)} business questions in everyday wording: ${answerable} the data can answer, ${refuse} it should turn down (data that isn't there, private fields, requests to change data)${unclear ? `, and ${unclear} with more than one fair reading` : ""}. `
          : "Business questions in everyday wording. ",
        "Another company's AI model wrote them, with their answers, without seeing Askwell's code. They stayed sealed until the code was frozen and the predictions were saved; then they were opened once, and nothing was tuned on them.",
      ),
      h("dt", {}, "Earlier questions"),
      h(
        "dd",
        {},
        "The sets used to test v0.2 and v0.3 helped shape this version, so they no longer count as a fair test. This round's set joins them now; the next version needs a new sealed set.",
      ),
      h("dt", {}, "Other databases"),
      h(
        "dd",
        { attrs: { "data-checks": !checksLoaded ? "incomplete" : over.length ? "failed" : "passed" } },
        !checksLoaded
          ? `We also ran public test databases built by other researchers, against a rule that on none may the share of wrong answers rise more than ${Math.round(GATE_RISE * 100)} points over v0.3. ${notLoaded.length === 1 ? "One of their reports" : `${notLoaded.length} of their reports`} could not be loaded (${notLoaded.join(", ")}), so no summary is given here; what did load is under “Database by database”.`
          : lines.length
          ? `We also ran ${databases} public test databases built by other researchers, connected directly and uploaded as spreadsheet files. The rule: on none may the share of wrong answers rise more than ${Math.round(GATE_RISE * 100)} points over v0.3. ` +
              (over.length
                ? `${times(over.length, "check", "checks")} broke it.`
                : `None did; the largest rise was ${points(biggest?.rise ?? 0)} points.`)
          : "We also ran public test databases built by other researchers; their reports could not be loaded.",
      ),
      h("dt", {}, "Cost"),
      spend !== null
        ? h("dd", { attrs: { "data-cost": "complete" } }, `The three measurement runs above cost $${spend.toFixed(2)} in model calls.`)
        : h(
            "dd",
            { attrs: { "data-cost": "incomplete" } },
            runs.some((l) => !l.report)
              ? `Not shown: the total needs all three runs' reports, and ${runs.filter((l) => !l.report).map((l) => l.id).join(", ")} did not load.`
              : `Not shown: ${runs.filter((l) => typeof l.report?.spent_usd !== "number").map((l) => l.id).join(", ")} does not record its cost, so a total would be short.`,
          ),
    ),
    checkFold,
  );
}

function fold(id: string, title: string, definition: string, ...body: (HTMLElement | null)[]): HTMLDetailsElement {
  return h(
    "details",
    { class: "fold", attrs: { id } },
    h("summary", {}, title),
    h("div", { class: "fold-body" }, h("p", { class: "fold-def" }, definition), ...body.filter((b): b is HTMLElement => b !== null)),
  );
}

function sourcesFold(now: Report | undefined, before: Report | undefined, sonnet: Report | undefined): HTMLDetailsElement {
  const rows: [string, string, string, string][] = [];
  const add = (report: Report | undefined, figure: string, field: string, rate: Rate | undefined, count = false) => {
    if (report && rate) rows.push([figure, report.run_id, field, count || rate.rate === null ? `${rate.n} of ${rate.of}` : `${rate.n} of ${rate.of} (${pct(rate.rate)})`]);
  };
  const t = now ? trialsOf(now) : 3;
  add(now, "Askwell, right", `question_level, system ${ASKWELL}: right`, right(now, ASKWELL));
  add(now, "Askwell, wrong among answers", `table, system ${ASKWELL}: wrong_answer_rate_given_answered`, row(now, ASKWELL)?.wrong_answer_rate_given_answered);
  add(now, "Askwell, turned down", `table, system ${ASKWELL}: refusal_recall, over ${t} trials`, row(now, ASKWELL)?.refusal_recall, true);
  add(now, "AI writing SQL, right", `question_level, system ${DIRECT}: right`, right(now, DIRECT));
  add(now, "AI writing SQL, wrong among answers", `table, system ${DIRECT}: wrong_answer_rate_given_answered`, row(now, DIRECT)?.wrong_answer_rate_given_answered);
  add(now, "AI writing SQL, turned down", `table, system ${DIRECT}: refusal_recall`, row(now, DIRECT)?.refusal_recall, true);
  add(before, "Before, right", `question_level, system ${ASKWELL}: right`, right(before, ASKWELL));
  add(before, "Before, wrong among answers", `table, system ${ASKWELL}: wrong_answer_rate_given_answered`, row(before, ASKWELL)?.wrong_answer_rate_given_answered);
  add(sonnet, "Larger model (1 run), right", `table, system ${ASKWELL}: execution_accuracy`, right(sonnet, ASKWELL));
  add(sonnet, "Larger model, wrong among answers", `table, system ${ASKWELL}: wrong_answer_rate_given_answered`, row(sonnet, ASKWELL)?.wrong_answer_rate_given_answered);
  const amb = now?.ambiguous?.find((a) => a.system === ASKWELL);
  if (now && amb) {
    rows.push(["More than one reading, accepted", now.run_id, `ambiguous, system ${ASKWELL}: answered_without_asking`, `${amb.answered_without_asking.n} of ${amb.answered_without_asking.of}`]);
    rows.push(["More than one reading, outside", now.run_id, `ambiguous, system ${ASKWELL}: wrong`, `${amb.wrong.n} of ${amb.wrong.of}`]);
  }
  const kinds = now ? wrongKinds(now) : [];
  for (const k of kinds)
    rows.push([`Wrong: ${k.label.toLowerCase()}`, now!.run_id, `misses, system ${ASKWELL}, outcome wrong: ${k.items.join(", ")}`, `${k.trials} trials`]);

  return fold(
    "sources",
    "Where each figure comes from",
    "Held-out questions are questions kept from the people building Askwell until its code was frozen, so it could not be tuned to them; the one-shot baseline is the same model writing SQL directly.",
    h(
      "p",
      {},
      "Askwell appears in the reports as ledgerline, its earlier name. A question counts as right when Askwell returned the gold answer's rows in at least 2 of its 3 trials; wrong answers and refusals are counted over every answer in every trial. ",
      "The before figures are the same questions run on main before v0.4's second pass (commit 6aa2a01). The kinds of wrong answer are ADR-010's reading of the triage notes; their counts come from the report's misses. Ambiguous questions are scored on their own row.",
    ),
    rows.length
      ? h(
          "div",
          { class: "scroll" },
          h(
            "table",
            { class: "sources" },
            h("thead", {}, h("tr", {}, ...["Figure", "Report", "Field", "Value"].map((c) => h("th", { attrs: { scope: "col" } }, c)))),
            h(
              "tbody",
              {},
              ...rows.map(([figure, id, field, value]) =>
                h("tr", {}, h("th", { attrs: { scope: "row" } }, figure), h("td", {}, jsonLink(id)), h("td", {}, h("code", {}, field)), h("td", {}, value)),
              ),
            ),
          ),
        )
      : null,
  );
}

function checkSection(sources: HTMLDetailsElement, reports: HTMLDetailsElement, triage: boolean): HTMLElement {
  const docs: [string, string, string][] = [
    ["Decision record", "docs/adr/ADR-010-accuracy-v04.md", "ADR-010: what changed, the result, and every miss"],
    ["Predictions", "builds/v04/predictions.md", "Written and saved before the questions were opened"],
  ];
  const runs: [string, string][] = [
    [FINAL, "Askwell and the AI writing SQL, 3 runs"],
    [BEFORE, "Askwell before this round of work, 3 runs"],
    [SONNET, "Askwell on the larger model, 1 run"],
  ];
  return section(
    "check",
    "Check every number",
    para("Every figure above is read from these files, saved with the code. Each report lists every question it got wrong and why."),
    h(
      "ul",
      { class: "doc-list" },
      ...docs.map(([label, path, note]) => h("li", {}, h("span", { class: "label" }, label), repoLink(path, path), h("span", { class: "small" }, note))),
      ...runs.map(([id, note]) => h("li", {}, h("span", { class: "label" }, "Report"), reportLink(id), h("span", { class: "small" }, note))),
    ),
    h(
      "div",
      { class: "folds" },
      sources,
      fold(
        "notes",
        "Every question it missed, explained",
        "The triage file holds a hand-written note on every question Askwell missed: what went wrong and the cause.",
        triage ? h("p", {}, repoLink("evals/triage/fieldservice.yaml", "evals/triage/fieldservice.yaml")) : null,
      ),
      reports,
    ),
  );
}

function historySection(v03: Report | undefined, v02: Report | undefined, gate: HTMLDetailsElement): HTMLElement {
  const items: HTMLElement[] = [];
  const v03Right = right(v03, ASKWELL);
  const v03Wrong = row(v03, ASKWELL)?.wrong_answer_rate_given_answered;
  if (v03Right && v03Wrong)
    items.push(
      h(
        "li",
        { attrs: { "data-version": "v0.3" } },
        h("strong", { class: "history-version" }, "v0.3"),
        h("span", {}, `${v03Right.n} of ${v03Right.of} questions right, ${pct(v03Wrong.rate ?? 0)} of answers wrong, on its own sealed set. `),
        h("span", { class: "history-links" }, reportLink(V03, "Report"), repoLink("docs/adr/ADR-008-accuracy-v03.md", "ADR-008")),
      ),
    );
  const v02Row = row(v02, ASKWELL);
  if (v02 && v02Row)
    items.push(
      h(
        "li",
        { attrs: { "data-version": "v0.2" } },
        h("strong", { class: "history-version" }, "v0.2"),
        h(
          "span",
          {},
          `${v02Row.execution_accuracy.n} of ${v02Row.execution_accuracy.of} answers right over ${trialsOf(v02)} runs of ${v02Row.execution_accuracy.of / trialsOf(v02)} questions, ${pct(v02Row.wrong_answer_rate_given_answered.rate ?? 0)} of answers wrong. `,
        ),
        h("span", { class: "history-links" }, reportLink(V02, "Report"), repoLink("docs/adr/ADR-007-grammar-v02.md", "ADR-007")),
      ),
    );
  return section(
    "history",
    "Earlier versions",
    para("Each version was measured on its own sealed questions. Those questions are now seen, so these figures are not a fair comparison with this round's."),
    items.length ? h("ul", { class: "history" }, ...items) : null,
    h("div", { class: "folds" }, gate),
  );
}

interface GateLine {
  schema: string;
  before: Rate;
  after: Rate;
  rise: number;
  failed: boolean;
}

function gateLines(before: Report | undefined, after: Report | undefined, system: string): GateLine[] {
  if (!before || !after) return [];
  const out: GateLine[] = [];
  for (const r of after.table.filter((t) => t.system === system)) {
    const b = row(before, system, r.schema)?.wrong_answer_rate_given_answered;
    const a = r.wrong_answer_rate_given_answered;
    if (!b || b.rate === null || a.rate === null) continue;
    const rise = a.rate - b.rate;
    out.push({ schema: r.schema, before: b, after: a, rise, failed: rise > GATE_RISE });
  }
  return out;
}

function dbName(schema: string): string {
  return schema.startsWith("spider_") ? schema.slice("spider_".length) : schema;
}

function gateTable(caption: string, rows: GateLine[]): HTMLElement {
  return h(
    "div",
    { class: "scroll" },
    h(
      "table",
      { class: "gate" },
      h("caption", {}, caption),
      h(
        "thead",
        {},
        h("tr", {}, ...["Database", "Wrong before", "Wrong after", "Change, points", "Rule"].map((c) => h("th", { attrs: { scope: "col" } }, c))),
      ),
      h(
        "tbody",
        {},
        ...rows.map((g) =>
          h(
            "tr",
            { attrs: { "data-schema": g.schema, "data-failed": String(g.failed) } },
            h("th", { attrs: { scope: "row" } }, dbName(g.schema)),
            h("td", {}, `${pct(g.before.rate ?? 0)} (${g.before.n} of ${g.before.of})`),
            h("td", {}, `${pct(g.after.rate ?? 0)} (${g.after.n} of ${g.after.of})`),
            h("td", {}, points(g.rise)),
            h("td", { class: g.failed ? "failed" : "" }, g.failed ? "Failed" : "Passed"),
          ),
        ),
      ),
    ),
  );
}

function gateFold(
  now: Report | undefined,
  before: Report | undefined,
  gate: { runs: Loaded[]; spider: [Loaded, Loaded]; csv: [Loaded, Loaded] },
): HTMLDetailsElement {
  const spider = gate.spider.map((l) => l.report);
  const csv = gate.csv.map((l) => l.report);
  const spiderLines = gateLines(spider[0], spider[1], GATE.spider.system);
  const csvLines = gateLines(csv[0], csv[1], GATE.csv.system);
  const world = spiderLines.find((g) => g.schema === "spider_world_1");
  const ties = spider[1]?.misses.filter(
    (m) => m.schema === "spider_world_1" && m.outcome === "wrong" && m.tag === "gold_issue",
  ).length;
  const csvWorldBefore = row(csv[0], GATE.csv.system, "spider_world_1");
  const csvWorldAfter = row(csv[1], GATE.csv.system, "spider_world_1");
  const rightBefore = right(before, ASKWELL);
  const rightNow = right(now, ASKWELL);
  const perDb = spider[1]?.table.find((t) => t.system === GATE.spider.system)?.coverage.of;

  const reasons: string[] = [];
  if (rightBefore && rightNow)
    reasons.push(
      `the gain on the held-out questions is clear: ${rightBefore.n} to ${rightNow.n} of ${rightNow.of} right, with fewer wrong answers;`,
    );
  if (world && ties !== undefined)
    reasons.push(
      `${ties} of world_1's ${world.after.n} wrong answers are ties, where several rows are equally right and the gold answer keeps only one of them;`,
    );
  if (csvWorldBefore && csvWorldAfter)
    reasons.push(
      `uploaded as CSV files, world_1 went from answering ${csvWorldBefore.coverage.n} questions to answering ${csvWorldAfter.coverage.n}, ${csvWorldAfter.execution_accuracy.n} of them right.`,
    );

  return fold(
    "release-check",
    "v0.3’s release check that failed, and why it shipped anyway",
    "Spider is a public set of test databases and questions written by other researchers; world_1 is one of them, about countries and the languages they speak.",
    h(
      "p",
      {},
      `Before v0.3 could ship, a rule set in advance said that on each new test database, the share of wrong answers among those given could rise by at most ${Math.round(GATE_RISE * 100)} points.${perDb ? ` Each database here was asked ${perDb} questions it had never seen, once.` : ""}`,
    ),
    spiderLines.length ? gateTable("Spider databases, read on the repeat run", spiderLines) : null,
    csvLines.length ? gateTable("The same databases uploaded as CSV files", csvLines) : null,
    unloaded([...gate.runs, ...gate.spider, ...gate.csv]),
    // The failure and the override are recorded in ADR-008, so they are shown whatever
    // loads; the reports only add the figures behind them.
    h(
      "div",
      { class: "notice override" },
      h(
        "p",
        {},
        h("strong", {}, "The rule said not to ship. "),
        `world_1 failed it, as a database and as CSV uploads. Cristian read the failures and approved the release anyway, on 2026-11-15. ${reasons.length ? "His reasons, recorded in ADR-008:" : "His reasons are recorded in ADR-008."}`,
      ),
      reasons.length ? h("ul", {}, ...reasons.map((r) => h("li", {}, r))) : null,
      h("p", {}, h("a", { attrs: { href: ADR_008 } }, "Read ADR-008, with the gate and the override in full")),
    ),
    h(
      "p",
      { class: "small" },
      "Reports: ",
      ...[GATE.spider.before, GATE.spider.after, GATE.csv.before, GATE.csv.after].flatMap((id, i) => [i ? ", " : "", jsonLink(id)]),
      ".",
    ),
  );
}

function rateCell(rate: Rate): HTMLElement {
  if (rate.rate === null || rate.ci95 === null) return h("td", { class: "muted" }, "n/a");
  const [low, high] = rate.ci95;
  return h(
    "td",
    {},
    h("strong", {}, pct(rate.rate)),
    h("div", { class: "muted" }, `${rate.n} of ${rate.of}`),
    h("div", { class: "muted" }, `range ${Math.round(low * 100)}–${Math.round(high * 100)}%`),
  );
}

function schemaTitle(schema: string): string {
  if (schema === "fieldservice") return "fieldservice (the synthetic demo business)";
  if (schema.startsWith("spider_")) return `Spider: ${schema.slice("spider_".length)}`;
  return schema;
}

function definitions(): HTMLElement {
  const list = h("dl", { class: "definitions" });
  for (const metric of METRICS) {
    append(list, h("dt", {}, `${metric.label} (${metric.better} is better)`), h("dd", {}, metric.definition));
  }
  append(
    list,
    h("dt", {}, "Gold answer"),
    h("dd", {}, "The rows a hand-written, checked SQL query returns for the question. The questions and gold answers were fixed before Askwell's code was written."),
    h("dt", {}, "Range"),
    h(
      "dd",
      {},
      "The 95% Wilson interval: given how few questions there are, the true rate is very likely inside it. Two systems whose ranges overlap may not really differ.",
    ),
    h("dt", {}, "Triage file"),
    h("dd", {}, "A hand-written note on every miss: what went wrong and why, tagged by cause."),
  );
  return h("div", { attrs: { id: "definitions" } }, h("h3", {}, "What the numbers mean"), list);
}

function floorBox(floor: Floor): HTMLElement {
  const verdict = floor.met ? "Floor met" : "Floor not met";
  return h(
    "div",
    { class: `notice ${floor.met ? "ok" : "error"} floor`, attrs: { "data-met": String(floor.met) } },
    h("strong", {}, `${verdict}${floor.status_note ? ` ${floor.status_note}` : ""}.`),
    h(
      "ul",
      {},
      ...floor.checks.map((check) => {
        const label = METRICS.find((m) => m.key === check.metric)?.label ?? check.metric;
        const value = check.rate.rate === null ? "n/a" : pct(check.rate.rate);
        return h("li", {}, `${label} must be ${check.rule}: it is ${value}, ${check.met ? "met" : "not met"}.`);
      }),
    ),
    floor.cause ? h("p", {}, `Why: ${floor.cause}`) : null,
    floor.next ? h("p", {}, `Next: ${floor.next}`) : null,
  );
}

function missOutcome(miss: Miss): string {
  const label = MISS_OUTCOMES[miss.outcome] ?? miss.outcome;
  return miss.system === "askwell_csv" ? `${label} (CSV upload)` : label;
}

function missList(misses: Miss[]): HTMLElement {
  const counts = new Map<string, number>();
  for (const miss of misses) counts.set(miss.tag, (counts.get(miss.tag) ?? 0) + 1);
  const tally = [...counts.entries()]
    .sort((a, b) => b[1] - a[1] || a[0].localeCompare(b[0]))
    .map(([tag, n]) => h("li", {}, `${n} × ${tag}: ${TAGS[tag] ?? tag}`));
  return h(
    "details",
    { class: "misses" },
    h("summary", {}, `${misses.length} Askwell ${misses.length === 1 ? "miss" : "misses"}, each with its cause`),
    h("ul", {}, ...tally),
    h(
      "div",
      { class: "scroll" },
      h(
        "table",
        {},
        h("thead", {}, h("tr", {}, ...["Question", "Result", "Cause", "Note"].map((c) => h("th", { attrs: { scope: "col" } }, c)))),
        h(
          "tbody",
          {},
          ...misses.map((m) =>
            h(
              "tr",
              {},
              h("td", {}, h("code", {}, m.item_id)),
              h("td", {}, missOutcome(m)),
              h("td", {}, m.tag),
              h("td", { class: "note" }, m.note),
            ),
          ),
        ),
      ),
    ),
  );
}

function schemaSection(report: Report, schema: string): HTMLElement {
  const rows = report.table.filter((r) => r.schema === schema);
  const table = h(
    "table",
    { class: "metrics" },
    h("thead", {}, h("tr", {}, h("th", { attrs: { scope: "col" } }, "System"), ...METRICS.map((m) => h("th", { attrs: { scope: "col" } }, m.label)))),
    h(
      "tbody",
      {},
      ...rows.map((r) =>
        h(
          "tr",
          { attrs: { "data-system": r.system, "data-model": r.model } },
          h("th", { attrs: { scope: "row" } }, SYSTEMS[r.system] ?? r.system, h("div", { class: "muted" }, r.model)),
          ...METRICS.map((m) => rateCell(r[m.key])),
        ),
      ),
    ),
  );
  const misses = report.misses.filter((m) => m.schema === schema);
  return h(
    "section",
    { class: "schema", attrs: { "data-schema": schema } },
    h("h4", {}, schemaTitle(schema)),
    ...report.floors.filter((f) => f.schema === schema).map(floorBox),
    h("div", { class: "scroll" }, table),
    misses.length ? missList(misses) : h("p", { class: "muted" }, "Askwell missed nothing here."),
    report.triage_files.includes(schema)
      ? h("p", {}, h("a", { class: "triage", attrs: { href: `/api/triage/${encodeURIComponent(schema)}` } }, `Triage file for ${schema}`))
      : null,
  );
}

function picker(reports: Summary[], current: string): HTMLElement | null {
  if (reports.length < 2) return null;
  const select = h("select", { attrs: { id: "report" } });
  for (const r of reports) {
    const option = h("option", { attrs: { value: r.id } }, `${r.id} (${r.schemas.length} ${r.schemas.length === 1 ? "schema" : "schemas"})`);
    option.selected = r.id === current;
    select.appendChild(option);
  }
  select.addEventListener("change", () => {
    location.href = `?report=${encodeURIComponent(select.value)}#reports`;
  });
  return h("p", { class: "picker" }, h("label", { attrs: { for: "report" } }, "Report"), select);
}

// An export run that has no answers yet carries no simulation mark either, so a missing
// mark means a real model only when the run finished.
function banner(report: Report): HTMLElement {
  if (report.simulation) {
    return h("div", { class: "notice info banner", attrs: { role: "note", id: "simulated" } }, h("strong", {}, "Simulated. "), report.simulation);
  }
  if (report.status === "complete") {
    return h("div", { class: "notice ok banner", attrs: { role: "note" } }, "Measured with a real model.");
  }
  return h(
    "div",
    { class: "notice error banner", attrs: { role: "note" } },
    h("strong", {}, "Not measured. "),
    `This run is ${report.status}, so its numbers cover only the questions answered so far.`,
  );
}

function reportBody(report: Report, reports: Summary[]): HTMLElement[] {
  const schemas = [...new Set(report.table.map((r) => r.schema))];
  return [
    picker(reports, report.run_id),
    banner(report),
    h("h3", { attrs: { id: "report-title" } }, `Benchmark results: ${report.run_id}`),
    h("p", { attrs: { id: "status" } }, `Status: ${report.status}.`),
    h("p", {}, "The whole report as JSON: ", jsonLink(report.run_id), "."),
    h(
      "p",
      {},
      "Each schema is a database with a fixed set of questions. Askwell is compared with a one-shot baseline: the same model writes the SQL itself, and it runs read-only with no check in between.",
    ),
    report.notes.length ? h("ul", { class: "notes" }, ...report.notes.map((n) => h("li", {}, n))) : null,
    definitions(),
    ...schemas.map((schema) => schemaSection(report, schema)),
  ].filter((e): e is HTMLElement => e !== null);
}

function reportsFold(...body: HTMLElement[]): HTMLDetailsElement {
  return fold(
    "reports",
    "Every report, database by database",
    "Execution accuracy is how often the answer matched a checked answer key; refusal recall is how often it turned down a question it should have; a triage file explains each miss.",
    ...body,
  );
}

function openFoldFor(hash: string): void {
  const target = hash ? document.getElementById(decodeURIComponent(hash.slice(1))) : null;
  const holder = target?.closest("details");
  if (holder) holder.open = true;
}

// A section that compares runs drops the rows of a report that did not load; it says
// which, so the rows left never read as the whole comparison.
function withMissing(section: HTMLElement | null, runs: Loaded[]): HTMLElement | null {
  const notice = section ? unloaded(runs) : null;
  if (section && notice) section.insertBefore(notice, section.children[1] ?? null);
  return section;
}

async function start(): Promise<void> {
  let reports: Summary[];
  try {
    reports = await getJson<Summary[]>("/api/reports");
  } catch (err) {
    renderStatement(undefined, undefined);
    append(
      main,
      section(
        "check",
        "Check every number",
        h("div", { class: "notice error", attrs: { role: "alert" } }, err instanceof Error ? err.message : "The report could not be loaded."),
      ),
    );
    return;
  }
  const listed = new Set(reports.map((r) => r.id));
  const [final, before, sonnet, spider03, spider04, csv03, csv04, v03, v03Before, v02, gateSpiderBefore, gateSpiderAfter, gateCsvBefore] = await Promise.all(
    [
      FINAL,
      BEFORE,
      SONNET,
      CHECKS.spider.v03,
      CHECKS.spider.v04,
      CHECKS.csv.v03,
      CHECKS.csv.v04,
      V03,
      V03_BEFORE,
      V02,
      GATE.spider.before,
      GATE.spider.after,
      GATE.csv.before,
    ].map((id) => loadIf(listed, id)),
  );
  const now = final.report;
  renderStatement(now, before.report);

  const id = new URLSearchParams(location.search).get("report");
  let reportFold: HTMLDetailsElement;
  if (!reports.length) {
    reportFold = reportsFold(h("p", {}, "No report has been committed yet."));
  } else {
    try {
      reportFold = reportsFold(...reportBody(await load(id ?? (listed.has(FINAL) ? FINAL : reports[0].id)), reports));
    } catch (err) {
      reportFold = reportsFold(
        h("div", { class: "notice error", attrs: { role: "alert" } }, err instanceof Error ? err.message : "The report could not be loaded."),
      );
    }
  }
  // A link to one report names it in ?report=, so its fold opens on arrival.
  if (id) reportFold.open = true;

  append(
    main,
    withMissing(compareSection(now, before.report), [before]),
    withMissing(breakdownSection(now, before.report, sonnet.report), [before, sonnet]),
    withMissing(predictionsSection(now, before.report, sonnet.report), [before, sonnet]),
    dataSection([final, before, sonnet], { spider: [spider03, spider04], csv: [csv03, csv04] }),
    checkSection(sourcesFold(now, before.report, sonnet.report), reportFold, Boolean(now?.triage_files.includes("fieldservice"))),
    withMissing(
      historySection(
        v03.report,
        v02.report,
        gateFold(v03.report, v03Before.report, { runs: [v03, v03Before], spider: [gateSpiderBefore, gateSpiderAfter], csv: [gateCsvBefore, csv03] }),
      ),
      [v03, v02],
    ),
  );
  const missing = unloaded([final, before, sonnet]);
  if (missing) statement.appendChild(missing);
  openFoldFor(location.hash);
}

window.addEventListener("hashchange", () => openFoldFor(location.hash));
main.addEventListener("click", (event) => {
  const link = (event.target as Element | null)?.closest("a");
  const href = link?.getAttribute("href");
  if (href?.startsWith("#")) openFoldFor(href);
});

void start();
