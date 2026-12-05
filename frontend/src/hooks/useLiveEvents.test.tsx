import { act, render, screen, waitFor } from "@testing-library/react";
import { afterEach, describe, expect, it, vi } from "vitest";

import { clearTokens, saveTokens } from "../api/client";
import { AuthProvider } from "./useAuth";
import { LiveEventsProvider, useLiveEvents } from "./useLiveEvents";

class MockWebSocket {
  static OPEN = 1;
  static instances: MockWebSocket[] = [];

  url: string;
  readyState = 0;
  onopen: (() => void) | null = null;
  onmessage: ((event: { data: string }) => void) | null = null;
  onclose: ((event: { code: number }) => void) | null = null;
  onerror: (() => void) | null = null;
  sent: string[] = [];

  constructor(url: string) {
    this.url = url;
    MockWebSocket.instances.push(this);
  }

  send(data: string) {
    this.sent.push(data);
  }

  close() {
    this.readyState = 3;
  }

  triggerOpen() {
    this.readyState = MockWebSocket.OPEN;
    this.onopen?.();
  }

  triggerMessage(payload: unknown) {
    this.onmessage?.({ data: JSON.stringify(payload) });
  }
}

function Probe() {
  const { status, lastEvent } = useLiveEvents();
  return (
    <div>
      <span data-testid="ws-status">{status}</span>
      <span data-testid="ws-event">{lastEvent ? String(lastEvent.data?.title ?? lastEvent.type) : "none"}</span>
    </div>
  );
}

describe("LiveEventsProvider", () => {
  afterEach(() => {
    clearTokens();
    MockWebSocket.instances = [];
    vi.restoreAllMocks();
  });

  it("connects with access token and dispatches incident events", async () => {
    saveTokens({
      access_token: "live-jwt",
      refresh_token: "refresh",
      token_type: "bearer",
      expires_in: 900
    });

    vi.stubGlobal("WebSocket", MockWebSocket);
    vi.stubGlobal(
      "fetch",
      vi.fn(async () =>
        new Response(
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
        )
      )
    );

    render(
      <AuthProvider>
        <LiveEventsProvider>
          <Probe />
        </LiveEventsProvider>
      </AuthProvider>
    );

    await waitFor(() => {
      expect(MockWebSocket.instances.length).toBe(1);
    });
    expect(MockWebSocket.instances[0].url).toContain("/ws/live?token=live-jwt");

    act(() => {
      MockWebSocket.instances[0].triggerOpen();
    });
    expect(screen.getByTestId("ws-status")).toHaveTextContent("connected");

    act(() => {
      MockWebSocket.instances[0].triggerMessage({
        type: "incident.created",
        data: { incident_id: "inc-9", title: "Redis memory pressure" }
      });
    });
    expect(screen.getByTestId("ws-event")).toHaveTextContent("Redis memory pressure");
  });
});
