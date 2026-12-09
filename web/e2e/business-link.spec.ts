import { expect, test } from "@playwright/test";

for (const path of ["/", "/results/", "/try/", "/value/"]) {
  test(`${path} links to Ortega Solutions in its footer`, async ({ page }) => {
    await page.goto(path);
    const link = page.locator("footer.sitefoot a");
    await expect(link).toHaveText("Ortega Solutions");
    await expect(link).toHaveAttribute("href", "https://ortegasolutions.ai");
  });
}
