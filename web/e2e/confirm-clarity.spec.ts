import { expect, test } from "@playwright/test";
import { lastExportedRequest, startWorkspace } from "./helpers";

test("Confirm requires a visible data column and sends category values only by choice", async ({ page }) => {
  await startWorkspace(page);
  await page.locator("#files").setInputFiles({
    name: "orders.csv",
    mimeType: "text/csv",
    buffer: Buffer.from("id,status,contact_email\n1,credit review,\n2,warehouse hold,\n"),
  });
  await expect(page.locator(".file-name")).toHaveText("orders.csv");
  await page.getByRole("button", { name: "Check my files" }).click();
  await page.getByRole("button", { name: "Next: confirm your fields" }).click();

  const key = page.getByRole("checkbox", { name: "Show to AI: orders.id", exact: true });
  const status = page.getByRole("checkbox", { name: "Show to AI: orders.status", exact: true });
  const email = page.getByRole("checkbox", { name: "Show to AI: orders.contact_email", exact: true });
  const statusRow = page.getByRole("row").filter({ has: status });
  const share = statusRow.getByRole("checkbox", { name: "Share these values with the model" });
  const warning = page.getByRole("alert").filter({ hasText: "The AI won't see any columns, so it can't answer questions." });
  const confirm = page.getByRole("button", { name: "Confirm and continue" });
  const preview = page.locator("#prompt-preview");

  await expect(page.getByRole("columnheader", { name: "Show to AI" })).toBeVisible();
  await expect(key).toBeChecked();
  await expect(status).toBeChecked();
  await expect(email).not.toBeChecked();
  await expect(page.getByRole("row").filter({ has: email })).toContainText("hidden automatically");
  await expect(statusRow.getByText("credit review, warehouse hold", { exact: true })).toBeVisible();
  await expect(page.getByText("Shared values go to a third-party model.", { exact: false })).toBeVisible();
  await expect(share).not.toBeChecked();
  await expect(preview).toContainText("- status: text");
  await expect(preview).not.toContainText("warehouse hold");

  await share.check();
  await expect(preview).toContainText("warehouse hold");
  await status.uncheck();
  await expect(warning).toBeVisible();
  await expect(confirm).toBeDisabled();
  await expect(key).toBeChecked();
  await key.uncheck();
  await expect(warning).toBeVisible();
  await expect(confirm).toBeDisabled();
  await expect(share).toBeDisabled();
  await expect(share).not.toBeChecked();
  await expect(preview).not.toContainText("- status:");
  await expect(preview).not.toContainText("warehouse hold");

  await status.check();
  await expect(warning).toBeHidden();
  await expect(confirm).toBeEnabled();
  await expect(share).toBeEnabled();
  await expect(share).not.toBeChecked();
  await share.check();
  await expect(preview).toContainText("warehouse hold");
  await confirm.click();

  await expect(page.getByRole("heading", { name: "Ask a question" })).toBeVisible();
  await page.getByLabel("Your question").fill("How many orders?");
  await page.getByRole("main").getByRole("button", { name: "Ask" }).click();
  await expect(page.locator("table.answer td")).toHaveText(["2"]);
  const system = lastExportedRequest().messages[0].content;
  expect(system).toContain("warehouse hold");
  expect(system).not.toContain("contact_email");

  await page.getByRole("navigation").getByRole("button", { name: "Confirm" }).click();
  await expect(status).toBeChecked();
  await expect(key).not.toBeChecked();
  await expect(share).toBeChecked();
});
