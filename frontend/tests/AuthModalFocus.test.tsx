import { act, render, screen, within } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { MemoryRouter } from "react-router-dom";
import { describe, expect, it } from "vitest";

import { App } from "../src/App";

function renderApp(path = "/"): void {
  render(
    <MemoryRouter initialEntries={[path]}>
      <App />
    </MemoryRouter>,
  );
}

const dialog = () => screen.getByRole("dialog");
const opener = () => screen.getByRole("button", { name: "Sign in" });
const closeButton = () => within(dialog()).getByRole("button", { name: "Close" });
const lastControl = () => within(dialog()).getByRole("button", { name: "Create an account" });

/** The sign-in dialog behaves as the drawer does (uiPrimitives.test.tsx). */
describe("focus in the sign-in dialog", () => {
  it("goes to the dialog when it opens, so the keyboard starts inside it", async () => {
    renderApp();

    await userEvent.click(opener());

    expect(dialog()).toHaveFocus();
    await userEvent.tab();
    expect(closeButton()).toHaveFocus();
  });

  it("goes to the dialog when the page opens it by itself", () => {
    renderApp("/workspace");

    expect(dialog()).toHaveFocus();
  });

  it("goes from its last control back to its first one, and the other way with Shift", async () => {
    renderApp();
    await userEvent.click(opener());
    act(() => {
      lastControl().focus();
    });

    await userEvent.tab();
    expect(closeButton()).toHaveFocus();

    await userEvent.tab({ shift: true });
    expect(lastControl()).toHaveFocus();
  });

  it("stays in the dialog when the control that had it goes away with its form", async () => {
    renderApp();
    await userEvent.click(opener());

    await userEvent.click(lastControl());

    expect(within(dialog()).getByRole("heading", { name: "Create your account" })).toBeVisible();
    expect(dialog()).toHaveFocus();
  });

  it("does not leave the tab that switched the form", async () => {
    renderApp();
    await userEvent.click(opener());

    await userEvent.click(within(dialog()).getByRole("tab", { name: "Create an account" }));

    expect(within(dialog()).getByRole("tab", { name: "Create an account" })).toHaveFocus();
  });

  it("goes back to what opened the dialog", async () => {
    renderApp();
    await userEvent.click(opener());

    await userEvent.keyboard("{Escape}");

    expect(screen.queryByRole("dialog")).not.toBeInTheDocument();
    expect(opener()).toHaveFocus();
  });
});
