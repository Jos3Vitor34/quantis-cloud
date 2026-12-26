import type { Locator, Page } from "@playwright/test";

import { expect, test } from "./fixtures";

test("a recruiter tours the demo workspace without a browser error", async ({ page }) => {
  // Loading the page wakes the API up before the demo click.
  const warmUp = page.waitForRequest((request) => request.url().endsWith("/api/v1/health"));
  await page.goto("/");
  expect((await warmUp).method()).toBe("GET");
  await page.getByRole("button", { name: "Explore 1-click demo" }).click();
  await expect(page.getByRole("heading", { level: 1, name: "Sample audit workspace" })).toBeVisible();

  const audits = page.getByRole("navigation", { name: "Audits" });
  await expect(audits.getByRole("button")).toHaveCount(2);
  await audits.getByRole("button", { name: /^Q3_2026_Accounts_Payable_Ledger\.xlsx/ }).click();

  const audit = page.getByRole("region", { name: "Q3_2026_Accounts_Payable_Ledger.xlsx" });
  await expect(audit.getByRole("status", { name: "Audit status" })).toContainText("14 findings");
  await audit.getByRole("tab", { name: /Benford/ }).click();
  const benford = audit.getByRole("figure", { name: "Leading digits of amount_usd" });
  await expect(benford).toContainText("Deviates from Benford's Law");
  await expect(benford.getByRole("img")).toHaveCount(9);

  await page.getByRole("tab", { name: "Transaction batches" }).click();
  const batches = page.getByRole("navigation", { name: "Evaluated batches" });
  await batches.getByRole("button", { name: /^Q4_2026_Wire_Disbursements_Batch/ }).click();
  const batch = page.getByRole("region", { name: "Q4_2026_Wire_Disbursements_Batch" });
  await expect(batch.getByRole("meter", { name: "Batch risk score" })).toBeVisible();
  await expect(batch).toContainText(/92\.55\s*out of 100/);

  await page.setViewportSize({ width: 390, height: 844 });
  expect(await horizontalOverflow(page), "horizontal scroll at 390px").toBeLessThanOrEqual(0);
  // The report names the audited file, whose name has nowhere to break.
  await page.getByRole("tab", { name: "Spreadsheet audits" }).click();
  for (const filename of [
    "Q3_2026_Accounts_Payable_Ledger.xlsx",
    "FY2026_Travel_Expense_Reimbursements.csv",
  ]) {
    await audits.getByRole("button", { name: filename }).click();
    await expect(
      page.getByRole("region", { name: "Executive summary" }).getByText(filename),
    ).toBeVisible();
    expect(
      await horizontalOverflow(page),
      `horizontal scroll at 390px in ${filename}`,
    ).toBeLessThanOrEqual(0);
  }
  await page.getByRole("tab", { name: "Transaction batches" }).click();
  await expect(batch).toBeVisible();

  // The same workspace in Portuguese: longer strings, same 390px rule, no lost session.
  await page.getByRole("button", { name: "Português (Brasil)" }).click();
  await expect(
    page.getByRole("heading", { level: 1, name: "Espaço de trabalho de demonstração" }),
  ).toBeVisible();
  await expect(page.locator("html")).toHaveAttribute("lang", "pt-BR");
  await expect(batch).toContainText(/92,55\s*de 100/);
  expect(await horizontalOverflow(page), "horizontal scroll at 390px in Portuguese").toBeLessThanOrEqual(0);
  // "US$" makes the amounts wider, and the panel is at its narrowest beside the page outline.
  const volume = batch.getByText(/^US\$\s348\.088,33$/);
  for (const width of [390, 1280]) {
    await page.setViewportSize({ width, height: 844 });
    expect(await lineCount(volume), `lines of the volume screened at ${String(width)}px`).toBe(1);
  }

  await page.getByRole("button", { name: "Encerrar demonstração" }).click();
  const portugueseHeadline = page.getByRole("heading", {
    level: 1,
    name: "Encontre o lançamento que não fecha.",
  });
  await expect(portugueseHeadline).toBeVisible();
  // The choice is remembered across a reload.
  await page.reload();
  await expect(portugueseHeadline).toBeVisible();
});

async function horizontalOverflow(page: Page): Promise<number> {
  return page.evaluate(
    () => document.documentElement.scrollWidth - document.documentElement.clientWidth,
  );
}

async function lineCount(text: Locator): Promise<number> {
  return text.evaluate((element) => {
    const { height } = element.getBoundingClientRect();
    return Math.round(height / Number.parseFloat(getComputedStyle(element).lineHeight));
  });
}
