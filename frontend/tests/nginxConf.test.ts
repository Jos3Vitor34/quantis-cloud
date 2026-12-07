import { readFileSync } from "node:fs";
import { join } from "node:path";
import { describe, expect, it } from "vitest";

import { apiOrigin, renderNginxConf } from "../scripts/nginxConf";

// Vitest runs from frontend/ (jsdom gives import.meta.url a non-file scheme).
const TEMPLATE = readFileSync(join(process.cwd(), "nginx.conf.template"), "utf8");

describe("apiOrigin", () => {
  it("keeps only scheme, host and port", () => {
    expect(apiOrigin("https://api.example.com/v1/")).toBe("https://api.example.com");
    expect(apiOrigin("http://127.0.0.1:8000")).toBe("http://127.0.0.1:8000");
    expect(apiOrigin("https://quantis-api-1.us-central1.run.app/")).toBe(
      "https://quantis-api-1.us-central1.run.app",
    );
  });

  it("falls back to the bundle's default API when unset", () => {
    expect(apiOrigin(undefined)).toBe("http://localhost:8000");
    expect(apiOrigin("")).toBe("http://localhost:8000");
  });

  it("refuses anything that is not an http(s) URL", () => {
    expect(() => apiOrigin("javascript:alert(1)")).toThrow();
    expect(() => apiOrigin("not a url")).toThrow();
    expect(() => apiOrigin("ftp://files.example.com")).toThrow();
  });
});

describe("renderNginxConf", () => {
  const rendered = renderNginxConf(TEMPLATE, "https://api.example.com/v1/");

  it("allows the browser to reach the API origin and nothing else", () => {
    expect(rendered).toContain(
      "add_header Content-Security-Policy \"default-src 'self'; script-src 'self'; " +
        "style-src 'self'; style-src-attr 'unsafe-inline'; img-src 'self' data:; " +
        "font-src 'self' data:; connect-src 'self' https://api.example.com; " +
        "frame-ancestors 'none'; base-uri 'self'; form-action 'self'; object-src 'none'\" always;",
    );
    expect(rendered).not.toContain("__API_ORIGIN__");
  });

  it("sends HSTS and keeps the existing security headers", () => {
    expect(rendered).toContain(
      'add_header Strict-Transport-Security "max-age=31536000; includeSubDomains" always;',
    );
    expect(rendered).toContain('add_header X-Content-Type-Options "nosniff" always;');
    expect(rendered).toContain('add_header X-Frame-Options "DENY" always;');
    expect(rendered).toContain(
      'add_header Referrer-Policy "strict-origin-when-cross-origin" always;',
    );
  });

  it("sends every header on error responses too", () => {
    const headerLines = rendered
      .split("\n")
      .filter((line) => line.trimStart().startsWith("add_header"));
    expect(headerLines).toHaveLength(5);
    for (const line of headerLines) {
      expect(line.trimEnd()).toMatch(/ always;$/);
    }
  });

  it("refuses a template without the placeholder", () => {
    expect(() => renderNginxConf("server {}", "https://api.example.com")).toThrow();
  });
});
