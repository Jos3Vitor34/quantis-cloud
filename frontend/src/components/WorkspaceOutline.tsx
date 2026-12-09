import { useEffect, useMemo, useRef, useState } from "react";

import { useI18n } from "../i18n/I18nProvider";
import { cx } from "./ui/cx";
import { SectionIcon } from "./ui/SectionIcon";
import type { SectionIconName } from "./ui/SectionIcon";

export const SECTION_IDS = {
  overview: "section-overview",
  executive: "section-executive",
  patterns: "section-patterns",
  remediation: "section-remediation",
  benford: "section-benford",
  findings: "section-findings",
  columns: "section-columns",
  batches: "section-batches",
  batchScore: "section-batch-score",
  batchNarrative: "section-batch-narrative",
  batchFindings: "section-batch-findings",
} as const;

export type WorkspaceModule = "audits" | "batches";

interface OutlineItem {
  id: string;
  icon: SectionIconName;
  label: string;
}

const TAB_DEFAULT_SECTION: Record<string, string> = {
  risks: SECTION_IDS.patterns,
  benford: SECTION_IDS.benford,
  findings: SECTION_IDS.findings,
};

function scrollToSection(id: string): void {
  const target = document.getElementById(id);
  if (target !== null && typeof target.scrollIntoView === "function") {
    target.scrollIntoView({ behavior: "smooth", block: "start" });
  }
}

export interface WorkspaceOutlineProps {
  variant: "sidebar" | "bar";
  activeModule: WorkspaceModule;
  /** Currently active sub-tab key so scrollspy resets cleanly when tabs switch. */
  activeTabKey?: string;
  /** Optional hook to activate a sub-tab before scrolling to a section inside it. */
  onNavigate?: (sectionId: string) => void;
}

/**
 * Sticky workspace table of contents with icons and live scroll-spy.
 * Uses `sticky top-20 self-start` directly on the `<aside>` inside a full-height flex row
 * so it stays anchored for the entire scroll height of the workspace.
 */
export function WorkspaceOutline({
  variant,
  activeModule,
  activeTabKey,
  onNavigate,
}: WorkspaceOutlineProps) {
  const { t } = useI18n();
  const items: OutlineItem[] = useMemo(
    () =>
      activeModule === "audits"
        ? [
            { id: SECTION_IDS.overview, icon: "overview", label: t.outline.overview },
            { id: SECTION_IDS.executive, icon: "executive", label: t.outline.executive },
            { id: SECTION_IDS.patterns, icon: "findings", label: t.outline.patterns },
            { id: SECTION_IDS.remediation, icon: "executive", label: t.outline.remediation },
            { id: SECTION_IDS.benford, icon: "benford", label: t.outline.benford },
            { id: SECTION_IDS.findings, icon: "findings", label: t.outline.findings },
            { id: SECTION_IDS.columns, icon: "columns", label: t.outline.columns },
          ]
        : [
            { id: SECTION_IDS.batchScore, icon: "benford", label: t.outline.batchScore },
            { id: SECTION_IDS.batchNarrative, icon: "executive", label: t.outline.batchNarrative },
            { id: SECTION_IDS.batchFindings, icon: "findings", label: t.outline.batchFindings },
          ],
    [activeModule, t],
  );

  const defaultId = items[0]?.id ?? SECTION_IDS.overview;
  const [selectedId, setSelectedId] = useState<string>(defaultId);
  const lockedRef = useRef(false);
  const unlockTimerRef = useRef<number | null>(null);
  const prevTabKeyRef = useRef(activeTabKey);
  const activeId = items.some((item) => item.id === selectedId) ? selectedId : defaultId;

  useEffect(() => {
    return () => {
      if (unlockTimerRef.current !== null) {
        window.clearTimeout(unlockTimerRef.current);
      }
    };
  }, []);

  useEffect(() => {
    if (prevTabKeyRef.current === activeTabKey) {
      return;
    }
    prevTabKeyRef.current = activeTabKey;
    if (lockedRef.current || activeTabKey === undefined) {
      return;
    }
    const fallback = TAB_DEFAULT_SECTION[activeTabKey];
    if (fallback !== undefined) {
      // eslint-disable-next-line react-hooks/set-state-in-effect -- sync scrollspy highlight when parent switches sub-tab
      setSelectedId(fallback);
    }
  }, [activeTabKey]);

  useEffect(() => {
    if (typeof IntersectionObserver === "undefined") {
      return;
    }

    const ids = items.map((item) => item.id);
    const ratios = new Map<string, number>();

    const observer = new IntersectionObserver(
      (entries) => {
        for (const entry of entries) {
          ratios.set(entry.target.id, entry.isIntersecting ? entry.intersectionRatio : 0);
        }
        if (lockedRef.current) {
          return;
        }
        let bestId: string | null = null;
        let bestRatio = 0;
        for (const id of ids) {
          if (document.getElementById(id) === null) {
            ratios.delete(id);
            continue;
          }
          const ratio = ratios.get(id) ?? 0;
          if (ratio > bestRatio) {
            bestRatio = ratio;
            bestId = id;
          }
        }
        if (bestId !== null) {
          setSelectedId(bestId);
        }
      },
      { rootMargin: "-16% 0px -58% 0px", threshold: [0, 0.15, 0.4, 0.7] },
    );

    const observeAll = () => {
      for (const id of ids) {
        const element = document.getElementById(id);
        if (element !== null) {
          observer.observe(element);
        } else {
          ratios.delete(id);
        }
      }
    };

    observeAll();
    const mutation = new MutationObserver(observeAll);
    mutation.observe(document.body, { childList: true, subtree: true });

    return () => {
      observer.disconnect();
      mutation.disconnect();
    };
  }, [items, activeTabKey]);

  function handleSelect(id: string) {
    lockedRef.current = true;
    if (unlockTimerRef.current !== null) {
      window.clearTimeout(unlockTimerRef.current);
    }
    unlockTimerRef.current = window.setTimeout(() => {
      lockedRef.current = false;
      unlockTimerRef.current = null;
    }, 600);
    setSelectedId(id);
    onNavigate?.(id);
    // Wait two frames so React commits any sub-tab switch and lays out the newly mounted target.
    window.requestAnimationFrame(() => {
      window.requestAnimationFrame(() => {
        scrollToSection(id);
      });
    });
  }

  if (variant === "bar") {
    return (
      <nav
        aria-label={t.outline.heading}
        className="mt-4 flex items-center gap-1.5 overflow-x-auto pb-1 xl:hidden"
      >
        {items.map((item) => {
          const active = activeId === item.id;
          return (
            <button
              key={item.id}
              type="button"
              aria-current={active ? "location" : undefined}
              onClick={() => {
                handleSelect(item.id);
              }}
              className={cx(
                "inline-flex shrink-0 items-center gap-1.5 rounded-md border px-2.5 py-1.5 text-label font-medium transition-[color,background-color,border-color] duration-150 focus-visible:outline-2 focus-visible:outline-offset-2 focus-visible:outline-pen",
                active
                  ? "border-pen bg-pen-tint text-pen"
                  : "border-rule bg-surface text-ink-2 hover:border-rule-strong hover:text-ink",
              )}
            >
              <SectionIcon name={item.icon} className="h-3.5 w-3.5" />
              <span>{item.label}</span>
            </button>
          );
        })}
      </nav>
    );
  }

  return (
    <aside
      aria-label={t.outline.heading}
      className="sticky top-20 hidden w-56 shrink-0 self-start xl:block"
    >
      <nav className="rounded-lg border border-rule bg-surface p-3 shadow-panel">
        <p className="px-2 pb-2 text-caption font-semibold text-ink-3">{t.outline.heading}</p>
        <ul className="space-y-0.5">
          {items.map((item) => {
            const active = activeId === item.id;
            return (
              <li key={item.id}>
                <button
                  type="button"
                  aria-current={active ? "location" : undefined}
                  onClick={() => {
                    handleSelect(item.id);
                  }}
                  className={cx(
                    "flex w-full items-center gap-2.5 rounded-md px-2.5 py-2 text-left text-ui transition-[color,background-color,box-shadow] duration-150 focus-visible:outline-2 focus-visible:outline-offset-2 focus-visible:outline-pen",
                    active
                      ? "bg-pen-tint font-medium text-pen shadow-[inset_2px_0_0_var(--color-pen)]"
                      : "text-ink-2 hover:bg-sunken hover:text-ink",
                  )}
                >
                  <SectionIcon
                    name={item.icon}
                    className={active ? "text-pen" : "text-ink-3"}
                  />
                  <span className="truncate">{item.label}</span>
                </button>
              </li>
            );
          })}
        </ul>
      </nav>
    </aside>
  );
}
