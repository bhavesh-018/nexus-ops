import { fireEvent, render, screen } from "@testing-library/react";
import { MemoryRouter } from "react-router-dom";
import { afterEach, describe, expect, it, vi } from "vitest";

import { clearTokens, saveTokens } from "../api/client";
import { AuthProvider } from "../hooks/useAuth";
import { AssistantPage } from "./AssistantPage";

describe("AssistantPage", () => {
  afterEach(() => {
    clearTokens();
    vi.restoreAllMocks();
  });

  it("submits an operational question and renders evidence-backed answer with tool citations", async () => {
    saveTokens({
      access_token: "token",
      refresh_token: "refresh",
      token_type: "bearer",
      expires_in: 900
    });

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
              email: "vera@acme.io",
              full_name: "Vera Viewer",
              role: "viewer",
              is_active: true,
              created_at: "2026-12-06T10:00:00Z"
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
                created_at: "2026-12-06T10:00:00Z",
                updated_at: "2026-12-06T10:00:00Z"
              }
            ]),
            { status: 200 }
          );
        }
        if (url.includes("/api/v1/incidents")) {
          return new Response(JSON.stringify([]), { status: 200 });
        }
        if (url.endsWith("/api/v1/assistant/ask") && method === "POST") {
          return new Response(
            JSON.stringify({
              question: "Why is Payment Service down?",
              answer:
                "Payment Service is down due to DB connection pool exhaustion (20/20 active).",
              evidence_backed: true,
              citations: [
                {
                  tool: "fetch_metrics",
                  summary: "error_rate_percent peaked at 24.0%",
                  details: { max: 24.0 }
                }
              ],
              suggested_followups: ["Show correlated trace spans"],
              llm_provider: "mock-rule-based"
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
          <AssistantPage />
        </AuthProvider>
      </MemoryRouter>
    );

    const input = await screen.findByLabelText("Ask operations question");
    fireEvent.change(input, { target: { value: "Why is Payment Service down?" } });
    fireEvent.click(screen.getByRole("button", { name: /^ask$/i }));

    expect(
      await screen.findByText(/DB connection pool exhaustion \(20\/20 active\)/i)
    ).toBeInTheDocument();
    expect(screen.getByText("Evidence-backed")).toBeInTheDocument();
    expect(screen.getByText("fetch_metrics")).toBeInTheDocument();
  });
});
