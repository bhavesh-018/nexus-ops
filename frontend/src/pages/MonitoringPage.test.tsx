import { fireEvent, render, screen, waitFor } from "@testing-library/react";
import { MemoryRouter } from "react-router-dom";
import { afterEach, describe, expect, it, vi } from "vitest";

import { clearTokens, saveTokens } from "../api/client";
import { AuthProvider } from "../hooks/useAuth";
import { MonitoringPage } from "./MonitoringPage";

function stubMonitoringApi(role: "admin" | "viewer") {
  saveTokens({
    access_token: "token",
    refresh_token: "refresh",
    token_type: "bearer",
    expires_in: 900
  });

  let burstCalls = 0;

  vi.stubGlobal(
    "fetch",
    vi.fn(async (input: RequestInfo | URL, init?: RequestInit) => {
      const url = String(input);
      const method = init?.method ?? "GET";

      if (url.endsWith("/api/v1/auth/me")) {
        return new Response(
          JSON.stringify({
            id: "u1",
            organization_id: "o1",
            email: "ada@acme.io",
            full_name: "Ada Admin",
            role,
            is_active: true,
            created_at: "2026-12-05T10:00:00Z"
          }),
          { status: 200 }
        );
      }
      if (url.endsWith("/api/v1/services")) {
        return new Response(
          JSON.stringify([
            {
              id: "s1",
              organization_id: "o1",
              name: "Payment Service",
              slug: "payment-service",
              environment: "production",
              tier: "tier1",
              status: "healthy",
              health_url: null,
              metadata: {},
              created_at: "2026-12-05T10:00:00Z",
              updated_at: "2026-12-05T10:00:00Z"
            }
          ]),
          { status: 200 }
        );
      }
      if (url.includes("/api/v1/telemetry/metrics/summary")) {
        return new Response(
          JSON.stringify([
            {
              service_id: "s1",
              name: "latency_p95_ms",
              count: 3,
              min: 110,
              max: 260,
              avg: 175,
              latest: 185
            }
          ]),
          { status: 200 }
        );
      }
      if (url.includes("/api/v1/telemetry/metrics") && method === "GET") {
        return new Response(
          JSON.stringify([
            {
              id: 2,
              service_id: "s1",
              name: "latency_p95_ms",
              value: 185,
              labels: {},
              recorded_at: "2026-12-05T10:05:00Z"
            },
            {
              id: 1,
              service_id: "s1",
              name: "latency_p95_ms",
              value: 110,
              labels: {},
              recorded_at: "2026-12-05T10:04:00Z"
            }
          ]),
          { status: 200 }
        );
      }
      if (
        (url.endsWith("/api/v1/telemetry/metrics") || url.endsWith("/api/v1/telemetry/events")) &&
        method === "POST"
      ) {
        burstCalls += 1;
        return new Response(JSON.stringify([]), { status: 201 });
      }
      return new Response("not found", { status: 404 });
    })
  );

  return () => burstCalls;
}

describe("MonitoringPage", () => {
  afterEach(() => {
    clearTokens();
    vi.restoreAllMocks();
  });

  it("renders metric summary KPIs and allows admin to emit a sample burst", async () => {
    const getBurstCalls = stubMonitoringApi("admin");

    render(
      <MemoryRouter>
        <AuthProvider>
          <MonitoringPage />
        </AuthProvider>
      </MemoryRouter>
    );

    expect(await screen.findByRole("heading", { name: "Metrics" })).toBeInTheDocument();
    expect(await screen.findAllByText("185.0 ms")).toHaveLength(2);
    expect(screen.getAllByText("260.0 ms")).toHaveLength(2);

    fireEvent.click(screen.getByRole("button", { name: "Emit sample burst" }));
    await waitFor(() => {
      expect(getBurstCalls()).toBe(2);
    });
    expect(await screen.findByText(/Emitted 40 metric samples/)).toBeInTheDocument();
  });

  it("hides sample burst emission button for viewer role", async () => {
    stubMonitoringApi("viewer");

    render(
      <MemoryRouter>
        <AuthProvider>
          <MonitoringPage />
        </AuthProvider>
      </MemoryRouter>
    );

    expect(await screen.findByRole("heading", { name: "Metrics" })).toBeInTheDocument();
    expect(await screen.findAllByText("185.0 ms")).toHaveLength(2);
    expect(screen.queryByRole("button", { name: "Emit sample burst" })).not.toBeInTheDocument();
  });
});
