import { fireEvent, render, screen } from "@testing-library/react";
import { MemoryRouter } from "react-router-dom";
import { afterEach, describe, expect, it, vi } from "vitest";

import { clearTokens, saveTokens } from "../api/client";
import { AuthProvider } from "../hooks/useAuth";
import { LogsTracesPage } from "./LogsTracesPage";

describe("LogsTracesPage", () => {
  afterEach(() => {
    clearTokens();
    vi.restoreAllMocks();
  });

  it("lists structured logs and opens a portaled trace timeline drawer on trace click", async () => {
    saveTokens({
      access_token: "token",
      refresh_token: "refresh",
      token_type: "bearer",
      expires_in: 900
    });

    const traceId = "2837779c91a3fa097b722898efa31268";

    vi.stubGlobal(
      "fetch",
      vi.fn(async (input: RequestInfo | URL) => {
        const url = String(input);
        if (url.endsWith("/api/v1/auth/me")) {
          return new Response(
            JSON.stringify({
              id: "u1",
              organization_id: "o1",
              email: "ada@acme.io",
              full_name: "Ada Admin",
              role: "admin",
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
                status: "degraded",
                health_url: null,
                metadata: {},
                created_at: "2026-12-05T10:00:00Z",
                updated_at: "2026-12-05T10:00:00Z"
              }
            ]),
            { status: 200 }
          );
        }
        if (url.includes("/api/v1/telemetry/events")) {
          return new Response(
            JSON.stringify([
              {
                id: "e1",
                service_id: "s1",
                event_type: "log",
                severity: "error",
                trace_id: traceId,
                message: "Database connection pool exhausted: 20/20",
                attributes: { fault: "db_exhaustion" },
                occurred_at: "2026-12-05T10:05:00Z"
              }
            ]),
            { status: 200 }
          );
        }
        if (url.includes(`/api/v1/telemetry/traces/${traceId}`)) {
          return new Response(
            JSON.stringify({
              trace_id: traceId,
              event_count: 2,
              services_involved: ["s1"],
              events: [
                {
                  id: "e0",
                  service_id: "s1",
                  event_type: "log",
                  severity: "info",
                  trace_id: traceId,
                  message: "Payment request received",
                  attributes: {},
                  occurred_at: "2026-12-05T10:04:59Z"
                },
                {
                  id: "e1",
                  service_id: "s1",
                  event_type: "log",
                  severity: "error",
                  trace_id: traceId,
                  message: "Database connection pool exhausted: 20/20",
                  attributes: { fault: "db_exhaustion" },
                  occurred_at: "2026-12-05T10:05:00Z"
                }
              ]
            }),
            { status: 200 }
          );
        }
        return new Response("not found", { status: 404 });
      })
    );

    render(
      <MemoryRouter>
        <AuthProvider>
          <LogsTracesPage />
        </AuthProvider>
      </MemoryRouter>
    );

    expect(
      await screen.findByText("Database connection pool exhausted: 20/20")
    ).toBeInTheDocument();

    fireEvent.click(screen.getByRole("button", { name: traceId.slice(0, 10) }));

    expect(await screen.findByText("Trace Timeline")).toBeInTheDocument();
    expect(await screen.findByText("Payment request received")).toBeInTheDocument();
    expect(screen.getByRole("dialog").parentElement?.parentElement).toBe(document.body);
  });
});
