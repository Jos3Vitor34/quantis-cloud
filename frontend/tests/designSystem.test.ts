/// <reference types="vite/client" />
import { readFile } from "node:fs/promises";
import { describe, expect, it } from "vitest";

/**
 * FRONTEND_DESIGN.md §3 and §8: the tokens exist, the fonts are self-hosted, and no
 * source file uses a gradient, shadow, blur or backdrop utility.
 */
const SCRIPTS = import.meta.glob<string>("../src/**/*.{ts,tsx}", {
  query: "?raw",
  import: "default",
  eager: true,
});

// Vitest turns every `.css` import into an empty module, so stylesheets come from disk.
const STYLESHEET_PATHS = Object.keys(import.meta.glob("../src/**/*.css"));
const STYLESHEETS = Object.fromEntries(
  await Promise.all(
    STYLESHEET_PATHS.map(
      async (path) => [path, await readFile(new URL(path, import.meta.url), "utf8")] as const,
    ),
  ),
);

const SOURCES: Record<string, string> = { ...SCRIPTS, ...STYLESHEETS };

const INDEX_CSS = SOURCES["../src/index.css"] ?? "";
const MAIN_TSX = SOURCES["../src/main.tsx"] ?? "";

/** Tailwind utilities and CSS properties that draw depth or glow (§3.1). */
const BANNED = [
  /(?<![\w-])(?:inset-|text-|drop-)?shadow(?![\w])/,
  /box-shadow/,
  /gradient/,
  // Tailwind v4's gradient utilities: bg-linear-to-r, bg-radial, bg-conic-180, ...
  /(?<![\w-])bg-(?:linear|radial|conic)(?![\w])/,
  /(?<![\w.-])blur(?![\w(])/,
  /blur-/,
  /backdrop-/,
];

describe("design tokens", () => {
  it.each([
    ["--color-ledger", "#eef2ec"],
    ["--color-surface", "#fcfdfb"],
    ["--color-sunken", "#e4eae2"],
    ["--color-rule", "#c9d3cb"],
    ["--color-rule-strong", "#9fb0a4"],
    ["--color-ink", "#14202b"],
    ["--color-ink-2", "#45525e"],
    ["--color-ink-3", "#5f6b76"],
    ["--color-pen", "#1f4fd8"],
    ["--color-pen-deep", "#173ba3"],
    ["--color-pen-tint", "#dfe7fb"],
    ["--color-flag", "#f3d98b"],
    ["--color-alarm", "#f6d6d1"],
    ["--color-error", "#9b1c1c"],
    ["--color-clear", "#1f6b45"],
    ["--color-clear-tint", "#d8eadf"],
  ])("defines %s as %s", (token, value) => {
    expect(INDEX_CSS).toMatch(new RegExp(`${token}:\\s*${value};`, "i"));
  });

  it.each([
    ["--font-display", "Source Serif 4 Variable"],
    ["--font-sans", "Source Sans 3 Variable"],
    ["--font-mono", "Source Code Pro Variable"],
  ])("puts the self-hosted face first in %s", (token, family) => {
    expect(INDEX_CSS).toMatch(new RegExp(`${token}:\\s*"${family}",`));
  });

  it.each([
    ["--text-label", "0.8125rem", "1.125rem"],
    ["--text-ui", "0.875rem", "1.25rem"],
    ["--text-prose", "1rem", "1.625rem"],
    ["--text-h3", "1.125rem", "1.5rem"],
    ["--text-h2", "1.3125rem", "1.75rem"],
    ["--text-h1", "1.5rem", "2rem"],
    ["--text-figure", "2.25rem", "2.5rem"],
    ["--text-display", "3rem", "3.25rem"],
  ])("sets the %s step to %s on %s", (token, size, lineHeight) => {
    expect(INDEX_CSS).toMatch(new RegExp(`${token}:\\s*${size};`));
    expect(INDEX_CSS).toMatch(new RegExp(`${token}--line-height:\\s*${lineHeight};`));
  });

  it("loads all three faces from the installed packages, never from a CDN", () => {
    expect(MAIN_TSX).toContain('import "@fontsource-variable/source-serif-4/opsz.css";');
    expect(MAIN_TSX).toContain('import "@fontsource-variable/source-sans-3";');
    expect(MAIN_TSX).toContain('import "@fontsource-variable/source-code-pro";');
    for (const source of Object.values(SOURCES)) {
      expect(source).not.toMatch(/fonts\.(googleapis|gstatic)\.com/);
    }
  });
});

describe("no depth or glow effects in frontend/src", () => {
  it("scans a non-empty set of sources", () => {
    expect(Object.keys(SCRIPTS).length).toBeGreaterThan(10);
    expect(STYLESHEET_PATHS).toContain("../src/index.css");
    expect(INDEX_CSS).toContain("@theme");
  });

  it.each(Object.entries(SOURCES))("%s uses no shadow, gradient, blur or backdrop", (_, source) => {
    for (const pattern of BANNED) {
      expect(source).not.toMatch(pattern);
    }
  });
});
