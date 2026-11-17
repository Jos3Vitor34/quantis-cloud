// Vitest stubs `.css` imports (even with `?raw`), so the design-system test reads the
// stylesheets from disk. `@types/node` is not installed; this is the one function it needs.
declare module "node:fs/promises" {
  export function readFile(path: URL, encoding: "utf8"): Promise<string>;
}
