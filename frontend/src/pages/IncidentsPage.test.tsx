import { fireEvent, render, screen, waitFor } from "@testing-library/react";
import { MemoryRouter } from "react-router-dom";
import { afterEach, describe, expect, it, vi } from "vitest";

import { clearTokens, saveTokens } from "../api/client";
import { AuthProvider } from "../hooks/useAuth";
import type { IncidentEvent } from "../types/api";
import { IncidentsPage } from "./IncidentsPage";

function seedTokens() {
  saveTokens({
    access_token: "token",
    refresh_token: "refresh",
    token_type: "bearer",
    expires_in: 900
  });
}

describe("IncidentsPage", () => {
  afterEach(() => {
    clearTokens();
    vi.restoreAllMocks();
  });

  it("lists incidents, opens a portaled detail drawer, transitions status, and adds a note", async () => {
    seedTokens();

    let incidentStatus = "open";
    const events: IncidentEvent[] = [
      {
        id: "ev-1",
        incident_id: "inc-1",
        event_type: "threshold_breached",
        description: "error_rate_percent reached 12.5 (threshold gt 5.0)",
        payload: { metric_name: "error_rate_percent", value: 12.5, threshold: 5.0 },
        created_at: "2026-12-05T10:00:00Z"
      }
    ];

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
              email: "op@acme.io",
              full_name: "Omar Operator",
              role: "operator",
              is_active: true,
              created_at: "2026-12-05T09:00:00Z"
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
                status: "down",
                health_url: null,
                metadata: {},
                created_at: "2026-12-05T09:00:00Z",
                updated_at: "2026-12-05T09:00:00Z"
              }
            ]),
            { status: 200 }
          );
        }

        if (url.includes("/api/v1/incidents/inc-1/events") && method === "POST") {
          const body = JSON.parse(String(init?.body ?? "{}")) as { description: string };
          const created: IncidentEvent = {
            id: "ev-note",
            incident_id: "inc-1",
            event_type: "note_added",
            description: body.description,
            payload: { actor_id: "u1" },
            created_at: "2026-12-05T10:05:00Z"
          };
          events.push(created);
          return new Response(JSON.stringify(created), { status: 201 });
        }

        if (url.endsWith("/api/v1/incidents/inc-1") && method === "PATCH") {
          const body = JSON.parse(String(init?.body ?? "{}")) as { status?: string };
          if (body.status) {
            incidentStatus = body.status;
            events.push({
              id: "ev-status",
              incident_id: "inc-1",
              event_type: "status_changed",
              description: `Status changed from open to ${body.status}`,
              payload: { from: "open", to: body.status },
              created_at: "2026-12-05T10:02:00Z"
            });
          }
          return new Response(
            JSON.stringify({
              id: "inc-1",
              organization_id: "o1",
              service_id: "s1",
              assigned_to: null,
              title: "High error rate on Payment Service",
              severity: "critical",
              status: incidentStatus,
              dedup_key: "rule:r1",
              started_at: "2026-12-05T10:00:00Z",
              resolved_at: null
            }),
            { status: 200 }
          );
        }

        if (url.endsWith("/api/v1/incidents/inc-1") && method === "GET") {
          return new Response(
            JSON.stringify({
              id: "inc-1",
              organization_id: "o1",
              service_id: "s1",
              assigned_to: null,
              title: "High error rate on Payment Service",
              severity: "critical",
              status: incidentStatus,
              dedup_key: "rule:r1",
              started_at: "2026-12-05T10:00:00Z",
              resolved_at: null,
              events
            }),
            { status: 200 }
          );
        }

        if (url.includes("/api/v1/incidents") && method === "GET") {
          return new Response(
            JSON.stringify([
              {
                id: "inc-1",
                organization_id: "o1",
                service_id: "s1",
                assigned_to: null,
                title: "High error rate on Payment Service",
                severity: "critical",
                status: incidentStatus,
                dedup_key: "rule:r1",
                started_at: "2026-12-05T10:00:00Z",
                resolved_at: null
              }
            ]),
            { status: 200 }
          );
        }

        return new Response("not found", { status: 404 });
      })
    );

    render(
      <MemoryRouter>
        <AuthProvider>
          <IncidentsPage />
        </AuthProvider>
      </MemoryRouter>
    );

    expect(
      await screen.findByText("High error rate on Payment Service")
    ).toBeInTheDocument();
    expect(screen.getByRole("button", { name: /open incident/i })).toBeInTheDocument();

    fireEvent.click(screen.getByRole("button", { name: "Inspect" }));

    expect(
      await screen.findByText("error_rate_percent reached 12.5 (threshold gt 5.0)")
    ).toBeInTheDocument();
    expect(screen.getByRole("dialog").parentElement?.parentElement).toBe(document.body);

    fireEvent.click(screen.getByRole("button", { name: "Investigate" }));

    expect(
      await screen.findByText("Status changed from open to investigating")
    ).toBeInTheDocument();

    const noteInput = screen.getByLabelText("Add timeline note");
    fireEvent.change(noteInput, { target: { value: "Rolled back canary deployment." } });
    fireEvent.click(screen.getByRole("button", { name: /add note/i }));

    expect(
      await screen.findByText("Rolled back canary deployment.")
    ).toBeInTheDocument();
  });

  it("hides write controls for viewer role", async () => {
    seedTokens();

    vi.stubGlobal(
      "fetch",
      vi.fn(async (input: RequestInfo | URL) => {
        const url = String(input);
        if (url.endsWith("/api/v1/auth/me")) {
          return new Response(
            JSON.stringify({
              id: "u2",
              organization_id: "o1",
              email: "vera@acme.io",
              full_name: "Vera Viewer",
              role: "viewer",
              is_active: true,
              created_at: "2026-12-05T09:00:00Z"
            }),
            { status: 200 }
          );
        }
        if (url.endsWith("/api/v1/services")) {
          return new Response(JSON.stringify([]), { status: 200 });
        }
        if (url.endsWith("/api/v1/incidents/inc-1")) {
          return new Response(
            JSON.stringify({
              id: "inc-1",
              organization_id: "o1",
              service_id: "s1",
              assigned_to: null,
              title: "DB latency spike",
              severity: "warning",
              status: "open",
              dedup_key: null,
              started_at: "2026-12-05T10:00:00Z",
              resolved_at: null,
              events: []
            }),
            { status: 200 }
          );
        }
        if (url.includes("/api/v1/incidents")) {
          return new Response(
            JSON.stringify([
              {
                id: "inc-1",
                organization_id: "o1",
                service_id: "s1",
                assigned_to: null,
                title: "DB latency spike",
                severity: "warning",
                status: "open",
                dedup_key: null,
                started_at: "2026-12-05T10:00:00Z",
                resolved_at: null
              }
            ]),
            { status: 200 }
          );
        }
        return new Response("not found", { status: 404 });
      })
    );

    render(
      <MemoryRouter>
        <AuthProvider>
          <IncidentsPage />
        </AuthProvider>
      </MemoryRouter>
    );

    expect(await screen.findByText("DB latency spike")).toBeInTheDocument();
    expect(screen.queryByRole("button", { name: /open incident/i })).not.toBeInTheDocument();

    fireEvent.click(screen.getByRole("button", { name: "Inspect" }));

    await waitFor(() => {
      expect(screen.getByText(/read-only access/i)).toBeInTheDocument();
    });
    expect(screen.queryByRole("button", { name: "Investigate" })).not.toBeInTheDocument();
    expect(screen.queryByLabelText("Add timeline note")).not.toBeInTheDocument();
  });
});
