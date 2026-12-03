import { expect, test, type Page } from "@playwright/test";

async function section(page: Page, url: string): Promise<string[]> {
  await page.goto(url);
  const data = page.locator("section#data");
  await expect(data.getByRole("heading", { name: "Your data and the AI" })).toBeVisible();
  await expect(data.getByRole("columnheader")).toHaveText(["What goes to the AI", "What never goes"]);
  const goes = data.locator("tbody td:nth-child(1)");
  await expect(goes).toHaveCount(4);
  for (const item of [
    "Your question",
    "Table and column names",
    "Each column's type",
    "the descriptions you wrote",
    "how the tables link",
    "today's date and time zone",
    "only if you tick “Share these values with the model”",
    "The demo database always shares the values of its category columns",
  ]) {
    await expect(goes.filter({ hasText: item })).toHaveCount(1);
  }
  const never = data.locator("tbody td:nth-child(2)");
  for (const item of ["Your rows", "The rows of an answer", "Columns you hide", "Your files"]) {
    await expect(never.filter({ hasText: item })).toHaveCount(1);
  }
  await expect(data).toContainText("a retry sends that answer back with the check's reasons");
  await expect(data).toContainText("Rows sent to the AI: 0");
  await expect(page.locator("body")).not.toContainText(/never sees your data/i);
  const parts = await data.locator("h2, p, th, td").allTextContents();
  return parts.map((text) => text.replace(/\s+/g, " ").trim());
}

test("the front page and the try page say the same about what goes to the AI", async ({ page }) => {
  const front = await section(page, "/");
  await expect(page.locator("#promise")).toHaveText("Ask your database a question. The AI never sees your rows.");
  const tryPage = await section(page, "/try/");
  expect(tryPage).toEqual(front);
});
