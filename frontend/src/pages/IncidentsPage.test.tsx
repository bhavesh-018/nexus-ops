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

        if (url.includes("/api/v1/incidents/inc-1/investigations") && method === "GET") {
          return new Response(JSON.stringify([]), { status: 200 });
        }

        if (url.includes("/api/v1/incidents/inc-1/investigate") && method === "POST") {
          return new Response(
            JSON.stringify({
              id: "rep-1",
              incident_id: "inc-1",
              summary: "Investigated Payment Service using 6 tools.",
              affected_services: ["Payment Service"],
              timeline: [],
              probable_root_cause: "Database connection pool exhaustion in 'Payment Service'.",
              supporting_evidence: [
                {
                  observation_id: "obs-2",
                  tool: "fetch_metrics",
                  finding: "error_rate_percent=24.0 (gt 5.0)",
                  details: { observed: 24.0 }
                }
              ],
              confidence_score: 0.88,
              recommended_actions: [
                {
                  title: "Increase DB pool size",
                  reason: "Pool saturated at 20/20",
                  risk_level: "medium",
                  requires_approval: true
                }
              ],
              evidence_verified: true,
              tool_calls_count: 6,
              reflection_retries: 0,
              llm_provider: "mock-rule-based",
              created_at: "2026-12-05T10:06:00Z"
            }),
            { status: 201 }
          );
        }

        if (url.includes("/api/v1/incidents/inc-1/resolution") && method === "POST") {
          incidentStatus = "resolved";
          return new Response(
            JSON.stringify({
              id: "res-1",
              incident_id: "inc-1",
              incident_title: "High error rate on Payment Service",
              service_id: "s1",
              service_name: "Payment Service",
              severity: "critical",
              root_cause_confirmed: "DB pool exhausted at 20/20",
              resolution_summary: "Scaled pool to 60",
              steps_taken: ["Scaled pool"],
              similarity_score: null,
              created_at: "2026-12-05T10:07:00Z"
            }),
            { status: 201 }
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

    fireEvent.click(screen.getByRole("button", { name: /run ai investigation/i }));
    expect(
      await screen.findByText(/Database connection pool exhaustion in 'Payment Service'/i)
    ).toBeInTheDocument();
    expect(screen.getByText("Verified by tool evidence")).toBeInTheDocument();
    expect(screen.getByText("Approval required")).toBeInTheDocument();

    fireEvent.click(screen.getByRole("button", { name: /record confirmed rca/i }));
    fireEvent.change(screen.getByLabelText("Confirmed Root Cause"), {
      target: { value: "DB pool exhausted at 20/20" }
    });
    fireEvent.change(screen.getByLabelText("Resolution Summary"), {
      target: { value: "Scaled pool to 60" }
    });
    fireEvent.click(screen.getByRole("button", { name: /save & embed rca/i }));
    expect(
      await screen.findByText(/confirmed rca embedded into pgvector/i)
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
        if (url.includes("/api/v1/incidents/inc-1/investigations")) {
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
    expect(screen.queryByRole("button", { name: /run ai investigation/i })).not.toBeInTheDocument();
    expect(screen.queryByRole("button", { name: /record confirmed rca/i })).not.toBeInTheDocument();
    expect(screen.queryByLabelText("Add timeline note")).not.toBeInTheDocument();
  });
});
