import { expect, test, type Page } from "@playwright/test";

async function section(page: Page, url: string): Promise<string[]> {
  await page.goto(url);
  const data = page.locator("section#data");
  await expect(data.getByRole("heading", { name: "Your data and the AI" })).toBeVisible();
  await expect(data.getByRole("columnheader")).toHaveText(["What goes to the AI", "What never goes"]);
  await expect(data).toContainText("Share these values with the model");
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
