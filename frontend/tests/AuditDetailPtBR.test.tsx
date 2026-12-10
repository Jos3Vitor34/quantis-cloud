import { screen, within } from "@testing-library/react";
import { afterEach, describe, expect, it, vi } from "vitest";

import { AnomalyTable } from "../src/components/AnomalyTable";
import { BenfordChart } from "../src/components/BenfordChart";
import { ExecutiveReportPanel } from "../src/components/ExecutiveReportPanel";
import { CONFORMING_AMOUNTS, DEVIATING_AMOUNTS, anomaly, executiveReport } from "./auditFixtures";
import { renderInPortuguese } from "./i18nTestUtils";

afterEach(() => {
  vi.restoreAllMocks();
});

/** Intl may separate a currency symbol with a no-break space. */
function plain(text: string | null): string {
  return (text ?? "").replace(/[\u00a0\u202f]/g, " ");
}

describe("findings table in Portuguese", () => {
  it("words the filters, headers, labels and paging in Portuguese", () => {
    renderInPortuguese(
      <AnomalyTable
        anomalies={[
          anomaly("OUTLIER_IQR", "HIGH"),
          anomaly("DUPLICATE_EXACT", "MEDIUM", { column_name: null }),
        ]}
        total={2}
        limit={25}
        offset={0}
        anomalyType={null}
        severity={null}
        onFilterChange={() => undefined}
        onPageChange={() => undefined}
      />,
    );
    expect(screen.getByLabelText("Tipo de achado")).toBeInTheDocument();
    expect(screen.getByRole("option", { name: "Todos os tipos" })).toBeInTheDocument();
    expect(screen.getByRole("option", { name: "Todas as severidades" })).toBeInTheDocument();
    expect(screen.getByRole("columnheader", { name: "Severidade" })).toBeInTheDocument();
    expect(screen.getByRole("columnheader", { name: "Linha" })).toBeInTheDocument();
    expect(screen.getAllByText("Valor atípico (IQR)").length).toBeGreaterThan(0);
    expect(screen.getByText("Linha inteira")).toBeInTheDocument();
    expect(within(screen.getByRole("table")).getByText("Alta")).toBeInTheDocument();
    expect(screen.getByText("Exibindo 1–2 de 2 achados")).toBeInTheDocument();
    expect(screen.getByRole("button", { name: "Próxima página" })).toBeInTheDocument();
    // Backend content stays as the server wrote it.
    expect(screen.getAllByText("<= 900.00").length).toBe(2);
  });

  it("translates the observed values the engine writes where a row has no cell value", () => {
    renderInPortuguese(
      <AnomalyTable
        anomalies={[
          anomaly("DUPLICATE_EXACT", "MEDIUM", {
            column_name: null,
            observed_value: "Same values as row 65 in every column",
          }),
          anomaly("MISSING_VALUE", "LOW", { column_name: "approver", observed_value: "(blank)" }),
        ]}
        total={2}
        limit={25}
        offset={0}
        anomalyType={null}
        severity={null}
        onFilterChange={() => undefined}
        onPageChange={() => undefined}
      />,
    );
    const table = within(screen.getByRole("table"));
    expect(table.getByText("Mesmos valores da linha 65 em todas as colunas")).toBeInTheDocument();
    expect(table.getByText("Em branco")).toBeInTheDocument();
    expect(table.queryByText("(blank)")).not.toBeInTheDocument();
  });

  it("words the empty state in Portuguese", () => {
    renderInPortuguese(
      <AnomalyTable
        anomalies={[]}
        total={0}
        limit={25}
        offset={0}
        anomalyType={null}
        severity={null}
        onFilterChange={() => undefined}
        onPageChange={() => undefined}
      />,
    );
    expect(screen.getByText("Nenhum achado. Todas as verificações passaram.")).toBeInTheDocument();
  });
});

describe("Benford chart in Portuguese", () => {
  it("words the verdict, the figures and each digit bar in Portuguese", () => {
    renderInPortuguese(<BenfordChart analysis={DEVIATING_AMOUNTS} />);
    expect(screen.getByText("Desvia da Lei de Benford")).toBeInTheDocument();
    expect(screen.getByText("Valores testados")).toBeInTheDocument();
    expect(screen.getByText("329,93")).toBeInTheDocument();
    expect(screen.getByText("< 0,001")).toBeInTheDocument();
    expect(
      screen.getByRole("img", { name: "Dígito 1: 19,3% observado (70 valores), 30,1% esperado" }),
    ).toBeInTheDocument();
    expect(screen.getByText("Mostrar a tabela de dígitos")).toBeInTheDocument();
  });

  it("words a conforming verdict in Portuguese", () => {
    renderInPortuguese(<BenfordChart analysis={CONFORMING_AMOUNTS} />);
    expect(screen.getByText("Segue a Lei de Benford")).toBeInTheDocument();
  });
});

describe("executive report in Portuguese", () => {
  it("words the panel in Portuguese and keeps the narrative in English", async () => {
    renderInPortuguese(
      <ExecutiveReportPanel
        jobId="0b9f8a5e-6c1d-4e2f-8a3b-9c4d5e6f7a8b"
        loadReport={() => Promise.resolve(executiveReport())}
      />,
    );
    expect(screen.getByRole("heading", { name: "Resumo executivo" })).toBeInTheDocument();
    const exposure = await screen.findByRole("group", { name: "Exposição financeira calculada" });
    expect(plain(exposure.textContent)).toContain("US$ 143.000,00");
    expect(screen.getByRole("heading", { name: "Padrões de risco" })).toBeInTheDocument();
    expect(screen.getByRole("heading", { name: "Plano de remediação" })).toBeInTheDocument();
    expect(screen.getByText("Imediatamente")).toBeInTheDocument();
    expect(screen.getByRole("button", { name: "Gerar o relatório novamente" })).toBeInTheDocument();
    expect(
      screen.getByText(
        "The Q3 ledger carries a material formula injection payload and two extreme payments.",
      ),
    ).toBeInTheDocument();
    const patterns = screen.getByRole("list", { name: "Padrões de risco" });
    expect(within(patterns).getByText("2 achados")).toBeInTheDocument();
  });
});
