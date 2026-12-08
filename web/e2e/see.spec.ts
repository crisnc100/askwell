import { expect, test, type Page } from "@playwright/test";
import fs from "node:fs";
import path from "node:path";
import { fileURLToPath } from "node:url";

const HERE = path.dirname(fileURLToPath(import.meta.url));
const FIXTURE = JSON.parse(fs.readFileSync(path.join(HERE, "fixtures", "demo-answers.json"), "utf-8")) as {
  examples: string[];
  answers: Record<string, Record<string, unknown>>;
};
const UNPAID = FIXTURE.answers["How many invoices are still unpaid?"];

// Shaped as /ask returns an ask with something switched off: the check refused the form
// that named the hidden field, and the server echoes what it kept back.
const REFUSED = {
  ...UNPAID,
  intent: null,
  validation: {
    ok: false,
    attempts: [
      {
        answer: "{}",
        intent: { intent_type: "summary", entity: "invoices", metrics: [{ agg: "count" }], filters: [{ field: "status", op: "eq", value: "unpaid" }] },
        parse_error: null,
        issues: [{ code: "hidden_field", location: "filters[0].field", message: "invoices.status is hidden" }],
        provenance: null,
      },
    ],
  },
  sql: null,
  params: null,
  columns: [],
  rows: [],
  refusal: "the question needs invoices.status, which is not available",
  hidden: ["parts", "invoices.status"],
};

async function demo(page: Page, bodies: unknown[] = []): Promise<void> {
  await page.route("**/schemas/fieldservice/examples", (route) => route.fulfill({ json: FIXTURE.examples }));
  await page.route("**/ask", async (route) => {
    const body = route.request().postDataJSON() as { question: string; hidden?: string[] };
    bodies.push(body);
    await route.fulfill({ json: body.hidden ? { ...REFUSED, question: body.question } : { ...UNPAID, question: body.question } });
  });
  await page.goto("/");
  await expect(page.locator("#slip")).toHaveAttribute("data-state", "answered");
}

const fieldSwitch = (page: Page, key: string) => page.locator(`[data-field="${key}"] button[role="switch"]`);
const tableSwitch = (page: Page, table: string) => page.locator(`#see [data-table="${table}"] .see-table-switch`);

test("the panel lists every table and field, with keys and links locked", async ({ page }) => {
  await demo(page);
  const open = page.getByRole("button", { name: "What the AI can see" });
  await expect(page.locator("#see")).toBeHidden();
  await open.click();
  await expect(open).toHaveAttribute("aria-expanded", "true");
  await expect(page.locator("#see-title")).toBeFocused();
  await expect(page.locator("#see .see-table")).toHaveCount(8);
  await expect(page.locator("#see-tally")).toHaveText("Everything is switched on.");
  await expect(page.locator("#see-reset")).toBeDisabled();
  await expect(page.locator("#see")).toContainText("used by code to connect tables");
  // 14 key and link fields: no switch of their own.
  await expect(page.locator("#see .see-field.is-locked")).toHaveCount(14);
  await expect(page.locator("#see .see-field.is-locked button")).toHaveCount(0);
  await expect(page.locator('[data-field="work_orders.site_id"]')).toHaveClass(/is-locked/);
  await expect(fieldSwitch(page, "work_orders.site_id")).toHaveCount(0);
  await expect(page.locator("#see .see-field.is-never")).toHaveCount(2);
  await expect(page.locator('[data-field="users.email"]')).toContainText("never shown");
  await expect(page.locator("#see button[role='switch'][aria-checked='true']")).toHaveCount(8 + 37);
});

test("switching off and on changes what is sent, and a table goes with all its fields", async ({ page }) => {
  const bodies: { question: string; hidden?: string[] }[] = [];
  await demo(page, bodies);
  await page.getByRole("button", { name: "What the AI can see" }).click();

  await fieldSwitch(page, "invoices.status").click();
  await expect(fieldSwitch(page, "invoices.status")).toHaveAttribute("aria-checked", "false");
  await expect(fieldSwitch(page, "invoices.status")).toBeFocused();
  await expect(page.locator('[data-field="invoices.status"]')).toContainText("hidden");
  await tableSwitch(page, "parts").click();
  await expect(tableSwitch(page, "parts")).toHaveAttribute("aria-checked", "false");
  await expect(page.locator('#see [data-table="parts"] .see-field.is-off')).toHaveCount(6);
  await expect(page.locator('#see [data-table="parts"] .see-fields button')).toHaveCount(0);
  await expect(page.locator('#see [data-table="parts"]')).toContainText("every link to it goes too");
  await expect(page.locator("#see-tally")).toHaveText("The AI is shown 7 of 8 tables and 31 of 37 fields you can switch.");
  await expect(page.locator("#see-summary")).toBeVisible();

  await page.getByRole("button", { name: "Ask with this choice" }).click();
  await expect(page.locator("#see")).toBeHidden();
  await expect(page.locator("#question")).toBeFocused();
  await page.locator("#ask-button").click();
  await expect(page.locator("#slip")).toHaveAttribute("data-state", "answered");
  expect(bodies.at(-1)).toEqual({ schema_id: "fieldservice", question: "How many invoices are still unpaid?", hidden: ["invoices.status", "parts"] });
  await expect(page.locator("#check-text")).toContainText("Not answered");
  await expect(page.locator("#carbon-hidden")).toContainText("parts");
  await expect(page.locator("#carbon-hidden")).toContainText("invoices.status");
  await expect(page.locator("#carbon-hidden .ctable-name")).toHaveText("Not shown");

  await page.getByRole("button", { name: "What the AI can see" }).click();
  await page.getByRole("button", { name: "Switch everything on" }).click();
  await expect(page.locator("#see-tally")).toHaveText("Everything is switched on.");
  await page.getByRole("button", { name: "Close" }).last().click();
  await page.locator("#ask-button").click();
  await expect(page.locator("#check-text")).toContainText("Passed");
  // With everything on, the ask is sent exactly as before the panel existed.
  expect(bodies.at(-1)).toEqual({ schema_id: "fieldservice", question: "How many invoices are still unpaid?" });
});

test("a table on with every field off says it can still count rows", async ({ page }) => {
  await demo(page);
  await page.getByRole("button", { name: "What the AI can see" }).click();
  for (const field of ["sku", "name", "category", "unit_cost", "unit_price"]) await fieldSwitch(page, `parts.${field}`).click();
  await expect(page.locator('#see [data-table="parts"]')).toContainText("it can still count its rows");
  await expect(tableSwitch(page, "parts")).toHaveAttribute("aria-checked", "true");
});

test("the recorded answer is marked as not matching once a switch is off", async ({ page }) => {
  await demo(page);
  await expect(page.locator("#slip-stale")).toBeHidden();
  await page.getByRole("button", { name: "What the AI can see" }).click();
  await fieldSwitch(page, "customers.region").click();
  await expect(page.locator("#slip-stale")).toBeVisible();
  await expect(page.locator("#slip-stale")).toContainText("recorded answer was made with everything switched on");
  await expect(page.locator("#slip")).toHaveAttribute("data-stale", "true");
  await fieldSwitch(page, "customers.region").click();
  await expect(page.locator("#slip-stale")).toBeHidden();
  await expect(page.locator("#slip")).toHaveAttribute("data-stale", "false");
});

test("the choice stays in this browser across a reload", async ({ page }) => {
  await demo(page);
  await page.getByRole("button", { name: "What the AI can see" }).click();
  await tableSwitch(page, "sites").click();
  await page.reload();
  await expect(page.locator("#slip")).toHaveAttribute("data-state", "answered");
  await expect(page.locator("#see-summary")).toContainText("7 of 8 tables");
  await expect(page.locator("#slip-stale")).toBeVisible();
});

test("the replay says what the server kept from the AI, only when the answer says so", async ({ page }) => {
  await demo(page);
  await page.getByRole("button", { name: "See the flow in action" }).click();
  await page.getByRole("button", { name: "Show all" }).click();
  await expect(page.locator("#flow-steps")).not.toContainText("The AI was not shown");

  await page.getByRole("button", { name: "What the AI can see" }).click();
  await fieldSwitch(page, "invoices.status").click();
  await page.getByRole("button", { name: "Ask with this choice" }).click();
  await page.locator("#ask-button").click();
  await expect(page.locator(".step[data-step='rows']")).toHaveAttribute("data-filled", "true");
  await page.getByRole("button", { name: "See the flow in action" }).click();
  await page.getByRole("button", { name: "Show all" }).click();
  // The echo lists parts too: the replay shows the server's list, not the panel's.
  await expect(page.locator("#flow-steps > li").nth(2)).toContainText("The AI was not shown: parts, invoices.status.");
});
