import { expect, test, type Page } from "@playwright/test";
import fs from "node:fs";
import path from "node:path";
import { fileURLToPath } from "node:url";

const HERE = path.dirname(fileURLToPath(import.meta.url));
const FIXTURE = JSON.parse(fs.readFileSync(path.join(HERE, "fixtures", "demo-answers.json"), "utf-8")) as {
  examples: string[];
  answers: Record<string, Record<string, unknown>>;
};
const SOURCE = "https://github.com/crisnc100/askwell/blob/main/";

const SITES_FORM = {
  intent_type: "grouped_summary",
  entity: "customers",
  group_by: [{ field: "name" }],
  metrics: [{ agg: "count", related: "sites", alias: "sites" }],
};
const SITES_ATTEMPT = { answer: "{}", intent: SITES_FORM, parse_error: null, issues: [], provenance: null };

// Shaped as the API returns them (askwell/pipeline/service.py): a second try that answered
// carries the first try under first_pass; one that did not sits under second_pass.
const SECOND_PASS = {
  question: "How many sites does each customer have, counting those with none?",
  intent: SITES_FORM,
  validation: {
    ok: true,
    attempts: [SITES_ATTEMPT, SITES_ATTEMPT],
    fills: [
      { ok: true, attempts: [SITES_ATTEMPT] },
      { ok: true, attempts: [SITES_ATTEMPT] },
    ],
    first_pass: {
      ok: false,
      attempts: [
        {
          answer: "{}",
          intent: { intent_type: "grouped_summary", entity: "customers", metrics: [{ agg: "count", field: "site_count" }] },
          parse_error: null,
          issues: [{ code: "unknown_field", location: "metrics[0].field", message: "customers has no field site_count" }],
          provenance: null,
        },
        {
          answer: "{}",
          intent: { intent_type: "unanswerable", unanswerable_reason: "counting rows with none needs a form this try lacks" },
          parse_error: null,
          issues: [],
          provenance: null,
        },
      ],
    },
  },
  sql: "SELECT t0.name, count(t1.id) AS sites \nFROM customers AS t0 LEFT OUTER JOIN sites AS t1 ON t1.customer_id = t0.id GROUP BY t0.name",
  params: {},
  columns: ["name", "sites"],
  rows: [["Acme", 3], ["Birch", 0], ["Cobalt", 2], ["Dune", 1], ["Elm", 4], ["Fern", 2], ["Gale", 0]],
  truncated: false,
  tied_at_cutoff: false,
  refusal: null,
};

const DISAGREED = {
  question: "Which customers grew the most?",
  intent: null,
  validation: {
    ok: false,
    attempts: [
      {
        answer: "{}",
        intent: { intent_type: "unanswerable", unanswerable_reason: "grew is not defined for customers" },
        parse_error: null,
        issues: [],
        provenance: null,
      },
    ],
    second_pass: {
      ok: false,
      attempts: [SITES_ATTEMPT, SITES_ATTEMPT],
      fills: [
        { ok: true, attempts: [SITES_ATTEMPT] },
        { ok: true, attempts: [SITES_ATTEMPT] },
      ],
      disagreed: true,
    },
  },
  sql: null,
  params: null,
  columns: [],
  rows: [],
  truncated: false,
  refusal: "grew is not defined for customers",
};

const RETRIED = {
  ...FIXTURE.answers["How many invoices are still unpaid?"],
  question: "How many unpaid bills?",
  validation: {
    ok: true,
    attempts: [
      {
        answer: "{}",
        intent: { intent_type: "summary", entity: "bills", metrics: [{ agg: "count" }] },
        parse_error: null,
        issues: [{ code: "unknown_entity", location: "entity", message: "there is no table bills" }],
        provenance: null,
      },
      {
        answer: "{}",
        intent: {
          intent_type: "summary",
          entity: "invoices",
          metrics: [{ agg: "count" }],
          filters: [{ field: "status", op: "eq", value: "unpaid" }],
        },
        parse_error: null,
        issues: [],
        provenance: null,
      },
    ],
  },
};

const UNPAID_ATTEMPT = RETRIED.validation.attempts[1];

const UNREADABLE = {
  ...FIXTURE.answers["How many invoices are still unpaid?"],
  question: "Unpaid invoice count?",
  validation: {
    ok: true,
    attempts: [
      { answer: "not a form", intent: null, parse_error: "text did not validate: Field required", issues: [], provenance: null },
      UNPAID_ATTEMPT,
    ],
  },
};

const DATED = {
  trace_id: "3f2a9c1e-7b44-4d0e-9a51-0c6f1e2d8b77",
  question: "How many invoices for work orders were issued last month?",
  intent: {
    intent_type: "summary",
    entity: "invoices",
    metrics: [{ agg: "count", alias: "n" }],
    date_range: { field: "issued_at", relative: "last_month" },
  },
  validation: {
    ok: true,
    attempts: [
      {
        answer: "{}",
        intent: {
          intent_type: "summary",
          entity: "invoices",
          metrics: [{ agg: "count", alias: "n" }],
          date_range: { field: "issued_at", relative: "last_month" },
        },
        parse_error: null,
        issues: [],
        provenance: null,
      },
    ],
  },
  sql:
    "SELECT count(*) AS n \nFROM invoices AS t0 JOIN work_orders AS t1 ON t1.id = t0.work_order_id \nWHERE t0.issued_at >= %(param_1)s AND t0.issued_at < %(param_2)s",
  params: { param_1: "2026-11-01T00:00:00", param_2: "2026-12-01T00:00:00" },
  columns: ["n"],
  rows: [[42]],
  truncated: false,
  refusal: null,
};

const ISSUED = { ...UNPAID_ATTEMPT, intent: { intent_type: "summary", entity: "invoices", metrics: [{ agg: "count" }], date_range: { field: "issued_at", relative: "last_month" } } };
const PAID = { ...UNPAID_ATTEMPT, intent: { intent_type: "summary", entity: "invoices", metrics: [{ agg: "count" }], date_range: { field: "paid_at", relative: "last_month" } } };

// Shaped as service.py's two-fill first try returns rows that differ: no SQL of its own,
// the two readings as options.
const CLARIFIED = {
  question: "How many invoices last month?",
  intent: null,
  validation: {
    ok: true,
    attempts: [ISSUED, PAID],
    fills: [
      { ok: true, attempts: [ISSUED] },
      { ok: true, attempts: [PAID] },
    ],
    clarified: true,
  },
  sql: null,
  params: null,
  columns: [],
  rows: [],
  truncated: false,
  refusal: null,
  clarification: {
    prompt: "Two readings gave different answers. Which did you mean?",
    options: [
      { description: "Invoices issued last month", intent: ISSUED.intent, validation: { ok: true, attempts: [] }, sql: "SELECT 1", params: null, columns: ["n"], rows: [[12]], truncated: false },
      { description: "Invoices paid last month", intent: PAID.intent, validation: { ok: true, attempts: [] }, sql: "SELECT 1", params: null, columns: ["n"], rows: [[9]], truncated: false },
    ],
  },
};

// Two answers whose dates cannot all be tied to the relative range: a series of two
// periods, and a range beside a filter that brings its own date.
const DATED_SERIES = {
  ...DATED,
  question: "Per month this year, invoices issued next to invoices paid",
  intent: {
    ...DATED.intent,
    series: [
      { metric: { agg: "count" }, date_field: "issued_at", alias: "issued" },
      { metric: { agg: "count" }, date_field: "paid_at", alias: "paid" },
    ],
  },
  params: {
    param_1: "2026-01-01T00:00:00",
    param_2: "2027-01-01T00:00:00",
    param_3: "2026-01-01T00:00:00",
    param_4: "2027-01-01T00:00:00",
  },
};
const DATED_FILTER = {
  ...DATED,
  question: "Invoices issued last month that were due after New Year",
  intent: { ...DATED.intent, filters: [{ field: "due_at", op: "gt", value: "2026-01-01" }] },
  params: { param_1: "2026-11-01T00:00:00", param_2: "2026-12-01T00:00:00", param_3: "2026-01-01" },
};

const QUERY_FAILED_ANSWER = {
  ...FIXTURE.answers["How many invoices are still unpaid?"],
  question: "How many unpaid invoices, if the query fails?",
  sql: null,
  params: null,
  columns: [],
  rows: [],
  refusal: "the query failed",
};

const EXTRA: Record<string, unknown> = {
  [QUERY_FAILED_ANSWER.question as string]: QUERY_FAILED_ANSWER,
  [DATED_SERIES.question]: DATED_SERIES,
  [DATED_FILTER.question]: DATED_FILTER,
  [CLARIFIED.question]: CLARIFIED,
  [UNREADABLE.question as string]: UNREADABLE,
  [DATED.question]: DATED,
  [SECOND_PASS.question]: SECOND_PASS,
  [DISAGREED.question]: DISAGREED,
  [RETRIED.question as string]: RETRIED,
};

async function demo(page: Page): Promise<void> {
  await page.route("**/schemas/fieldservice/examples", (route) => route.fulfill({ json: FIXTURE.examples }));
  await page.route("**/ask", async (route) => {
    const { question } = route.request().postDataJSON() as { question: string };
    const answer = EXTRA[question] ?? FIXTURE.answers[question];
    await route.fulfill(answer ? { json: answer } : { status: 409, json: { detail: "no recorded model answer" } });
  });
  await page.goto("/");
  await expect(page.locator("#stamp")).toHaveClass(/is-down/, { timeout: 15_000 });
}

async function askAndOpen(page: Page, question: string): Promise<void> {
  await page.locator("#question").fill(question);
  await page.locator("#ask-button").click();
  await expect(page.locator(".step[data-step='rows']")).toHaveAttribute("data-filled", "true");
  await page.getByRole("button", { name: "See the flow in action" }).click();
  await page.getByRole("button", { name: "Show all" }).click();
}

const visibleSteps = (page: Page) => page.locator("#flow-steps > li:not([hidden])");
const titles = (page: Page) => page.locator("#flow-steps > li .flow-title");

test("the control opens a replay of the answer on the slip and plays its steps in order", async ({ page }) => {
  await demo(page);
  const open = page.getByRole("button", { name: "See the flow in action" });
  await expect(open).toHaveAttribute("aria-expanded", "false");
  await expect(page.locator("#flow")).toBeHidden();

  await open.click();
  await expect(open).toHaveAttribute("aria-expanded", "true");
  await expect(page.locator("#flow")).toBeVisible();
  await expect(page.locator("#flow-title")).toBeFocused();
  await expect(page.locator("#flow")).toContainText("A replay of what just happened");
  await expect(page.locator("#flow")).toContainText("The AI never sees the rows.");
  await expect(page.locator("#flow-of")).toContainText("How many invoices are still unpaid?");

  await expect(visibleSteps(page)).toHaveCount(1);
  await expect(visibleSteps(page).first()).toContainText("How many invoices are still unpaid?");
  await expect(page.getByRole("button", { name: "Pause" })).toBeVisible();
  await expect(visibleSteps(page)).toHaveCount(2, { timeout: 5_000 });
  await expect(visibleSteps(page).nth(1)).toHaveAttribute("data-lane", "code");
  await expect(visibleSteps(page).nth(1)).toHaveAttribute("aria-current", "step");
  await expect(visibleSteps(page)).toHaveCount(3, { timeout: 5_000 });
  await expect(page.locator("#flow-position")).toHaveText("Step 3 of 9");
  await expect(page.locator("#flow-announce")).toHaveText("Step 3 of 9: Code: Writes the AI's brief");
  await expect(visibleSteps(page)).toHaveCount(4, { timeout: 5_000 });
  await expect(visibleSteps(page).nth(3)).toHaveAttribute("data-lane", "ai");

  await expect(titles(page)).toHaveText([
    /^YouYou ask$/,
    /^CodeChecks the limits$/,
    /^CodeWrites the AI's brief$/,
    /^AIFills in the form$/,
    /^CodeReads the reply into the form$/,
    /^CodeChecks the form$/,
    /^CodeBuilds the SQL$/,
    /^CodeRuns it read-only$/,
    /^CodeHands you the answer$/,
  ]);
});

test("every value in the replay is read from the answer", async ({ page }) => {
  await demo(page);
  await page.getByRole("button", { name: "See the flow in action" }).click();
  await page.getByRole("button", { name: "Show all" }).click();
  const steps = page.locator("#flow-steps > li");
  // The answer carries no account of what this ask's brief held, so the replay gives none.
  await expect(steps.nth(2)).toContainText("The question, plus the names of the tables and columns it may use. No rows.");
  await steps.nth(2).locator("details.flow-more summary").click();
  await expect(steps.nth(2)).not.toContainText(/registry|tables, \d+ columns|never shown|users\.email/);
  await expect(steps.nth(3).locator(".form-lines")).toContainText("status = unpaid");
  await expect(steps.nth(4)).toContainText("Fits");
  await expect(steps.nth(5)).toContainText("Passed");
  await expect(steps.nth(6).locator(".flow-sql")).toContainText("FROM invoices");
  await expect(steps.nth(6).locator(".flow-sql")).toContainText("'unpaid'");
  await expect(steps.nth(7)).toContainText("1 row came back.");
  await expect(steps.nth(7).locator(".answer-rows td")).toHaveText(["161"]);
  await expect(steps.nth(7).locator(".flow-none")).toContainText("Rows sent to the AI: 0");
  await expect(steps.nth(8)).toContainText("Checked 161");
  await expect(steps.nth(8)).toContainText("The form and the SQL above show how it was made.");
  // The recorded answer shipped with the page carries no trace id: it was not logged here.
  await expect(steps.nth(8).locator(".flow-log")).toHaveCount(0);
  // Only the question spans both lanes; the answer is code's, in code's lane.
  await expect(steps.nth(0)).toHaveAttribute("data-lane", "you");
  await expect(steps.nth(8)).toHaveAttribute("data-lane", "code");
  await expect(steps.nth(8).locator(".flow-aside.lane-ai")).toHaveCount(1);
  const answerBox = await steps.nth(8).locator(".flow-card").boundingBox();
  const aiLane = await page.locator(".flow-lanes .lane-ai").boundingBox();
  expect(answerBox!.x + answerBox!.width).toBeLessThanOrEqual(aiLane!.x + 1);
  // What the AI did sits in its own lane, printed as carbon; code's steps sit beside it.
  await expect(steps.nth(3).locator(".flow-card")).toHaveClass(/lane-ai/);
  await expect(steps.nth(6).locator(".flow-card")).toHaveClass(/lane-code/);
});

test("pause holds the replay, next step steps it, show all ends it", async ({ page }) => {
  await demo(page);
  await page.getByRole("button", { name: "See the flow in action" }).click();
  await expect(visibleSteps(page)).toHaveCount(1);
  await page.getByRole("button", { name: "Pause" }).click();
  await expect(page.getByRole("button", { name: "Play" })).toBeVisible();
  await page.waitForTimeout(3_500);
  await expect(visibleSteps(page)).toHaveCount(1);

  await page.getByRole("button", { name: "Next step" }).click();
  await expect(visibleSteps(page)).toHaveCount(2);
  await expect(page.locator("#flow-position")).toHaveText("Step 2 of 9");
  await page.waitForTimeout(3_500);
  await expect(visibleSteps(page)).toHaveCount(2);

  await page.getByRole("button", { name: "Show all" }).click();
  await expect(visibleSteps(page)).toHaveCount(9);
  await expect(page.locator("#flow-position")).toHaveText("All 9 steps");
  await expect(page.getByRole("button", { name: "Next step" })).toBeDisabled();
  await expect(page.getByRole("button", { name: "Show all" })).toBeDisabled();

  await page.getByRole("button", { name: "Replay" }).click();
  await expect(visibleSteps(page)).toHaveCount(1);
  await expect(page.getByRole("button", { name: "Pause" })).toBeVisible();
});

test("the replay works from the keyboard", async ({ page }) => {
  await demo(page);
  const open = page.getByRole("button", { name: "See the flow in action" });
  await open.focus();
  await page.keyboard.press("Enter");
  await expect(page.locator("#flow-title")).toBeFocused();
  await page.keyboard.press("Tab");
  await expect(page.getByRole("button", { name: "Pause" })).toBeFocused();
  await page.keyboard.press("Enter");
  await page.keyboard.press("Tab");
  await page.keyboard.press("Tab");
  await expect(page.getByRole("button", { name: "Show all" })).toBeFocused();
  await page.keyboard.press("Enter");
  await expect(visibleSteps(page)).toHaveCount(9);
  await page.getByRole("button", { name: "Close" }).focus();
  await page.keyboard.press("Enter");
  await expect(page.locator("#flow")).toBeHidden();
  await expect(open).toBeFocused();
  await expect(open).toHaveAttribute("aria-expanded", "false");
});

test("with reduced motion every step is shown at once and nothing moves", async ({ page }) => {
  await page.emulateMedia({ reducedMotion: "reduce" });
  await demo(page);
  await page.getByRole("button", { name: "See the flow in action" }).click();
  await expect(visibleSteps(page)).toHaveCount(9);
  await expect(page.locator("#flow-position")).toHaveText("All 9 steps");
  const animations = await page
    .locator("#flow-steps > li > *")
    .evaluateAll((els) => els.map((el) => getComputedStyle(el).animationName));
  expect(new Set(animations)).toEqual(new Set(["none"]));
});

test("a refused ask replays its steps and stops without SQL or rows", async ({ page }) => {
  await demo(page);
  await askAndOpen(page, "Delete all void invoices.");
  await expect(titles(page)).toHaveText([
    /You ask$/,
    /Checks the limits$/,
    /Writes the AI's brief$/,
    /Fills in the form$/,
    /Reads the reply into the form$/,
    /Checks the form$/,
    /Says it can't answer$/,
  ]);
  const steps = page.locator("#flow-steps > li");
  await expect(steps.nth(3)).toContainText("Can't answer safely");
  await expect(steps.nth(5)).toContainText("Nothing to build");
  await expect(steps.nth(6)).toContainText("The request asks to delete data");
  await expect(steps.nth(6)).toContainText("No SQL was built and no query ran.");
  await expect(page.locator("#flow .flow-sql")).toHaveCount(0);
});

test("a retry shows the turned-down form, its reasons, and the form that passed", async ({ page }) => {
  await demo(page);
  await askAndOpen(page, "How many unpaid bills?");
  await expect(titles(page)).toHaveText([
    /You ask$/,
    /Checks the limits$/,
    /Writes the AI's brief$/,
    /Fills in the form$/,
    /Reads the reply into the form$/,
    /Checks the form$/,
    /Fills the form again$/,
    /Reads the reply into the form$/,
    /Checks the form$/,
    /Builds the SQL$/,
    /Runs it read-only$/,
    /Hands you the answer$/,
  ]);
  const steps = page.locator("#flow-steps > li");
  await expect(steps.nth(3).locator(".form-lines")).toContainText("bills");
  await expect(steps.nth(5)).toContainText("Turned down");
  await expect(steps.nth(5)).toContainText("there is no table bills");
  await expect(steps.nth(5)).toContainText("Sent back to the AI once");
  await expect(steps.nth(6).locator(".form-lines")).toContainText("status = unpaid");
  await expect(steps.nth(8)).toContainText("Passed");
});

test("a second-try ask replays both tries, both fills and their agreement", async ({ page }) => {
  await demo(page);
  await askAndOpen(page, SECOND_PASS.question);
  await expect(titles(page)).toHaveText([
    /You ask$/,
    /Checks the limits$/,
    /Writes the AI's brief$/,
    /Fills in the form$/,
    /Reads the reply into the form$/,
    /Checks the form$/,
    /Fills the form again$/,
    /Reads the reply into the form$/,
    /Checks the form$/,
    /Second try, with the full form$/,
    /Second try\. Fill 1: Fills in the form$/,
    /Second try\. Fill 1: Reads the reply into the form$/,
    /Second try\. Fill 1: Checks the form$/,
    /Second try\. Fill 2: Fills in the form$/,
    /Second try\. Fill 2: Reads the reply into the form$/,
    /Second try\. Fill 2: Checks the form$/,
    /Second try\. Compares the two fills$/,
    /Builds the SQL$/,
    /Runs it read-only$/,
    /Hands you the answer$/,
  ]);
  const steps = page.locator("#flow-steps > li");
  await expect(steps.nth(5)).toContainText("customers has no field site_count");
  await expect(steps.nth(8)).toContainText("Nothing to build");
  await expect(steps.nth(9)).toContainText("two fills side by side");
  await expect(steps.nth(10).locator(".flow-words")).toContainText("sites = for each row, the count of its sites, 0 when it has none");
  await expect(steps.nth(16)).toContainText("Agreed");
  await expect(steps.nth(16)).toContainText("Both fills returned the same rows.");
  await expect(steps.nth(18)).toContainText("7 rows came back.");
  await expect(steps.nth(18).locator(".answer-rows tbody tr")).toHaveCount(5);
  await expect(steps.nth(18)).toContainText("And 2 more rows.");
  await expect(steps.nth(19)).toContainText("7 rows");
});

test("a second try whose fills disagreed ends with the first try's reason", async ({ page }) => {
  await demo(page);
  await askAndOpen(page, DISAGREED.question);
  const steps = page.locator("#flow-steps > li");
  await expect(titles(page).last()).toHaveText(/Says it can't answer$/);
  const compare = steps.filter({ hasText: "Compares the two fills" });
  await expect(compare).toContainText("Differed");
  await expect(compare).toContainText("Code built and ran both fills' queries, and their rows differed.");
  await expect(compare).toContainText("So this try does not answer.");
  await expect(compare).not.toContainText("Agreed");
  await expect(steps.last()).toContainText("Grew is not defined for customers.");
  await expect(steps.last()).toContainText("The second try's two queries ran but their rows differed");
  await expect(steps.last()).not.toContainText("No SQL was built");
  await expect(steps.last()).toHaveAttribute("data-lane", "code");
  // The queries ran to be compared, so the map does not call them not reached.
  for (const id of ["sql", "run"]) {
    await expect(page.locator(`#flow-map .flow-map-node[data-node="${id}"]`)).not.toHaveClass(/is-unused/);
    await expect(page.locator(`#flow-map .flow-map-node[data-node="${id}"]`)).toHaveClass(/is-done/);
  }
});

test("first-try fills whose rows differ ask which reading was meant, never agreed", async ({ page }) => {
  await demo(page);
  await askAndOpen(page, CLARIFIED.question);
  const steps = page.locator("#flow-steps > li");
  const compare = steps.filter({ hasText: "Compares the two fills" });
  await expect(compare).toContainText("Differed");
  await expect(compare).toContainText("So it asks which reading you meant.");
  await expect(compare).not.toContainText("Agreed");
  await expect(titles(page).last()).toHaveText(/Asks which you meant$/);
  await expect(steps.last()).toContainText("Which one?");
  await expect(steps.last().locator(".flow-facts li")).toHaveText(["Invoices issued last month", "Invoices paid last month"]);
  await expect(steps.last()).not.toContainText("No SQL was built");
});

test("each step names the part that did it and links to its source", async ({ page }) => {
  await demo(page);
  await askAndOpen(page, SECOND_PASS.question);
  const parts = await page.locator("#flow-steps .flow-part").evaluateAll((els) =>
    els.map((el) => [el.textContent?.split(" · ")[0], el.querySelector("a")?.getAttribute("href")]),
  );
  const expected: Record<string, string> = {
    Limits: "askwell/workspace/limits.py",
    "Prompt builder": "askwell/pipeline/prompt.py",
    "Model call": "askwell/llm/gateway.py",
    "Form reader": "askwell/llm/gateway.py",
    Validator: "askwell/core/validate.py",
    "Second try": "askwell/pipeline/service.py",
    "Agreement check": "askwell/pipeline/service.py",
    "SQL builder": "askwell/core/sqlbuild.py",
    "Read-only runner": "askwell/core/executor.py",
    Answer: "askwell/pipeline/graph.py",
  };
  expect(new Set(parts.map(([name]) => name))).toEqual(new Set(Object.keys(expected)));
  for (const [name, href] of parts) expect(href).toBe(SOURCE + expected[name as string]);
  for (const file of new Set(Object.values(expected))) {
    expect(fs.existsSync(path.join(HERE, "..", "..", file)), file).toBe(true);
  }
});

test("a new ask closes the replay of the last one", async ({ page }) => {
  await demo(page);
  const open = page.getByRole("button", { name: "See the flow in action" });
  await open.click();
  await expect(page.locator("#flow")).toBeVisible();
  await page.locator("#question").fill("Delete all void invoices.");
  await page.locator("#ask-button").click();
  await expect(page.locator("#flow")).toBeHidden();
  await expect(page.locator(".step[data-step='rows']")).toHaveAttribute("data-filled", "true");
  await open.click();
  await expect(page.locator("#flow-of")).toContainText("Delete all void invoices.");
});

test("a failed ask leaves no control to replay", async ({ page }) => {
  await demo(page);
  await page.locator("#question").fill("A question with no recorded answer");
  await page.locator("#ask-button").click();
  await expect(page.locator("#slip-error")).toBeVisible();
  await expect(page.getByRole("button", { name: "See the flow in action" })).toBeHidden();
});

test("at 390 px the replay stacks into one lane and nothing scrolls sideways", async ({ page }) => {
  await page.setViewportSize({ width: 390, height: 844 });
  await demo(page);
  await askAndOpen(page, SECOND_PASS.question);
  await expect(page.locator(".flow-lanes")).toBeHidden();
  const overflow = await page.evaluate(() => document.documentElement.scrollWidth - document.documentElement.clientWidth);
  expect(overflow).toBe(0);
});

test("while playing, each new step is brought into view", async ({ page }) => {
  await page.setViewportSize({ width: 1280, height: 720 });
  await demo(page);
  await page.getByRole("button", { name: "See the flow in action" }).click();
  await expect(visibleSteps(page)).toHaveCount(5, { timeout: 15_000 });
  await expect(visibleSteps(page).last()).toBeInViewport({ timeout: 3_000 });
});

test("a visitor who scrolls during play is not pulled back", async ({ page }) => {
  await page.setViewportSize({ width: 1280, height: 720 });
  await demo(page);
  await page.getByRole("button", { name: "See the flow in action" }).click();
  await expect(visibleSteps(page)).toHaveCount(2, { timeout: 5_000 });
  // Let the page settle from following step 2 before the visitor scrolls.
  await page.waitForTimeout(1_000);
  await page.mouse.move(640, 400);
  await page.mouse.wheel(0, -400);
  // Back to the top of the page, as a visitor scrolling up to the slip would.
  await page.evaluate(() => window.scrollTo(0, 0));
  await expect(visibleSteps(page)).toHaveCount(4, { timeout: 8_000 });
  await page.waitForTimeout(800);
  expect(await page.evaluate(() => window.scrollY)).toBe(0);
  await expect(visibleSteps(page).last()).not.toBeInViewport();
});

test("with reduced motion a replay never scrolls the page", async ({ page }) => {
  await page.emulateMedia({ reducedMotion: "reduce" });
  await page.setViewportSize({ width: 1280, height: 720 });
  await demo(page);
  await page.getByRole("button", { name: "See the flow in action" }).click();
  const before = await page.evaluate(() => window.scrollY);
  await page.getByRole("button", { name: "Replay" }).click();
  await expect(visibleSteps(page)).toHaveCount(5, { timeout: 15_000 });
  await page.waitForTimeout(500);
  expect(await page.evaluate(() => window.scrollY)).toBe(before);
});

test("an answer that does not fit the form goes back to the AI without a check", async ({ page }) => {
  await demo(page);
  await askAndOpen(page, UNREADABLE.question as string);
  await expect(titles(page)).toHaveText([
    /You ask$/,
    /Checks the limits$/,
    /Writes the AI's brief$/,
    /Fills in the form$/,
    /Reads the reply into the form$/,
    /Fills the form again$/,
    /Reads the reply into the form$/,
    /Checks the form$/,
    /Builds the SQL$/,
    /Runs it read-only$/,
    /Hands you the answer$/,
  ]);
  const steps = page.locator("#flow-steps > li");
  await expect(steps.nth(4)).toContainText("Doesn't fit");
  await expect(steps.nth(4)).toContainText("text did not validate: Field required");
  await expect(steps.nth(4)).toContainText("Sent back to the AI once, with the reason.");
  await expect(steps.nth(6)).toContainText("Fits");
});

test("the deeper detail is folded and comes from the answer", async ({ page }) => {
  await demo(page);
  await askAndOpen(page, DATED.question);
  const steps = page.locator("#flow-steps > li");
  const sql = steps.nth(6);
  await expect(sql).toContainText("Dates worked out by code: “last month” became 2026-11-01 00:00:00 to 2026-12-01 00:00:00.");
  const fold = sql.locator("details.flow-more");
  await expect(fold).not.toHaveAttribute("open", "");
  await expect(fold.locator(".flow-facts").first()).toBeHidden();
  await fold.locator("summary").click();
  await expect(fold).toContainText("JOIN work_orders ON work_orders.id = invoices.work_order_id");
  await expect(fold).toContainText('param_1 = "2026-11-01T00:00:00"');

  const reader = steps.nth(4).locator("details.flow-more");
  await reader.locator("summary").click();
  await expect(reader.locator(".flow-json")).toContainText('"relative": "last_month"');

  await expect(steps.nth(8).locator(".flow-log")).toContainText("Logged as ask 3f2a9c1e");
  await expect(steps.nth(8).locator(".flow-log")).toContainText("Never the rows.");
  await expect(steps.nth(8).locator(".flow-log a")).toHaveAttribute("href", `${SOURCE}askwell/core/audit.py`);

  const limits = steps.nth(1).locator("details.flow-more");
  await limits.locator("summary").click();
  const hrefs = await limits.locator("a").evaluateAll((els) => els.map((el) => el.getAttribute("href")));
  expect(hrefs).toEqual(["askwell/workspace/limits.py", "askwell/llm/budget.py", "askwell/llm/daily.py"].map((f) => SOURCE + f));
  for (const file of ["askwell/llm/budget.py", "askwell/llm/daily.py", "askwell/core/audit.py"]) {
    expect(fs.existsSync(path.join(HERE, "..", "..", file)), file).toBe(true);
  }
});

const mapNode = (page: Page, id: string) => page.locator(`#flow-map .flow-map-node[data-node="${id}"]`);

test("the map shows every part, lights the one at work, and marks what this ask skipped", async ({ page }) => {
  await demo(page);
  await page.getByRole("button", { name: "See the flow in action" }).click();
  await expect(page.locator("#flow-map .flow-map-node")).toHaveText([
    /Checks the limits/, /Writes the AI's brief/, /Fills in the form/, /Reads the reply/, /Checks the form/,
    /Second try/, /Builds the SQL/, /Runs it read-only/, /Answers, logs it/,
  ]);
  await expect(mapNode(page, "model")).toHaveClass(/is-ai/);
  await expect(mapNode(page, "second")).toHaveClass(/is-unused/);
  await expect(mapNode(page, "second")).toContainText("not needed");

  await page.getByRole("button", { name: "Pause" }).click();
  await page.getByRole("button", { name: "Next step" }).click();
  await page.getByRole("button", { name: "Next step" }).click();
  await page.getByRole("button", { name: "Next step" }).click();
  await expect(page.locator("#flow-position")).toHaveText("Step 4 of 9");
  await expect(page.locator("#flow-map .is-live")).toHaveCount(1);
  await expect(mapNode(page, "model")).toHaveClass(/is-live/);
  await expect(mapNode(page, "model")).toHaveAttribute("aria-current", "step");
  await expect(mapNode(page, "limits")).toHaveClass(/is-done/);
  await expect(mapNode(page, "brief")).toHaveClass(/is-done/);
  await expect(mapNode(page, "check")).not.toHaveClass(/is-done|is-live/);
  await expect(page.locator("#flow-now")).toHaveText("Now: Fills in the form (AI)");

  await page.getByRole("button", { name: "Show all" }).click();
  await expect(page.locator("#flow-map .is-live")).toHaveCount(0);
  await expect(page.locator("#flow-map .is-done")).toHaveCount(8);
});

test("on a refusal the map marks the SQL and the run as not reached", async ({ page }) => {
  await demo(page);
  await askAndOpen(page, "Delete all void invoices.");
  for (const id of ["sql", "run"]) {
    await expect(mapNode(page, id)).toHaveClass(/is-unused/);
    await expect(mapNode(page, id)).toContainText("not reached");
  }
  await expect(mapNode(page, "answer")).toHaveClass(/is-done/);
});

test("on a second-try ask the map lights the second try", async ({ page }) => {
  await demo(page);
  await askAndOpen(page, SECOND_PASS.question);
  await expect(mapNode(page, "second")).not.toHaveClass(/is-unused/);
  await expect(mapNode(page, "second")).toHaveClass(/is-done/);
});

test("on a tall wide screen the map stays in view while the steps play below", async ({ page }) => {
  await page.setViewportSize({ width: 1366, height: 900 });
  await demo(page);
  await page.getByRole("button", { name: "See the flow in action" }).click();
  await expect(visibleSteps(page)).toHaveCount(7, { timeout: 20_000 });
  await expect(page.locator("#flow-map .is-live")).toBeInViewport();
  await expect(visibleSteps(page).last()).toBeInViewport({ timeout: 3_000 });
  await expect(page.locator("#flow-now")).toBeHidden();
});

test("next step brings the step it shows into view", async ({ page }) => {
  await page.setViewportSize({ width: 1280, height: 720 });
  await demo(page);
  await page.getByRole("button", { name: "See the flow in action" }).click();
  await page.getByRole("button", { name: "Pause" }).click();
  for (let i = 0; i < 6; i++) await page.getByRole("button", { name: "Next step" }).click();
  await expect(visibleSteps(page)).toHaveCount(7);
  await expect(visibleSteps(page).last()).toBeInViewport({ timeout: 3_000 });
});

test("with reduced motion next step never scrolls the page", async ({ page }) => {
  await page.emulateMedia({ reducedMotion: "reduce" });
  await page.setViewportSize({ width: 1280, height: 720 });
  await demo(page);
  await page.getByRole("button", { name: "See the flow in action" }).click();
  await page.getByRole("button", { name: "Replay" }).click();
  await page.getByRole("button", { name: "Pause" }).click();
  const before = await page.evaluate(() => window.scrollY);
  for (let i = 0; i < 6; i++) await page.getByRole("button", { name: "Next step" }).click();
  await expect(visibleSteps(page)).toHaveCount(7);
  await page.waitForTimeout(500);
  expect(await page.evaluate(() => window.scrollY)).toBe(before);
});

test("resolved dates are shown only when they can be tied to the relative range", async ({ page }) => {
  await demo(page);
  for (const question of [DATED_SERIES.question, DATED_FILTER.question]) {
    await askAndOpen(page, question);
    await expect(page.locator("#flow-of")).toContainText(question);
    await expect(page.locator("#flow-steps")).toContainText("Builds the SQL");
    await expect(page.locator("#flow-steps")).not.toContainText("Dates worked out by code");
  }
});

test("scrolling by keyboard from a replay button or a source link stops the following", async ({ page }) => {
  await page.setViewportSize({ width: 1280, height: 720 });
  await demo(page);
  await page.getByRole("button", { name: "See the flow in action" }).click();
  await expect(visibleSteps(page)).toHaveCount(2, { timeout: 5_000 });
  await page.waitForTimeout(1_000);
  await page.getByRole("button", { name: "Pause" }).focus();
  await page.keyboard.press("Home");
  await expect.poll(() => page.evaluate(() => window.scrollY)).toBe(0);
  await expect(visibleSteps(page)).toHaveCount(4, { timeout: 8_000 });
  await page.waitForTimeout(800);
  expect(await page.evaluate(() => window.scrollY)).toBe(0);

  await page.getByRole("button", { name: "Pause" }).click();
  await page.getByRole("button", { name: "Show all" }).click();
  await page.getByRole("button", { name: "Replay" }).click();
  await expect(visibleSteps(page)).toHaveCount(2, { timeout: 5_000 });
  await page.waitForTimeout(1_000);
  await page.locator("#flow-steps .flow-part a").first().focus();
  await page.keyboard.press("Home");
  await expect.poll(() => page.evaluate(() => window.scrollY)).toBe(0);
  await expect(visibleSteps(page)).toHaveCount(4, { timeout: 8_000 });
  await page.waitForTimeout(800);
  expect(await page.evaluate(() => window.scrollY)).toBe(0);
});

test("a query that failed marks the SQL builder and the runner as used", async ({ page }) => {
  await demo(page);
  await askAndOpen(page, QUERY_FAILED_ANSWER.question as string);
  await expect(page.locator("#flow-steps > li").last()).toContainText("The form passed, but its query failed");
  for (const id of ["sql", "run"]) {
    const node = page.locator(`#flow-map .flow-map-node[data-node="${id}"]`);
    await expect(node).not.toHaveClass(/is-unused/);
    await expect(node).not.toContainText("not reached");
    await expect(node).toHaveClass(/is-done/);
  }
});
