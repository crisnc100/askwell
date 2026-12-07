import { expect, test } from "@playwright/test";
import { readFileSync } from "node:fs";
import { formulaLines } from "../src/trace";

const recorded = JSON.parse(readFileSync(new URL("../src/recorded-answer.json", import.meta.url), "utf-8"));

const groupedPer = {
  intent_type: "grouped_summary",
  entity: "work_orders",
  per: {
    group_by: [{ field: "site_id" }],
    metrics: [{ agg: "count", alias: "job_count" }],
  },
  group_by: [{ field: "customers.region" }],
  metrics: [{ agg: "percentile", percentile: 75, field: "job_count", alias: "p75" }],
};

test("the formula describes the two grouping levels and how the percentile is calculated", () => {
  expect(formulaLines(groupedPer)).toEqual([
    "Step 1: for each site_id, job_count = count of rows. Rows with blank group keys are excluded.",
    "Step 2: p75 = percentile 75 of job_count across those groups for each customers.region (interpolated between adjacent sorted values)",
  ]);
});

test("the front page shows the percentile after the per group counts", async ({ page }) => {
  await page.route("**/schemas/fieldservice/examples", (route) => route.fulfill({ json: [] }));
  await page.route("**/ask", (route) => route.fulfill({ json: { ...recorded, intent: groupedPer } }));
  await page.goto("/");
  await expect(page.locator("#stamp")).toHaveClass(/is-down/, { timeout: 15_000 });
  await page.locator("#question").fill("Compare the upper end of site job counts across markets");
  await page.locator("#ask-button").click();
  await expect(page.locator(".step[data-step='sql']")).toHaveAttribute("data-filled", "true");
  const lines = page.locator("#form-lines");
  await expect(lines).toContainText("First, for each site_id");
  await expect(lines).toContainText("Count of rows as job_count");
  await expect(lines).toContainText("Then percentile 75");
  await expect(lines).toContainText("customers.region");
});
