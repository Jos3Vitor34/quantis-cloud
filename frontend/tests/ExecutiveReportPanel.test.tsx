import { act, render, screen, within } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { describe, expect, it, vi } from "vitest";

import { ExecutiveReportPanel } from "../src/components/ExecutiveReportPanel";
import type { ExecutiveReportLoader } from "../src/components/ExecutiveReportPanel";
import { LanguageSwitch } from "../src/components/LanguageSwitch";
import { I18nProvider } from "../src/i18n/I18nProvider";
import { ApiError } from "../src/services/authApi";
import type { ExecutiveReportResponse } from "../src/types/audit";
import { executiveReport } from "./auditFixtures";
import { fullText } from "./textMatchers";

const JOB_ID = "0b9f8a5e-6c1d-4e2f-8a3b-9c4d5e6f7a8b";
const OTHER_JOB_ID = "7c1e2d3f-4a5b-4c6d-8e7f-9a0b1c2d3e4f";

interface Deferred {
  resolve: (report: ExecutiveReportResponse) => void;
  reject: (error: unknown) => void;
}

/** A loader whose calls stay pending until the test settles them. */
function controlledLoader() {
  const pending: Deferred[] = [];
  const loader = vi.fn<ExecutiveReportLoader>(
    () =>
      new Promise<ExecutiveReportResponse>((resolve, reject) => {
        pending.push({ resolve, reject });
      }),
  );
  return {
    loader,
    settle: async (index: number, outcome: ExecutiveReportResponse | Error): Promise<void> => {
      const call = pending[index];
      if (call === undefined) {
        throw new Error(`no pending call ${String(index)}`);
      }
      await act(async () => {
        if (outcome instanceof Error) {
          call.reject(outcome);
        } else {
          call.resolve(outcome);
        }
        await Promise.resolve();
      });
    },
  };
}

async function renderLoaded(report: ExecutiveReportResponse = executiveReport()) {
  const loader = vi.fn<ExecutiveReportLoader>().mockResolvedValue(report);
  const view = render(<ExecutiveReportPanel jobId={JOB_ID} loadReport={loader} />);
  await screen.findByRole("button", { name: "Regenerate report" });
  return { loader, ...view };
}

function rateLimited(): ApiError {
  return new ApiError(
    429,
    "Too many executive report generations. Try again later.",
    "AUDIT_REPORT_RATE_LIMITED",
    1800,
  );
}

describe("ExecutiveReportPanel", () => {
  it("loads the job's report on mount without forcing a regeneration", async () => {
    const { loader, settle } = controlledLoader();
    render(<ExecutiveReportPanel jobId={JOB_ID} loadReport={loader} />);

    expect(loader).toHaveBeenCalledWith(JOB_ID, { force: false, language: "en" });
    expect(screen.getByRole("status")).toHaveTextContent(/preparing the executive summary/i);

    expect(screen.getByRole("region", { name: "Executive summary" })).toBeInTheDocument();
    await settle(0, executiveReport());

    expect(screen.getByRole("status")).toBeEmptyDOMElement();
    expect(
      screen.getByText(/carries a material formula injection payload/i),
    ).toBeInTheDocument();
  });

  it("shows the exposure as a currency total with its column", async () => {
    await renderLoaded();

    const exposure = screen.getByRole("group", { name: /financial exposure/i });
    expect(within(exposure).getByText(fullText("$143,000.00"))).toBeInTheDocument();
    expect(exposure).toHaveTextContent(/outliers in the amount column/i);
  });

  it("sizes the exposure column to its figure, so a wide pt-BR total never wraps on desktop", async () => {
    await renderLoaded();

    const exposure = screen.getByRole("group", { name: /financial exposure/i });
    // A fixed 16rem column broke "US$ 283.900,00" over two lines at 1440px.
    expect(exposure.parentElement).toHaveClass("md:grid-cols-[minmax(0,1fr)_auto]");
    expect(exposure).toHaveClass("md:min-w-[16rem]");
    const caption = within(exposure).getByText(
      (_, element) =>
        element?.tagName === "P" && /outliers in the amount column/i.test(element.textContent),
    );
    expect(caption).toHaveClass("max-w-[16rem]");
  });

  it("formats other currencies by their code", async () => {
    await renderLoaded(
      executiveReport({
        total_calculated_financial_exposure: 1250.5,
        exposure_currency: "EUR",
        exposure_column: "amount_eur",
      }),
    );

    const exposure = screen.getByRole("group", { name: /financial exposure/i });
    expect(within(exposure).getByText(fullText("€1,250.50"))).toBeInTheDocument();
  });

  it("falls back to the bare code when the currency is not one Intl knows", async () => {
    await renderLoaded(
      executiveReport({ total_calculated_financial_exposure: 10, exposure_currency: "NOTCODE" }),
    );

    const exposure = screen.getByRole("group", { name: /financial exposure/i });
    expect(within(exposure).getByText(fullText("10.00 NOTCODE"))).toBeInTheDocument();
  });

  it("prints a negative exposure with a true minus sign", async () => {
    await renderLoaded(executiveReport({ total_calculated_financial_exposure: -75 }));

    const exposure = screen.getByRole("group", { name: /financial exposure/i });
    expect(within(exposure).getByText(fullText("−$75.00"))).toBeInTheDocument();
  });

  it("says when there is no monetary column", async () => {
    await renderLoaded(
      executiveReport({ total_calculated_financial_exposure: 0, exposure_column: null }),
    );

    expect(
      screen.getByRole("group", { name: /financial exposure/i }),
    ).toHaveTextContent(/no monetary column was found/i);
  });

  it("lists every severity count from the reconciled breakdown", async () => {
    await renderLoaded();

    const counts = screen.getByRole("list", { name: /findings by severity/i });
    const items = within(counts).getAllByRole("listitem");
    expect(items.map((item) => item.textContent)).toEqual([
      "Critical1",
      "High5",
      "Medium3",
      "Low2",
    ]);
  });

  it("shows each key pattern with its class, severity, count and columns", async () => {
    await renderLoaded();

    const pattern = screen
      .getByRole("heading", { name: "Two payments far outside the normal range" })
      .closest("li");
    expect(pattern).not.toBeNull();
    const card = within(pattern as HTMLElement);
    expect(card.getByText("Outlier (IQR)")).toBeInTheDocument();
    expect(card.getByText("High")).toBeInTheDocument();
    expect(card.getByText(/2 findings/)).toBeInTheDocument();
    const toggle = card.queryByRole("button", { name: /show details/i });
    if (toggle !== null) {
      await userEvent.click(toggle);
    }
    expect(card.getByText(/amount/, { selector: "dd" })).toBeInTheDocument();
    expect(card.getByText(/beyond the interquartile fences/)).toBeInTheDocument();
    expect(card.getByText(/possible overpayment/i)).toBeInTheDocument();
  });

  it("says a clean audit has no patterns", async () => {
    await renderLoaded(
      executiveReport({
        total_anomalies: 0,
        severity_breakdown: { CRITICAL: 0, HIGH: 0, MEDIUM: 0, LOW: 0 },
        key_patterns: [],
      }),
    );

    expect(screen.getByText(/no risk patterns to report/i)).toBeInTheDocument();
  });

  it("orders the remediation steps by priority, in words", async () => {
    await renderLoaded();

    const steps = screen.getByRole("list", { name: /remediation/i });
    expect(steps.tagName).toBe("OL");
    const items = within(steps).getAllByRole("listitem");
    expect(items).toHaveLength(3);
    expect(items[0]).toHaveTextContent(/^Immediately/);
    expect(items[0]).toHaveTextContent("Spreadsheet Formula Sanitization");
    expect(items[0]).toHaveTextContent("Quarantine the file");
    expect(items[1]).toHaveTextContent(/^Short term/);
    expect(items[2]).toHaveTextContent(/^Medium term/);
  });

  it("credits the model that wrote a Vertex AI report", async () => {
    await renderLoaded();

    const credit = screen.getByText(/narrative written by gemini-2\.5-flash/i);
    expect(credit).toHaveTextContent(
      /counts, severities and exposure are computed from the audit, not by the model/i,
    );
    expect(credit).toHaveTextContent("6 Nov 2026, 12:00 UTC");
  });

  it("says when the rules engine wrote the report instead", async () => {
    await renderLoaded(
      executiveReport({ model_name: "deterministic-fallback-v1", is_fallback: true }),
    );

    expect(screen.getByText(/written by the quantis rules engine/i)).toBeInTheDocument();
    expect(screen.queryByText(/written by gemini/i)).not.toBeInTheDocument();
  });

  it("regenerates with force and keeps the old report visible meanwhile", async () => {
    const user = userEvent.setup();
    const { loader, settle } = controlledLoader();
    render(<ExecutiveReportPanel jobId={JOB_ID} loadReport={loader} />);
    await settle(0, executiveReport());

    await user.click(screen.getByRole("button", { name: "Regenerate report" }));

    expect(loader).toHaveBeenLastCalledWith(JOB_ID, { force: true, language: "en" });
    const button = screen.getByRole("button", { name: "Regenerating…" });
    expect(button).toHaveAttribute("aria-disabled", "true");
    expect(screen.getByRole("region", { name: "Executive summary" })).not.toHaveAttribute(
      "aria-busy",
    );
    expect(screen.getByRole("status")).toHaveTextContent("Regenerating the report…");
    expect(screen.getByText(/carries a material formula injection/i)).toBeInTheDocument();

    await user.click(button);
    expect(loader).toHaveBeenCalledTimes(2);

    await settle(1, executiveReport({ executive_summary: "A fresh synthesis of the ledger." }));

    expect(screen.getByText("A fresh synthesis of the ledger.")).toBeInTheDocument();
    expect(screen.getByRole("status")).toHaveTextContent("Report regenerated.");
    expect(screen.getByRole("button", { name: "Regenerate report" })).not.toHaveAttribute(
      "aria-disabled",
      "true",
    );
  });

  it("offers no regeneration for a shared sample the model has already reported on", async () => {
    const { loader, settle } = controlledLoader();
    render(<ExecutiveReportPanel jobId={JOB_ID} loadReport={loader} shared />);
    await settle(0, executiveReport({ is_fallback: false }));

    // The server returns the saved report whatever is asked, so the button would do nothing.
    expect(screen.getByText(/written by gemini/i)).toBeInTheDocument();
    expect(screen.queryByRole("button", { name: "Regenerate report" })).not.toBeInTheDocument();
  });

  it("lets a visitor ask for a shared sample's first model-written report", async () => {
    const user = userEvent.setup();
    const { loader, settle } = controlledLoader();
    render(<ExecutiveReportPanel jobId={JOB_ID} loadReport={loader} shared />);
    await settle(0, executiveReport({ is_fallback: true, model_name: "deterministic-fallback-v1" }));

    await user.click(screen.getByRole("button", { name: "Regenerate report" }));
    expect(loader).toHaveBeenLastCalledWith(JOB_ID, { force: true, language: "en" });
    await settle(1, executiveReport({ is_fallback: false }));

    expect(screen.getByRole("status")).toHaveTextContent("Report regenerated.");
    expect(screen.queryByRole("button", { name: "Regenerate report" })).not.toBeInTheDocument();
  });

  it("explains a refused regeneration and keeps the cached report", async () => {
    const user = userEvent.setup();
    const { loader, settle } = controlledLoader();
    render(<ExecutiveReportPanel jobId={JOB_ID} loadReport={loader} />);
    await settle(0, executiveReport());

    await user.click(screen.getByRole("button", { name: "Regenerate report" }));
    await settle(1, rateLimited());

    expect(screen.getByRole("alert")).toHaveTextContent(
      "You have generated too many executive reports. Try again in about 30 minutes.",
    );
    expect(screen.getByText(/carries a material formula injection/i)).toBeInTheDocument();
  });

  it("explains a failed first load and retries without forcing", async () => {
    const user = userEvent.setup();
    const { loader, settle } = controlledLoader();
    render(<ExecutiveReportPanel jobId={JOB_ID} loadReport={loader} />);

    await settle(
      0,
      new ApiError(
        409,
        "Audit job has not completed processing yet.",
        "AUDIT_JOB_NOT_COMPLETED",
      ),
    );

    expect(screen.getByRole("alert")).toHaveTextContent(/available once the audit has completed/i);
    expect(screen.queryByRole("button", { name: "Regenerate report" })).not.toBeInTheDocument();

    await user.click(screen.getByRole("button", { name: "Try again" }));
    expect(loader).toHaveBeenLastCalledWith(JOB_ID, { force: false, language: "en" });
    await settle(1, executiveReport());

    expect(screen.queryByRole("alert")).not.toBeInTheDocument();
    expect(screen.getByRole("button", { name: "Regenerate report" })).toBeInTheDocument();
  });

  it("loads the new job's report and ignores a late reply for the old one", async () => {
    const { loader, settle } = controlledLoader();
    const { rerender } = render(<ExecutiveReportPanel jobId={JOB_ID} loadReport={loader} />);

    rerender(<ExecutiveReportPanel jobId={OTHER_JOB_ID} loadReport={loader} />);
    expect(loader).toHaveBeenLastCalledWith(OTHER_JOB_ID, { force: false, language: "en" });

    await settle(1, executiveReport({ executive_summary: "The other job's summary." }));
    await settle(0, executiveReport({ executive_summary: "A stale summary." }));

    expect(screen.getByText("The other job's summary.")).toBeInTheDocument();
    expect(screen.queryByText("A stale summary.")).not.toBeInTheDocument();
  });

  it("keeps another job's regeneration pending when an earlier one finishes", async () => {
    const user = userEvent.setup();
    const { loader, settle } = controlledLoader();
    const { rerender } = render(<ExecutiveReportPanel jobId={JOB_ID} loadReport={loader} />);
    await settle(0, executiveReport());
    await user.click(screen.getByRole("button", { name: "Regenerate report" }));

    rerender(<ExecutiveReportPanel jobId={OTHER_JOB_ID} loadReport={loader} />);
    await settle(2, executiveReport({ job_id: OTHER_JOB_ID }));
    await user.click(screen.getByRole("button", { name: "Regenerate report" }));
    expect(loader).toHaveBeenLastCalledWith(OTHER_JOB_ID, { force: true, language: "en" });

    await settle(1, executiveReport({ generated_at: "2026-11-06T12:05:00Z" }));

    const button = screen.getByRole("button", { name: "Regenerating…" });
    expect(button).toHaveAttribute("aria-disabled", "true");
    await user.click(button);
    expect(loader).toHaveBeenCalledTimes(4);
  });

  it("keeps a regenerated report over a late cached read of the same job", async () => {
    const user = userEvent.setup();
    const { loader, settle } = controlledLoader();
    const { rerender } = render(<ExecutiveReportPanel jobId={JOB_ID} loadReport={loader} />);
    await settle(0, executiveReport({ executive_summary: "The cached summary of the ledger." }));
    await user.click(screen.getByRole("button", { name: "Regenerate report" }));

    rerender(<ExecutiveReportPanel jobId={OTHER_JOB_ID} loadReport={loader} />);
    await settle(2, executiveReport({ job_id: OTHER_JOB_ID }));
    rerender(<ExecutiveReportPanel jobId={JOB_ID} loadReport={loader} />);
    expect(loader).toHaveBeenLastCalledWith(JOB_ID, { force: false, language: "en" });

    await settle(
      1,
      executiveReport({
        executive_summary: "The regenerated summary of the ledger.",
        generated_at: "2026-11-06T12:05:00Z",
      }),
    );
    await settle(3, executiveReport({ executive_summary: "The cached summary of the ledger." }));

    expect(screen.getByText("The regenerated summary of the ledger.")).toBeInTheDocument();
    expect(screen.queryByText("The cached summary of the ledger.")).not.toBeInTheDocument();
  });
});

describe("ExecutiveReportPanel in two languages", () => {
  const ENGLISH = executiveReport({ executive_summary: "The ledger needs a review." });
  const PORTUGUESE = executiveReport({
    language: "pt-BR",
    executive_summary: "O razão precisa de uma revisão.",
  });

  function renderWithSwitch(loader: ExecutiveReportLoader) {
    render(
      <I18nProvider>
        <LanguageSwitch />
        <ExecutiveReportPanel jobId={JOB_ID} loadReport={loader} />
      </I18nProvider>,
    );
  }

  it("asks for the report of the language it switches to, and says it is being prepared", async () => {
    const user = userEvent.setup();
    const { loader, settle } = controlledLoader();
    renderWithSwitch(loader);
    await settle(0, ENGLISH);

    await user.click(screen.getByRole("button", { name: "Português (Brasil)" }));

    expect(loader).toHaveBeenLastCalledWith(JOB_ID, { force: false, language: "pt-BR" });
    expect(screen.queryByText("The ledger needs a review.")).not.toBeInTheDocument();
    expect(screen.getByRole("status")).toHaveTextContent(/preparando/i);

    await settle(1, PORTUGUESE);

    expect(screen.getByText("O razão precisa de uma revisão.")).toBeInTheDocument();
    expect(screen.getByRole("status")).toBeEmptyDOMElement();
  });

  it("does not show a late report of the language it left", async () => {
    const user = userEvent.setup();
    const { loader, settle } = controlledLoader();
    renderWithSwitch(loader);
    await user.click(screen.getByRole("button", { name: "Português (Brasil)" }));

    await settle(1, PORTUGUESE);
    await settle(0, ENGLISH);

    expect(screen.getByText("O razão precisa de uma revisão.")).toBeInTheDocument();
    expect(screen.queryByText("The ledger needs a review.")).not.toBeInTheDocument();
  });

  it("keeps the regeneration of one language apart from the other", async () => {
    const user = userEvent.setup();
    const { loader, settle } = controlledLoader();
    renderWithSwitch(loader);
    await settle(0, ENGLISH);
    await user.click(screen.getByRole("button", { name: "Regenerate report" }));
    await user.click(screen.getByRole("button", { name: "Português (Brasil)" }));
    await settle(2, PORTUGUESE);

    // The English one is still being written: Portuguese neither waits for it nor shows it.
    expect(screen.getByRole("button", { name: "Gerar o relatório novamente" })).toBeEnabled();
    await settle(1, { ...ENGLISH, generated_at: "2026-11-06T12:05:00Z" });
    expect(screen.getByText("O razão precisa de uma revisão.")).toBeInTheDocument();
    expect(screen.getByRole("status")).toBeEmptyDOMElement();

    await user.click(screen.getByRole("button", { name: "Gerar o relatório novamente" }));
    expect(loader).toHaveBeenLastCalledWith(JOB_ID, { force: true, language: "pt-BR" });
  });
});
