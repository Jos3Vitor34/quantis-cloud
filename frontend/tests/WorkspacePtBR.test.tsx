import { screen, within } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { afterEach, beforeEach, describe, expect, it, vi } from "vitest";

import { job, report } from "./auditFixtures";
import {
  TEST_API,
  jsonResponse,
  openDemoWorkspaceInPortuguese,
  routeWorkspace,
} from "./i18nTestUtils";

const fetchMock = vi.fn<typeof fetch>();
const SAMPLE = job({ is_sample: true, filename: "Q3_ledger.xlsx", anomaly_count: 14 });

beforeEach(() => {
  fetchMock.mockReset();
  vi.stubGlobal("fetch", fetchMock);
});

afterEach(() => {
  vi.unstubAllGlobals();
  vi.restoreAllMocks();
});

describe("workspace in Portuguese", () => {
  it("shows the heading, the audit section and the empty states in Portuguese", async () => {
    routeWorkspace(fetchMock);
    await openDemoWorkspaceInPortuguese();

    expect(
      screen.getByRole("heading", { level: 1, name: "Espaço de trabalho de demonstração" }),
    ).toBeInTheDocument();
    expect(screen.getByRole("heading", { name: "Auditorias de planilhas" })).toBeInTheDocument();
    expect(
      await screen.findByText("Nenhuma auditoria ainda. Envie uma planilha para começar."),
    ).toBeInTheDocument();
    expect(
      screen.getByText("O relatório da auditoria selecionada aparece aqui."),
    ).toBeInTheDocument();
  });

  it("words a listed audit in Portuguese with a pt-BR date", async () => {
    routeWorkspace(fetchMock, {
      [`GET ${TEST_API("/audits")}`]: () => jsonResponse({ items: [SAMPLE], total: 1 }),
      [`GET ${TEST_API(`/audits/${SAMPLE.id}/report`)}`]: () => jsonResponse(report(SAMPLE, [])),
      [TEST_API(`/audits/${SAMPLE.id}/executive-report`)]: () =>
        jsonResponse({}, { status: 500 }),
    });
    await openDemoWorkspaceInPortuguese();

    const nav = await screen.findByRole("navigation", { name: "Auditorias" });
    const item = await within(nav).findByRole("button", { name: /Q3_ledger/ });
    expect(item).toHaveTextContent("Exemplo");
    expect(item).toHaveTextContent("Concluída");
    expect(item).toHaveTextContent("14 achados");
    expect(item).toHaveTextContent("5 de nov. de 2026");
    expect(
      await screen.findByRole("button", { name: "Baixar Excel destacado (.xlsx)" }),
    ).toBeInTheDocument();
    expect(screen.getByText("Linhas")).toBeInTheDocument();
    await userEvent.click(screen.getByRole("tab", { name: "Lei de Benford" }));
    expect(screen.getByRole("heading", { name: "Lei de Benford" })).toBeInTheDocument();
  });

  it("shows the upload form in Portuguese and refuses a wrong file type in Portuguese", async () => {
    routeWorkspace(fetchMock);
    await openDemoWorkspaceInPortuguese();

    await userEvent.click(screen.getByRole("button", { name: "+ Nova auditoria" }));
    const form = screen.getByRole("form", { name: "Auditar uma planilha" });
    expect(within(form).getByText("Solte um arquivo .csv ou .xlsx aqui")).toBeInTheDocument();
    expect(within(form).getByText("Até 5 MB no modo de demonstração")).toBeInTheDocument();
    await userEvent.click(within(form).getByRole("button", { name: "Iniciar auditoria" }));
    expect(within(form).getByRole("alert")).toHaveTextContent(
      "Escolha um arquivo .csv ou .xlsx para auditar.",
    );

    const input = form.querySelector<HTMLInputElement>('input[type="file"]');
    if (input === null) throw new Error("no file input");
    await userEvent.upload(input, new File(["x"], "notes.txt", { type: "text/plain" }), {
      applyAccept: false,
    });
    await userEvent.click(within(form).getByRole("button", { name: "Iniciar auditoria" }));
    expect(within(form).getByRole("alert")).toHaveTextContent(
      "notes.txt não é um arquivo .csv ou .xlsx.",
    );
  });

  it("says in Portuguese that the file storage is down", async () => {
    routeWorkspace(fetchMock, {
      [`POST ${TEST_API("/audits")}`]: () =>
        jsonResponse(
          {
            detail: "File storage is temporarily unavailable. Please try again in a moment.",
            error_code: "STORAGE_UNAVAILABLE",
          },
          { status: 503 },
        ),
    });
    await openDemoWorkspaceInPortuguese();

    await userEvent.click(screen.getByRole("button", { name: "+ Nova auditoria" }));
    const form = screen.getByRole("form", { name: "Auditar uma planilha" });
    const input = form.querySelector<HTMLInputElement>('input[type="file"]');
    if (input === null) throw new Error("no file input");
    await userEvent.upload(input, new File(["id\n1\n"], "ledger.csv", { type: "text/csv" }));
    await userEvent.click(within(form).getByRole("button", { name: "Iniciar auditoria" }));

    expect(await within(form).findByRole("alert")).toHaveTextContent(
      "O armazenamento de arquivos está temporariamente indisponível. Tente novamente em instantes.",
    );
  });

  it("words a list failure in Portuguese and re-words it on a switch", async () => {
    routeWorkspace(fetchMock, {
      [`GET ${TEST_API("/audits")}`]: () => Promise.reject(new TypeError("offline")),
    });
    await openDemoWorkspaceInPortuguese();

    const nav = screen.getByRole("navigation", { name: "Auditorias" });
    expect(await within(nav).findByRole("alert")).toHaveTextContent(
      /Não foi possível carregar suas auditorias\. Não foi possível conectar ao servidor/,
    );
    await userEvent.click(screen.getByRole("button", { name: "English" }));
    expect(within(screen.getByRole("navigation", { name: "Audits" })).getByRole("alert")).toHaveTextContent(
      /Your audits could not be loaded\. Unable to reach the server/,
    );
  });
});
