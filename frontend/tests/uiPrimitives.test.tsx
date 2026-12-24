import { act, render, screen, within } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { useState } from "react";
import { describe, expect, it } from "vitest";

import {
  JudgementChip,
  lifecycleOf,
  ProvenanceTag,
  severityRank,
  StatusMark,
  tierRank,
} from "../src/components/ui/Badges";
import {
  Cell,
  DataTable,
  HeaderCell,
  Row,
  RowHeaderCell,
  TableRegion,
} from "../src/components/ui/DataTable";
import { KeyFigure, splitMinorUnits } from "../src/components/ui/KeyFigure";
import { MasterDetail } from "../src/components/ui/MasterDetail";
import { SlideOver } from "../src/components/ui/SlideOver";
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
    expect(chips[0]).toHaveClass("text-on-error");
    expect(chips[1]).toHaveClass("bg-alarm", "text-error", "border-error/30");
    expect(chips[2]).toHaveClass("bg-flag", "text-on-flag");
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
    expect(tag).toHaveClass("bg-flag", "text-on-flag", "border-rule-strong");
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

  it("renders a row header with the row's density and a medium weight", () => {
    render(
      <TableRegion label="Profile table">
        <DataTable caption="Profile" density="compact">
          <tbody>
            <Row>
              <RowHeaderCell>amount_usd</RowHeaderCell>
              <Cell numeric>4</Cell>
            </Row>
          </tbody>
        </DataTable>
      </TableRegion>,
    );
    const header = screen.getByRole("rowheader", { name: "amount_usd" });
    expect(header).toHaveAttribute("scope", "row");
    expect(header).toHaveClass("py-1", "px-3", "text-ui", "font-medium", "text-left");
    expect(screen.getByRole("row", { name: "amount_usd 4" })).toBeInTheDocument();
  });

  it("divides rows with a hairline and highlights only interactive rows", () => {
    renderTable();
    const [, plain, interactive] = screen.getAllByRole("row");
    expect(plain).toHaveClass("border-b", "border-rule");
    expect(plain?.className).not.toMatch(/hover:/);
    expect(interactive).toHaveClass("hover:bg-sunken");
  });
});

/** FRONTEND_DESIGN.md §2 and §7: the carried total. */
describe("KeyFigure", () => {
  it.each([
    ["$143,000.00", ["$143,000", ".00", ""]],
    ["€1,250.50", ["€1,250", ".50", ""]],
    ["10.00 NOTCODE", ["10", ".00", " NOTCODE"]],
    ["−$5,291.86", ["−$5,291", ".86", ""]],
    ["¥1,250", ["¥1,250", "", ""]],
    ["92.55", ["92", ".55", ""]],
    ["1,250", ["1,250", "", ""]],
  ])("splits %s into whole, minor units and suffix", (value, parts) => {
    expect(splitMinorUnits(value)).toEqual(parts);
  });

  it("sets the minor units smaller, keeps the whole text and rules it twice", () => {
    render(<KeyFigure value="$143,000.00" data-testid="total" />);
    const figure = screen.getByTestId("total");
    expect(figure).toHaveTextContent(/^\$143,000\.00$/);
    expect(figure).toHaveClass(
      "font-display",
      "text-figure",
      "tabular-nums",
      "lining-nums",
      "border-b-4",
      "border-double",
      "border-ink",
    );
    expect(screen.getByText(".00")).toHaveClass("text-[0.6em]", "text-ink-2");
  });

  it("wraps a long figure only after a thousands separator, never inside it", () => {
    const { container } = render(<KeyFigure value="US$ 12.283.900,00" data-testid="total" />);
    const figure = screen.getByTestId("total");
    expect(figure).toHaveTextContent(/^US\$ 12\.283\.900,00$/);
    expect(figure).not.toHaveClass("[overflow-wrap:anywhere]");
    const breaks = container.querySelectorAll("wbr");
    expect([...breaks].map((wbr) => wbr.previousSibling?.textContent)).toEqual(["US$ 12.", "283."]);
  });

  it("can drop the rule and use the smaller step", () => {
    render(<KeyFigure value="$9.10" ruled={false} size="h2" data-testid="plain" />);
    const figure = screen.getByTestId("plain");
    expect(figure).toHaveClass("text-h2");
    expect(figure).not.toHaveClass("border-double");
  });
});

/** FRONTEND_DESIGN.md §6. */
describe("MasterDetail", () => {
  it("is a named region with a rail before the detail, side by side from lg", () => {
    render(
      <MasterDetail
        title="Transaction batches"
        description="Screen payments."
        rail={<p>The list</p>}
      >
        <p>The detail</p>
      </MasterDetail>,
    );
    const region = screen.getByRole("region", { name: "Transaction batches" });
    expect(within(region).getByRole("heading", { level: 2, name: "Transaction batches" })).toHaveClass(
      "font-display",
      "text-h2",
    );
    expect(within(region).getByText("Screen payments.")).toHaveClass("text-ink-2");
    const rail = within(region).getByText("The list").parentElement;
    const detail = within(region).getByText("The detail").parentElement;
    expect(rail).toHaveClass("rounded-lg", "border", "border-rule", "bg-surface");
    expect(rail?.parentElement).toHaveClass("grid", "lg:grid-cols-[280px_minmax(0,1fr)]");
    expect(detail).toHaveClass("min-w-0");
    expect(rail?.compareDocumentPosition(detail as Node)).toBe(Node.DOCUMENT_POSITION_FOLLOWING);
  });
});

/** FRONTEND_DESIGN.md §3.3. */
describe("SlideOver", () => {
  function Drawer() {
    const [open, setOpen] = useState(false);
    // Held here, so each key renders the drawer again, as a poll in the workspace does.
    const [text, setText] = useState("");
    return (
      <>
        <button
          type="button"
          onClick={() => {
            setOpen(true);
          }}
        >
          Open
        </button>
        <SlideOver
          open={open}
          title="Drawer"
          closeLabel="Close"
          onClose={() => {
            setOpen(false);
          }}
        >
          <input
            aria-label="Inside"
            value={text}
            onChange={(event) => {
              setText(event.target.value);
            }}
          />
          <input type="hidden" name="last" value="never takes the focus" />
        </SlideOver>
      </>
    );
  }

  it("takes the focus when it opens, so the keyboard starts inside it", async () => {
    render(<Drawer />);

    await userEvent.click(screen.getByRole("button", { name: "Open" }));

    expect(screen.getByRole("dialog", { name: "Drawer" })).toHaveFocus();
    await userEvent.tab();
    expect(screen.getByRole("button", { name: "Close" })).toHaveFocus();
  });

  it("does not take the focus back from its own fields while it stays open", async () => {
    render(<Drawer />);
    await userEvent.click(screen.getByRole("button", { name: "Open" }));

    await userEvent.type(screen.getByLabelText("Inside"), "abc");

    expect(screen.getByLabelText("Inside")).toHaveFocus();
    expect(screen.getByLabelText("Inside")).toHaveValue("abc");
  });

  it("gives the focus back to what opened it", async () => {
    render(<Drawer />);
    await userEvent.click(screen.getByRole("button", { name: "Open" }));

    await userEvent.keyboard("{Escape}");

    expect(screen.queryByRole("dialog")).not.toBeInTheDocument();
    expect(screen.getByRole("button", { name: "Open" })).toHaveFocus();
  });

  it("goes from its last control back to its first one, and the other way with Shift", async () => {
    render(<Drawer />);
    await userEvent.click(screen.getByRole("button", { name: "Open" }));
    await userEvent.click(screen.getByLabelText("Inside"));

    await userEvent.tab();
    expect(screen.getByRole("button", { name: "Close" })).toHaveFocus();

    await userEvent.tab({ shift: true });
    expect(screen.getByLabelText("Inside")).toHaveFocus();
  });

  it("goes to its last control with Shift+Tab as soon as it opens", async () => {
    render(<Drawer />);
    await userEvent.click(screen.getByRole("button", { name: "Open" }));

    await userEvent.tab({ shift: true });

    expect(screen.getByLabelText("Inside")).toHaveFocus();
  });

  it("brings the focus back in when it is no longer on any control", async () => {
    render(<Drawer />);
    await userEvent.click(screen.getByRole("button", { name: "Open" }));
    act(() => {
      screen.getByRole("dialog").blur();
    });

    await userEvent.tab();

    expect(screen.getByRole("button", { name: "Close" })).toHaveFocus();
  });
});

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
