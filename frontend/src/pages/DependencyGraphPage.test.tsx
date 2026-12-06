import { fireEvent, render, screen } from "@testing-library/react";
import { MemoryRouter } from "react-router-dom";
import { afterEach, describe, expect, it, vi } from "vitest";

import { clearTokens, saveTokens } from "../api/client";
import { AuthProvider } from "../hooks/useAuth";
import { DependencyGraphPage } from "./DependencyGraphPage";

const SAMPLE_GRAPH = {
  nodes: [
    {
      id: "svc-ord",
      name: "Order Service",
      slug: "order-service",
      environment: "production",
      tier: "tier1",
      status: "healthy",
      active_incidents: 0,
      impacted_by_dependency: true,
      impact_reason: "Hard dependency on down service 'Payment Service'"
    },
    {
      id: "svc-pay",
      name: "Payment Service",
      slug: "payment-service",
      environment: "production",
      tier: "tier1",
      status: "down",
      active_incidents: 1,
      impacted_by_dependency: false,
      impact_reason: null
    }
  ],
  edges: [
    {
      id: "edge-1",
      source_service_id: "svc-ord",
      target_service_id: "svc-pay",
      protocol: "http",
      criticality: "hard",
      created_at: "2026-12-06T10:00:00Z"
    }
  ],
  blast_radius: [
    {
      root_service_id: "svc-pay",
      root_service_name: "Payment Service",
      root_status: "down",
      impacted_service_ids: ["svc-ord"],
      impacted_service_names: ["Order Service"]
    }
  ]
};

describe("DependencyGraphPage", () => {
  afterEach(() => {
    clearTokens();
    vi.restoreAllMocks();
  });

  it("renders active blast radius and opens portaled Add Dependency drawer for operator/admin", async () => {
    saveTokens({
      access_token: "token",
      refresh_token: "refresh",
      token_type: "bearer",
      expires_in: 900
    });

    const createCalls: unknown[] = [];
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
        if (url.endsWith("/api/v1/dependencies/graph") && method === "GET") {
          return new Response(JSON.stringify(SAMPLE_GRAPH), { status: 200 });
        }
        if (url.endsWith("/api/v1/dependencies") && method === "POST") {
          const body = JSON.parse(String(init?.body ?? "{}"));
          createCalls.push(body);
          return new Response(
            JSON.stringify({
              id: "edge-2",
              ...body,
              created_at: "2026-12-06T10:05:00Z"
            }),
            { status: 201 }
          );
        }
        return new Response("not found", { status: 404 });
      })
    );

    render(
      <MemoryRouter>
        <AuthProvider>
          <DependencyGraphPage />
        </AuthProvider>
      </MemoryRouter>
    );

    expect(await screen.findByText("Impacts: Order Service")).toBeInTheDocument();
    expect(screen.getByTestId("dependency-graph-canvas")).toBeInTheDocument();

    fireEvent.click(screen.getByRole("button", { name: /add dependency/i }));
    const dialog = await screen.findByRole("dialog", { name: /add dependency/i });
    expect(dialog.parentElement?.parentElement).toBe(document.body);

    fireEvent.click(screen.getByRole("button", { name: /save dependency/i }));
    await vi.waitFor(() => {
      expect(createCalls.length).toBe(1);
    });
  });

  it("hides Add Dependency button for viewer role", async () => {
    saveTokens({
      access_token: "token",
      refresh_token: "refresh",
      token_type: "bearer",
      expires_in: 900
    });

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
        if (url.endsWith("/api/v1/dependencies/graph")) {
          return new Response(JSON.stringify(SAMPLE_GRAPH), { status: 200 });
        }
        return new Response("not found", { status: 404 });
      })
    );

    render(
      <MemoryRouter>
        <AuthProvider>
          <DependencyGraphPage />
        </AuthProvider>
      </MemoryRouter>
    );

    expect(await screen.findByText("Impacts: Order Service")).toBeInTheDocument();
    expect(screen.queryByRole("button", { name: /add dependency/i })).not.toBeInTheDocument();
  });
});
