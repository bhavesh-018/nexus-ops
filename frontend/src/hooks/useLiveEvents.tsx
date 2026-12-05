import {
  createContext,
  useCallback,
  useContext,
  useEffect,
  useMemo,
  useRef,
  useState,
  type ReactNode
} from "react";

import { getStoredTokens, refreshAccessToken } from "../api/client";
import type { LiveEvent } from "../types/api";
import { useAuth } from "./useAuth";

export type ConnectionStatus = "connecting" | "connected" | "reconnecting" | "disconnected";
export type LiveEventListener = (event: LiveEvent) => void;

interface LiveEventsContextValue {
  status: ConnectionStatus;
  lastEvent: LiveEvent | null;
  subscribe: (listener: LiveEventListener) => () => void;
}

const DEFAULT_CONTEXT: LiveEventsContextValue = {
  status: "disconnected",
  lastEvent: null,
  subscribe: () => () => {}
};

const LiveEventsContext = createContext<LiveEventsContextValue>(DEFAULT_CONTEXT);

const WS_CLOSE_UNAUTHORIZED = 4401;
const MAX_BACKOFF_MS = 15_000;
const PING_INTERVAL_MS = 30_000;

export function buildLiveWebSocketUrl(token: string): string {
  const apiBase = import.meta.env.VITE_API_BASE_URL ?? "";
  if (apiBase) {
    const url = new URL("/ws/live", apiBase);
    url.protocol = url.protocol === "https:" ? "wss:" : "ws:";
    url.searchParams.set("token", token);
    return url.toString();
  }
  const proto = window.location.protocol === "https:" ? "wss:" : "ws:";
  return `${proto}//${window.location.host}/ws/live?token=${encodeURIComponent(token)}`;
}

export function LiveEventsProvider({ children }: { children: ReactNode }) {
  const { user } = useAuth();
  const [status, setStatus] = useState<ConnectionStatus>("disconnected");
  const [lastEvent, setLastEvent] = useState<LiveEvent | null>(null);
  const listenersRef = useRef<Set<LiveEventListener>>(new Set());

  const subscribe = useCallback((listener: LiveEventListener) => {
    listenersRef.current.add(listener);
    return () => {
      listenersRef.current.delete(listener);
    };
  }, []);

  useEffect(() => {
    if (!user || typeof WebSocket === "undefined") {
      setStatus("disconnected");
      return;
    }

    let disposed = false;
    let socket: WebSocket | null = null;
    let reconnectTimer: number | null = null;
    let pingTimer: number | null = null;
    let attempt = 0;

    function clearTimers() {
      if (reconnectTimer !== null) {
        window.clearTimeout(reconnectTimer);
        reconnectTimer = null;
      }
      if (pingTimer !== null) {
        window.clearInterval(pingTimer);
        pingTimer = null;
      }
    }

    function connect(explicitToken?: string) {
      if (disposed) return;
      const token = explicitToken ?? getStoredTokens().access;
      if (!token) {
        setStatus("disconnected");
        return;
      }

      setStatus(attempt === 0 ? "connecting" : "reconnecting");
      const ws = new WebSocket(buildLiveWebSocketUrl(token));
      socket = ws;

      ws.onopen = () => {
        if (disposed) {
          ws.close();
          return;
        }
        attempt = 0;
        setStatus("connected");
        pingTimer = window.setInterval(() => {
          if (ws.readyState === WebSocket.OPEN) {
            ws.send("ping");
          }
        }, PING_INTERVAL_MS);
      };

      ws.onmessage = (message) => {
        if (disposed || typeof message.data !== "string") return;
        try {
          const parsed = JSON.parse(message.data) as LiveEvent;
          if (parsed.type === "pong" || parsed.type === "ws.connected") {
            return;
          }
          setLastEvent(parsed);
          for (const listener of listenersRef.current) {
            listener(parsed);
          }
        } catch {
          // ignore malformed frames
        }
      };

      ws.onclose = (event) => {
        clearTimers();
        if (disposed) return;

        if (event.code === WS_CLOSE_UNAUTHORIZED) {
          void refreshAccessToken().then((fresh) => {
            if (disposed) return;
            if (fresh) {
              attempt = 0;
              connect(fresh);
            } else {
              setStatus("disconnected");
            }
          });
          return;
        }

        attempt += 1;
        const delay = Math.min(1000 * 2 ** (attempt - 1), MAX_BACKOFF_MS);
        setStatus("reconnecting");
        reconnectTimer = window.setTimeout(() => {
          connect();
        }, delay);
      };

      ws.onerror = () => {
        // onclose always follows and drives reconnect/backoff
      };
    }

    connect();

    return () => {
      disposed = true;
      clearTimers();
      if (socket && socket.readyState <= WebSocket.OPEN) {
        socket.close();
      }
    };
  }, [user]);

  const value = useMemo<LiveEventsContextValue>(
    () => ({ status, lastEvent, subscribe }),
    [status, lastEvent, subscribe]
  );

  return <LiveEventsContext.Provider value={value}>{children}</LiveEventsContext.Provider>;
}

export function useLiveEvents(): LiveEventsContextValue {
  return useContext(LiveEventsContext);
}
