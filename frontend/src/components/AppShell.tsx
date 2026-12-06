import { useEffect, useState } from "react";
import { createPortal } from "react-dom";
import {
  Activity,
  AlertTriangle,
  BookOpen,
  Bot,
  FileText,
  LayoutGrid,
  LogOut,
  Network,
  Server,
  ShieldCheck,
  Terminal,
  X
} from "lucide-react";
import { Link, NavLink, Outlet } from "react-router-dom";

import { useAuth } from "../hooks/useAuth";
import {
  LiveEventsProvider,
  useLiveEvents,
  type ConnectionStatus
} from "../hooks/useLiveEvents";

const NAV_ITEMS = [
  { to: "/", label: "Overview", icon: LayoutGrid, end: true },
  { to: "/incidents", label: "Incidents", icon: AlertTriangle, end: false },
  { to: "/assistant", label: "AI Assistant", icon: Bot, end: false },
  { to: "/monitoring", label: "Monitoring", icon: Activity, end: false },
  { to: "/logs", label: "Logs & Traces", icon: FileText, end: false },
  { to: "/graph", label: "Dependency Graph", icon: Network, end: false },
  { to: "/history", label: "Historical RAG", icon: BookOpen, end: false },
  { to: "/services", label: "Services", icon: Server, end: false }
];

const CONNECTION_INDICATOR: Record<ConnectionStatus, { dot: string; label: string }> = {
  connected: { dot: "bg-emerald-500", label: "Live" },
  connecting: { dot: "bg-amber-500", label: "Connecting" },
  reconnecting: { dot: "bg-amber-500", label: "Reconnecting" },
  disconnected: { dot: "bg-slate-600", label: "Offline" }
};

interface AlertToast {
  kicker: string;
  title: string;
}

function AppShellLayout() {
  const { user, logout, logoutAll } = useAuth();
  const { status, subscribe } = useLiveEvents();
  const [toast, setToast] = useState<AlertToast | null>(null);

  useEffect(() => {
    let dismissTimer: number | null = null;
    const unsubscribe = subscribe((event) => {
      if (event.type === "incident.created") {
        const title =
          typeof event.data?.title === "string" ? event.data.title : "New incident triggered";
        const severity =
          typeof event.data?.severity === "string" ? event.data.severity : "warning";
        setToast({ kicker: `New ${severity} incident`, title });
      } else if (event.type === "investigation.completed") {
        const cause =
          typeof event.data?.probable_root_cause === "string"
            ? event.data.probable_root_cause
            : "AI root-cause report is ready";
        const verified = event.data?.evidence_verified === true;
        setToast({
          kicker: verified ? "AI investigation verified" : "AI investigation completed",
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

  return (
    <div className="min-h-screen bg-canvas text-slate-100 flex">
      <aside className="w-56 shrink-0 border-r border-border bg-surface flex flex-col justify-between">
        <div>
          <div className="h-12 px-4 border-b border-border flex items-center gap-2.5">
            <div className="flex h-6 w-6 items-center justify-center rounded border border-border bg-panel text-slate-200">
              <Terminal className="h-3.5 w-3.5" />
            </div>
            <span className="text-sm font-semibold tracking-tight text-slate-100">NexusOps</span>
          </div>

          <nav aria-label="Primary" className="p-2.5 space-y-0.5">
            {NAV_ITEMS.map(({ to, label, icon: Icon, end }) => (
              <NavLink
                key={to}
                to={to}
                end={end}
                className={({ isActive }) =>
                  `flex items-center gap-2.5 rounded-md px-2.5 py-1.5 text-xs font-medium transition-all duration-150 ${
                    isActive
                      ? "bg-panel text-slate-100 border border-border"
                      : "text-slate-400 border border-transparent hover:text-slate-200 hover:bg-panel/50"
                  }`
                }
              >
                <Icon className="h-3.5 w-3.5 shrink-0" />
                <span>{label}</span>
              </NavLink>
            ))}
          </nav>

          <div className="mx-3 mt-4 border-t border-border pt-4">
            <p className="px-1.5 text-[10px] font-medium uppercase tracking-wider text-slate-500">
              Upcoming Phases
            </p>
            <ul className="mt-2 space-y-1 px-1.5 text-xs text-slate-500">
              <li>Remediation Center</li>
            </ul>
          </div>
        </div>

        <div className="border-t border-border p-3 space-y-2.5">
          {user && (
            <div className="flex items-start justify-between gap-2">
              <div className="min-w-0">
                <p className="truncate text-xs font-medium text-slate-200">{user.full_name}</p>
                <p className="truncate text-[11px] text-slate-400">{user.email}</p>
              </div>
              <span className="shrink-0 inline-flex items-center gap-1 rounded border border-border bg-canvas px-1.5 py-0.5 font-mono text-[10px] text-slate-300">
                <ShieldCheck className="h-2.5 w-2.5 text-slate-400" />
                {user.role}
              </span>
            </div>
          )}

          <div className="flex gap-1.5">
            <button
              type="button"
              onClick={() => void logout()}
              className="flex-1 inline-flex items-center justify-center gap-1.5 rounded-md border border-border bg-panel px-2 py-1.5 text-xs font-medium text-slate-300 transition-colors hover:text-white hover:border-slate-600"
            >
              <LogOut className="h-3 w-3" />
              Sign out
            </button>
            <button
              type="button"
              onClick={() => void logoutAll()}
              title="Revoke sessions on all devices"
              className="rounded-md border border-border bg-canvas px-2 py-1.5 text-[11px] text-slate-400 transition-colors hover:text-slate-200 hover:border-slate-600"
            >
              All
            </button>
          </div>
        </div>
      </aside>

      <div className="flex-1 min-w-0 flex flex-col">
        <header className="h-12 shrink-0 border-b border-border bg-surface/60 px-6 flex items-center justify-between">
          <p className="text-xs text-slate-400">
            Workspace <span className="text-slate-600">/</span>{" "}
            <span className="text-slate-200 font-medium">
              Dependency Mapping &amp; RAG (Phase 5)
            </span>
          </p>
          <div className="flex items-center gap-3">
            <span
              className="inline-flex items-center gap-1.5 rounded border border-border bg-canvas px-2 py-0.5 font-mono text-[11px] text-slate-300"
              title="Real-time WebSocket feed status"
            >
              <span className={`h-1.5 w-1.5 rounded-full ${indicator.dot}`} />
              {indicator.label}
            </span>
            <span className="font-mono text-[11px] text-slate-400">API v1</span>
          </div>
        </header>

        <main className="flex-1 p-6 max-w-6xl w-full mx-auto">
          <Outlet />
        </main>
      </div>

      {toast &&
        createPortal(
          <div
            role="status"
            aria-live="polite"
            className="fixed bottom-5 right-5 z-50 w-80 rounded-lg border border-border bg-surface p-3.5 shadow-xl animate-fade-up"
          >
            <div className="flex items-start justify-between gap-2">
              <div className="min-w-0">
                <p className="font-mono text-[10px] uppercase tracking-wider text-amber-400">
                  {toast.kicker}
                </p>
                <p className="mt-0.5 truncate text-xs font-medium text-slate-100">{toast.title}</p>
              </div>
              <button
                type="button"
                aria-label="Dismiss notification"
                onClick={() => setToast(null)}
                className="rounded p-0.5 text-slate-400 hover:bg-panel hover:text-slate-200"
              >
                <X className="h-3.5 w-3.5" />
              </button>
            </div>
            <div className="mt-2.5 flex justify-end">
              <Link
                to="/incidents"
                onClick={() => setToast(null)}
                className="text-[11px] font-medium text-blue-400 hover:text-blue-300"
              >
                Open Incidents →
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
