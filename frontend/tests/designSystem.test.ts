/// <reference types="vite/client" />
import { readFile } from "node:fs/promises";
import { createElement, createRef } from "react";
import { render, screen } from "@testing-library/react";
import { describe, expect, it } from "vitest";

import { Button } from "../src/components/ui/Button";
import { FIELD, FIELD_LABEL } from "../src/components/ui/controls";
import { Input } from "../src/components/ui/Input";
import packageJson from "../package.json";

/**
 * FRONTEND_DESIGN.md §3 and §8: the tokens exist, the fonts are self-hosted, elevation and
 * motion use semantic tokens with `prefers-reduced-motion` support, and no script uses raw
 * Tailwind palette colors.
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
    ["--color-on-pen", "#ffffff"],
    ["--color-on-flag", "#14202b"],
    ["--color-on-error", "#ffffff"],
  ])("defines %s as %s", (token, value) => {
    expect(INDEX_CSS).toMatch(new RegExp(`${token}:\\s*${value};`, "i"));
  });

  it.each([
    ["--font-display", "Plus Jakarta Sans Variable"],
    ["--font-sans", "DM Sans Variable"],
    ["--font-mono", "Roboto Mono Variable"],
  ])("puts the self-hosted face first in %s", (token, family) => {
    expect(INDEX_CSS).toMatch(new RegExp(`${token}:\\s*"${family}",`));
  });

  it.each([
    ["--text-caption", "0.75rem", "1rem"],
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

  it("installs only the font packages main.tsx loads", () => {
    const fontPackages = Object.keys(packageJson.dependencies).filter((name) =>
      name.startsWith("@fontsource"),
    );
    expect(fontPackages.filter((name) => !MAIN_TSX.includes(`"${name}`))).toEqual([]);
  });

  it("loads all three faces from the installed packages, never from a CDN", () => {
    expect(MAIN_TSX).toContain('import "@fontsource-variable/plus-jakarta-sans";');
    expect(MAIN_TSX).toContain('import "@fontsource-variable/dm-sans";');
    expect(MAIN_TSX).toContain('import "@fontsource-variable/roboto-mono";');
    for (const source of Object.values(SOURCES)) {
      expect(source).not.toMatch(/fonts\.(googleapis|gstatic)\.com/);
    }
  });
});

describe("night ledger dark theme", () => {
  const MEDIA_DARK_BLOCK =
    INDEX_CSS.match(
      /@media\s*\(prefers-color-scheme:\s*dark\)\s*\{\s*:root:not\(\[data-theme="light"\]\)\s*\{([\s\S]*?)\}\s*\}/,
    )?.[1] ?? "";
  const ATTR_DARK_BLOCK = INDEX_CSS.match(/\[data-theme="dark"\]\s*\{([\s\S]*?)\}/)?.[1] ?? "";
  const ATTR_LIGHT_BLOCK = INDEX_CSS.match(/\[data-theme="light"\]\s*\{([\s\S]*?)\}/)?.[1] ?? "";

  it("supports OS preference, [data-theme=dark], and [data-theme=light] manual override", () => {
    expect(MEDIA_DARK_BLOCK).toContain("color-scheme: dark;");
    expect(ATTR_DARK_BLOCK).toContain("color-scheme: dark;");
    expect(ATTR_LIGHT_BLOCK).toContain("color-scheme: light;");
  });

  it.each([
    ["--color-ledger", "#111815"],
    ["--color-surface", "#18201c"],
    ["--color-sunken", "#0c120f"],
    ["--color-rule", "#2a3530"],
    ["--color-rule-strong", "#3d4a44"],
    ["--color-ink", "#e6ece7"],
    ["--color-ink-2", "#a9b5ae"],
    ["--color-ink-3", "#87948d"],
    ["--color-pen", "#7b9bff"],
    ["--color-pen-deep", "#a3b8ff"],
    ["--color-pen-tint", "#1c2747"],
    ["--color-flag", "#4a3f1a"],
    ["--color-alarm", "#3d1f1c"],
    ["--color-error", "#ff9a8f"],
    ["--color-clear", "#7fd1a3"],
    ["--color-clear-tint", "#16301f"],
    ["--color-on-pen", "#111815"],
    ["--color-on-flag", "#f3d98b"],
    ["--color-on-error", "#111815"],
  ])("overrides %s to %s in both system dark and [data-theme=dark]", (token, value) => {
    const pattern = new RegExp(`${token}:\\s*${value};`, "i");
    expect(MEDIA_DARK_BLOCK).toMatch(pattern);
    expect(ATTR_DARK_BLOCK).toMatch(pattern);
  });
});

describe("Button and Input primitives", () => {
  it("Button defaults to secondary, type=button, and forwards refs", () => {
    const ref = createRef<HTMLButtonElement>();
    render(createElement(Button, { ref }, "Export"));
    const button = screen.getByRole("button", { name: "Export" });
    expect(ref.current).toBe(button);
    expect(button).toHaveAttribute("type", "button");
    expect(button).toHaveClass(
      "border",
      "border-rule-strong",
      "bg-surface",
      "text-ink",
      "rounded-md",
      "focus-visible:outline-2",
      "focus-visible:outline-pen",
    );
  });

  it("Button primary variant uses semantic contrast token text-on-pen", () => {
    render(createElement(Button, { variant: "primary", type: "submit", block: true }, "Save"));
    const button = screen.getByRole("button", { name: "Save" });
    expect(button).toHaveAttribute("type", "submit");
    expect(button).toHaveClass("bg-pen", "text-on-pen", "flex", "w-full");
    expect(button).not.toHaveClass("text-white");
  });

  it("Input sits on bg-sunken with rule-strong hairline, forwards refs, and matches FIELD", () => {
    const ref = createRef<HTMLInputElement>();
    render(createElement(Input, { ref, "aria-label": "Account", placeholder: "1001" }));
    const input = screen.getByRole("textbox", { name: "Account" });
    expect(ref.current).toBe(input);
    expect(input).toHaveClass(
      "bg-sunken",
      "border",
      "border-rule-strong",
      "rounded-md",
      "text-base",
      "text-ink",
      "focus-visible:outline-2",
      "focus-visible:outline-pen",
    );
    expect(FIELD).toContain("bg-sunken");
    expect(FIELD_LABEL).toContain("text-ink-3");
  });
});

describe("elevation and motion tokens in frontend/src", () => {
  it("scans a non-empty set of sources", () => {
    expect(Object.keys(SCRIPTS).length).toBeGreaterThan(10);
    expect(STYLESHEET_PATHS).toContain("../src/index.css");
    expect(INDEX_CSS).toContain("@theme");
  });

  it.each([
    "--shadow-control",
    "--shadow-panel",
    "--shadow-panel-hover",
    "--shadow-primary",
    "--animate-fade-up",
    "--animate-scan-row",
    "--animate-bar-grow",
    "--animate-shimmer",
  ])("defines %s in index.css", (token) => {
    expect(INDEX_CSS).toContain(`${token}:`);
  });

  it("honors prefers-reduced-motion globally", () => {
    expect(INDEX_CSS).toMatch(/@media\s*\(prefers-reduced-motion:\s*reduce\)/);
  });
});

const HARDCODED_COLORS = [
  /\b(?:text|bg|border)-(?:white|black)\b/,
  /\b(?:text|bg|border)-(?:slate|gray|zinc|neutral|stone|red|blue|green|yellow|amber|emerald|indigo|sky|rose)-\d/,
];

describe("semantic colors only in frontend/src scripts", () => {
  it.each(Object.entries(SCRIPTS))("%s uses no hardcoded palette colors", (_, source) => {
    for (const pattern of HARDCODED_COLORS) {
      expect(source).not.toMatch(pattern);
    }
  });
});
