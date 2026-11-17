import { render, screen, within } from "@testing-library/react";
import { describe, expect, it } from "vitest";

import {
  JudgementChip,
  lifecycleOf,
  ProvenanceTag,
  severityRank,
  StatusMark,
  tierRank,
} from "../src/components/ui/Badges";
import { Cell, DataTable, HeaderCell, Row, TableRegion } from "../src/components/ui/DataTable";
import { Identifier, Inset, Panel } from "../src/components/ui/Surface";

/** FRONTEND_DESIGN.md §4: three badge grammars that never share a style. */
describe("StatusMark (lifecycle)", () => {
  it.each([
    ["PENDING", "waiting"],
    ["QUEUED", "waiting"],
    ["PROCESSING", "running"],
    ["RUNNING", "running"],
    ["COMPLETED", "complete"],
    ["FAILED", "failed"],
  ] as const)("maps %s to %s", (status, state) => {
    expect(lifecycleOf(status)).toBe(state);
  });

  it("shows the word, hides the glyph and has no fill or border", () => {
    render(<StatusMark state="running">Running</StatusMark>);
    const mark = screen.getByText("Running").closest("[data-lifecycle]");
    expect(mark).not.toBeNull();
    expect(mark).toHaveAttribute("data-lifecycle", "running");
    expect(mark).toHaveTextContent(/^Running$/);
    expect(mark?.className).not.toMatch(/\bbg-|\bborder\b|\bring-/);
    const glyph = mark?.querySelector("svg");
    expect(glyph).toHaveAttribute("aria-hidden", "true");
  });

  it.each([
    ["waiting", "text-ink-3"],
    ["running", "text-ink-3"],
    ["complete", "text-clear"],
    ["failed", "text-error"],
  ] as const)("colours only the %s glyph (%s)", (state, glyphClass) => {
    const { container } = render(<StatusMark state={state}>Label</StatusMark>);
    expect(container.querySelector("svg")).toHaveClass(glyphClass);
    expect(screen.getByText("Label")).toHaveClass("text-ink-2");
  });
});

describe("JudgementChip (severity, risk tier)", () => {
  it.each([
    ["CRITICAL", 4],
    ["HIGH", 3],
    ["MEDIUM", 2],
    ["LOW", 1],
  ] as const)("ranks severity %s as %i", (severity, rank) => {
    expect(severityRank(severity)).toBe(rank);
  });

  it.each([
    ["CRITICAL", 4],
    ["ELEVATED", 3],
    ["MODERATE", 2],
    ["LOW", 1],
  ] as const)("ranks risk tier %s as %i", (tier, rank) => {
    expect(tierRank(tier)).toBe(rank);
  });

  it.each([1, 2, 3, 4] as const)("fills %i of the four rank bars and keeps the word", (rank) => {
    const { container } = render(<JudgementChip rank={rank}>Word</JudgementChip>);
    const chip = container.firstElementChild;
    expect(chip).toHaveAttribute("data-rank", String(rank));
    expect(chip).toHaveTextContent(/^Word$/);
    const glyph = chip?.querySelector("svg");
    expect(glyph).toHaveAttribute("aria-hidden", "true");
    expect(glyph?.querySelectorAll("rect")).toHaveLength(4);
    expect(glyph?.querySelectorAll('rect[data-filled="true"]')).toHaveLength(rank);
  });

  it("makes only the top rank a solid chip", () => {
    const { container } = render(
      <>
        <JudgementChip rank={4}>Critical</JudgementChip>
        <JudgementChip rank={3}>High</JudgementChip>
        <JudgementChip rank={2}>Medium</JudgementChip>
        <JudgementChip rank={1}>Low</JudgementChip>
      </>,
    );
    const chips = Array.from(container.querySelectorAll("[data-rank]"));
    expect(chips.map((chip) => chip.classList.contains("bg-error"))).toEqual([
      true,
      false,
      false,
      false,
    ]);
    expect(chips[0]).toHaveClass("text-white");
    expect(chips[1]).toHaveClass("bg-alarm", "text-error", "border-error/30");
    expect(chips[2]).toHaveClass("bg-flag", "text-ink");
    expect(chips[3]).toHaveClass("bg-surface", "text-ink", "border-rule-strong");
    for (const chip of chips) {
      expect(chip).toHaveClass("rounded-xs", "border");
    }
  });
});

describe("ProvenanceTag", () => {
  it("is an outlined tag with no fill by default", () => {
    render(<ProvenanceTag>Rules engine</ProvenanceTag>);
    const tag = screen.getByText("Rules engine");
    expect(tag).toHaveClass("border", "border-rule-strong", "text-ink-2", "rounded-xs");
    expect(tag.className).not.toMatch(/\bbg-/);
  });

  it("uses the highlighter for samples and keeps its title", () => {
    render(
      <ProvenanceTag tone="highlight" title="A read-only sample">
        Sample
      </ProvenanceTag>,
    );
    const tag = screen.getByText("Sample");
    expect(tag).toHaveClass("bg-flag", "border-rule-strong");
    expect(tag).toHaveAttribute("title", "A read-only sample");
  });
});

/** FRONTEND_DESIGN.md §5. */
describe("DataTable", () => {
  function renderTable(density?: "default" | "compact") {
    return render(
      <TableRegion label="Findings table">
        <DataTable caption="Findings" density={density}>
          <thead>
            <tr>
              <HeaderCell>Finding</HeaderCell>
              <HeaderCell numeric>Row</HeaderCell>
            </tr>
          </thead>
          <tbody>
            <Row>
              <Cell>Formula injection</Cell>
              <Cell numeric>123</Cell>
            </Row>
            <Row interactive>
              <Cell>Outlier</Cell>
              <Cell numeric>−1,200.00</Cell>
            </Row>
          </tbody>
        </DataTable>
      </TableRegion>,
    );
  }

  it("scrolls inside a focusable, labelled region on a surface frame", () => {
    renderTable();
    const region = screen.getByRole("region", { name: "Findings table" });
    expect(region).toHaveAttribute("tabindex", "0");
    expect(region).toHaveClass(
      "overflow-x-auto",
      "bg-surface",
      "border",
      "border-rule",
      "rounded-lg",
    );
    expect(within(region).getByRole("table", { name: "Findings" })).toHaveClass("w-full");
  });

  it("uses 36px rows by default: 20px lines and 8px vertical padding", () => {
    renderTable();
    for (const cell of screen.getAllByRole("cell")) {
      expect(cell).toHaveClass("py-2", "px-3", "text-ui");
    }
  });

  it("uses 28px rows when compact: 4px vertical padding", () => {
    renderTable("compact");
    for (const cell of screen.getAllByRole("cell")) {
      expect(cell).toHaveClass("py-1", "px-3", "text-ui");
      expect(cell).not.toHaveClass("py-2");
    }
  });

  it("styles the header row as sunken, label-sized and ruled", () => {
    renderTable();
    for (const header of screen.getAllByRole("columnheader")) {
      expect(header).toHaveAttribute("scope", "col");
      expect(header).toHaveClass(
        "bg-sunken",
        "text-label",
        "text-ink-3",
        "font-medium",
        "border-b",
        "border-rule-strong",
      );
    }
  });

  it("right-aligns numbers with lining tabular figures, header included", () => {
    renderTable();
    const numericHeader = screen.getByRole("columnheader", { name: "Row" });
    expect(numericHeader).toHaveClass("text-right");
    const amount = screen.getByRole("cell", { name: "−1,200.00" });
    expect(amount).toHaveClass("text-right", "tabular-nums", "lining-nums");
    expect(screen.getByRole("cell", { name: "Outlier" })).toHaveClass("text-left");
  });

  it("divides rows with a hairline and highlights only interactive rows", () => {
    renderTable();
    const [, plain, interactive] = screen.getAllByRole("row");
    expect(plain).toHaveClass("border-b", "border-rule");
    expect(plain?.className).not.toMatch(/hover:/);
    expect(interactive).toHaveClass("hover:bg-sunken");
  });
});

/** FRONTEND_DESIGN.md §3.3. */
describe("surfaces", () => {
  it("Panel is a surface with a hairline, 8px radius and 16/24px padding", () => {
    render(<Panel aria-label="Report">Body</Panel>);
    const panel = screen.getByLabelText("Report");
    expect(panel.tagName).toBe("SECTION");
    expect(panel).toHaveClass("bg-surface", "border", "border-rule", "rounded-lg", "p-4", "md:p-6");
  });

  it("Panel can render as another element", () => {
    render(
      <Panel as="div" data-testid="plain">
        Body
      </Panel>,
    );
    expect(screen.getByTestId("plain").tagName).toBe("DIV");
  });

  it("Inset is a sunken well with a hairline", () => {
    render(<Inset data-testid="well">Payload</Inset>);
    expect(screen.getByTestId("well")).toHaveClass(
      "bg-sunken",
      "border",
      "border-rule",
      "rounded-md",
    );
  });

  it("Identifier sets ids in the monospace face on a sunken chip", () => {
    render(<Identifier>TXN-005</Identifier>);
    const id = screen.getByText("TXN-005");
    expect(id.tagName).toBe("CODE");
    expect(id).toHaveClass("font-mono", "bg-sunken", "border", "border-rule", "rounded-xs");
  });
});
