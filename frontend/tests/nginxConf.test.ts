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

  it("turns off the browser features the app never asks for", () => {
    expect(rendered).toContain(
      'add_header Permissions-Policy "camera=(), microphone=(), geolocation=(), payment=(), usb=()" always;',
    );
  });

  it("does not say which nginx version answers", () => {
    expect(rendered.split("\n").map((line) => line.trim())).toContain("server_tokens off;");
  });

  it("sends every header on error responses too", () => {
    const headerLines = rendered
      .split("\n")
      .filter((line) => line.trimStart().startsWith("add_header"));
    expect(headerLines).toHaveLength(6);
    for (const line of headerLines) {
      expect(line.trimEnd()).toMatch(/ always;$/);
    }
  });

  it("compresses text assets, also behind Cloud Run's front end", () => {
    // Cloud Run adds a Via header, and nginx leaves such requests uncompressed by default.
    const directives = rendered.split("\n").map((line) => line.trim());
    expect(directives).toContain("gzip on;");
    expect(directives).toContain("gzip_proxied any;");
    expect(directives).toContain("gzip_vary on;");
    const types = directives.find((line) => line.startsWith("gzip_types "));
    for (const type of ["text/css", "application/javascript", "text/javascript", "image/svg+xml"]) {
      expect(types).toContain(type);
    }
  });

  it("refuses a template without the placeholder", () => {
    expect(() => renderNginxConf("server {}", "https://api.example.com")).toThrow();
  });
});
