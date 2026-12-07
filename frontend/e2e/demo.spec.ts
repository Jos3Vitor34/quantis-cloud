import { expect, test } from "./fixtures";

test("a recruiter tours the demo workspace without a browser error", async ({ page }) => {
  await page.goto("/");
  await page.getByRole("button", { name: "Start the 1-click recruiter demo" }).click();
  await expect(page.getByRole("heading", { level: 1, name: "Sample audit workspace" })).toBeVisible();

  const audits = page.getByRole("navigation", { name: "Audits" });
  await expect(audits.getByRole("button")).toHaveCount(2);
  await audits.getByRole("button", { name: /^Q3_2026_Accounts_Payable_Ledger\.xlsx/ }).click();

  const audit = page.getByRole("region", { name: "Q3_2026_Accounts_Payable_Ledger.xlsx" });
  await expect(audit.getByRole("status", { name: "Audit status" })).toContainText("14 findings");
  const benford = audit.getByRole("figure", { name: "Leading digits of amount_usd" });
  await expect(benford).toContainText("Deviates from Benford's Law");
  await expect(benford.getByRole("img")).toHaveCount(9);

  const batches = page.getByRole("navigation", { name: "Evaluated batches" });
  await batches.getByRole("button", { name: /^Q4_2026_Wire_Disbursements_Batch/ }).click();
  const batch = page.getByRole("region", { name: "Q4_2026_Wire_Disbursements_Batch" });
  await expect(batch.getByRole("meter", { name: "Batch risk score" })).toBeVisible();
  await expect(batch).toContainText(/92\.55\s*out of 100/);

  await page.setViewportSize({ width: 390, height: 844 });
  const overflow = await page.evaluate(
    () => document.documentElement.scrollWidth - document.documentElement.clientWidth,
  );
  expect(overflow, "horizontal scroll at 390px").toBeLessThanOrEqual(0);

  await page.getByRole("button", { name: "End demo session" }).click();
  await expect(page.getByRole("button", { name: "Start the 1-click recruiter demo" })).toBeVisible();
});
