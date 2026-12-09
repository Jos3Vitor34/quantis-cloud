import { render, screen } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { afterEach, describe, expect, it } from "vitest";

import { ThemeSwitch } from "../src/components/ThemeSwitch";
import { THEME_STORAGE_KEY } from "../src/hooks/useTheme";
import { I18nProvider } from "../src/i18n/I18nProvider";

function renderSwitch() {
  return render(
    <I18nProvider>
      <ThemeSwitch />
    </I18nProvider>,
  );
}

afterEach(() => {
  window.localStorage.clear();
  document.documentElement.removeAttribute("data-theme");
});

describe("ThemeSwitch and useTheme", () => {
  it("starts in system mode with no data-theme attribute and leaves storage empty", () => {
    renderSwitch();

    const systemButton = screen.getByRole("button", { name: "System theme" });
    expect(systemButton).toHaveAttribute("aria-pressed", "true");
    expect(document.documentElement.hasAttribute("data-theme")).toBe(false);
    expect(window.localStorage.length).toBe(0);
  });

  it("switches between dark, light and system, updating data-theme and localStorage", async () => {
    const user = userEvent.setup();
    renderSwitch();

    await user.click(screen.getByRole("button", { name: "Dark theme" }));
    expect(document.documentElement.getAttribute("data-theme")).toBe("dark");
    expect(window.localStorage.getItem(THEME_STORAGE_KEY)).toBe("dark");
    expect(screen.getByRole("button", { name: "Dark theme" })).toHaveAttribute("aria-pressed", "true");

    await user.click(screen.getByRole("button", { name: "Light theme" }));
    expect(document.documentElement.getAttribute("data-theme")).toBe("light");
    expect(window.localStorage.getItem(THEME_STORAGE_KEY)).toBe("light");
    expect(screen.getByRole("button", { name: "Light theme" })).toHaveAttribute(
      "aria-pressed",
      "true",
    );

    await user.click(screen.getByRole("button", { name: "System theme" }));
    expect(document.documentElement.hasAttribute("data-theme")).toBe(false);
    expect(window.localStorage.getItem(THEME_STORAGE_KEY)).toBe("system");
    expect(screen.getByRole("button", { name: "System theme" })).toHaveAttribute(
      "aria-pressed",
      "true",
    );
  });

  it("restores a stored dark preference on mount", () => {
    window.localStorage.setItem(THEME_STORAGE_KEY, "dark");
    renderSwitch();

    expect(document.documentElement.getAttribute("data-theme")).toBe("dark");
    expect(screen.getByRole("button", { name: "Dark theme" })).toHaveAttribute("aria-pressed", "true");
  });
});
