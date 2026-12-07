import { expect, test, type Page } from "@playwright/test";
import fs from "node:fs";
import path from "node:path";
import { fileURLToPath } from "node:url";
import { formulaLines, tieNote } from "../src/trace";

const HERE = path.dirname(fileURLToPath(import.meta.url));
const FIXTURE = JSON.parse(fs.readFileSync(path.join(HERE, "fixtures", "demo-answers.json"), "utf-8")) as {
  examples: string[];
};
const RECORDED = JSON.parse(fs.readFileSync(path.join(HERE, "..", "src", "recorded-answer.json"), "utf-8")) as Record<
  string,
  unknown
>;

const TOP_TWO = {
  within: ["customers.region"],
  order_by: [{ target: "hours", direction: "desc" }],
  limit: 2,
};

test("a share names its metric and the group its total is over", () => {
  expect(formulaLines({
    metrics: [
      { agg: "sum", field: "labor_hours", alias: "hours" },
      { agg: "share", of: "hours", within: ["customers.region"], alias: "region_part" },
      { agg: "share", of: "hours", within: [], as_percent: true },
      { agg: "share", of: "hours" },
    ],
  })).toEqual([
    "region_part = hours ÷ the total of hours over the rows with the same customers.region (empty when that total is 0)",
    "share = hours ÷ the total of hours over all rows × 100 (empty when that total is 0)",
  ]);
});

test("a ranking within groups says what it keeps and how ties are cut", () => {
  expect(formulaLines({ metrics: [], rank_within: TOP_TWO })).toEqual([
    "Kept: the first 2 rows for each customers.region, by hours high to low; rows tied at the cut are cut in a fixed order, and the answer says so.",
  ]);
  expect(formulaLines({ rank_within: { ...TOP_TWO, limit: "2" } })).toEqual([]);
});

test("the tie note speaks of groups only when the answer ranks within them", () => {
  expect(tieNote({ rank_within: TOP_TWO })).toBe("In at least one group, more rows tie with the last one kept.");
  expect(tieNote({ limit: 3 })).toBe("More rows tie with the last one shown.");
  expect(tieNote(null)).toBe("More rows tie with the last one shown.");
});

async function ask(page: Page, answer: Record<string, unknown>): Promise<void> {
  await page.route("**/schemas/fieldservice/examples", (route) => route.fulfill({ json: FIXTURE.examples }));
  await page.route("**/ask", async (route) => {
    const { question } = route.request().postDataJSON() as { question: string };
    await route.fulfill({ json: { ...RECORDED, question, ...answer } });
  });
  await page.goto("/");
  await expect(page.locator("#stamp")).toHaveClass(/is-down/, { timeout: 15_000 });
  await page.locator("#question").fill("A question the second pass answered");
  await page.locator("#ask-button").click();
  await expect(page.locator(".step[data-step='sql']")).toHaveAttribute("data-filled", "true");
}

test("the form lines describe a share and a ranking within groups in words", async ({ page }) => {
  await ask(page, {
    intent: {
      intent_type: "grouped_summary",
      entity: "work_orders",
      group_by: [{ field: "customers.region" }, { field: "customers.name" }],
      metrics: [
        { agg: "sum", field: "labor_hours", alias: "hours" },
        { agg: "share", of: "hours", within: ["customers.region"], alias: "region_part" },
      ],
      rank_within: TOP_TWO,
    },
    tied_at_cutoff: true,
  });
  const lines = page.locator("#form-lines");
  await expect(lines).toContainText("hours ÷ its total within the same customers.region");
  await expect(lines).toContainText("first 2 per customers.region, by hours, high to low");
  await expect(page.locator(".tie-note")).toHaveText("In at least one group, more rows tie with the last one kept.");
  await expect(page.locator(".carbon [data-table='customers']")).toHaveClass(/is-used/);
});
