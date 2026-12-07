// Link-preview metadata. Open Graph needs absolute URLs, so the tags are only emitted when the
// build knows the public site address (VITE_SITE_URL, from the SITE_URL repository variable).
import type { Plugin } from "vite";

export const SITE_DESCRIPTION =
  "Serverless financial audit workspace: spreadsheet anomaly detection, Benford analysis and " +
  "AI-assisted transaction risk review. Try the one-click demo.";

const SITE_TITLE = "Quantis Cloud";

function escapeAttribute(value: string): string {
  return value
    .replaceAll("&", "&amp;")
    .replaceAll('"', "&quot;")
    .replaceAll("<", "&lt;")
    .replaceAll(">", "&gt;");
}

export function siteMetaTags(siteUrl: string | undefined): string {
  const trimmed = siteUrl?.trim() ?? "";
  if (trimmed === "") {
    return "";
  }
  const url = new URL(trimmed);
  if (url.protocol !== "https:" && url.protocol !== "http:") {
    throw new Error(`VITE_SITE_URL must be an http(s) URL, got ${url.protocol}`);
  }
  const pageUrl = url.href.endsWith("/") ? url.href : `${url.href}/`;
  const tags: [string, string, string][] = [
    ["property", "og:type", "website"],
    ["property", "og:title", SITE_TITLE],
    ["property", "og:description", SITE_DESCRIPTION],
    ["property", "og:url", pageUrl],
    ["property", "og:image", `${url.origin}/og-image.png`],
    ["property", "og:image:width", "1200"],
    ["property", "og:image:height", "630"],
    ["name", "twitter:card", "summary_large_image"],
  ];
  return tags
    .map(([kind, key, value]) => `<meta ${kind}="${key}" content="${escapeAttribute(value)}" />`)
    .join("\n    ");
}

export function siteMetaPlugin(siteUrl: string | undefined): Plugin {
  const tags = siteMetaTags(siteUrl);
  return {
    name: "quantis-site-meta",
    transformIndexHtml(html: string): string {
      return tags === "" ? html : html.replace("</head>", `  ${tags}\n  </head>`);
    },
  };
}
