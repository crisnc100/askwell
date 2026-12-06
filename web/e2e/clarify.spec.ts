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

test("switching choices while a save is in flight serializes saves so the last choice wins", async ({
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

  const choices = page.locator("section.clarification button.choice");
  await expect(choices).toHaveCount(2);

  const events: string[] = [];
  let inFlight = 0;
  let maxInFlight = 0;
  let seen = 0;
  let firstStarted!: () => void;
  const firstPickInFlight = new Promise<void>((resolve) => {
    firstStarted = resolve;
  });
  let releaseFirst!: () => void;
  const holdFirst = new Promise<void>((resolve) => {
    releaseFirst = resolve;
  });
  let secondFinished!: () => void;
  const allSaved = new Promise<void>((resolve) => {
    secondFinished = resolve;
  });

  await page.route("**/api/workspace/ask/pick", async (route) => {
    seen += 1;
    const body = route.request().postDataJSON() as { trace_id: string; choice: number };
    inFlight += 1;
    maxInFlight = Math.max(maxInFlight, inFlight);
    events.push(`start:${body.choice}`);
    if (seen === 1) {
      firstStarted();
      await holdFirst;
    }
    const response = await route.fetch();
    const payload = (await response.json()) as { ok: boolean; choice: number };
    expect(response.status()).toBe(200);
    expect(payload).toMatchObject({ ok: true, choice: body.choice });
    events.push(`end:${body.choice}`);
    inFlight -= 1;
    await route.fulfill({ response });
    if (seen === 2) {
      secondFinished();
    }
  });

  // Start saving choice 0 and hold it in flight while the user switches choices.
  await choices.nth(0).click();
  await firstPickInFlight;

  await choices.nth(1).click();
  await choices.nth(0).click();
  await choices.nth(1).click();

  await expect(choices.nth(1)).toHaveAttribute("aria-pressed", "true");
  await expect(choices.nth(0)).toHaveAttribute("aria-pressed", "false");
  await expect(page.locator("table.answer th")).toHaveText(["paid_orders"]);
  // No concurrent save runs while the first save is still in flight.
  expect(seen).toBe(1);
  expect(maxInFlight).toBe(1);
  expect(events).toEqual(["start:0"]);

  releaseFirst();
  await allSaved;

  expect(seen).toBe(2);
  expect(maxInFlight).toBe(1);
  expect(events).toEqual(["start:0", "end:0", "start:1", "end:1"]);
  await expect(page.locator(".notice.error")).toHaveCount(0);
});
