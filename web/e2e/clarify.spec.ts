import { expect, test } from "@playwright/test";
import fs from "node:fs";
import path from "node:path";
import { EXPORT_DIR } from "../playwright.config";
import { SAMPLE, startWorkspace } from "./helpers";

function exportedCount(): number {
  if (!fs.existsSync(EXPORT_DIR)) return 0;
  return fs.readdirSync(EXPORT_DIR).filter((f) => f.endsWith(".json")).length;
}

test("disagreeing fills show two plain choices, and picking one shows its answer and records the pick", async ({
  page,
}) => {
  await startWorkspace(page);

  for (const name of ["customers.csv", "orders.csv"]) {
    const stored = page.waitForResponse(
      (r) => r.url().includes("/api/workspace/files") && r.request().method() === "PUT",
    );
    await page.locator("#files").setInputFiles(path.join(SAMPLE, name));
    expect((await stored).status()).toBe(200);
  }
  await page.getByRole("button", { name: "Check my files" }).click();
  await page.getByRole("button", { name: "Next: confirm your fields" }).click();
  await page.getByRole("button", { name: "Confirm and continue" }).click();

  await page.locator("#question").fill("How many active orders?");
  await page.getByRole("main").getByRole("button", { name: "Ask" }).click();

  const clarification = page.locator("section.clarification");
  await expect(clarification).toBeVisible();
  await expect(clarification.locator(".clarification-prompt")).toHaveText("Which did you mean?");
  const choices = clarification.locator("button.choice");
  await expect(choices).toHaveCount(2);
  await expect(choices.nth(0)).toContainText("orders");
  await expect(choices.nth(1)).toContainText("status = paid");
  // No answer table until the user picks a reading.
  await expect(page.locator("table.answer")).toHaveCount(0);

  const modelCallsBeforePick = exportedCount();
  const pickSaved = page.waitForResponse(
    (r) => r.url().includes("/api/workspace/ask/pick") && r.request().method() === "POST",
  );
  await choices.nth(1).click();
  const pickResponse = await pickSaved;
  expect(pickResponse.status()).toBe(200);
  expect(await pickResponse.json()).toMatchObject({ ok: true, choice: 1 });

  await expect(choices.nth(1)).toHaveAttribute("aria-pressed", "true");
  await expect(choices.nth(0)).toHaveAttribute("aria-pressed", "false");
  await expect(page.locator("table.answer th")).toHaveText(["paid_orders"]);
  await expect(page.locator("table.answer tbody td")).toHaveCount(1);
  const paidCount = await page.locator("table.answer tbody td").textContent();

  // Picking made no extra model call.
  expect(exportedCount()).toBe(modelCallsBeforePick);

  // Switching to the first choice shows the other reading's answer and records the new pick.
  const secondPick = page.waitForResponse(
    (r) => r.url().includes("/api/workspace/ask/pick") && r.request().method() === "POST",
  );
  await choices.nth(0).click();
  expect((await secondPick).status()).toBe(200);
  await expect(page.locator("table.answer th")).toHaveText(["all_orders"]);
  const allCount = await page.locator("table.answer tbody td").textContent();
  expect(allCount).not.toBe(paidCount);
  expect(exportedCount()).toBe(modelCallsBeforePick);
});
