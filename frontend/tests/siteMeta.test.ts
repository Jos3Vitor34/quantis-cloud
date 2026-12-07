import { readFileSync } from "node:fs";
import { join } from "node:path";
import { describe, expect, it } from "vitest";

import { SITE_DESCRIPTION, siteMetaPlugin, siteMetaTags } from "../vite/siteMeta";

describe("siteMetaTags", () => {
  it("adds nothing without a public site URL", () => {
    expect(siteMetaTags(undefined)).toBe("");
    expect(siteMetaTags("   ")).toBe("");
  });

  it("describes the site with absolute Open Graph URLs", () => {
    const tags = siteMetaTags("https://quantis-web.example.run.app/");

    expect(tags).toContain('<meta property="og:type" content="website" />');
    expect(tags).toContain('<meta property="og:title" content="Quantis Cloud" />');
    expect(tags).toContain(`<meta property="og:description" content="${SITE_DESCRIPTION}" />`);
    expect(tags).toContain(
      '<meta property="og:url" content="https://quantis-web.example.run.app/" />',
    );
    expect(tags).toContain(
      '<meta property="og:image" content="https://quantis-web.example.run.app/og-image.png" />',
    );
    expect(tags).toContain('<meta property="og:image:width" content="1200" />');
    expect(tags).toContain('<meta property="og:image:height" content="630" />');
    expect(tags).toContain('<meta name="twitter:card" content="summary_large_image" />');
  });

  it("uses the site origin even when the URL carries a path", () => {
    expect(siteMetaTags("https://example.com/app")).toContain(
      '<meta property="og:image" content="https://example.com/og-image.png" />',
    );
  });

  it("refuses a URL that is not http(s)", () => {
    expect(() => siteMetaTags("javascript:alert(1)")).toThrow();
  });
});

describe("siteMetaPlugin", () => {
  it("inserts the tags just before </head>", () => {
    const plugin = siteMetaPlugin("https://example.com");
    const transform = plugin.transformIndexHtml;
    expect(typeof transform).toBe("function");
    const html = (transform as (html: string) => string)("<head><title>x</title></head>");

    expect(html).toMatch(/<title>x<\/title>\s*<meta property="og:type"[\s\S]*\/>\s*<\/head>$/);
  });
});

describe("index.html", () => {
  it("carries the site description", () => {
    const html = readFileSync(join(process.cwd(), "index.html"), "utf8");

    expect(html).toContain(`<meta name="description" content="${SITE_DESCRIPTION}" />`);
  });
});
