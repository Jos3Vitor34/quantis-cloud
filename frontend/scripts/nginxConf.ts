// Renders nginx.conf.template for the web image. Run in the Docker build stage with Node's
// type stripping: `node scripts/nginxConf.ts <template> <output>`, reading VITE_API_BASE_URL.
import { readFileSync, writeFileSync } from "node:fs";
import { pathToFileURL } from "node:url";

const PLACEHOLDER = "__API_ORIGIN__";
// The bundle's own default (src/types/auth.ts) when the build gets no API URL.
const DEFAULT_API_BASE_URL = "http://localhost:8000";

/** `scheme://host[:port]` of the API, for the CSP's connect-src. */
export function apiOrigin(apiBaseUrl: string | undefined): string {
  const url = new URL(apiBaseUrl === undefined || apiBaseUrl === "" ? DEFAULT_API_BASE_URL : apiBaseUrl);
  if (url.protocol !== "https:" && url.protocol !== "http:") {
    throw new Error(`VITE_API_BASE_URL must be an http(s) URL, got ${url.protocol}`);
  }
  return url.origin;
}

export function renderNginxConf(template: string, apiBaseUrl: string | undefined): string {
  if (!template.includes(PLACEHOLDER)) {
    throw new Error(`The nginx template has no ${PLACEHOLDER} placeholder.`);
  }
  return template.replaceAll(PLACEHOLDER, apiOrigin(apiBaseUrl));
}

const entry = process.argv[1];
if (entry !== undefined && import.meta.url === pathToFileURL(entry).href) {
  const [templatePath, outputPath] = process.argv.slice(2);
  if (templatePath === undefined || outputPath === undefined) {
    throw new Error("Usage: node scripts/nginxConf.ts <template> <output>");
  }
  const template = readFileSync(templatePath, "utf8");
  writeFileSync(outputPath, renderNginxConf(template, process.env.VITE_API_BASE_URL));
}
