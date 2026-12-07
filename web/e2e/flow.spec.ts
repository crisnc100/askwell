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

const EXTRA: Record<string, unknown> = {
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
  await expect(visibleSteps(page).nth(1)).toHaveAttribute("data-lane", "ai");
  await expect(visibleSteps(page).nth(1)).toHaveAttribute("aria-current", "step");
  await expect(visibleSteps(page)).toHaveCount(3, { timeout: 5_000 });
  await expect(visibleSteps(page).nth(2)).toHaveAttribute("data-lane", "code");
  await expect(page.locator("#flow-position")).toHaveText("Step 3 of 6");
  await expect(page.locator("#flow-announce")).toHaveText(/Step 3 of 6: Code: Checks the form/);

  await expect(titles(page)).toHaveText([
    /^YouYou ask$/,
    /^AIReads the question and fills the form$/,
    /^CodeChecks the form against the registry$/,
    /^CodeBuilds the SQL from the form$/,
    /^CodeRuns the query, read-only$/,
    /^CodeHands you the answer$/,
  ]);
});

test("every value in the replay is read from the answer", async ({ page }) => {
  await demo(page);
  await page.getByRole("button", { name: "See the flow in action" }).click();
  await page.getByRole("button", { name: "Show all" }).click();
  const steps = page.locator("#flow-steps > li");
  await expect(steps.nth(1).locator(".form-lines")).toContainText("status = unpaid");
  await expect(steps.nth(2)).toContainText("Passed");
  await expect(steps.nth(3).locator(".flow-sql")).toContainText("FROM invoices");
  await expect(steps.nth(3).locator(".flow-sql")).toContainText("'unpaid'");
  await expect(steps.nth(4)).toContainText("1 row came back.");
  await expect(steps.nth(4).locator(".answer-rows td")).toHaveText(["161"]);
  await expect(steps.nth(4).locator(".flow-none")).toContainText("Rows sent to the AI: 0");
  await expect(steps.nth(5)).toContainText("Checked 161");
  await expect(steps.nth(5)).toContainText("The form and the SQL above show how it was made.");
  // Only the question spans both lanes; the answer is code's, in code's lane.
  await expect(steps.nth(0)).toHaveAttribute("data-lane", "you");
  await expect(steps.nth(5)).toHaveAttribute("data-lane", "code");
  await expect(steps.nth(5).locator(".flow-aside.lane-ai")).toHaveCount(1);
  const answerBox = await steps.nth(5).locator(".flow-card").boundingBox();
  const aiLane = await page.locator(".flow-lanes .lane-ai").boundingBox();
  expect(answerBox!.x + answerBox!.width).toBeLessThanOrEqual(aiLane!.x + 1);
  // What the AI did sits in its own lane, printed as carbon; code's steps sit beside it.
  await expect(steps.nth(1).locator(".flow-card")).toHaveClass(/lane-ai/);
  await expect(steps.nth(3).locator(".flow-card")).toHaveClass(/lane-code/);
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
  await expect(page.locator("#flow-position")).toHaveText("Step 2 of 6");
  await page.waitForTimeout(3_500);
  await expect(visibleSteps(page)).toHaveCount(2);

  await page.getByRole("button", { name: "Show all" }).click();
  await expect(visibleSteps(page)).toHaveCount(6);
  await expect(page.locator("#flow-position")).toHaveText("All 6 steps");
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
  await expect(visibleSteps(page)).toHaveCount(6);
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
  await expect(visibleSteps(page)).toHaveCount(6);
  await expect(page.locator("#flow-position")).toHaveText("All 6 steps");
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
    /Reads the question and fills the form$/,
    /Checks the form against the registry$/,
    /Says it can't answer$/,
  ]);
  const steps = page.locator("#flow-steps > li");
  await expect(steps.nth(1)).toContainText("Can't answer safely");
  await expect(steps.nth(2)).toContainText("Nothing to build");
  await expect(steps.nth(3)).toContainText("The request asks to delete data");
  await expect(steps.nth(3)).toContainText("No SQL was built and no query ran.");
  await expect(page.locator("#flow .flow-sql")).toHaveCount(0);
});

test("a retry shows the turned-down form, its reasons, and the form that passed", async ({ page }) => {
  await demo(page);
  await askAndOpen(page, "How many unpaid bills?");
  await expect(titles(page)).toHaveText([
    /You ask$/,
    /Reads the question and fills the form$/,
    /Checks the form against the registry$/,
    /Fills the form again$/,
    /Checks the form against the registry$/,
    /Builds the SQL from the form$/,
    /Runs the query, read-only$/,
    /Hands you the answer$/,
  ]);
  const steps = page.locator("#flow-steps > li");
  await expect(steps.nth(1).locator(".form-lines")).toContainText("bills");
  await expect(steps.nth(2)).toContainText("Turned down");
  await expect(steps.nth(2)).toContainText("there is no table bills");
  await expect(steps.nth(2)).toContainText("Sent back to the AI once");
  await expect(steps.nth(3).locator(".form-lines")).toContainText("status = unpaid");
  await expect(steps.nth(4)).toContainText("Passed");
});

test("a second-try ask replays both tries, both fills and their agreement", async ({ page }) => {
  await demo(page);
  await askAndOpen(page, SECOND_PASS.question);
  await expect(titles(page)).toHaveText([
    /You ask$/,
    /Reads the question and fills the form$/,
    /Checks the form against the registry$/,
    /Fills the form again$/,
    /Checks the form against the registry$/,
    /Tries once more, with the full form$/,
    /Second try\. Fill 1: Reads the question and fills the form$/,
    /Second try\. Fill 1: Checks the form against the registry$/,
    /Second try\. Fill 2: Reads the question and fills the form$/,
    /Second try\. Fill 2: Checks the form against the registry$/,
    /Second try\. Compares the two fills$/,
    /Builds the SQL from the form$/,
    /Runs the query, read-only$/,
    /Hands you the answer$/,
  ]);
  const steps = page.locator("#flow-steps > li");
  await expect(steps.nth(2)).toContainText("customers has no field site_count");
  await expect(steps.nth(4)).toContainText("Nothing to build");
  await expect(steps.nth(5)).toContainText("two fills side by side");
  await expect(steps.nth(6).locator(".flow-words")).toContainText("sites = for each row, the count of its sites, 0 when it has none");
  await expect(steps.nth(10)).toContainText("Agreed");
  await expect(steps.nth(10)).toContainText("Both fills returned the same rows.");
  await expect(steps.nth(12)).toContainText("7 rows came back.");
  await expect(steps.nth(12).locator(".answer-rows tbody tr")).toHaveCount(5);
  await expect(steps.nth(12)).toContainText("And 2 more rows.");
  await expect(steps.nth(13)).toContainText("7 rows");
});

test("a second try whose fills disagreed ends with the first try's reason", async ({ page }) => {
  await demo(page);
  await askAndOpen(page, DISAGREED.question);
  const steps = page.locator("#flow-steps > li");
  await expect(titles(page).last()).toHaveText(/Says it can't answer$/);
  await expect(page.locator("#flow-steps")).toContainText("Disagreed");
  await expect(page.locator("#flow-steps")).toContainText("The two fills returned different rows");
  await expect(steps.last()).toContainText("Grew is not defined for customers.");
  await expect(steps.last()).toHaveAttribute("data-lane", "code");
  await expect(page.locator("#flow .flow-sql")).toHaveCount(0);
});

test("each step names the part that did it and links to its source", async ({ page }) => {
  await demo(page);
  await askAndOpen(page, SECOND_PASS.question);
  const parts = await page.locator("#flow-steps .flow-part").evaluateAll((els) =>
    els.map((el) => [el.textContent?.split(" · ")[0], el.querySelector("a")?.getAttribute("href")]),
  );
  const expected: Record<string, string> = {
    "Model call": "askwell/llm/gateway.py",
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
