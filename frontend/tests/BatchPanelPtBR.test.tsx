import { screen, within } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { afterEach, beforeEach, describe, expect, it, vi } from "vitest";

import { WIRE_SAMPLE_ID, batchEvaluation, summaryOf } from "./batchFixtures";
import {
  TEST_API,
  jsonResponse,
  openDemoWorkspaceInPortuguese,
  routeWorkspace,
} from "./i18nTestUtils";

const fetchMock = vi.fn<typeof fetch>();

beforeEach(() => {
  fetchMock.mockReset();
  vi.stubGlobal("fetch", fetchMock);
});

afterEach(() => {
  vi.unstubAllGlobals();
  vi.restoreAllMocks();
});

function batchesSection(): HTMLElement {
  const heading = screen.getByRole("heading", { name: "Lotes de transações" });
  const section = heading.closest("section");
  if (section === null) throw new Error("no batch section");
  return section;
}

describe("transaction batches in Portuguese", () => {
  it("shows the form in Portuguese and keeps the example batch in English", async () => {
    routeWorkspace(fetchMock);
    await openDemoWorkspaceInPortuguese();
    await userEvent.click(screen.getByRole("tab", { name: "Lotes de transações" }));
    expect(
      await screen.findByText(
        "Nenhum lote ainda. Carregue o lote de exemplo abaixo para ver como a análise funciona.",
      ),
    ).toBeInTheDocument();

    await userEvent.click(screen.getByRole("button", { name: "+ Novo lote" }));
    const form = screen.getByRole("form", { name: "Avaliar um lote de transações" });
    expect(within(form).getByLabelText("Nome do lote")).toBeInTheDocument();
    expect(within(form).getByLabelText("Moeda")).toBeInTheDocument();
    expect(within(form).getByLabelText("Transações (JSON)")).toBeInTheDocument();
    expect(within(form).getByRole("checkbox", { name: /Avaliar em segundo plano/ })).toBeChecked();

    await userEvent.click(within(form).getByRole("button", { name: "Carregar o lote de exemplo" }));
    expect(within(form).getByLabelText("Nome do lote")).toHaveValue("October vendor payments");
  });

  it("words the client-side JSON checks in Portuguese", async () => {
    routeWorkspace(fetchMock);
    await openDemoWorkspaceInPortuguese();
    await userEvent.click(screen.getByRole("tab", { name: "Lotes de transações" }));
    await userEvent.click(screen.getByRole("button", { name: "+ Novo lote" }));

    const form = screen.getByRole("form", { name: "Avaliar um lote de transações" });
    await userEvent.click(within(form).getByRole("button", { name: "Avaliar lote" }));
    expect(within(form).getByRole("alert")).toHaveTextContent("Informe o nome do lote.");

    await userEvent.type(within(form).getByLabelText("Nome do lote"), "Lote de teste");
    await userEvent.type(within(form).getByLabelText("Transações (JSON)"), "not json");
    await userEvent.click(within(form).getByRole("button", { name: "Avaliar lote" }));
    expect(within(form).getByRole("alert")).toHaveTextContent(/não são um JSON válido/);

    await userEvent.click(screen.getByRole("button", { name: "English" }));
    expect(within(screen.getByRole("form", { name: "Evaluate a transaction batch" })).getByRole("alert")).toHaveTextContent(
      "The transactions are not valid JSON.",
    );
  });

  it("words the evaluation, the risk meter and the categories in Portuguese", async () => {
    const evaluation = batchEvaluation();
    routeWorkspace(fetchMock, {
      [`GET ${TEST_API("/batches")}`]: () =>
        jsonResponse({ items: [summaryOf(evaluation)], total: 1 }),
      [`GET ${TEST_API(`/batches/${WIRE_SAMPLE_ID}`)}`]: () => jsonResponse(evaluation),
    });
    await openDemoWorkspaceInPortuguese();
    await userEvent.click(screen.getByRole("tab", { name: "Lotes de transações" }));

    const section = batchesSection();
    const list = within(section).getByRole("navigation", { name: "Lotes avaliados" });
    const item = await within(list).findByRole("button", { name: /Q4_2026_Wire/ });
    expect(item).toHaveTextContent("Risco crítico, 2 achados");

    const meter = await within(section).findByRole("meter", {
      name: "Pontuação de risco do lote",
    });
    expect(meter).toHaveAttribute("aria-valuetext", "92,55 de 100, risco crítico");
    expect(within(section).getByText("92,55")).toBeInTheDocument();
    expect(within(section).getByText("Motor de regras")).toBeInTheDocument();
    expect(within(section).getByText("Fracionamento abaixo do limite")).toBeInTheDocument();
    expect(within(section).getAllByText("Confiança").length).toBe(2);
    expect(within(section).getByText(/60 transações em USD, enviado em/)).toBeInTheDocument();
    // The narrative is backend content and stays English.
    expect(
      within(section).getByText(
        "5 of 60 transactions were flagged. Review the CRITICAL and HIGH entries before release.",
      ),
    ).toBeInTheDocument();
  });
});
