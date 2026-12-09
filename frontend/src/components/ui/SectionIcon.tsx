import { cx } from "./cx";

export type SectionIconName =
  | "overview"
  | "executive"
  | "benford"
  | "findings"
  | "columns"
  | "batches";

interface SectionIconProps {
  name: SectionIconName;
  className?: string;
}

/**
 * 16px geometric icons shared between section headers and the sticky workspace outline,
 * giving the reader an immediate visual landmark for where they are on the page.
 */
export function SectionIcon({ name, className }: SectionIconProps) {
  return (
    <svg
      aria-hidden="true"
      viewBox="0 0 16 16"
      width="16"
      height="16"
      fill="none"
      stroke="currentColor"
      strokeWidth="1.5"
      strokeLinecap="round"
      strokeLinejoin="round"
      className={cx("shrink-0", className)}
    >
      {name === "overview" && (
        <>
          <rect x="2" y="2" width="5" height="5" rx="1" />
          <rect x="9" y="2" width="5" height="5" rx="1" />
          <rect x="2" y="9" width="5" height="5" rx="1" />
          <rect x="9" y="9" width="5" height="5" rx="1" />
        </>
      )}
      {name === "executive" && (
        <>
          <path d="M4 2.5h5.5L13 6v7.5a1 1 0 0 1-1 1H4a1 1 0 0 1-1-1v-10a1 1 0 0 1 1-1Z" />
          <path d="M9.5 2.5V6H13M5.5 8.5h5M5.5 11.2h3.5" />
        </>
      )}
      {name === "benford" && (
        <>
          <path d="M2 13.5h12" />
          <rect x="3" y="4" width="2.2" height="9.5" rx="0.5" fill="currentColor" stroke="none" />
          <rect x="6.9" y="6.8" width="2.2" height="6.7" rx="0.5" fill="currentColor" stroke="none" />
          <rect x="10.8" y="9.2" width="2.2" height="4.3" rx="0.5" fill="currentColor" stroke="none" />
        </>
      )}
      {name === "findings" && (
        <>
          <path d="M8 2 13.8 12.5a.8.8 0 0 1-.7 1.2H2.9a.8.8 0 0 1-.7-1.2L8 2Z" />
          <path d="M8 6.2v3.3M8 11.6h.01" />
        </>
      )}
      {name === "columns" && (
        <>
          <rect x="2" y="2.5" width="12" height="11" rx="1.2" />
          <path d="M2 6h12M6.2 6v7.5M10.2 6v7.5" />
        </>
      )}
      {name === "batches" && (
        <>
          <path d="M8 2.2 13.8 5.4 8 8.6 2.2 5.4 8 2.2Z" />
          <path d="M2.2 8.4 8 11.6l5.8-3.2M2.2 11.2 8 14.4l5.8-3.2" />
        </>
      )}
    </svg>
  );
}
