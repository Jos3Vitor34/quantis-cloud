import { render, screen, within } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { describe, expect, it, vi } from "vitest";

import { AnomalyTable } from "../src/components/AnomalyTable";
import type { AnomalyTableProps } from "../src/components/AnomalyTable";
import { anomaly } from "./auditFixtures";

const FINDINGS = [
  anomaly("FORMULA_INJECTION", "CRITICAL", {
    row_index: 61,
    column_name: "description",
    observed_value: "'=CMD|' /C calc'!A0",
    expected_or_threshold: "No formula triggers",
  }),
  anomaly("BENFORD_VIOLATION", "HIGH", {
    row_index: null,
    column_name: "amount",
    observed_value: "chi_square=42.5993",
    expected_or_threshold: "chi_square <= 15.5073",
  }),
  anomaly("DUPLICATE_PARTIAL", "HIGH", { row_index: 63, column_name: null }),
];

function renderTable(overrides: Partial<AnomalyTableProps> = {}) {
  const props: AnomalyTableProps = {
    anomalies: FINDINGS,
    total: 3,
    limit: 25,
    offset: 0,
    anomalyType: null,
    severity: null,
    onFilterChange: vi.fn(),
    onPageChange: vi.fn(),
    ...overrides,
  };
  render(<AnomalyTable {...props} />);
  return props;
}

function rows() {
  const table = screen.getByRole("table", { name: /findings/i });
  // Skip the header row.
  return within(table).getAllByRole("row").slice(1);
}

describe("AnomalyTable", () => {
  it("lists each finding with its severity, kind, location and values", () => {
    renderTable();

    expect(rows()).toHaveLength(3);
    const [first, second, third] = rows();
    expect(first).toHaveTextContent("Critical");
    expect(first).toHaveTextContent("Formula injection");
    expect(first).toHaveTextContent("61");
    expect(first).toHaveTextContent("description");
    // Shown exactly as the server neutralized it: the leading quote stays.
    expect(within(first as HTMLElement).getByText("'=CMD|' /C calc'!A0")).toBeVisible();
    expect(second).toHaveTextContent("Benford deviation");
    expect(second).toHaveTextContent("Whole column");
    expect(third).toHaveTextContent("Partial duplicate");
    expect(third).toHaveTextContent("Whole row");
  });

  it("reports a new type filter", async () => {
    const props = renderTable({ severity: "HIGH" });

    await userEvent.selectOptions(screen.getByLabelText("Finding type"), "FORMULA_INJECTION");

    expect(props.onFilterChange).toHaveBeenCalledWith({
      anomalyType: "FORMULA_INJECTION",
      severity: "HIGH",
    });
  });

  it("reports a new severity filter and clears it again", async () => {
    const props = renderTable({ anomalyType: "OUTLIER_IQR", severity: "LOW" });

    await userEvent.selectOptions(screen.getByLabelText("Severity"), "");

    expect(props.onFilterChange).toHaveBeenCalledWith({
      anomalyType: "OUTLIER_IQR",
      severity: null,
    });
  });

  it("shows the current filters as selected", () => {
    renderTable({ anomalyType: "MISSING_VALUE", severity: "LOW" });

    expect(screen.getByLabelText("Finding type")).toHaveValue("MISSING_VALUE");
    expect(screen.getByLabelText("Severity")).toHaveValue("LOW");
  });

  it("pages forward and back", async () => {
    const page = Array.from({ length: 25 }, (_, index) =>
      anomaly("MISSING_VALUE", "LOW", { row_index: 26 + index }),
    );
    const props = renderTable({ anomalies: page, total: 60, limit: 25, offset: 25 });

    expect(screen.getByText("Showing 26–50 of 60 findings")).toBeVisible();
    await userEvent.click(screen.getByRole("button", { name: "Next page" }));
    await userEvent.click(screen.getByRole("button", { name: "Previous page" }));

    expect(props.onPageChange).toHaveBeenNthCalledWith(1, 50);
    expect(props.onPageChange).toHaveBeenNthCalledWith(2, 0);
  });

  it("disables paging past either end but keeps the buttons focusable", async () => {
    const props = renderTable({ total: 3, limit: 25, offset: 0 });
    const previous = screen.getByRole("button", { name: "Previous page" });
    const next = screen.getByRole("button", { name: "Next page" });

    await userEvent.click(next);
    await userEvent.click(previous);

    // aria-disabled, not `disabled`: focus must not fall to <body> on the last page.
    expect(previous).toHaveAttribute("aria-disabled", "true");
    expect(next).toHaveAttribute("aria-disabled", "true");
    expect(next).not.toBeDisabled();
    expect(props.onPageChange).not.toHaveBeenCalled();
    expect(screen.getByText("Showing 1–3 of 3 findings")).toBeVisible();
  });

  it("announces the visible range after a page or filter change", () => {
    renderTable({ total: 3 });

    expect(screen.getByText("Showing 1–3 of 3 findings")).toHaveAttribute("aria-live", "polite");
  });

  it("says when no finding matches the filters", () => {
    renderTable({ anomalies: [], total: 0, anomalyType: "DUPLICATE_EXACT" });

    expect(screen.getByText("No findings match these filters.")).toBeVisible();
    expect(screen.queryByRole("table")).not.toBeInTheDocument();
  });

  it("says when a spreadsheet has no findings at all", () => {
    renderTable({ anomalies: [], total: 0 });

    expect(screen.getByText("No findings. Every check passed.")).toBeVisible();
  });
});
