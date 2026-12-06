import { expect, test, type Page } from "@playwright/test";
import fs from "node:fs";
import path from "node:path";
import { fileURLToPath } from "node:url";

const HERE = path.dirname(fileURLToPath(import.meta.url));
const FIXTURE = JSON.parse(fs.readFileSync(path.join(HERE, "fixtures", "demo-answers.json"), "utf-8")) as {
  examples: string[];
};
const RECORDED = JSON.parse(fs.readFileSync(path.join(HERE, "..", "src", "recorded-answer.json"), "utf-8")) as Record<
  string,
  unknown
>;

async function ask(page: Page, intent: Record<string, unknown>): Promise<void> {
  await page.route("**/schemas/fieldservice/examples", (route) => route.fulfill({ json: FIXTURE.examples }));
  await page.route("**/ask", async (route) => {
    const { question } = route.request().postDataJSON() as { question: string };
    await route.fulfill({ json: { ...RECORDED, question, intent } });
  });
  await page.goto("/");
  await expect(page.locator("#stamp")).toHaveClass(/is-down/, { timeout: 15_000 });
  await page.locator("#question").fill("A question the second pass answered");
  await page.locator("#ask-button").click();
  await expect(page.locator(".step[data-step='sql']")).toHaveAttribute("data-filled", "true");
}

test("the form lines describe the second pass's slots in words", async ({ page }) => {
  await ask(page, {
    intent_type: "grouped_summary",
    entity: "customers",
    group_by: [{ field: "name" }],
    metrics: [
      { agg: "count", related: "sites", alias: "sites" },
      { agg: "sum", related: "work_orders", field: "labor_hours", where: [{ field: "status", op: "eq", value: "open" }] },
      { agg: "calc", op: "divide", left: "sites", right: "hours" },
      { agg: "sum", field: { op: "multiply", left: "a", right: { op: "subtract", left: "b", right: "c" } } },
    ],
  });
  const lines = page.locator("#form-lines");
  await expect(lines).toContainText("sites per row, 0 when none");
  await expect(lines).toContainText("labor_hours of work_orders per row, 0 when none, where status = open");
  await expect(lines).toContainText("sites ÷ hours");
  await expect(lines).toContainText("a × (b − c)");
  await expect(page.locator(".carbon [data-table='sites']")).toHaveClass(/is-used/);
});
