import { API_BASE_URL } from "../types/auth";

/**
 * Wakes a scaled-to-zero API while the visitor reads the landing page, so the demo click
 * usually lands on a warm instance. The outcome is ignored: it never rejects.
 */
export async function warmUpApi(): Promise<void> {
  try {
    await fetch(`${API_BASE_URL}/api/v1/health`, { method: "GET" });
  } catch {
    // A cold or unreachable API is reported by the first real request, not by the warm-up.
  }
}
