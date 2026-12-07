import { useId } from "react";

import { Breakable } from "./auditLabels";
import { cx } from "./ui/cx";
import { Cell, DataTable, HeaderCell, Row, RowHeaderCell, TableRegion } from "./ui/DataTable";
import { useI18n } from "../i18n/I18nProvider";
import type { Locale, Messages } from "../i18n/messages";
import type { BenfordColumnAnalysis, BenfordStatus } from "../types/audit";

/** The test's verdict: clear when it conforms, the alarm tint when it deviates, outlined when untested. */
const STATUS_CLASS: Record<BenfordStatus, string> = {
  CONFORMS: "border-clear/30 bg-clear-tint text-clear",
  VIOLATION: "border-error/30 bg-alarm text-error",
  INSUFFICIENT_SAMPLE_SIZE: "border-rule-strong text-ink-2",
};

function statusLabel(status: BenfordStatus, t: Messages): string {
  switch (status) {
    case "CONFORMS":
      return t.benford.conforms;
    case "VIOLATION":
      return t.benford.violation;
    case "INSUFFICIENT_SAMPLE_SIZE":
      return t.benford.untested;
  }
}

/** Fixed decimals, with the locale's decimal separator (no grouping, as before). */
function fixed(value: number, digits: number, locale: Locale): string {
  const text = value.toFixed(digits);
  return locale === "en" ? text : text.replace(".", ",");
}

function formatPValue(value: number, locale: Locale): string {
  return value < 0.001 ? `< ${fixed(0.001, 3, locale)}` : fixed(value, 3, locale);
}

/**
 * Top of the scale: the next 10% step above every bar and expectation, plus one more when the
 * tallest comes within 5 points of it, leaving room for that bar's hover label.
 */
function scaleMax(analysis: BenfordColumnAnalysis): number {
  const highest = Math.max(
    ...analysis.digit_distribution.flatMap((stat) => [stat.observed_ratio, stat.expected_ratio]),
  );
  const step = Math.max(0.1, Math.ceil(highest * 10) / 10);
  return step - highest < 0.05 ? step + 0.1 : step;
}

function Stat({ term, value }: { term: string; value: string }) {
  return (
    <div>
      <dt className="text-label text-ink-3">{term}</dt>
      <dd className="font-display text-h2 tabular-nums lining-nums">{value}</dd>
    </div>
  );
}

interface BenfordChartProps {
  analysis: BenfordColumnAnalysis;
}

/**
 * Observed share of each leading digit (flat bars) against Benford's expectation (ink ticks),
 * with the chi-square test beside it. Hover or focus a bar for its figures; the table lists them
 * all.
 */
export function BenfordChart({ analysis }: BenfordChartProps) {
  const captionId = useId();
  const { t, format, locale } = useI18n();
  const max = scaleMax(analysis);
  const gridSteps = Array.from({ length: Math.round(max * 10) + 1 }, (_, step) => step / 10);
  const tested = analysis.eligible && analysis.chi_square !== null && analysis.p_value !== null;

  return (
    <figure aria-labelledby={captionId} className="border-t border-rule pt-5 first:border-t-0 first:pt-0">
      <div className="flex flex-wrap items-baseline justify-between gap-x-4 gap-y-2">
        <figcaption id={captionId} className="font-display text-h3 font-semibold">
          {t.benford.captionPrefix}{" "}
          <span className="[overflow-wrap:anywhere]">
            <Breakable text={analysis.column_name} />
          </span>
        </figcaption>
        <span
          className={cx(
            "inline-block rounded-xs border px-1.5 py-0.5 text-xs leading-4 font-semibold whitespace-nowrap",
            STATUS_CLASS[analysis.status],
          )}
        >
          {statusLabel(analysis.status, t)}
        </span>
      </div>

      {!tested ? (
        <p className="mt-3 max-w-[60ch] text-prose text-ink-2">{t.benford.needs}</p>
      ) : (
        <>
          <dl className="mt-4 flex flex-wrap gap-x-8 gap-y-3">
            <Stat term={t.benford.valuesTested} value={format.count(analysis.sample_size)} />
            <Stat term={t.benford.chiSquare} value={fixed(analysis.chi_square ?? 0, 2, locale)} />
            <Stat term={t.benford.pValue} value={formatPValue(analysis.p_value ?? 0, locale)} />
            <Stat term={t.benford.limit} value={fixed(analysis.critical_value, 2, locale)} />
          </dl>

          {/* Headroom above the tallest bar for its hover label. */}
          <div className="mt-12 flex gap-2">
            {/* Value axis: recessive labels on the same grid as the bars. */}
            <div
              aria-hidden="true"
              className="relative h-48 w-9 shrink-0 text-right text-xs text-ink-3"
            >
              {gridSteps.map((step) => (
                <span
                  key={step}
                  className="absolute right-0 translate-y-1/2 tabular-nums"
                  style={{ bottom: `${String((step / max) * 100)}%` }}
                >
                  {Math.round(step * 100)}%
                </span>
              ))}
            </div>
            <div className="min-w-0 flex-1">
              <div className="relative h-48">
                {gridSteps.map((step) => (
                  <div
                    key={step}
                    aria-hidden="true"
                    className={cx(
                      "absolute inset-x-0 border-t",
                      step === 0 ? "border-ink-3" : "border-rule",
                    )}
                    style={{ bottom: `${String((step / max) * 100)}%` }}
                  />
                ))}
                <div className="absolute inset-0 flex gap-1.5 sm:gap-3">
                  {analysis.digit_distribution.map((stat) => {
                    const observed = format.percent(stat.observed_ratio);
                    const expected = format.percent(stat.expected_ratio);
                    const count = format.count(stat.observed_count);
                    return (
                      <div
                        key={stat.digit}
                        role="img"
                        tabIndex={0}
                        aria-label={t.benford.digitLabel(
                          stat.digit,
                          observed,
                          count,
                          stat.observed_count,
                          expected,
                        )}
                        className="group relative flex-1 focus-visible:outline-2 focus-visible:outline-offset-2 focus-visible:outline-pen"
                      >
                        <div
                          className="absolute inset-x-0 bottom-0 rounded-t-xs bg-ink-3 transition-colors duration-120 group-hover:bg-ink-2 motion-reduce:transition-none"
                          style={{ height: `${String((stat.observed_ratio / max) * 100)}%` }}
                        />
                        <div
                          className="absolute -inset-x-1 h-0.5 bg-ink"
                          style={{ bottom: `${String((stat.expected_ratio / max) * 100)}%` }}
                        />
                        <span
                          aria-hidden="true"
                          // Just above this bar (or its expectation tick, if higher).
                          style={{
                            bottom: `calc(${String((Math.max(stat.observed_ratio, stat.expected_ratio) / max) * 100)}% + 0.5rem)`,
                          }}
                          className="pointer-events-none absolute left-1/2 z-10 hidden w-max -translate-x-1/2 rounded-md bg-ink px-2.5 py-1.5 text-xs leading-snug text-white tabular-nums group-hover:block group-focus-visible:block"
                        >
                          {t.benford.tipDigit(stat.digit)}
                          <br />
                          {t.benford.tipObserved(observed, count)}
                          <br />
                          {t.benford.tipExpected(expected)}
                        </span>
                      </div>
                    );
                  })}
                </div>
              </div>
              <div
                aria-hidden="true"
                className="mt-1.5 flex gap-1.5 text-center text-ui text-ink-2 sm:gap-3"
              >
                {analysis.digit_distribution.map((stat) => (
                  <span key={stat.digit} className="flex-1 tabular-nums">
                    {stat.digit}
                  </span>
                ))}
              </div>
            </div>
          </div>

          <div aria-hidden="true" className="mt-3 flex flex-wrap gap-x-6 gap-y-1 text-ui text-ink-2">
            <span className="inline-flex items-center gap-2">
              <span className="inline-block h-3 w-3 rounded-t-xs bg-ink-3" />
              {t.benford.legendObserved}
            </span>
            <span className="inline-flex items-center gap-2">
              <span className="inline-block h-0.5 w-4 bg-ink" />
              {t.benford.legendExpected}
            </span>
          </div>
        </>
      )}

      <details className="mt-3 text-ui">
        <summary className="cursor-pointer text-ink-2 underline underline-offset-4 hover:text-pen focus-visible:outline-2 focus-visible:outline-offset-2 focus-visible:outline-pen">
          {t.benford.showTable}
        </summary>
        <TableRegion label={t.benford.tableLabel(analysis.column_name)} className="mt-2 max-w-md">
          <DataTable caption={t.benford.tableCaption(analysis.column_name)} density="compact">
            <thead>
              <tr>
                <HeaderCell>{t.benford.colDigit}</HeaderCell>
                <HeaderCell numeric>{t.benford.colValues}</HeaderCell>
                <HeaderCell numeric>{t.benford.colObserved}</HeaderCell>
                <HeaderCell numeric>{t.benford.colExpected}</HeaderCell>
              </tr>
            </thead>
            <tbody>
              {analysis.digit_distribution.map((stat) => (
                <Row key={stat.digit}>
                  <RowHeaderCell className="tabular-nums">{stat.digit}</RowHeaderCell>
                  <Cell numeric>{format.count(stat.observed_count)}</Cell>
                  <Cell numeric>{format.percent(stat.observed_ratio)}</Cell>
                  <Cell numeric>{format.percent(stat.expected_ratio)}</Cell>
                </Row>
              ))}
            </tbody>
          </DataTable>
        </TableRegion>
      </details>
    </figure>
  );
}
