import type { MatcherFunction } from "@testing-library/react";

/**
 * Matches the innermost element whose whole text is `text`, even when it is split across child
 * elements (the carried total sets its cents in their own span: `$143,000<span>.00</span>`).
 */
export function fullText(text: string): MatcherFunction {
  return (_content, element) => {
    if (element?.textContent !== text) {
      return false;
    }
    return Array.from(element.children).every((child) => child.textContent !== text);
  };
}
