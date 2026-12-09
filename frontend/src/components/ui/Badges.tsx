import type { ComponentPropsWithoutRef, ReactNode } from "react";

import { cx } from "./cx";
import type { AnomalySeverity, AuditJobStatus } from "../../types/audit";
import type { BatchEvaluationStatus, BatchRiskTier } from "../../types/batch";

/*
 * FRONTEND_DESIGN.md §4: three badge grammars that never share a style.
 * - Lifecycle (where a job is): a glyph and a word, no fill and no border.
 * - Judgement (how grave a finding or batch is): a tinted chip with a rank glyph.
 * - Provenance (where a result comes from): an outlined tag.
 * Every glyph is decorative; the word always carries the meaning.
 */

// ---------------------------------------------------------------- lifecycle

export type Lifecycle = "waiting" | "running" | "complete" | "failed";

const LIFECYCLE_OF: Record<AuditJobStatus | BatchEvaluationStatus, Lifecycle> = {
  PENDING: "waiting",
  QUEUED: "waiting",
  PROCESSING: "running",
  RUNNING: "running",
  COMPLETED: "complete",
  FAILED: "failed",
};

/** Audit jobs and batch evaluations name their states differently; both map to one lifecycle. */
export function lifecycleOf(status: AuditJobStatus | BatchEvaluationStatus): Lifecycle {
  return LIFECYCLE_OF[status];
}

const LIFECYCLE_GLYPH_CLASS: Record<Lifecycle, string> = {
  waiting: "text-ink-3",
  running: "text-ink-3",
  complete: "text-clear",
  failed: "text-error",
};

/** 12px circle glyphs: empty, half, check and cross. */
function LifecycleGlyph({ state }: { state: Lifecycle }) {
  return (
    <svg
      aria-hidden="true"
      viewBox="0 0 12 12"
      width="12"
      height="12"
      fill="none"
      stroke="currentColor"
      strokeWidth="1.5"
      strokeLinecap="round"
      strokeLinejoin="round"
      className={cx("shrink-0", LIFECYCLE_GLYPH_CLASS[state])}
    >
      <circle cx="6" cy="6" r="4.75" />
      {state === "running" && <path d="M6 1.25a4.75 4.75 0 0 0 0 9.5Z" fill="currentColor" />}
      {state === "complete" && <path d="M3.9 6.15 5.3 7.5 8.1 4.6" />}
      {state === "failed" && <path d="M4.4 4.4 7.6 7.6M7.6 4.4 4.4 7.6" />}
    </svg>
  );
}

export interface StatusMarkProps {
  state: Lifecycle;
  /** The state in words, e.g. "Running". */
  children: ReactNode;
  className?: string;
}

/** Lifecycle: where a job or batch is. A glyph and a word, never a filled pill. */
export function StatusMark({ state, children, className }: StatusMarkProps) {
  return (
    <span
      data-lifecycle={state}
      className={cx("inline-flex items-center gap-1.5 text-ui whitespace-nowrap", className)}
    >
      <LifecycleGlyph state={state} />
      <span className="text-ink-2">{children}</span>
    </span>
  );
}

// ---------------------------------------------------------------- judgement

/** 4 is the gravest: Critical severity or the Critical risk tier. */
export type Rank = 1 | 2 | 3 | 4;

const SEVERITY_RANK: Record<AnomalySeverity, Rank> = {
  CRITICAL: 4,
  HIGH: 3,
  MEDIUM: 2,
  LOW: 1,
};

const TIER_RANK: Record<BatchRiskTier, Rank> = {
  CRITICAL: 4,
  ELEVATED: 3,
  MODERATE: 2,
  LOW: 1,
};

export function severityRank(severity: AnomalySeverity): Rank {
  return SEVERITY_RANK[severity];
}

export function tierRank(tier: BatchRiskTier): Rank {
  return TIER_RANK[tier];
}

/** Only rank 4 is solid; the others are tints with a hairline in a related tone. */
const RANK_CLASS: Record<Rank, string> = {
  4: "border-error bg-error text-on-error",
  3: "border-error/30 bg-alarm text-error",
  2: "border-flag bg-flag text-on-flag",
  1: "border-rule-strong bg-surface text-ink",
};

const RANKS = [1, 2, 3, 4] as const;

/** Four 2×8px bars, filled up to the rank. */
function RankGlyph({ rank }: { rank: Rank }) {
  return (
    <svg
      aria-hidden="true"
      viewBox="0 0 11 8"
      width="11"
      height="8"
      fill="currentColor"
      className="shrink-0"
    >
      {RANKS.map((bar) => (
        <rect
          key={bar}
          data-filled={bar <= rank ? "true" : "false"}
          x={(bar - 1) * 3}
          y="0"
          width="2"
          height="8"
          opacity={bar <= rank ? 1 : 0.3}
        />
      ))}
    </svg>
  );
}

export interface JudgementChipProps {
  rank: Rank;
  /** The severity or tier in words, e.g. "High". */
  children: ReactNode;
  className?: string;
}

/** Judgement: how grave a finding or batch is. A tinted chip whose glyph repeats the rank. */
export function JudgementChip({ rank, children, className }: JudgementChipProps) {
  return (
    <span
      data-rank={rank}
      className={cx(
        "inline-flex items-center gap-1 rounded-xs border px-1.5 py-0.5 text-caption font-semibold whitespace-nowrap",
        RANK_CLASS[rank],
        className,
      )}
    >
      <RankGlyph rank={rank} />
      {children}
    </span>
  );
}

// ---------------------------------------------------------------- provenance

export interface ProvenanceTagProps extends ComponentPropsWithoutRef<"span"> {
  /** "highlight" is the highlighter tint, kept for read-only samples. */
  tone?: "plain" | "highlight";
}

/** Provenance: where a result comes from (sample, rules engine, AI-enriched). An outlined tag. */
export function ProvenanceTag({ tone = "plain", className, children, ...rest }: ProvenanceTagProps) {
  return (
    <span
      {...rest}
      className={cx(
        "inline-block rounded-xs border border-rule-strong px-1.5 py-0.5 text-caption font-medium whitespace-nowrap",
        tone === "highlight" ? "bg-flag text-on-flag" : "text-ink-2",
        className,
      )}
    >
      {children}
    </span>
  );
}
