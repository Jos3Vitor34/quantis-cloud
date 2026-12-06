import { readFile } from "node:fs/promises";
import { describe, expect, it } from "vitest";

/**
 * The tab icon: before it existed, every page load asked for /favicon.ico and got a 404. It is
 * drawn with the ledger's own materials (FRONTEND_DESIGN.md §2–§3): ink on ledger paper with a
 * hairline, a "Q" over the carried total's double rule.
 */
const read = (path: string) => readFile(new URL(path, import.meta.url), "utf8");

const INDEX_HTML = await read("../index.html");
const FAVICON = await read("../public/favicon.svg");
const INDEX_CSS = await read("../src/index.css");

const hexColors = (text: string) =>
  [...text.matchAll(/#[0-9a-f]{6}\b/gi)].map(([color]) => color.toLowerCase());

describe("favicon", () => {
  it("is declared by the page as an SVG icon served from the site root", () => {
    expect(INDEX_HTML).toContain('<link rel="icon" type="image/svg+xml" href="/favicon.svg" />');
  });

  it("is a square SVG document", () => {
    expect(FAVICON).toMatch(/^<svg xmlns="http:\/\/www\.w3\.org\/2000\/svg"/);
    expect(FAVICON).toContain('viewBox="0 0 32 32"');
  });

  it("uses only design-system colours", () => {
    const tokens = new Set(hexColors(INDEX_CSS));
    const used = hexColors(FAVICON);

    expect(used.length).toBeGreaterThan(0);
    for (const color of used) {
      expect(tokens, `${color} is not a token in src/index.css`).toContain(color);
    }
  });

  it("draws no gradient, filter, shadow or text that needs a web font", () => {
    for (const forbidden of ["Gradient", "<filter", "shadow", "blur", "<text", "<image"]) {
      expect(FAVICON).not.toContain(forbidden);
    }
  });
});
