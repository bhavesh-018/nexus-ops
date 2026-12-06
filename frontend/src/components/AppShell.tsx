import { useEffect, useState } from "react";
import { createPortal } from "react-dom";
import {
  Activity,
  AlertTriangle,
  BookOpen,
  FileText,
  LayoutGrid,
  LogOut,
  Network,
  Server,
  TerminalSquare,
  X
} from "lucide-react";
import { Link, NavLink, Outlet, useLocation } from "react-router-dom";

import { useAuth } from "../hooks/useAuth";
import {
  LiveEventsProvider,
  useLiveEvents,
  type ConnectionStatus
} from "../hooks/useLiveEvents";

const NAV_GROUPS = [
  {
    label: "Operations",
    items: [
      { to: "/", label: "Overview", icon: LayoutGrid, end: true },
      { to: "/incidents", label: "Incidents", icon: AlertTriangle, end: false },
      { to: "/assistant", label: "Ops Assistant", icon: TerminalSquare, end: false }
    ]
  },
  {
    label: "Observability",
    items: [
      { to: "/monitoring", label: "Metrics", icon: Activity, end: false },
      { to: "/logs", label: "Logs & Traces", icon: FileText, end: false }
    ]
  },
  {
    label: "Topology & Knowledge",
    items: [
      { to: "/graph", label: "Service Map", icon: Network, end: false },
      { to: "/history", label: "Runbooks & RCA", icon: BookOpen, end: false }
    ]
  },
  {
    label: "Catalog",
    items: [{ to: "/services", label: "Services", icon: Server, end: false }]
  }
];

const ROUTE_BREADCRUMBS: Record<string, { section: string; title: string }> = {
  "/": { section: "Operations", title: "Overview" },
  "/incidents": { section: "Operations", title: "Incidents" },
  "/assistant": { section: "Operations", title: "Ops Assistant" },
  "/monitoring": { section: "Observability", title: "Metrics" },
  "/logs": { section: "Observability", title: "Logs & Traces" },
  "/graph": { section: "Topology", title: "Service Map" },
  "/history": { section: "Knowledge", title: "Runbooks & RCA" },
  "/services": { section: "Catalog", title: "Services" }
};

const CONNECTION_INDICATOR: Record<ConnectionStatus, { dot: string; label: string }> = {
  connected: { dot: "bg-emerald-500", label: "Connected" },
  connecting: { dot: "bg-amber-500", label: "Connecting" },
  reconnecting: { dot: "bg-amber-500", label: "Reconnecting" },
  disconnected: { dot: "bg-slate-600", label: "Offline" }
};

interface AlertToast {
  kicker: string;
  title: string;
}

function getInitials(name: string): string {
  const parts = name.trim().split(/\s+/).filter(Boolean);
  if (parts.length === 0) return "U";
  if (parts.length === 1) return parts[0].slice(0, 2).toUpperCase();
  return `${parts[0][0]}${parts[parts.length - 1][0]}`.toUpperCase();
}

function AppShellLayout() {
  const { user, logout, logoutAll } = useAuth();
  const { status, subscribe } = useLiveEvents();
  const location = useLocation();
  const [toast, setToast] = useState<AlertToast | null>(null);

  useEffect(() => {
    let dismissTimer: number | null = null;
    const unsubscribe = subscribe((event) => {
      if (event.type === "incident.created") {
        const title =
          typeof event.data?.title === "string" ? event.data.title : "New incident triggered";
        const severity =
          typeof event.data?.severity === "string" ? event.data.severity : "warning";
        setToast({ kicker: `${severity} incident`, title });
      } else if (event.type === "investigation.completed") {
        const cause =
          typeof event.data?.probable_root_cause === "string"
            ? event.data.probable_root_cause
            : "Investigation report ready";
        const verified = event.data?.evidence_verified === true;
        setToast({
          kicker: verified ? "RCA verified" : "Investigation complete",
          title: cause
        });
      } else {
        return;
      }
      if (dismissTimer !== null) window.clearTimeout(dismissTimer);
      dismissTimer = window.setTimeout(() => setToast(null), 8000);
    });
    return () => {
      unsubscribe();
      if (dismissTimer !== null) window.clearTimeout(dismissTimer);
    };
  }, [subscribe]);

  const indicator = CONNECTION_INDICATOR[status];
  const crumb = ROUTE_BREADCRUMBS[location.pathname] ?? {
    section: "Operations",
    title: "Workspace"
  };

  return (
    <div className="h-screen overflow-hidden bg-canvas text-slate-100 flex">
      <aside className="w-[228px] shrink-0 h-full border-r border-border bg-surface flex flex-col">
        <div className="h-12 shrink-0 px-4 border-b border-border flex items-center gap-2.5">
          <div className="flex h-6 w-6 items-center justify-center rounded-[5px] bg-slate-100 text-canvas">
            <svg viewBox="0 0 16 16" className="h-3.5 w-3.5" fill="none" aria-hidden="true">
              <path
                d="M3 12.5V3.5L13 12.5V3.5"
                stroke="currentColor"
                strokeWidth="2"
                strokeLinecap="square"
                strokeLinejoin="miter"
              />
            </svg>
          </div>
          <span className="text-[13px] font-semibold tracking-[-0.01em] text-slate-100">
            NexusOps
          </span>
        </div>

        <nav
          aria-label="Primary"
          className="flex-1 overflow-y-auto px-2.5 py-3 space-y-5"
        >
          {NAV_GROUPS.map((group) => (
            <div key={group.label}>
              <p className="px-2.5 mb-1.5 text-[10px] font-medium uppercase tracking-[0.06em] text-slate-500">
                {group.label}
              </p>
              <div className="space-y-0.5">
                {group.items.map(({ to, label, icon: Icon, end }) => (
                  <NavLink
                    key={to}
                    to={to}
                    end={end}
                    className={({ isActive }) =>
                      `relative flex items-center gap-2.5 rounded-[5px] px-2.5 py-1.5 text-[12.5px] font-medium transition-colors duration-100 ${
                        isActive
                          ? "bg-white/[0.06] text-slate-50 before:absolute before:left-0 before:top-1.5 before:bottom-1.5 before:w-[2px] before:rounded-r before:bg-blue-500"
                          : "text-slate-400 hover:text-slate-200 hover:bg-white/[0.03]"
                      }`
                    }
                  >
                    <Icon className="h-3.5 w-3.5 shrink-0 opacity-85" />
                    <span className="truncate">{label}</span>
                  </NavLink>
                ))}
              </div>
            </div>
          ))}
        </nav>

        <div className="shrink-0 border-t border-border p-3 space-y-2.5 bg-surface">
          {user && (
            <div className="flex items-center gap-2.5">
              <div className="flex h-7 w-7 shrink-0 items-center justify-center rounded-md border border-border bg-panel font-mono text-[10px] font-semibold text-slate-200">
                {getInitials(user.full_name)}
              </div>
              <div className="min-w-0 flex-1">
                <div className="flex items-center justify-between gap-1.5">
                  <p className="truncate text-xs font-medium text-slate-200">{user.full_name}</p>
                  <span className="shrink-0 rounded bg-panel px-1.5 py-0.5 font-mono text-[9.5px] uppercase tracking-wider text-slate-400">
                    {user.role}
                  </span>
                </div>
                <p className="truncate text-[11px] text-slate-500">{user.email}</p>
              </div>
            </div>
          )}

          <div className="flex gap-1.5">
            <button
              type="button"
              onClick={() => void logout()}
              className="flex-1 inline-flex items-center justify-center gap-1.5 rounded-[5px] border border-border bg-panel/70 px-2 py-1 text-[11.5px] font-medium text-slate-300 transition-colors hover:bg-panel hover:text-slate-100"
            >
              <LogOut className="h-3 w-3" />
              Sign out
            </button>
            <button
              type="button"
              onClick={() => void logoutAll()}
              title="Revoke sessions on all devices"
              className="rounded-[5px] border border-border bg-canvas px-2 py-1 text-[11px] text-slate-500 transition-colors hover:text-slate-200 hover:border-slate-600"
            >
              All
            </button>
          </div>
        </div>
      </aside>

      <div className="flex-1 min-w-0 h-full flex flex-col overflow-hidden">
        <header className="h-12 shrink-0 border-b border-border bg-surface/80 px-6 flex items-center justify-between">
          <div className="flex items-center gap-2 text-xs">
            <span className="text-slate-500">{crumb.section}</span>
            <span className="text-slate-700">/</span>
            <span className="font-medium text-slate-100">{crumb.title}</span>
          </div>

          <div className="flex items-center gap-3">
            <span
              className="inline-flex items-center gap-1.5 text-[11px] font-medium text-slate-400"
              title="Real-time event stream status"
            >
              <span className={`h-1.5 w-1.5 rounded-full ${indicator.dot}`} />
              {indicator.label}
            </span>
          </div>
        </header>

        <div className="flex-1 overflow-y-auto">
          <main className="px-6 py-6 max-w-[1380px] w-full mx-auto">
            <Outlet />
          </main>
        </div>
      </div>

      {toast &&
        createPortal(
          <div
            role="status"
            aria-live="polite"
            className="fixed bottom-5 right-5 z-50 w-80 rounded-md border border-border bg-surface p-3.5 shadow-2xl animate-fade-up"
          >
            <div className="flex items-start justify-between gap-2">
              <div className="min-w-0">
                <p className="font-mono text-[10px] uppercase tracking-wider text-amber-400">
                  {toast.kicker}
                </p>
                <p className="mt-1 line-clamp-2 text-xs font-medium text-slate-100">
                  {toast.title}
                </p>
              </div>
              <button
                type="button"
                aria-label="Dismiss notification"
                onClick={() => setToast(null)}
                className="rounded p-0.5 text-slate-500 hover:bg-panel hover:text-slate-200"
              >
                <X className="h-3.5 w-3.5" />
              </button>
            </div>
            <div className="mt-2.5 flex justify-end border-t border-border pt-2">
              <Link
                to="/incidents"
                onClick={() => setToast(null)}
                className="text-[11px] font-medium text-blue-400 hover:text-blue-300"
              >
                View incident →
              </Link>
            </div>
          </div>,
          document.body
        )}
    </div>
  );
}

export function AppShell() {
  return (
    <LiveEventsProvider>
      <AppShellLayout />
    </LiveEventsProvider>
  );
}
