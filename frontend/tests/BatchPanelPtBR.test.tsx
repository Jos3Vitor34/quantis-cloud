import { screen, within } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { afterEach, beforeEach, describe, expect, it, vi } from "vitest";

import type { TransactionBatchCreateRequest } from "../src/types/batch";
import { WIRE_SAMPLE_ID, batchEvaluation, flagged, summaryOf } from "./batchFixtures";
import prose from "./fixtures/rulesEngineProse.json";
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
    // Not a sentence of the engine, so it is not translated.
    expect(
      within(section).getByText(
        "5 of 60 transactions were flagged. Review the CRITICAL and HIGH entries before release.",
      ),
    ).toBeInTheDocument();
  });

  it("breaks the volume screened only after a thousands separator", async () => {
    const evaluation = batchEvaluation({ total_monetary_volume: 12283900 });
    routeWorkspace(fetchMock, {
      [`GET ${TEST_API("/batches")}`]: () =>
        jsonResponse({ items: [summaryOf(evaluation)], total: 1 }),
      [`GET ${TEST_API(`/batches/${WIRE_SAMPLE_ID}`)}`]: () => jsonResponse(evaluation),
    });
    await openDemoWorkspaceInPortuguese();
    await userEvent.click(screen.getByRole("tab", { name: "Lotes de transações" }));

    const volume = (await screen.findByText("Volume analisado")).nextElementSibling;
    expect(volume).toHaveTextContent(/^US\$ 12\.283\.900,00$/);
    const breaks = [...(volume?.querySelectorAll("wbr") ?? [])];
    expect(breaks.map((wbr) => wbr.previousSibling?.textContent)).toEqual(["US$\u00a012.", "283."]);
    expect(volume?.outerHTML).not.toContain("overflow-wrap:anywhere");
  });
});

describe("the language of a batch's text", () => {
  const ENGINE = prose.batches.flatMap((entry) => entry.anomalies)[0]?.explanation ?? "";

  async function openBatch(evaluation: ReturnType<typeof batchEvaluation>): Promise<void> {
    routeWorkspace(fetchMock, {
      [`GET ${TEST_API("/batches")}`]: () =>
        jsonResponse({ items: [summaryOf(evaluation)], total: 1 }),
      [`GET ${TEST_API(`/batches/${WIRE_SAMPLE_ID}`)}`]: () => jsonResponse(evaluation),
    });
    await openDemoWorkspaceInPortuguese();
    await userEvent.click(screen.getByRole("tab", { name: "Lotes de transações" }));
    await screen.findByRole("meter", { name: "Pontuação de risco do lote" });
  }

  it.each(["pt-BR", "en"] as const)("asks for it in the page's language, %s", async (language) => {
    const submitted = vi.fn<(request: TransactionBatchCreateRequest) => void>();
    routeWorkspace(fetchMock, {
      [`POST ${TEST_API("/batches")}`]: (init) => {
        submitted(JSON.parse(init?.body as string) as TransactionBatchCreateRequest);
        return jsonResponse(batchEvaluation(), { status: 201 });
      },
    });
    await openDemoWorkspaceInPortuguese();
    if (language === "en") {
      await userEvent.click(screen.getByRole("button", { name: "English" }));
    }
    await userEvent.click(screen.getByRole("tab", { name: /Lotes de transações|Transaction batches/ }));
    await userEvent.click(screen.getByRole("button", { name: /Novo lote|New batch/ }));
    await userEvent.click(screen.getByRole("button", { name: /Carregar o lote|Load the example/i }));
    await userEvent.click(screen.getByRole("button", { name: /^(Avaliar lote|Evaluate batch)$/ }));

    await vi.waitFor(() => {
      expect(submitted).toHaveBeenCalledWith(expect.objectContaining({ language }));
    });
  });

  it("marks the model's English on the Portuguese page", async () => {
    await openBatch(
      batchEvaluation({
        is_fallback: false,
        summary_narrative: "One payment carries a formula.",
        anomalies: [flagged({ explanation: "The description holds a formula." })],
      }),
    );

    expect(screen.getByText("One payment carries a formula.")).toHaveAttribute("lang", "en");
    expect(screen.getByText("The description holds a formula.")).toHaveAttribute("lang", "en");
  });

  it("marks the model's Portuguese on the English page, and not the engine's English", async () => {
    await openBatch(
      batchEvaluation({
        is_fallback: false,
        language: "pt-BR",
        summary_narrative: "Um pagamento traz uma fórmula.",
        anomalies: [
          flagged({ explanation: "A descrição traz uma fórmula." }),
          flagged({ id: "b", explanation: ENGINE }),
        ],
      }),
    );
    for (const text of ["Um pagamento traz uma fórmula.", "A descrição traz uma fórmula."]) {
      expect(screen.getByText(text)).not.toHaveAttribute("lang");
    }

    await userEvent.click(screen.getByRole("button", { name: "English" }));

    for (const text of ["Um pagamento traz uma fórmula.", "A descrição traz uma fórmula."]) {
      expect(screen.getByText(text)).toHaveAttribute("lang", "pt-BR");
    }
    expect(screen.getByText(ENGINE)).not.toHaveAttribute("lang");
  });

  it("does not mark a text it translated", async () => {
    const [entry] = prose.batches;
    await openBatch(
      batchEvaluation({
        summary_narrative: entry?.summary_narrative ?? "",
        anomalies: [flagged({ explanation: ENGINE })],
      }),
    );

    const narrative = screen.getByText(/transações foram sinalizadas/);
    expect(narrative).not.toHaveAttribute("lang");
    expect(document.querySelectorAll("section [lang]")).toHaveLength(0);
  });
});
