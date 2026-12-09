import { act, render, screen } from "@testing-library/react";
import { afterEach, beforeEach, describe, expect, it, vi } from "vitest";

import { DemoSessionBanner } from "../src/components/DemoSessionBanner";

const NOW = new Date("2026-10-29T12:00:00Z");
const MINUTE = 60 * 1000;

function startedMinutesAgo(minutes: number): string {
  return new Date(NOW.getTime() - minutes * MINUTE).toISOString();
}

describe("DemoSessionBanner", () => {
  beforeEach(() => {
    vi.useFakeTimers({ now: NOW });
  });

  afterEach(() => {
    vi.useRealTimers();
  });

  it("announces evaluation mode and the time-limit expiration notice", () => {
    render(<DemoSessionBanner startedAt={startedMinutesAgo(0)} />);

    const banner = screen.getByRole("status");
    expect(banner).toHaveTextContent(/evaluation mode/i);
    expect(banner).toHaveTextContent("This demo session expires when the time limit ends.");
    expect(screen.getByRole("timer")).toHaveTextContent(/60 minutes remaining/i);
  });

  it("keeps the changing countdown out of the live status region", () => {
    // role="status" is polite: a countdown inside it would be read out every minute.
    render(<DemoSessionBanner startedAt={startedMinutesAgo(20)} />);

    expect(screen.getByRole("status")).not.toHaveTextContent(/remaining/i);
    expect(screen.getByRole("timer")).toHaveTextContent(/40 minutes remaining/i);
  });

  it("counts the remaining time from when the session started", () => {
    render(<DemoSessionBanner startedAt={startedMinutesAgo(20)} />);

    expect(screen.getByRole("timer")).toHaveTextContent(/40 minutes remaining/i);
  });

  it("uses the singular for the last minute", () => {
    render(<DemoSessionBanner startedAt={startedMinutesAgo(59)} />);

    expect(screen.getByRole("timer")).toHaveTextContent(/1 minute remaining/i);
  });

  it("ticks down while the page stays open", () => {
    render(<DemoSessionBanner startedAt={startedMinutesAgo(20)} />);

    act(() => {
      vi.advanceTimersByTime(5 * MINUTE);
    });

    expect(screen.getByRole("timer")).toHaveTextContent(/35 minutes remaining/i);
  });

  it("says when the demo session has ended", () => {
    render(<DemoSessionBanner startedAt={startedMinutesAgo(20)} />);

    act(() => {
      vi.advanceTimersByTime(41 * MINUTE);
    });

    expect(screen.getByRole("status")).toHaveTextContent(/demo session has ended/i);
    expect(screen.queryByRole("timer")).not.toBeInTheDocument();
  });
});
