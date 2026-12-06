import { fireEvent, render, screen } from "@testing-library/react";
import { MemoryRouter } from "react-router-dom";
import { afterEach, describe, expect, it, vi } from "vitest";

import { clearTokens, saveTokens } from "../api/client";
import { AuthProvider } from "../hooks/useAuth";
import { HistoryKnowledgePage } from "./HistoryKnowledgePage";

function seedTokens() {
  saveTokens({
    access_token: "token",
    refresh_token: "refresh",
    token_type: "bearer",
    expires_in: 900
  });
}

describe("HistoryKnowledgePage", () => {
  afterEach(() => {
    clearTokens();
    vi.restoreAllMocks();
  });

  it("runs semantic search across confirmed resolutions and allows admin to add a portaled knowledge doc", async () => {
    seedTokens();

    const createdDocs: unknown[] = [];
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
              role: "admin",
              is_active: true,
              created_at: "2026-12-06T09:00:00Z"
            }),
            { status: 200 }
          );
        }

        if (url.includes("/api/v1/history/incidents")) {
          const isSemantic = url.includes("q=");
          return new Response(
            JSON.stringify([
              {
                id: "res-1",
                incident_id: "inc-1",
                incident_title: "Payment DB connection pool exhaustion",
                service_id: "s1",
                service_name: "Payment Service",
                severity: "critical",
                root_cause_confirmed: "PostgreSQL pool saturated at 20/20",
                resolution_summary: "Increased PgBouncer pool size to 60",
                steps_taken: ["Checked pg_stat_activity", "Scaled pool to 60"],
                similarity_score: isSemantic ? 0.87 : null,
                created_at: "2026-12-06T10:00:00Z"
              }
            ]),
            { status: 200 }
          );
        }

        if (url.includes("/api/v1/knowledge") && method === "POST") {
          const body = JSON.parse(String(init?.body ?? "{}"));
          createdDocs.push(body);
          return new Response(
            JSON.stringify({
              id: "doc-2",
              organization_id: "o1",
              title: body.title,
              doc_type: body.doc_type,
              content: body.content,
              metadata: {},
              similarity_score: null,
              created_at: "2026-12-06T11:00:00Z"
            }),
            { status: 201 }
          );
        }

        if (url.includes("/api/v1/knowledge")) {
          return new Response(
            JSON.stringify([
              {
                id: "doc-1",
                organization_id: "o1",
                title: "DB Pool Saturation Runbook",
                doc_type: "runbook",
                content: "Inspect pg_stat_activity and increase PgBouncer pool limit.",
                metadata: {},
                similarity_score: url.includes("q=") ? 0.91 : null,
                created_at: "2026-12-06T10:30:00Z"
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
          <HistoryKnowledgePage />
        </AuthProvider>
      </MemoryRouter>
    );

    expect(
      await screen.findByText("Payment DB connection pool exhaustion")
    ).toBeInTheDocument();

    const searchInput = screen.getByLabelText("Semantic search query");
    fireEvent.change(searchInput, { target: { value: "postgres pool exhausted" } });
    fireEvent.click(screen.getByRole("button", { name: /search vectors/i }));

    expect(await screen.findByText("87% match")).toBeInTheDocument();

    // Switch to Runbooks & Docs tab and open portaled Add document drawer
    fireEvent.click(screen.getByRole("tab", { name: /runbooks & docs/i }));
    expect(await screen.findByText("DB Pool Saturation Runbook")).toBeInTheDocument();
    expect(screen.getByText("91% match")).toBeInTheDocument();

    fireEvent.click(screen.getByRole("button", { name: /add document/i }));
    const dialog = await screen.findByRole("dialog", { name: /add knowledge document/i });
    expect(dialog.parentElement?.parentElement).toBe(document.body);

    fireEvent.change(screen.getByLabelText("Title"), {
      target: { value: "Redis Eviction Postmortem" }
    });
    fireEvent.change(screen.getByLabelText("Content"), {
      target: { value: "Set maxmemory-policy to allkeys-lru and monitor eviction rate." }
    });
    fireEvent.click(screen.getByRole("button", { name: /save & embed/i }));

    await vi.waitFor(() => {
      expect(createdDocs.length).toBe(1);
    });
  });

  it("hides Add document and delete actions for viewer role", async () => {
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
              created_at: "2026-12-06T09:00:00Z"
            }),
            { status: 200 }
          );
        }
        if (url.includes("/api/v1/history/incidents")) {
          return new Response(JSON.stringify([]), { status: 200 });
        }
        if (url.includes("/api/v1/knowledge")) {
          return new Response(
            JSON.stringify([
              {
                id: "doc-1",
                organization_id: "o1",
                title: "Readonly Runbook",
                doc_type: "runbook",
                content: "Diagnostic checklist for latency spikes.",
                metadata: {},
                similarity_score: null,
                created_at: "2026-12-06T10:30:00Z"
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
          <HistoryKnowledgePage />
        </AuthProvider>
      </MemoryRouter>
    );

    fireEvent.click(await screen.findByRole("tab", { name: /runbooks & docs/i }));
    expect(await screen.findByText("Readonly Runbook")).toBeInTheDocument();
    expect(screen.queryByRole("button", { name: /add document/i })).not.toBeInTheDocument();
    expect(screen.queryByLabelText("Delete Readonly Runbook")).not.toBeInTheDocument();
  });
});
