import { render, screen, within } from "@testing-library/react";
import { describe, expect, it } from "vitest";

import { BenfordChart } from "../src/components/BenfordChart";
import { benford, CONFORMING_AMOUNTS, DEVIATING_AMOUNTS } from "./auditFixtures";

function chart() {
  return within(screen.getByRole("figure", { name: /amount_usd/i }));
}

describe("BenfordChart", () => {
  it("shows one bar per leading digit with observed and expected shares", () => {
    render(<BenfordChart analysis={DEVIATING_AMOUNTS} />);

    const bars = chart().getAllByRole("img", { name: /^digit \d/i });
    expect(bars).toHaveLength(9);
    // 150 of 362 values start with 4; Benford's Law expects 9.7%.
    expect(bars[3]).toHaveAccessibleName("Digit 4: 41.4% observed (150 values), 9.7% expected");
  });

  it("states the sample size and the chi-square test result", () => {
    render(<BenfordChart analysis={DEVIATING_AMOUNTS} />);

    expect(chart().getByText("362")).toBeVisible();
    expect(chart().getByText("329.93")).toBeVisible();
    expect(chart().getByText("< 0.001")).toBeVisible();
    expect(chart().getByText("15.51")).toBeVisible();
  });

  it("badges a deviating column", () => {
    render(<BenfordChart analysis={DEVIATING_AMOUNTS} />);

    expect(chart().getByText("Deviates from Benford's Law")).toBeVisible();
  });

  it("badges a conforming column and shows its p-value to three places", () => {
    render(<BenfordChart analysis={CONFORMING_AMOUNTS} />);

    expect(chart().getByText("Conforms to Benford's Law")).toBeVisible();
    expect(chart().getByText("0.554")).toBeVisible();
  });

  it("lists every digit in a table", () => {
    render(<BenfordChart analysis={CONFORMING_AMOUNTS} />);

    const table = chart().getByRole("table", { name: /leading digits of amount_usd/i });
    // A header row plus digits 1 to 9.
    expect(within(table).getAllByRole("row")).toHaveLength(10);
    // 127 of 422 values start with 1 (30.1%); Benford's Law also expects 30.1%.
    expect(within(table).getByRole("row", { name: "1 127 30.1% 30.1%" })).toBeInTheDocument();
  });

  it("explains a column that could not be tested instead of charting it", () => {
    render(
      <BenfordChart
        analysis={benford("amount_usd", [3, 2, 1, 0, 0, 0, 0, 0, 0], {
          eligible: false,
          status: "INSUFFICIENT_SAMPLE_SIZE",
          chi_square: null,
          p_value: null,
          conforms: null,
        })}
      />,
    );

    expect(chart().getByText("Not tested")).toBeVisible();
    expect(chart().getByText(/needs at least 30 positive values/i)).toBeVisible();
    // ID and sequence columns can have many values, so no count that reads as "too few".
    expect(chart().queryByText(/this column has/i)).not.toBeInTheDocument();
    expect(chart().queryAllByRole("img", { name: /^digit/i })).toHaveLength(0);
  });
});
