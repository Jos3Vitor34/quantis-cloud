import { act, render, screen } from "@testing-library/react";
import { afterEach, describe, expect, it } from "vitest";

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

  it("highlights the next section when the reading line falls in a gap, such as the tab bar", () => {
    render(<WorkspaceOutline variant="sidebar" activeModule="audits" />);
    layOut({ executive: [-1200, 180], benford: [260, 1100] });
    scrollPage();
    expect(current()).toBe("Benford chart");
  });

  it("highlights the last section once the page is scrolled to the bottom", () => {
    render(<WorkspaceOutline variant="sidebar" activeModule="audits" />);
    layOut({ findings: [-1400, 500], columns: [500, 760] });
    scrollPage(3000, 3000 - VIEWPORT);
    expect(current()).toBe("Column profile");
  });
});
