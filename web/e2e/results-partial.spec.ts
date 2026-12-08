import { expect, test } from "@playwright/test";
import fs from "node:fs";
import path from "node:path";
import { fileURLToPath } from "node:url";

// A summary built from several reports must never read as complete when one of them did
// not load. Expected figures are read from the committed reports.
const REPORTS = path.resolve(path.dirname(fileURLToPath(import.meta.url)), "..", "..", "evals", "reports");
const read = (id: string) => JSON.parse(fs.readFileSync(path.join(REPORTS, `${id}.json`), "utf-8"));

interface Rate {
  n: number;
  of: number;
  rate: number | null;
}
type Row = { system: string; schema: string; wrong_answer_rate_given_answered: Rate; refusal_recall: Rate };
type Report = { table: Row[]; spent_usd?: number };

const RUNS = ["v04-final-on", "v04-final-before", "v04-final-sonnet"];
const PAIRS: [string, string, string][] = [
  ["v03-spider-new", "v04-spider-new-on", "ledgerline"],
  ["v03-csv-new", "v04-spider-csv-on", "askwell_csv"],
];

function largestRise(): number {
  let top = -Infinity;
  for (const [was, now, system] of PAIRS) {
    const before: Report = read(was);
    for (const r of (read(now) as Report).table.filter((t) => t.system === system)) {
      const b = before.table.find((t) => t.system === system && t.schema === r.schema)?.wrong_answer_rate_given_answered;
      const a = r.wrong_answer_rate_given_answered;
      if (!b || b.rate === null || a.rate === null) continue;
      top = Math.max(top, a.rate - b.rate);
    }
  }
  return top;
}

const fail = (id: string) => `**/api/reports/${id}`;

test("with every report loaded, the database checks and the cost are stated in full", async ({ page }) => {
  await page.goto("/results/");
  const checks = page.locator("#data dd[data-checks]");
  await expect(checks).toHaveAttribute("data-checks", "passed");
  const rise = largestRise() * 100;
  await expect(checks).toContainText(`the largest rise was ${rise > 0 ? "+" : ""}${rise.toFixed(1)} points`);
  const total = RUNS.reduce((s, id) => s + (read(id) as Report).spent_usd!, 0);
  const cost = page.locator("#data dd[data-cost]");
  await expect(cost).toHaveAttribute("data-cost", "complete");
  await expect(cost).toHaveText(`The three measurement runs above cost $${total.toFixed(2)} in model calls.`);
});

test("a database check report that fails to load leaves no summary of the checks", async ({ page }) => {
  await page.route(fail("v04-spider-csv-on"), (route) => route.abort());
  await page.goto("/results/");
  const checks = page.locator("#data dd[data-checks]");
  await expect(checks).toHaveAttribute("data-checks", "incomplete");
  await expect(checks).toContainText("v04-spider-csv-on");
  await expect(checks).toContainText("no summary is given here");
  await expect(checks).not.toContainText("None did");
  await expect(checks).not.toContainText("largest rise");
  await expect(checks).not.toContainText("broke it");
  await expect(page.locator("#database-checks .unloaded")).toContainText("v04-spider-csv-on");
});

test("a run report that fails to load leaves no cost total and is named where it is missing", async ({ page }) => {
  await page.route(fail("v04-final-sonnet"), (route) => route.abort());
  await page.goto("/results/");
  const cost = page.locator("#data dd[data-cost]");
  await expect(cost).toHaveAttribute("data-cost", "incomplete");
  await expect(cost).toContainText("v04-final-sonnet did not load");
  await expect(cost).not.toContainText("$");
  await expect(page.locator("#breakdown .unloaded")).toContainText("v04-final-sonnet");
  await expect(page.locator("#predictions .unloaded")).toContainText("v04-final-sonnet");
});

test("a before-run report that fails to load drops every comparison with it and says so", async ({ page }) => {
  await page.route(fail("v04-final-before"), (route) => route.abort());
  await page.goto("/results/");
  await expect(page.locator('.line[data-line="right"] .figure strong')).toBeVisible();
  await expect(page.locator('.line[data-line="right"]')).not.toContainText("up from");
  await expect(page.locator('.line[data-line="wrong"]')).not.toContainText("down from");
  await expect(page.locator("#statement .unloaded")).toContainText("v04-final-before");
  await expect(page.locator('#compare [data-bar="before"]')).toHaveCount(0);
  await expect(page.locator("#compare .unloaded")).toContainText("v04-final-before");
  await expect(page.locator("#data dd[data-cost]")).toHaveAttribute("data-cost", "incomplete");
});

test("the AI writing SQL is never said to have answered a question it should turn down", async ({ page }) => {
  // In v04-final-on its one miss among these (h4-059, trial 2) was a query that hit the
  // output limit and errored, not an answer; the page states only how many it turned down.
  const direct = (read("v04-final-on") as Report).table.find((t) => t.system === "oneshot")!.refusal_recall;
  expect(direct.n).toBeLessThan(direct.of);
  await page.goto("/results/");
  const means = page.locator('.line[data-line="unsure"] .means');
  await expect(means).toContainText(`Writing SQL directly turned down ${direct.n} of ${direct.of}.`);
  await expect(means).not.toContainText("answered");
  await expect(page.locator("#compare [data-refusals]")).not.toContainText("answered");
});
