import { useId } from "react";

import { Breakable, formatCount, formatPercent } from "./auditLabels";
import { cx } from "./ui/cx";
import { Cell, DataTable, HeaderCell, Row, RowHeaderCell, TableRegion } from "./ui/DataTable";
import type { BenfordColumnAnalysis, BenfordStatus } from "../types/audit";

/** The test's verdict: clear when it conforms, the alarm tint when it deviates, outlined when untested. */
const STATUS: Record<BenfordStatus, { label: string; className: string }> = {
  CONFORMS: {
    label: "Conforms to Benford's Law",
    className: "border-clear/30 bg-clear-tint text-clear",
  },
  VIOLATION: {
    label: "Deviates from Benford's Law",
    className: "border-error/30 bg-alarm text-error",
  },
  INSUFFICIENT_SAMPLE_SIZE: {
    label: "Not tested",
    className: "border-rule-strong text-ink-2",
  },
};

function formatPValue(value: number): string {
  return value < 0.001 ? "< 0.001" : value.toFixed(3);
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
  const status = STATUS[analysis.status];
  const max = scaleMax(analysis);
  const gridSteps = Array.from({ length: Math.round(max * 10) + 1 }, (_, step) => step / 10);
  const tested = analysis.eligible && analysis.chi_square !== null && analysis.p_value !== null;

  return (
    <figure aria-labelledby={captionId} className="border-t border-rule pt-5 first:border-t-0 first:pt-0">
      <div className="flex flex-wrap items-baseline justify-between gap-x-4 gap-y-2">
        <figcaption id={captionId} className="font-display text-h3 font-semibold">
          Leading digits of{" "}
          <span className="[overflow-wrap:anywhere]">
            <Breakable text={analysis.column_name} />
          </span>
        </figcaption>
        <span
          className={cx(
            "inline-block rounded-xs border px-1.5 py-0.5 text-xs leading-4 font-semibold whitespace-nowrap",
            status.className,
          )}
        >
          {status.label}
        </span>
      </div>

      {!tested ? (
        <p className="mt-3 max-w-[60ch] text-prose text-ink-2">
          Benford&rsquo;s Law needs at least 30 positive values and skips ID, date and sequence
          columns, whose leading digits follow no natural pattern.
        </p>
      ) : (
        <>
          <dl className="mt-4 flex flex-wrap gap-x-8 gap-y-3">
            <Stat term="Values tested" value={formatCount(analysis.sample_size)} />
            <Stat term="Chi-square (χ²)" value={(analysis.chi_square ?? 0).toFixed(2)} />
            <Stat term="p-value" value={formatPValue(analysis.p_value ?? 0)} />
            <Stat term="Limit at α = 0.05" value={analysis.critical_value.toFixed(2)} />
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
                    const observed = formatPercent(stat.observed_ratio);
                    const expected = formatPercent(stat.expected_ratio);
                    const count = formatCount(stat.observed_count);
                    return (
                      <div
                        key={stat.digit}
                        role="img"
                        tabIndex={0}
                        aria-label={`Digit ${String(stat.digit)}: ${observed} observed (${count} ${stat.observed_count === 1 ? "value" : "values"}), ${expected} expected`}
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
                          Digit {stat.digit}
                          <br />
                          {observed} observed ({count})
                          <br />
                          {expected} expected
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
              Observed share
            </span>
            <span className="inline-flex items-center gap-2">
              <span className="inline-block h-0.5 w-4 bg-ink" />
              Benford&rsquo;s expectation
            </span>
          </div>
        </>
      )}

      <details className="mt-3 text-ui">
        <summary className="cursor-pointer text-ink-2 underline underline-offset-4 hover:text-pen focus-visible:outline-2 focus-visible:outline-offset-2 focus-visible:outline-pen">
          Show the digit table
        </summary>
        <TableRegion label={`Digit table for ${analysis.column_name}`} className="mt-2 max-w-md">
          <DataTable caption={`Leading digits of ${analysis.column_name}`} density="compact">
            <thead>
              <tr>
                <HeaderCell>Digit</HeaderCell>
                <HeaderCell numeric>Values</HeaderCell>
                <HeaderCell numeric>Observed</HeaderCell>
                <HeaderCell numeric>Expected</HeaderCell>
              </tr>
            </thead>
            <tbody>
              {analysis.digit_distribution.map((stat) => (
                <Row key={stat.digit}>
                  <RowHeaderCell className="tabular-nums">{stat.digit}</RowHeaderCell>
                  <Cell numeric>{formatCount(stat.observed_count)}</Cell>
                  <Cell numeric>{formatPercent(stat.observed_ratio)}</Cell>
                  <Cell numeric>{formatPercent(stat.expected_ratio)}</Cell>
                </Row>
              ))}
            </tbody>
          </DataTable>
        </TableRegion>
      </details>
    </figure>
  );
}
