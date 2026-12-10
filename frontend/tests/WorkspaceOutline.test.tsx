import { act, render, screen } from "@testing-library/react";
import { afterEach, describe, expect, it, vi } from "vitest";

import { SECTION_IDS, WorkspaceOutline } from "../src/components/WorkspaceOutline";

/** jsdom's viewport is 768px tall, so the reading line sits at 30% of it: 230.4px. */
const VIEWPORT = 768;

/** Places each audit section at [top, bottom) in viewport coordinates. */
function layOut(sections: Partial<Record<keyof typeof SECTION_IDS, [number, number]>>) {
  document.body.querySelectorAll("[data-test-section]").forEach((node) => {
    node.remove();
  });
  for (const [key, [top, bottom]] of Object.entries(sections)) {
    const section = document.createElement("section");
    section.id = SECTION_IDS[key as keyof typeof SECTION_IDS];
    section.dataset.testSection = "";
    section.getBoundingClientRect = () =>
      ({ top, bottom, height: bottom - top, left: 0, right: 800, width: 800, x: 0, y: top }) as DOMRect;
    document.body.append(section);
  }
}

function scrollPage(pageHeight = 5000, scrollY = 1000) {
  Object.defineProperty(document.documentElement, "scrollHeight", {
    configurable: true,
    value: pageHeight,
  });
  Object.defineProperty(window, "scrollY", { configurable: true, value: scrollY });
  act(() => {
    window.dispatchEvent(new Event("scroll"));
  });
}

function current(): string | null {
  const outline = screen.getByRole("complementary", { name: "On this page" });
  return outline.querySelector('[aria-current="location"]')?.textContent ?? null;
}

afterEach(() => {
  document.body.querySelectorAll("[data-test-section]").forEach((node) => {
    node.remove();
  });
});

describe("WorkspaceOutline scroll-spy", () => {
  it("highlights the section that crosses the reading line, however tall it is", () => {
    render(<WorkspaceOutline variant="sidebar" activeModule="audits" />);
    layOut({ overview: [-900, -400], executive: [-400, 1800], patterns: [1800, 2400] });
    scrollPage();
    expect(current()).toBe("Executive report");

    layOut({ executive: [-1900, 100], patterns: [100, 700], remediation: [700, 1200] });
    scrollPage();
    expect(current()).toBe("Risk patterns");
  });

  it("highlights a heading anchor nested inside a taller section once it passes the line", () => {
    render(<WorkspaceOutline variant="sidebar" activeModule="audits" />);
    // On the Risks tab, patterns and remediation are 24px anchors inside the executive section.
    layOut({ executive: [-748, 1518], patterns: [-10, 14], remediation: [911, 935] });
    scrollPage();
    expect(current()).toBe("Risk patterns");
  });

  it("keeps the switched tab's section lit while the page settles, then follows scrolling", () => {
    vi.useFakeTimers();
    try {
      const { rerender } = render(
        <WorkspaceOutline variant="sidebar" activeModule="audits" activeTabKey="risks" />,
      );
      layOut({ executive: [-216, 473], benford: [497, 1158] });
      rerender(<WorkspaceOutline variant="sidebar" activeModule="audits" activeTabKey="benford" />);
      scrollPage(); // scroll anchoring after the tab's content swap
      expect(current()).toBe("Benford chart");

      act(() => {
        vi.advanceTimersByTime(1000);
      });
      layOut({ executive: [-700, -10], benford: [10, 670] });
      scrollPage();
      expect(current()).toBe("Benford chart");
      layOut({ executive: [-216, 473], benford: [497, 1158] });
      scrollPage();
      expect(current()).toBe("Executive report");
    } finally {
      vi.useRealTimers();
    }
  });

  it("highlights the last section once the page is scrolled to the bottom", () => {
    render(<WorkspaceOutline variant="sidebar" activeModule="audits" />);
    layOut({ findings: [-1400, 500], columns: [500, 760] });
    scrollPage(3000, 3000 - VIEWPORT);
    expect(current()).toBe("Column profile");
  });
});
