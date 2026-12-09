import { useEffect, useRef, useState } from "react";
import type { ReactNode } from "react";

import { cx } from "./cx";

export interface RevealOnScrollProps {
  children: ReactNode;
  className?: string;
  /** Optional stagger delay in milliseconds when multiple blocks enter together. */
  delayMs?: number;
}

/**
 * Gently reveals a section with opacity and a 16px upward glide when it enters the viewport.
 * Triggers once per mount, degrades immediately when IntersectionObserver is unavailable,
 * and disables motion under `prefers-reduced-motion: reduce`.
 */
export function RevealOnScroll({ children, className, delayMs = 0 }: RevealOnScrollProps) {
  const ref = useRef<HTMLDivElement>(null);
  const [visible, setVisible] = useState(() => typeof IntersectionObserver === "undefined");

  useEffect(() => {
    const element = ref.current;
    if (visible || element === null || typeof IntersectionObserver === "undefined") {
      return;
    }

    const observer = new IntersectionObserver(
      (entries) => {
        if (entries.some((entry) => entry.isIntersecting)) {
          setVisible(true);
          observer.disconnect();
        }
      },
      { threshold: 0.06, rootMargin: "0px 0px -32px 0px" },
    );

    observer.observe(element);
    return () => {
      observer.disconnect();
    };
  }, [visible]);

  return (
    <div
      ref={ref}
      style={delayMs > 0 ? { transitionDelay: `${String(delayMs)}ms` } : undefined}
      className={cx(
        "transition-[opacity,transform] duration-500 ease-out motion-reduce:translate-y-0 motion-reduce:opacity-100 motion-reduce:transition-none",
        visible ? "translate-y-0 opacity-100" : "translate-y-4 opacity-0",
        className,
      )}
    >
      {children}
    </div>
  );
}
