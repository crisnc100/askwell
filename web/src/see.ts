import "./see.css";
import { append, clear, h } from "./dom";
import schema from "./demo-schema.json";
import locked from "./demo-locked.json";

// The visitor's choice of what the AI may see on the demo database. It lives in this
// browser only and goes with each ask; the server checks every name again
// (askwell/core/hiding.py) and builds that ask's brief without them.

const STORE = "askwell.see";
const LOCKED: Record<string, string[]> = locked;

const offTables = new Set<string>();
const offFields = new Set<string>();

const switchable = (table: (typeof schema)[number]) =>
  table.shown.filter((field) => !(LOCKED[table.table] ?? []).includes(field));

// What goes with an ask, in the schema's order: a table switched off stands for all of
// its fields, so its fields are not listed again.
export function hiddenNames(): string[] {
  const names: string[] = [];
  for (const table of schema) {
    if (offTables.has(table.table)) names.push(table.table);
    else for (const field of switchable(table)) if (offFields.has(`${table.table}.${field}`)) names.push(`${table.table}.${field}`);
  }
  return names;
}

function load(): void {
  let saved: unknown = null;
  try {
    saved = JSON.parse(localStorage.getItem(STORE) ?? "null");
  } catch {
    return;
  }
  if (!Array.isArray(saved)) return;
  for (const name of saved) {
    if (typeof name !== "string") continue;
    const [tableName, field] = name.split(".");
    const table = schema.find((t) => t.table === tableName);
    if (!table) continue;
    if (field === undefined) offTables.add(tableName);
    else if (switchable(table).includes(field)) offFields.add(name);
  }
}

function save(): void {
  try {
    localStorage.setItem(STORE, JSON.stringify(hiddenNames()));
  } catch {
    // Without storage the choice still holds until the page is closed.
  }
}

function lock(): SVGSVGElement {
  const ns = "http://www.w3.org/2000/svg";
  const svg = document.createElementNS(ns, "svg");
  svg.setAttribute("viewBox", "0 0 12 14");
  svg.setAttribute("width", "10");
  svg.setAttribute("height", "12");
  svg.setAttribute("aria-hidden", "true");
  svg.setAttribute("class", "see-lock");
  const shackle = document.createElementNS(ns, "path");
  shackle.setAttribute("d", "M3 6.5V4.2a3 3 0 0 1 6 0v2.3");
  const body = document.createElementNS(ns, "rect");
  for (const [k, v] of Object.entries({ x: "1", y: "6.5", width: "10", height: "6.5" })) body.setAttribute(k, v);
  svg.append(shackle, body);
  return svg;
}

export interface See {
  hidden(): string[];
  open(): void;
  close(toQuestion?: boolean): void;
  readonly isOpen: boolean;
}

export function mountSee(
  root: HTMLElement,
  summary: HTMLElement,
  onChange: () => void,
  onClose: (toQuestion: boolean) => void,
): See {
  const tables = root.querySelector<HTMLElement>("#see-tables")!;
  const tally = root.querySelector<HTMLElement>("#see-tally")!;
  const reset = root.querySelector<HTMLButtonElement>("#see-reset")!;
  const announce = root.querySelector<HTMLElement>("#see-announce")!;
  const title = root.querySelector<HTMLElement>("#see-title")!;
  load();

  const fieldTotal = schema.reduce((n, t) => n + switchable(t).length, 0);

  function counts(): { tablesOn: number; fieldsOff: number } {
    let fieldsOff = 0;
    for (const table of schema) {
      if (offTables.has(table.table)) fieldsOff += switchable(table).length;
      else fieldsOff += switchable(table).filter((f) => offFields.has(`${table.table}.${f}`)).length;
    }
    return { tablesOn: schema.length - offTables.size, fieldsOff };
  }

  function words(): string {
    const { tablesOn, fieldsOff } = counts();
    if (!offTables.size && !fieldsOff) return "Everything is switched on.";
    return `The AI is shown ${tablesOn} of ${schema.length} tables and ${fieldTotal - fieldsOff} of ${fieldTotal} fields you can switch.`;
  }

  function fieldItem(table: string, field: string, tableOff: boolean): HTMLElement {
    const key = `${table}.${field}`;
    const isLocked = (LOCKED[table] ?? []).includes(field);
    const off = tableOff || offFields.has(key);
    const state = off ? "off" : isLocked ? "locked" : "on";
    const cell = h(
      "span",
      { class: "see-cell" },
      state === "off" ? "hidden" : isLocked ? lock() : null,
      state === "locked" ? h("span", { class: "visually-hidden" }, "locked") : null,
    );
    const name = h("span", { class: "cname" }, field);
    if (isLocked || tableOff) {
      return h("li", { class: `see-field is-${state}`, attrs: { "data-field": key } }, name, cell);
    }
    const button = h(
      "button",
      {
        class: "see-switch",
        attrs: { type: "button", role: "switch", "aria-checked": String(!off), "aria-label": `${key}, shown to the AI` },
        on: {
          click: () => {
            if (offFields.has(key)) offFields.delete(key);
            else offFields.add(key);
            changed(`${key} ${offFields.has(key) ? "switched off" : "switched on"}.`, key);
          },
        },
      },
      name,
      cell,
    );
    return h("li", { class: `see-field is-${state}`, attrs: { "data-field": key } }, button);
  }

  function tableBlock(table: (typeof schema)[number]): HTMLElement {
    const off = offTables.has(table.table);
    const all = switchable(table);
    const allFieldsOff = !off && all.length > 0 && all.every((f) => offFields.has(`${table.table}.${f}`));
    const toggle = h(
      "button",
      {
        class: "see-table-switch",
        attrs: { type: "button", role: "switch", "aria-checked": String(!off), "aria-label": `Table ${table.table}, shown to the AI` },
        on: {
          click: () => {
            if (offTables.has(table.table)) offTables.delete(table.table);
            else offTables.add(table.table);
            changed(`Table ${table.table} ${offTables.has(table.table) ? "switched off, with every link to it" : "switched on"}.`, table.table);
          },
        },
      },
      h("span", { class: "see-track", attrs: { "aria-hidden": "true" } }, h("span", { class: "see-knob" })),
      h("span", { class: "see-state" }, off ? "Off" : "On"),
    );
    return h(
      "section",
      { class: `see-table${off ? " is-off" : ""}`, attrs: { "data-table": table.table, "aria-label": `Table ${table.table}` } },
      h("div", { class: "see-table-head" }, h("h3", { class: "ctable-name" }, table.table), toggle),
      h(
        "ul",
        { class: "see-fields", attrs: { "aria-label": `${table.table} fields` } },
        ...table.shown.map((field) => fieldItem(table.table, field, off)),
        ...table.hidden.map((field) =>
          h(
            "li",
            { class: "see-field is-never", attrs: { "data-field": `${table.table}.${field}` } },
            h("span", { class: "cname" }, field),
            h("span", { class: "see-cell" }, "never shown"),
          ),
        ),
      ),
      off
        ? h("p", { class: "see-note" }, "Not shown, and every link to it goes too.")
        : allFieldsOff
          ? h("p", { class: "see-note is-count" }, "Every field is off, but the table is on: it can still count its rows.")
          : null,
    );
  }

  function draw(focusKey?: string): void {
    clear(tables);
    append(tables, ...schema.map(tableBlock));
    tally.textContent = words();
    const changedAny = offTables.size > 0 || offFields.size > 0;
    reset.disabled = !changedAny;
    summary.textContent = changedAny ? words() : "";
    summary.hidden = !changedAny;
    if (focusKey !== undefined) {
      const target = focusKey.includes(".")
        ? tables.querySelector<HTMLElement>(`[data-field="${focusKey}"] button`)
        : tables.querySelector<HTMLElement>(`[data-table="${focusKey}"] .see-table-switch`);
      target?.focus();
    }
  }

  function changed(message: string, focusKey?: string): void {
    save();
    draw(focusKey);
    announce.textContent = `${message} ${words()}`;
    onChange();
  }

  reset.addEventListener("click", () => {
    offTables.clear();
    offFields.clear();
    changed("Everything switched back on.");
    title.focus();
  });
  root.querySelector<HTMLButtonElement>("#see-close")!.addEventListener("click", () => api.close());
  root.querySelector<HTMLButtonElement>("#see-done")!.addEventListener("click", () => api.close(true));

  draw();

  const api: See = {
    hidden: hiddenNames,
    get isOpen() {
      return !root.hidden;
    },
    open() {
      root.hidden = false;
      root.scrollIntoView({ block: "start", behavior: matchMedia("(prefers-reduced-motion: reduce)").matches ? "auto" : "smooth" });
      title.focus({ preventScroll: true });
    },
    close(toQuestion = false) {
      if (root.hidden) return;
      root.hidden = true;
      onClose(toQuestion);
    },
  };
  return api;
}
