import { screen, within } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { afterEach, beforeEach, describe, expect, it, vi } from "vitest";

import { DemoSessionBanner } from "../src/components/DemoSessionBanner";
import { API_BASE_URL } from "../src/types/auth";
import type { TokenResponse } from "../src/types/auth";
import { jsonResponse, renderAppInPortuguese, renderInPortuguese } from "./i18nTestUtils";

const fetchMock = vi.fn<typeof fetch>();

function demoSession(): TokenResponse {
  const timestamp = new Date().toISOString();
  return {
    access_token: "access",
    refresh_token: "refresh",
    token_type: "bearer",
    expires_in: 900,
    user: {
      id: "5f0c1d6e-0b0e-4a43-9c53-8a5d3a3b8f11",
      email: "demo-5f0c1d6e@demo.quantis.local",
      is_demo: true,
      created_at: timestamp,
      updated_at: timestamp,
    },
  };
}

beforeEach(() => {
  fetchMock.mockReset();
  vi.stubGlobal("fetch", fetchMock);
});

afterEach(() => {
  vi.unstubAllGlobals();
  vi.restoreAllMocks();
});

describe("sign-in page in Portuguese", () => {
  it("shows the heading, demo CTA, caption, pillars, preview and opens the sign-in modal in Portuguese", async () => {
    renderAppInPortuguese();
    expect(
      screen.getByRole("heading", { level: 1, name: "Encontre o lançamento que não fecha." }),
    ).toBeInTheDocument();
    expect(
      screen.getByRole("button", { name: "Explorar demonstração (1 clique)" }),
    ).toBeInTheDocument();
    expect(
      screen.getByText("Sem cadastro • Dados de exemplo prontos • Sessão de 1 hora"),
    ).toBeInTheDocument();
    expect(screen.getByRole("img", { name: /razão de exemplo/i })).toBeInTheDocument();
    expect(screen.getByText("Duplicidades e outliers")).toBeInTheDocument();
    expect(screen.getByText("Lei de Benford")).toBeInTheDocument();
    expect(screen.getByText("Parecer executivo com IA")).toBeInTheDocument();
    expect(screen.queryByRole("dialog")).not.toBeInTheDocument();

    await userEvent.click(screen.getByRole("button", { name: "Entrar" }));
    const dialog = screen.getByRole("dialog");
    expect(within(dialog).getByRole("heading", { name: "Entre na sua conta" })).toBeInTheDocument();
    expect(within(dialog).getByLabelText("E-mail")).toBeInTheDocument();
    expect(within(dialog).getByLabelText("Senha")).toBeInTheDocument();
    expect(within(dialog).getByRole("button", { name: "Entrar" })).toBeInTheDocument();
    expect(within(dialog).getByRole("tab", { name: "Criar uma conta" })).toBeInTheDocument();
  });

  it("words empty-field errors in Portuguese and re-words them on a switch", async () => {
    renderAppInPortuguese();
    await userEvent.click(screen.getByRole("button", { name: "Entrar" }));
    const dialog = screen.getByRole("dialog");
    await userEvent.click(within(dialog).getByRole("button", { name: "Entrar" }));
    expect(screen.getByText("Informe seu e-mail.")).toBeInTheDocument();
    expect(screen.getByText("Informe sua senha.")).toBeInTheDocument();

    await userEvent.click(screen.getByRole("button", { name: "English" }));
    expect(screen.getByText("Enter your email address.")).toBeInTheDocument();
    expect(screen.getByText("Enter your password.")).toBeInTheDocument();
    expect(screen.queryByText("Informe seu e-mail.")).not.toBeInTheDocument();
  });

  it("words a refused sign-in in Portuguese, and again in English after a switch", async () => {
    fetchMock.mockResolvedValue(
      jsonResponse(
        { detail: "Invalid email or password.", error_code: "AUTH_INVALID_CREDENTIALS" },
        { status: 401 },
      ),
    );
    renderAppInPortuguese();
    await userEvent.click(screen.getByRole("button", { name: "Entrar" }));
    const dialog = screen.getByRole("dialog");
    await userEvent.type(within(dialog).getByLabelText("E-mail"), "auditor@example.com");
    await userEvent.type(within(dialog).getByLabelText("Senha"), "wrong-pass1");
    await userEvent.click(within(dialog).getByRole("button", { name: "Entrar" }));

    expect(await screen.findByRole("alert")).toHaveTextContent("E-mail ou senha incorretos.");
    await userEvent.click(screen.getByRole("button", { name: "English" }));
    expect(screen.getByRole("alert")).toHaveTextContent("Invalid email or password.");
  });
});

describe("registration page in Portuguese", () => {
  it("shows the form and the password rules in Portuguese", async () => {
    renderAppInPortuguese("/register");
    expect(screen.getByRole("heading", { level: 1, name: "Crie sua conta" })).toBeInTheDocument();
    expect(screen.getByText("Pelo menos 8 caracteres, com uma letra e um número.")).toBeInTheDocument();
    expect(
      screen.getByText(
        "Guardamos suas 25 auditorias e seus 25 lotes mais recentes por 30 dias. Se o armazenamento encher, os mais antigos são apagados antes disso.",
      ),
    ).toBeInTheDocument();
    await userEvent.type(screen.getByLabelText("E-mail"), "auditor@example.com");
    await userEvent.type(screen.getByLabelText("Senha"), "short");
    await userEvent.click(screen.getByRole("button", { name: "Criar conta" }));
    expect(screen.getByText("Use pelo menos 8 caracteres.")).toBeInTheDocument();
    expect(screen.getByText("Já tem uma conta?")).toBeInTheDocument();
  });

  it("words an existing e-mail in Portuguese", async () => {
    fetchMock.mockResolvedValue(
      jsonResponse(
        { detail: "An account with this email already exists.", error_code: "AUTH_EMAIL_ALREADY_EXISTS" },
        { status: 409 },
      ),
    );
    renderAppInPortuguese("/register");
    await userEvent.type(screen.getByLabelText("E-mail"), "auditor@example.com");
    await userEvent.type(screen.getByLabelText("Senha"), "longenough1");
    await userEvent.click(screen.getByRole("button", { name: "Criar conta" }));
    expect(await screen.findByText("Já existe uma conta com este e-mail.")).toBeInTheDocument();
  });
});

describe("demo session in Portuguese", () => {
  it("shows the banner countdown in Portuguese", () => {
    renderInPortuguese(<DemoSessionBanner startedAt={new Date().toISOString()} />);
    expect(screen.getByText("Modo de avaliação.")).toBeInTheDocument();
    expect(screen.getByRole("status")).toHaveTextContent(
      "Esta sessão de demonstração expira ao fim do tempo limite.",
    );
    expect(screen.getByRole("timer")).toHaveTextContent("60 minutos restantes.");
  });

  it("shows the ended notice in Portuguese", () => {
    renderInPortuguese(<DemoSessionBanner startedAt="2020-01-01T00:00:00Z" />);
    expect(screen.getByRole("status")).toHaveTextContent(/sessão de demonstração terminou/i);
  });

  it("offers 'Encerrar demonstração' in the workspace header", async () => {
    fetchMock.mockImplementation((input) => {
      const url = typeof input === "string" ? input : input instanceof URL ? input.href : input.url;
      return Promise.resolve(
        url === `${API_BASE_URL}/api/v1/auth/demo`
          ? jsonResponse(demoSession())
          : jsonResponse({ items: [], total: 0 }),
      );
    });
    renderAppInPortuguese();
    await userEvent.click(screen.getByRole("button", { name: "Explorar demonstração (1 clique)" }));
    const header = await screen.findByRole("banner");
    expect(within(header).getByRole("button", { name: "Encerrar demonstração" })).toBeInTheDocument();
  });
});
