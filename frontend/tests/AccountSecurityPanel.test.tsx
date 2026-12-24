import { render, screen, waitFor, within } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { MemoryRouter } from "react-router-dom";
import { afterEach, beforeEach, describe, expect, it, vi } from "vitest";

import { App } from "../src/App";
import type { ErrorCode, TokenResponse } from "../src/types/auth";
import {
  TEST_API,
  jsonResponse,
  openDemoWorkspaceInPortuguese,
  renderAppInPortuguese,
  routeWorkspace,
} from "./i18nTestUtils";
import type { Route } from "./i18nTestUtils";

const EMAIL = "analyst@example.com";
const CURRENT = "Passw0rd1";
const NEW = "N3wPassword";
const CHANGE = `POST ${TEST_API("/auth/change-password")}`;
const LOGOUT_ALL = `POST ${TEST_API("/auth/logout-all")}`;

const fetchMock = vi.fn<typeof fetch>();

beforeEach(() => {
  fetchMock.mockReset();
  vi.stubGlobal("fetch", fetchMock);
});

afterEach(() => {
  vi.unstubAllGlobals();
  vi.restoreAllMocks();
});

function tokens(prefix: string): TokenResponse {
  return {
    access_token: `${prefix}-access`,
    refresh_token: `${prefix}-refresh`,
    token_type: "bearer",
    expires_in: 900,
    user: {
      id: "a1b2c3d4-0b0e-4a43-9c53-8a5d3a3b8f22",
      email: EMAIL,
      is_demo: false,
      created_at: "2026-10-29T12:00:00Z",
      updated_at: "2026-10-29T12:00:00Z",
    },
  };
}

function refusal(
  status: number,
  detail: string,
  errorCode: ErrorCode,
  headers: Record<string, string> = {},
): Route {
  return () =>
    new Response(JSON.stringify({ detail, error_code: errorCode }), {
      status,
      headers: { "Content-Type": "application/json", ...headers },
    });
}

function route(routes: Record<string, Route> = {}): void {
  routeWorkspace(fetchMock, {
    [`POST ${TEST_API("/auth/login")}`]: () => jsonResponse(tokens("first")),
    ...routes,
  });
}

/** The recorded calls to `METHOD url`. */
function callsTo(target: string): Parameters<typeof fetch>[] {
  return fetchMock.mock.calls.filter(
    ([url, init]) => typeof url === "string" && `${init?.method ?? "GET"} ${url}` === target,
  );
}

function bodyOf(call: Parameters<typeof fetch> | undefined): unknown {
  const body = call?.[1]?.body;
  if (typeof body !== "string") {
    throw new Error("expected a JSON string body");
  }
  return JSON.parse(body);
}

async function openPanel(): Promise<HTMLElement> {
  render(
    <MemoryRouter>
      <App />
    </MemoryRouter>,
  );
  await userEvent.click(screen.getByRole("button", { name: "Sign in" }));
  await userEvent.type(screen.getByLabelText("Email"), EMAIL);
  await userEvent.type(screen.getByLabelText("Password"), CURRENT);
  await userEvent.click(
    within(screen.getByRole("dialog")).getByRole("button", { name: "Sign in" }),
  );
  await userEvent.click(await screen.findByRole("button", { name: "Account security" }));
  return screen.getByRole("dialog", { name: "Account security" });
}

const currentField = () => screen.getByLabelText("Current password");
const newField = () => screen.getByLabelText("New password");
const confirmField = () => screen.getByLabelText("Confirm new password");
const submit = () => screen.getByRole("button", { name: "Change password" });

async function fill(current: string, next: string, confirmation: string = next): Promise<void> {
  for (const [field, text] of [
    [currentField(), current],
    [newField(), next],
    [confirmField(), confirmation],
  ] as const) {
    await userEvent.clear(field);
    if (text !== "") {
      await userEvent.type(field, text);
    }
  }
}

describe("account security panel", () => {
  it("is not offered in a demo session, which has no password", async () => {
    route();
    render(
      <MemoryRouter>
        <App />
      </MemoryRouter>,
    );
    await userEvent.click(screen.getByRole("button", { name: /explore 1-click demo/i }));
    await screen.findByRole("button", { name: "End demo session" });

    expect(screen.queryByRole("button", { name: "Account security" })).not.toBeInTheDocument();
  });

  it("offers a password change and a sign-out of every device, saying what each one does", async () => {
    route();
    const panel = within(await openPanel());

    expect(panel.getByRole("heading", { name: "Change password" })).toBeVisible();
    expect(panel.getByText(/other devices will be signed out/i)).toBeVisible();
    expect(panel.getByRole("heading", { name: "Sign out of all devices" })).toBeVisible();
    expect(panel.getByText(/including this one/i)).toBeVisible();
    expect(currentField()).toHaveAttribute("autocomplete", "current-password");
    expect(newField()).toHaveAttribute("autocomplete", "new-password");
    expect(confirmField()).toHaveAttribute("autocomplete", "new-password");
    expect(newField()).toHaveAccessibleDescription(
      "At least 8 characters, with a letter and a number.",
    );
  });
});

describe("changing the password in the panel", () => {
  it("changes it, says so, empties the form and stays in the workspace", async () => {
    route({ [CHANGE]: () => jsonResponse(tokens("second")) });
    await openPanel();
    await fill(CURRENT, NEW);

    await userEvent.click(submit());

    expect(await screen.findByRole("status")).toHaveTextContent(
      "Password changed. Your other devices were signed out.",
    );
    expect(bodyOf(callsTo(CHANGE)[0])).toEqual({ current_password: CURRENT, new_password: NEW });
    expect(currentField()).toHaveValue("");
    expect(newField()).toHaveValue("");
    expect(confirmField()).toHaveValue("");
    expect(screen.getByRole("dialog", { name: "Account security" })).toBeVisible();
    expect(screen.getByRole("heading", { name: /your workspace/i })).toBeVisible();
  });

  it("asks for every missing field without calling the server and focuses the first one", async () => {
    route();
    await openPanel();

    await userEvent.click(submit());

    expect(currentField()).toHaveAccessibleDescription("Enter your current password.");
    expect(newField()).toHaveAccessibleDescription(/^Enter a password\./);
    expect(confirmField()).toHaveAccessibleDescription("Enter the new password again.");
    expect(currentField()).toHaveFocus();
    expect(callsTo(CHANGE)).toHaveLength(0);
  });

  it.each([
    ["short", "Sh0rt", "Use at least 8 characters."],
    ["without a letter", "12345678", "Include a letter."],
    ["without a number", "abcdefgh", "Include a number."],
    ["too long", `a1${"b".repeat(127)}`, "Use at most 128 characters."],
    ["the current one", CURRENT, "Choose a password different from your current one."],
  ])("refuses a new password that is %s", async (_name, next, message) => {
    route();
    await openPanel();
    await fill(CURRENT, "");
    await userEvent.click(newField());
    await userEvent.paste(next);
    await userEvent.click(confirmField());
    await userEvent.paste(next);

    await userEvent.click(submit());

    expect(newField()).toBeInvalid();
    expect(newField()).toHaveAccessibleDescription(new RegExp(`^${message}`));
    expect(newField()).toHaveFocus();
    expect(confirmField()).toBeValid();
    expect(callsTo(CHANGE)).toHaveLength(0);
  });

  it("refuses a confirmation that is not the same", async () => {
    route();
    await openPanel();
    await fill(CURRENT, NEW, `${NEW}x`);

    await userEvent.click(submit());

    expect(confirmField()).toHaveAccessibleDescription("The two new passwords don’t match.");
    expect(confirmField()).toHaveFocus();
    expect(newField()).toBeValid();
    expect(callsTo(CHANGE)).toHaveLength(0);
  });

  it("says the current password is wrong next to it, and keeps the new one typed", async () => {
    route({
      [CHANGE]: refusal(403, "Current password is incorrect.", "AUTH_INVALID_CREDENTIALS"),
    });
    await openPanel();
    await fill("Wr0ngPassword", NEW);

    await userEvent.click(submit());

    await waitFor(() => {
      expect(currentField()).toHaveAccessibleDescription("The current password is incorrect.");
    });
    expect(currentField()).toHaveValue("");
    expect(currentField()).toHaveFocus();
    expect(newField()).toHaveValue(NEW);
    expect(confirmField()).toHaveValue(NEW);
    expect(screen.queryByRole("alert")).not.toBeInTheDocument();
    expect(screen.getByRole("heading", { name: /your workspace/i })).toBeVisible();
  });

  it("maps a server validation error to its field", async () => {
    route({
      [CHANGE]: refusal(422, "body.new_password: Too weak.", "VALIDATION_ERROR"),
    });
    await openPanel();
    await fill(CURRENT, NEW);

    await userEvent.click(submit());

    await waitFor(() => {
      expect(newField()).toHaveAccessibleDescription(/^Too weak\./);
    });
    expect(newField()).toHaveFocus();
  });

  it("falls back to an alert when a 422 names no field", async () => {
    const detail = "New password must differ from the current password.";
    route({ [CHANGE]: refusal(422, detail, "VALIDATION_ERROR") });
    await openPanel();
    await fill(CURRENT, NEW);

    await userEvent.click(submit());

    expect(await screen.findByRole("alert")).toHaveTextContent(detail);
  });

  it("says how long to wait after too many attempts, and keeps what was typed", async () => {
    route({
      [CHANGE]: refusal(429, "Too many attempts. Try again later.", "AUTH_RATE_LIMITED", {
        "Retry-After": "1800",
      }),
    });
    await openPanel();
    await fill(CURRENT, NEW);

    await userEvent.click(submit());

    expect(await screen.findByRole("alert")).toHaveTextContent(
      "Too many attempts. Try again in about 30 minutes.",
    );
    expect(currentField()).toHaveValue(CURRENT);
    expect(newField()).toHaveValue(NEW);
  });

  it("says the password may already have changed when the answer is lost", async () => {
    route({ [CHANGE]: () => Promise.reject(new TypeError("Failed to fetch")) });
    await openPanel();
    await fill(CURRENT, NEW);

    await userEvent.click(submit());

    expect(await screen.findByRole("alert")).toHaveTextContent(
      "The change could not be confirmed, so your password may already be the new one. If you are signed out, sign in with the new password; if it doesn’t work, use the old one.",
    );
    expect(screen.getByRole("heading", { name: /your workspace/i })).toBeVisible();
  });

  it("takes the confirmation away when the next attempt starts", async () => {
    route({ [CHANGE]: () => jsonResponse(tokens("second")) });
    await openPanel();
    await fill(CURRENT, NEW);
    await userEvent.click(submit());
    await screen.findByRole("status");

    await userEvent.click(submit());

    expect(screen.queryByRole("status")).not.toBeInTheDocument();
  });

  it("sends one request however often the button is pressed, and keeps focus on it", async () => {
    let answer: (response: Response) => void = () => undefined;
    route({
      [CHANGE]: () =>
        new Promise<Response>((resolve) => {
          answer = resolve;
        }),
    });
    await openPanel();
    await fill(CURRENT, NEW);

    await userEvent.click(submit());
    const pending = screen.getByRole("button", { name: "Changing password…" });
    expect(pending).toHaveAttribute("aria-disabled", "true");
    expect(pending).toHaveFocus();
    await userEvent.click(pending);
    answer(jsonResponse(tokens("second")));

    await screen.findByRole("status");
    expect(callsTo(CHANGE)).toHaveLength(1);
  });
});

describe("closing the panel while the password is being changed", () => {
  const CHANGED = "Password changed. Your other devices were signed out.";
  const wrongPassword = refusal(403, "Current password is incorrect.", "AUTH_INVALID_CREDENTIALS");
  const panel = () => screen.queryByRole("dialog", { name: "Account security" });
  const close = () => userEvent.click(screen.getByRole("button", { name: "Close" }));
  const reopen = () => userEvent.click(screen.getByRole("button", { name: "Account security" }));

  /** Submits a change the server has not answered yet; the function returned answers it. */
  async function submitHeldChange(): Promise<(answer: Response | Promise<Response>) => void> {
    let answer: (response: Response | Promise<Response>) => void = () => undefined;
    route({
      [CHANGE]: () =>
        new Promise<Response>((resolve) => {
          answer = resolve;
        }),
    });
    await openPanel();
    await fill(CURRENT, NEW);
    await userEvent.click(submit());
    return (response) => {
      answer(response);
    };
  }

  it("says in the workspace that it changed, until the user dismisses it", async () => {
    const answer = await submitHeldChange();
    await close();
    expect(panel()).not.toBeInTheDocument();
    expect(screen.queryByRole("status")).not.toBeInTheDocument();

    answer(jsonResponse(tokens("second")));

    expect(await screen.findByRole("status")).toHaveTextContent(CHANGED);
    expect(panel()).not.toBeInTheDocument();
    await userEvent.click(screen.getByRole("button", { name: "Dismiss" }));
    expect(screen.queryByRole("status")).not.toBeInTheDocument();
  });

  it.each<[string, () => Response | Promise<Response>, string]>([
    [
      "the current password was wrong",
      () => wrongPassword(undefined, new URL(TEST_API(""))),
      "Your password was not changed. The current password is incorrect.",
    ],
    [
      "there were too many attempts",
      () =>
        refusal(429, "Too many attempts. Try again later.", "AUTH_RATE_LIMITED", {
          "Retry-After": "1800",
        })(undefined, new URL(TEST_API(""))),
      "Your password was not changed. Too many attempts. Try again in about 30 minutes.",
    ],
    [
      "the answer was lost, which is no proof that it failed",
      () => Promise.reject(new TypeError("Failed to fetch")),
      "The change could not be confirmed, so your password may already be the new one.",
    ],
  ])("says in the workspace that %s", async (_name, response, text) => {
    const answer = await submitHeldChange();
    await close();

    answer(response());

    const notice = await screen.findByRole("alert");
    expect(notice.textContent.startsWith(text)).toBe(true);
  });

  it("shows the same attempt, still running, when the panel is opened again", async () => {
    const answer = await submitHeldChange();
    await close();

    await reopen();

    const pending = screen.getByRole("button", { name: "Changing password…" });
    expect(pending).toHaveAttribute("aria-disabled", "true");
    await userEvent.click(pending);
    answer(jsonResponse(tokens("second")));
    // One status: the panel says it, so the workspace behind it does not.
    expect(await screen.findByRole("status")).toHaveTextContent(CHANGED);
    expect(panel()).toContainElement(screen.getByRole("status"));
    expect(callsTo(CHANGE)).toHaveLength(1);
  });

  it("says it next to the field when the panel is opened again after a refusal", async () => {
    const answer = await submitHeldChange();
    await close();
    answer(wrongPassword(undefined, new URL(TEST_API(""))));
    await screen.findByRole("alert");

    await reopen();

    expect(currentField()).toHaveAccessibleDescription("The current password is incorrect.");
    expect(screen.queryByRole("alert")).not.toBeInTheDocument();
  });

  it("does not repeat in the workspace what the panel already said", async () => {
    const answer = await submitHeldChange();
    answer(jsonResponse(tokens("second")));
    await screen.findByRole("status");

    await close();
    expect(screen.queryByRole("status")).not.toBeInTheDocument();

    await reopen();
    expect(screen.queryByRole("status")).not.toBeInTheDocument();
  });
});

describe("signing out of every device in the panel", () => {
  const button = () => screen.getByRole("button", { name: "Sign out of all devices" });

  it("signs out everywhere and returns to the sign-in page", async () => {
    route({
      [LOGOUT_ALL]: () => jsonResponse({ message: "All sessions terminated successfully." }),
    });
    await openPanel();

    await userEvent.click(button());

    expect(await screen.findByRole("button", { name: /explore 1-click demo/i })).toBeVisible();
    expect(callsTo(LOGOUT_ALL)).toHaveLength(1);
    // As after a plain sign-out, the page does not ask for the password straight away.
    expect(screen.queryByRole("dialog")).not.toBeInTheDocument();
  });

  it("sends one request however often the button is pressed", async () => {
    let answer: (response: Response) => void = () => undefined;
    route({
      [LOGOUT_ALL]: () =>
        new Promise<Response>((resolve) => {
          answer = resolve;
        }),
    });
    await openPanel();

    await userEvent.click(button());
    const pending = screen.getByRole("button", { name: "Signing out of all devices…" });
    expect(pending).toHaveAttribute("aria-disabled", "true");
    await userEvent.click(pending);
    answer(jsonResponse({ message: "All sessions terminated successfully." }));

    await screen.findByRole("button", { name: /explore 1-click demo/i });
    expect(callsTo(LOGOUT_ALL)).toHaveLength(1);
  });

  it("says it failed and stays, so nobody believes the other devices are out", async () => {
    route({ [LOGOUT_ALL]: () => Promise.reject(new TypeError("Failed to fetch")) });
    await openPanel();

    await userEvent.click(button());

    expect(await screen.findByRole("alert")).toHaveTextContent(/unable to reach the server/i);
    expect(button()).not.toHaveAttribute("aria-disabled", "true");
    expect(screen.getByRole("button", { name: "Sign out" })).toBeVisible();
  });
});

describe("closing the panel while signing out of every device", () => {
  const FAILED =
    "Your other devices may still be signed in. Unable to reach the server. Check your connection and try again.";
  const close = () => userEvent.click(screen.getByRole("button", { name: "Close" }));
  const reopen = () => userEvent.click(screen.getByRole("button", { name: "Account security" }));

  /** Starts a sign-out the server has not answered yet; the function returned loses its answer. */
  async function startHeldSignOut(): Promise<() => void> {
    let lose: (reason: Error) => void = () => undefined;
    route({
      [LOGOUT_ALL]: () =>
        new Promise<Response>((_resolve, reject) => {
          lose = reject;
        }),
    });
    await openPanel();
    await userEvent.click(screen.getByRole("button", { name: "Sign out of all devices" }));
    return () => {
      lose(new TypeError("Failed to fetch"));
    };
  }

  it("says in the workspace that it failed, until the user dismisses it", async () => {
    const loseAnswer = await startHeldSignOut();
    await close();

    loseAnswer();

    expect(await screen.findByRole("alert")).toHaveTextContent(FAILED);
    expect(screen.queryByRole("dialog")).not.toBeInTheDocument();
    expect(screen.getByRole("button", { name: "Sign out" })).toHaveAttribute(
      "aria-disabled",
      "false",
    );
    await userEvent.click(screen.getByRole("button", { name: "Dismiss" }));
    expect(screen.queryByRole("alert")).not.toBeInTheDocument();
  });

  it("shows the same attempt, still running, when the panel is opened again", async () => {
    const loseAnswer = await startHeldSignOut();
    await close();

    await reopen();

    const pending = screen.getByRole("button", { name: "Signing out of all devices…" });
    expect(pending).toHaveAttribute("aria-disabled", "true");
    await userEvent.click(pending);
    loseAnswer();
    // One alert: the panel says it, so the workspace behind it does not.
    expect(await screen.findByRole("alert")).toHaveTextContent(/unable to reach the server/i);
    expect(screen.getByRole("dialog")).toContainElement(screen.getByRole("alert"));
    expect(callsTo(LOGOUT_ALL)).toHaveLength(1);
  });

  it("does not repeat in the workspace what the panel already said", async () => {
    const loseAnswer = await startHeldSignOut();
    loseAnswer();
    await screen.findByRole("alert");

    await close();

    expect(screen.queryByRole("alert")).not.toBeInTheDocument();
  });
});

describe("account security panel in Portuguese", () => {
  async function openPanelInPortuguese(): Promise<HTMLElement> {
    renderAppInPortuguese();
    await userEvent.click(screen.getByRole("button", { name: "Entrar" }));
    await userEvent.type(screen.getByLabelText("E-mail"), EMAIL);
    await userEvent.type(screen.getByLabelText("Senha"), CURRENT);
    await userEvent.click(
      within(screen.getByRole("dialog")).getByRole("button", { name: "Entrar" }),
    );
    await userEvent.click(await screen.findByRole("button", { name: "Segurança da conta" }));
    return screen.getByRole("dialog", { name: "Segurança da conta" });
  }

  async function fillInPortuguese(current: string, next: string, again: string): Promise<void> {
    await userEvent.type(screen.getByLabelText("Senha atual"), current);
    await userEvent.type(screen.getByLabelText("Nova senha"), next);
    await userEvent.type(screen.getByLabelText("Confirme a nova senha"), again);
    await userEvent.click(screen.getByRole("button", { name: "Alterar senha" }));
  }

  it("is not offered in a demo session", async () => {
    route();
    await openDemoWorkspaceInPortuguese();

    expect(screen.queryByRole("button", { name: "Segurança da conta" })).not.toBeInTheDocument();
  });

  it("changes the password", async () => {
    route({ [CHANGE]: () => jsonResponse(tokens("second")) });
    const panel = await openPanelInPortuguese();
    expect(panel).toHaveTextContent(/outros dispositivos/);

    await fillInPortuguese(CURRENT, NEW, NEW);

    expect(await screen.findByRole("status")).toHaveTextContent(
      "Senha alterada. As sessões em outros dispositivos foram encerradas.",
    );
  });

  it("words the refused fields", async () => {
    route();
    await openPanelInPortuguese();

    await fillInPortuguese(CURRENT, CURRENT, NEW);

    expect(screen.getByLabelText("Nova senha")).toHaveAccessibleDescription(
      /^Escolha uma senha diferente da atual\./,
    );
    expect(screen.getByLabelText("Confirme a nova senha")).toHaveAccessibleDescription(
      "As duas senhas novas não coincidem.",
    );
  });

  it("says the password may already have changed when the answer is lost", async () => {
    route({ [CHANGE]: () => Promise.reject(new TypeError("Failed to fetch")) });
    await openPanelInPortuguese();

    await fillInPortuguese(CURRENT, NEW, NEW);

    expect(await screen.findByRole("alert")).toHaveTextContent(
      "Não foi possível confirmar a troca, então a sua senha pode já ser a nova. Se a sessão terminar, entre com a nova senha; se ela não funcionar, use a antiga.",
    );
  });

  // The sign-in wording of the same code speaks of an e-mail, which this form does not have.
  it("says the current password is wrong", async () => {
    route({
      [CHANGE]: refusal(403, "Current password is incorrect.", "AUTH_INVALID_CREDENTIALS"),
    });
    await openPanelInPortuguese();

    await fillInPortuguese("Wr0ngPassword", NEW, NEW);

    await waitFor(() => {
      expect(screen.getByLabelText("Senha atual")).toHaveAccessibleDescription(
        "A senha atual está incorreta.",
      );
    });
  });

  it("says in the workspace how the change ended when the panel was closed", async () => {
    let answer: (response: Response) => void = () => undefined;
    route({
      [CHANGE]: () =>
        new Promise<Response>((resolve) => {
          answer = resolve;
        }),
    });
    await openPanelInPortuguese();
    await fillInPortuguese("Wr0ngPassword", NEW, NEW);
    await userEvent.click(screen.getByRole("button", { name: "Fechar" }));

    answer(
      jsonResponse(
        { detail: "Current password is incorrect.", error_code: "AUTH_INVALID_CREDENTIALS" },
        { status: 403 },
      ),
    );

    expect(await screen.findByRole("alert")).toHaveTextContent(
      "A sua senha não foi alterada. A senha atual está incorreta.",
    );
    expect(screen.getByRole("button", { name: "Dispensar" })).toBeVisible();
  });

  it("says in the workspace that signing out of every device failed", async () => {
    let lose: (reason: Error) => void = () => undefined;
    route({
      [LOGOUT_ALL]: () =>
        new Promise<Response>((_resolve, reject) => {
          lose = reject;
        }),
    });
    await openPanelInPortuguese();
    await userEvent.click(screen.getByRole("button", { name: "Sair de todos os dispositivos" }));
    await userEvent.click(screen.getByRole("button", { name: "Fechar" }));

    lose(new TypeError("Failed to fetch"));

    expect(await screen.findByRole("alert")).toHaveTextContent(
      "Os seus outros dispositivos podem continuar conectados. Não foi possível conectar ao servidor. Verifique sua conexão e tente novamente.",
    );
  });

  it("signs out of every device", async () => {
    route({
      [LOGOUT_ALL]: () => jsonResponse({ message: "All sessions terminated successfully." }),
    });
    await openPanelInPortuguese();

    await userEvent.click(screen.getByRole("button", { name: "Sair de todos os dispositivos" }));

    expect(
      await screen.findByRole("button", { name: /explorar demonstração/i }),
    ).toBeVisible();
  });
});
