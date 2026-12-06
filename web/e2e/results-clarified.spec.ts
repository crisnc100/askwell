import { expect, test } from "@playwright/test";
import fs from "node:fs";
import path from "node:path";
import { fileURLToPath } from "node:url";

const REPORT_PATH = path.resolve(
  path.dirname(fileURLToPath(import.meta.url)),
  "..",
  "..",
  "evals",
  "reports",
  "v04-agree-on.json",
);

interface Miss {
  schema: string;
  item_id: string;
  outcome: string;
}

test("the results page lists clarified misses with plain wording", async ({ page }) => {
  const report = JSON.parse(fs.readFileSync(REPORT_PATH, "utf-8")) as { misses: Miss[] };
  const fieldserviceMisses = report.misses.filter((m) => m.schema === "fieldservice");
  const clarifiedCount = fieldserviceMisses.filter((m) => m.outcome === "clarified").length;
  expect(clarifiedCount).toBeGreaterThan(0);

  await page.goto("/results/?report=v04-agree-on");
  const section = page.locator('section.schema[data-schema="fieldservice"]');
  const details = section.locator("details.misses");
  await details.locator("> summary").click();

  const rows = details.locator("tbody tr");
  await expect(rows).toHaveCount(fieldserviceMisses.length);

  const firstClarifiedIndex = fieldserviceMisses.findIndex((m) => m.outcome === "clarified");
  const firstClarified = fieldserviceMisses[firstClarifiedIndex];
  const clarifiedRow = rows.nth(firstClarifiedIndex);
  await expect(clarifiedRow.locator("td").nth(0)).toHaveText(firstClarified.item_id);
  await expect(clarifiedRow.locator("td").nth(1)).toHaveText("asked which meaning you wanted");

  const clarifiedCells = details.locator("tbody tr td:nth-child(2)", {
    hasText: "asked which meaning you wanted",
  });
  await expect(clarifiedCells).toHaveCount(clarifiedCount);
  await expect(
    details.locator("tbody tr td:nth-child(2)", { hasText: /^clarified$/ }),
  ).toHaveCount(0);
});
