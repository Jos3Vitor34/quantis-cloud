import { afterEach, beforeEach, describe, expect, it, vi } from "vitest";

import { warmUpApi } from "../src/services/warmUpApi";
import { API_BASE_URL } from "../src/types/auth";

describe("API warm-up on page load", () => {
  const fetchMock = vi.fn<typeof fetch>();

  beforeEach(() => {
    fetchMock.mockReset();
    vi.stubGlobal("fetch", fetchMock);
  });

  afterEach(() => {
    vi.unstubAllGlobals();
  });

  it("sends one unauthenticated GET to the health probe", async () => {
    fetchMock.mockResolvedValue(
      new Response(
        JSON.stringify({ status: "ok", service: "quantis-api", environment: "production", version: "0.1.0" }),
        { status: 200, headers: { "Content-Type": "application/json" } },
      ),
    );

    await warmUpApi();

    expect(fetchMock).toHaveBeenCalledTimes(1);
    const [target, init] = fetchMock.mock.calls[0] ?? [];
    expect(target).toBe(`${API_BASE_URL}/api/v1/health`);
    expect(init?.method ?? "GET").toBe("GET");
    expect(new Headers(init?.headers).has("Authorization")).toBe(false);
  });

  it("resolves when the API answers with an error status", async () => {
    fetchMock.mockResolvedValue(new Response("unavailable", { status: 503 }));

    await expect(warmUpApi()).resolves.toBeUndefined();
  });

  it("resolves when the API cannot be reached", async () => {
    fetchMock.mockRejectedValue(new TypeError("Failed to fetch"));

    await expect(warmUpApi()).resolves.toBeUndefined();
  });
});
