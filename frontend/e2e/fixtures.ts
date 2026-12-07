// Every page records console errors, uncaught exceptions and CSP violations; a test that saw
// any of them fails in teardown, so a policy that blocks a chart or a font cannot slip through.
import { expect, test as base } from "@playwright/test";

interface BrowserProblems {
  problems: string[];
}

export const test = base.extend<BrowserProblems>({
  problems: [
    async ({ page }, use) => {
      const problems: string[] = [];
      page.on("console", (message) => {
        if (message.type() === "error") {
          problems.push(`console: ${message.text().slice(0, 300)}`);
        }
      });
      page.on("pageerror", (error) => {
        problems.push(`pageerror: ${error.message}`);
      });
      await page.addInitScript(() => {
        document.addEventListener("securitypolicyviolation", (event) => {
          console.error(`CSP violation: ${event.violatedDirective} blocked ${event.blockedURI}`);
        });
      });
      await use(problems);
      expect(problems, "the browser reported errors").toEqual([]);
    },
    { auto: true },
  ],
});

export { expect };
