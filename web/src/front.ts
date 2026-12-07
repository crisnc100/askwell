import "./tokens.css";
import "./front.css";
import { ApiError, demo, type Answer } from "./api";
import { append, clear, h } from "./dom";
import schema from "./demo-schema.json";
import recorded from "./recorded-answer.json";
import { cellText, intentLines, isObject, list, readableSql } from "./form-text";
import { mountFlow } from "./flow";
import { mountSee } from "./see";
import { tieNotes } from "./trace";

// Workspace links handed out before the app moved to /try/ were "/#ws=<id>"; they keep
// working by forwarding, with the id still only in the fragment. A link pasted into a
// tab already on this page changes only the hash, so that is watched too.
function forwardWorkspaceLink(): void {
  if (/(?:^#|&)ws=[0-9a-f]{32}(?:&|$)/.test(location.hash)) {
    location.replace(`/try/${location.hash}`);
  }
}
forwardWorkspaceLink();
window.addEventListener("hashchange", forwardWorkspaceLink);


const $ = <T extends HTMLElement>(id: string) => document.getElementById(id) as T;

const slip = $<HTMLElement>("slip");
const form = $<HTMLFormElement>("ask");
const input = $<HTMLInputElement>("question");
const askButton = $<HTMLButtonElement>("ask-button");
const starters = $<HTMLElement>("starters");
const formLines = $<HTMLElement>("form-lines");
const checkText = $<HTMLElement>("check-text");
const sql = $<HTMLElement>("sql");
const sqlNote = $<HTMLElement>("sql-note");
const rows = $<HTMLElement>("rows");
const stamps = Array.from(document.querySelectorAll<HTMLElement>(".stamp"));
const error = $<HTMLElement>("slip-error");
const announce = $<HTMLElement>("announce");
const slipNo = $<HTMLOutputElement>("slip-no");
const carbonTables = $<HTMLElement>("carbon-tables");
const carbonHidden = $<HTMLElement>("carbon-hidden");
const carbonRest = $<HTMLDetailsElement>("carbon-rest");
const moreButton = $<HTMLButtonElement>("more-starters-toggle");
const moreStarters = $<HTMLElement>("more-starters");
const steps = Array.from(document.querySelectorAll<HTMLElement>("#steps .step"));
const flowOpen = $<HTMLButtonElement>("flow-open");
const flow = mountFlow($<HTMLElement>("flow"), () => {
  flowOpen.setAttribute("aria-expanded", "false");
  flowOpen.focus();
});
let shown: Answer | null = null;
let shownRecorded = false;
const stale = $<HTMLElement>("slip-stale");
const seeOpen = $<HTMLButtonElement>("see-open");
const see = mountSee(
  $<HTMLElement>("see"),
  $<HTMLElement>("see-summary"),
  () => markStale(),
  (toQuestion) => {
    seeOpen.setAttribute("aria-expanded", "false");
    (toQuestion ? input : seeOpen).focus();
  },
);

const sameNames = (a: string[], b: string[]) => a.length === b.length && a.every((name, i) => name === b[i]);

// An answer on the slip that was made with another choice of what the AI can see no
// longer matches the panel; it is marked, not passed off as the answer to the new choice.
function markStale(): void {
  const differs = shown !== null && !sameNames(shown.hidden ?? [], see.hidden());
  slip.dataset.stale = String(differs);
  stale.hidden = !differs;
  stale.textContent = !differs
    ? ""
    : shownRecorded
      ? "This recorded answer was made with everything switched on. Ask to get an answer with your choice."
      : "This answer was made with a different choice of what the AI can see. Ask again to use your new choice.";
}

seeOpen.addEventListener("click", () => {
  if (see.isOpen) {
    see.close();
    return;
  }
  see.open();
  seeOpen.setAttribute("aria-expanded", "true");
});

const STEP_MS = 340;
const reducedMotion = window.matchMedia("(prefers-reduced-motion: reduce)");
let timers: number[] = [];
let asked = 0;
const VISIBLE_STARTERS = 3;
const REFUSAL_STARTER = "Delete all void invoices.";

// Every "table.column" or bare column the form names, resolved against its base table.
function namedColumns(intent: unknown): Set<string> {
  const named = new Set<string>();
  if (!isObject(intent) || typeof intent.entity !== "string") return named;
  const base = intent.entity;
  named.add(`${base}.`);
  const add = (value: unknown) => {
    if (typeof value !== "string") return;
    named.add(value.includes(".") ? value : `${base}.${value}`);
    if (value.includes(".")) named.add(`${value.split(".")[0]}.`);
  };
  const walk = (node: unknown, key = ""): void => {
    if (Array.isArray(node)) {
      for (const item of node) walk(item, key);
    } else if (isObject(node)) {
      // A calc's left and right name metrics, not columns.
      const calc = node.agg === "calc";
      for (const [k, v] of Object.entries(node)) {
        if (node === intent && k === "metrics" && isObject(intent.per) && list(intent.group_by).length) continue;
        if (!(calc && (k === "left" || k === "right"))) walk(v, k);
      }
    } else if (["field", "date_field", "other_field", "select", "days_between", "left", "right", "within"].includes(key)) {
      add(node);
    } else if ((key === "has" || key === "related") && typeof node === "string") {
      named.add(`${node}.`);
    }
  };
  walk(intent);
  return named;
}

function columnCells(table: string, columns: string[]): HTMLElement {
  return h(
    "ul",
    { class: "cells", attrs: { "aria-label": `${table} columns` } },
    ...columns.map((column) =>
      h(
        "li",
        { attrs: { "data-column": `${table}.${column}` } },
        h("span", { class: "cname" }, column),
        h("span", { class: "cell", attrs: { "aria-label": "empty" } }),
      ),
    ),
  );
}

function tableBlock(table: (typeof schema)[number], named: Set<string>, off: Set<string>): HTMLElement {
  const block = h(
    "div",
    { class: "ctable", attrs: { "data-table": table.table } },
    h("p", { class: "ctable-name" }, table.table),
    columnCells(table.table, table.shown.filter((column) => !off.has(`${table.table}.${column}`))),
  );
  block.classList.toggle("is-used", named.has(`${table.table}.`));
  for (const li of block.querySelectorAll<HTMLElement>("[data-column]")) {
    li.classList.toggle("is-used", named.has(li.dataset.column ?? ""));
  }
  return block;
}

// The carbon opens on the tables the form named; every other table the AI was shown
// folds into one line, and the hidden columns always stay in view, with anything the
// server says was switched off for this ask.
function drawCarbon(named: Set<string>, empty = "The form named no table.", switchedOff: string[] = []): void {
  const off = new Set(switchedOff);
  const shownTables = schema.filter((t) => !off.has(t.table));
  const used = shownTables.filter((t) => named.has(`${t.table}.`));
  const rest = shownTables.filter((t) => !named.has(`${t.table}.`));
  clear(carbonTables);
  if (!used.length) carbonTables.appendChild(h("p", { class: "carbon-none" }, empty));
  for (const table of used) carbonTables.appendChild(tableBlock(table, named, off));

  const hiddenCell = (name: string, word: string) =>
    h("li", { class: "is-hidden" }, h("span", { class: "cname" }, name), h("span", { class: "cell" }, word));
  clear(carbonHidden);
  append(
    carbonHidden,
    h("p", { class: "ctable-name" }, switchedOff.length ? "Not shown" : "Never shown"),
    h(
      "ul",
      { class: "cells", attrs: { "aria-label": "Hidden columns" } },
      ...schema.flatMap((t) => t.hidden.map((column) => hiddenCell(`${t.table}.${column}`, "hidden"))),
      ...switchedOff.map((name) => hiddenCell(name, "switched off")),
    ),
  );

  clear(carbonRest);
  carbonRest.hidden = rest.length === 0;
  const others = used.length ? `${rest.length} other ${rest.length === 1 ? "table" : "tables"}` : `${rest.length} tables`;
  append(
    carbonRest,
    h("summary", {}, `${others}: names only`),
    h("div", { class: "tables" }, ...rest.map((table) => tableBlock(table, named, off))),
  );
}

function sentence(text: string): string {
  const trimmed = text.trim().replace(/\.$/, "");
  return `${trimmed.charAt(0).toUpperCase()}${trimmed.slice(1)}.`;
}

function stampWith(answered: boolean, value: string): void {
  for (const stamp of stamps) {
    clear(stamp);
    append(
      stamp,
      h("span", { class: "stamp-word" }, answered ? "Checked" : "Not answered"),
      h("span", { class: "stamp-value" }, value),
    );
    stamp.classList.toggle("is-refused", !answered);
  }
}

function fill(answer: Answer): void {
  clear(formLines);
  for (const [label, value] of intentLines(answer.intent)) {
    formLines.appendChild(h("div", {}, h("dt", {}, label), h("dd", {}, value)));
  }

  const attempts = answer.validation.attempts;
  const firstIssues = attempts.length > 1 ? attempts[0].issues : [];
  if (answer.refusal) {
    checkText.textContent = `Not answered. ${sentence(answer.refusal)} No query was run.`;
  } else if (answer.validation.ok) {
    checkText.textContent =
      firstIssues.length > 0
        ? `Passed on the second try. The first form failed: ${sentence(firstIssues[0].message)}`
        : "Passed. Every table and column on the form is one this database may show.";
  } else {
    const issues = attempts.length ? attempts[attempts.length - 1].issues : [];
    checkText.textContent = `Failed${issues.length ? `: ${sentence(issues[0].message)}` : "."} No query was run.`;
  }

  clear(sql);
  sql.appendChild(h("code", {}, answer.sql === null ? "No SQL was written." : readableSql(answer.sql, answer.params)));
  sqlNote.hidden = answer.sql === null;

  clear(rows);
  const answered = !answer.refusal && answer.sql !== null;
  if (!answered) {
    rows.appendChild(h("p", { class: "no-rows" }, "No rows. It said so instead of guessing."));
  } else {
    const numeric = answer.columns.map((_, i) => answer.rows.every((row) => row[i] === null || typeof row[i] === "number"));
    rows.appendChild(
      h(
        "div",
        { class: "rows-scroll", attrs: { tabindex: "0", role: "region", "aria-label": "Answer rows" } },
        h(
          "table",
          { class: "answer-rows" },
          h("thead", {}, h("tr", {}, ...answer.columns.map((c, i) => h("th", { class: numeric[i] ? "num" : "", attrs: { scope: "col" } }, c.replace("__", "."))))),
          h(
            "tbody",
            {},
            ...answer.rows.map((row) =>
              h("tr", {}, ...row.map((v, i) => h("td", { class: numeric[i] ? "num" : "" }, cellText(v)))),
            ),
          ),
        ),
      ),
    );
    if (answer.truncated) rows.appendChild(h("p", { class: "step-note" }, "Only the first rows are shown."));
    for (const note of tieNotes(answer)) rows.appendChild(h("p", { class: "step-note tie-note" }, note));
  }

  const count = answer.rows.length;
  const single = answered && count === 1 && answer.columns.length === 1 ? cellText(answer.rows[0][0]) : null;
  stampWith(answered, answered ? (single ?? `${count} ${count === 1 ? "row" : "rows"}`) : "Said so");
  drawCarbon(namedColumns(answer.intent), undefined, answer.hidden ?? []);
  announce.textContent = answered
    ? `Answered and checked: ${count} ${count === 1 ? "row" : "rows"}. Rows sent to the AI: 0.`
    : `Not answered: ${answer.refusal ?? "the form failed the check"}.`;
}

// Once down, the stamp stays down: dropping the finished animation keeps a resize or a
// print from replaying it.
for (const stamp of stamps) {
  stamp.addEventListener("animationend", () => stamp.classList.add("is-set"));
}

const BLANK_FORM = ["Table", "Count", "Filter"];
const BLANK_CHECK = checkText.textContent ?? "";

// A new ask wipes the slip before it is sent, so nothing of the last answer can stand
// under the new question, even when the ask then fails.
function reset(): void {
  for (const id of timers) window.clearTimeout(id);
  timers = [];
  for (const step of steps) step.dataset.filled = "false";
  clear(formLines);
  for (const label of BLANK_FORM) formLines.appendChild(h("div", {}, h("dt", {}, label), h("dd", {})));
  checkText.textContent = BLANK_CHECK;
  clear(sql);
  sqlNote.hidden = true;
  clear(rows);
  for (const stamp of stamps) {
    stamp.classList.remove("is-down", "is-set", "is-refused");
    clear(stamp);
  }
  drawCarbon(new Set(), "Waiting for the form.");
  announce.textContent = "";
  error.hidden = true;
  shown = null;
  markStale();
  flow.close();
  flowOpen.hidden = true;
  flowOpen.setAttribute("aria-expanded", "false");
}

// The one orchestrated motion: the slip fills step by step, then the stamp comes down.
function reveal(): void {
  const gap = reducedMotion.matches ? 0 : STEP_MS;
  steps.forEach((step, i) => {
    timers.push(window.setTimeout(() => (step.dataset.filled = "true"), gap * i));
  });
  timers.push(window.setTimeout(() => stamps.forEach((s) => s.classList.add("is-down")), gap * steps.length));
}

function setBusy(busy: boolean): void {
  askButton.disabled = busy;
  slip.setAttribute("aria-busy", String(busy));
  for (const button of starters.querySelectorAll<HTMLButtonElement>("li button")) button.disabled = busy;
}

function failure(err: unknown): string {
  if (err instanceof ApiError && err.status === 409) {
    return "This demo has no recorded answer for that question, and live answers are off here. Pick one of the questions above.";
  }
  if (err instanceof ApiError && err.status !== 404) return err.message;
  return "Something went wrong. Try again in a minute.";
}

function show(answer: Answer, recordedAnswer = false): void {
  asked += 1;
  slipNo.value = String(asked).padStart(4, "0");
  fill(answer);
  slip.dataset.state = "answered";
  shown = answer;
  shownRecorded = recordedAnswer;
  markStale();
  flowOpen.hidden = false;
  reveal();
}

flowOpen.addEventListener("click", () => {
  if (!shown) return;
  if (flow.isOpen) {
    flow.close();
    flowOpen.setAttribute("aria-expanded", "false");
    return;
  }
  flow.open(shown, `No. ${slipNo.value}, “${shown.question}”`);
  flowOpen.setAttribute("aria-expanded", "true");
});

async function ask(question: string): Promise<void> {
  if (!question || askButton.disabled) return;
  setBusy(true);
  reset();
  slip.dataset.state = "asking";
  try {
    show(await demo.ask(question, see.hidden()));
  } catch (err) {
    slip.dataset.state = "idle";
    error.textContent = failure(err);
    error.hidden = false;
  } finally {
    setBusy(false);
  }
}

form.addEventListener("submit", (event) => {
  event.preventDefault();
  void ask(input.value.trim());
});

moreButton.addEventListener("click", () => {
  const open = moreStarters.hidden;
  moreStarters.hidden = !open;
  moreButton.setAttribute("aria-expanded", String(open));
  moreButton.textContent = open ? "Fewer questions" : "More questions";
});

function starterItem(question: string): HTMLElement {
  const button = h("button", { attrs: { type: "button" } }, question);
  button.addEventListener("click", () => {
    input.value = question;
    void ask(question);
  });
  return h("li", {}, button);
}

async function loadStarters(): Promise<void> {
  let questions: string[];
  try {
    questions = await demo.examples();
  } catch {
    // The page still works with a typed question.
    return;
  }
  if (!questions.length) return;
  // The refusal example stays in view: saying no is part of what the demo shows.
  const first = questions.slice(0, VISIBLE_STARTERS);
  if (questions.includes(REFUSAL_STARTER) && !first.includes(REFUSAL_STARTER)) first.push(REFUSAL_STARTER);
  const later = questions.filter((q) => !first.includes(q));
  (starters.querySelector("ul") as HTMLUListElement).append(...first.map(starterItem));
  (moreStarters.querySelector("ul") as HTMLUListElement).append(...later.map(starterItem));
  moreButton.hidden = later.length === 0;
  starters.hidden = false;
  setBusy(askButton.disabled);
}

// The first starter's recorded answer ships with the page, so a visitor sees a whole
// answered slip before asking anything, at no cost to the live-answer budget.
input.value = recorded.question;
show(recorded as unknown as Answer, true);
void loadStarters();
