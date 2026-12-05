import { useCallback, useEffect, useMemo, useState } from "react";
import { createPortal } from "react-dom";
import { GitCommitHorizontal, RefreshCw, X } from "lucide-react";

import { ApiError } from "../api/client";
import { listServices } from "../api/services";
import { getTraceTimeline, listTelemetryEvents } from "../api/telemetry";
import { useAuth } from "../hooks/useAuth";
import type {
  LogSeverity,
  Service,
  TelemetryEvent,
  TelemetryEventType,
  TraceTimeline
} from "../types/api";

const SEVERITIES: LogSeverity[] = ["critical", "error", "warning", "info", "debug"];
const EVENT_TYPES: TelemetryEventType[] = ["log", "trace", "alert"];

const SEVERITY_STYLES: Record<LogSeverity, string> = {
  critical: "border-rose-900/70 bg-rose-950/50 text-rose-300",
  error: "border-red-900/70 bg-red-950/40 text-red-400",
  warning: "border-amber-900/70 bg-amber-950/40 text-amber-400",
  info: "border-border bg-panel text-slate-300",
  debug: "border-border bg-canvas text-slate-500"
};

export function LogsTracesPage() {
  const { loading: authLoading } = useAuth();
  const [services, setServices] = useState<Service[]>([]);
  const [events, setEvents] = useState<TelemetryEvent[]>([]);
  const [loading, setLoading] = useState(true);
  const [error, setError] = useState<string | null>(null);

  const [serviceId, setServiceId] = useState("");
  const [severity, setSeverity] = useState<LogSeverity | "">("");
  const [eventType, setEventType] = useState<TelemetryEventType | "">("");
  const [search, setSearch] = useState("");
  const [traceFilter, setTraceFilter] = useState("");

  // Portaled trace timeline drawer
  const [activeTrace, setActiveTrace] = useState<TraceTimeline | null>(null);
  const [traceLoading, setTraceLoading] = useState(false);
  const [traceError, setTraceError] = useState<string | null>(null);

  const serviceById = useMemo(
    () => new Map(services.map((s) => [s.id, s.name])),
    [services]
  );

  useEffect(() => {
    if (authLoading) return;
    let cancelled = false;
    void listServices()
      .then((list) => {
        if (!cancelled) setServices(list);
      })
      .catch(() => {
        // event fetch will report API errors
      });
    return () => {
      cancelled = true;
    };
  }, [authLoading]);

  const loadEvents = useCallback(async () => {
    if (authLoading) return;
    setLoading(true);
    setError(null);
    try {
      const list = await listTelemetryEvents({
        service_id: serviceId || undefined,
        severity: severity || undefined,
        event_type: eventType || undefined,
        trace_id: traceFilter.trim() || undefined,
        search: search.trim() || undefined,
        limit: 100
      });
      setEvents(list);
    } catch (err) {
      setError(err instanceof ApiError ? err.message : "Failed to load telemetry events");
    } finally {
      setLoading(false);
    }
  }, [authLoading, serviceId, severity, eventType, traceFilter, search]);

  useEffect(() => {
    void loadEvents();
  }, [loadEvents]);

  async function openTraceDrawer(traceId: string) {
    setTraceLoading(true);
    setTraceError(null);
    try {
      setActiveTrace(await getTraceTimeline(traceId));
    } catch (err) {
      setTraceError(err instanceof ApiError ? err.message : "Unable to load trace timeline");
    } finally {
      setTraceLoading(false);
    }
  }

  return (
    <div className="space-y-5 animate-fade-up">
      <div className="flex flex-wrap items-end justify-between gap-4">
        <div>
          <h1 className="text-xl font-semibold tracking-tight text-slate-100">
            Logs &amp; Traces Explorer
          </h1>
          <p className="mt-1 text-sm text-slate-400">
            Search structured events and correlate cross-service requests by <code className="font-mono text-slate-300">trace_id</code>.
          </p>
        </div>

        <button
          type="button"
          onClick={() => void loadEvents()}
          className="inline-flex items-center gap-1.5 rounded-md border border-border bg-surface px-3 py-1.5 text-xs font-medium text-slate-200 transition-colors hover:bg-panel"
        >
          <RefreshCw className="h-3.5 w-3.5" />
          Refresh
        </button>
      </div>

      <div className="flex flex-wrap items-center gap-2.5">
        <select
          aria-label="Filter by service"
          value={serviceId}
          onChange={(e) => setServiceId(e.target.value)}
          className="rounded-md border border-border bg-surface px-3 py-1.5 text-xs text-slate-200 focus:border-blue-500 focus:outline-none"
        >
          <option value="">All services</option>
          {services.map((svc) => (
            <option key={svc.id} value={svc.id}>
              {svc.name}
            </option>
          ))}
        </select>

        <select
          aria-label="Filter by severity"
          value={severity}
          onChange={(e) => setSeverity(e.target.value as LogSeverity | "")}
          className="rounded-md border border-border bg-surface px-3 py-1.5 text-xs text-slate-200 focus:border-blue-500 focus:outline-none"
        >
          <option value="">All severities</option>
          {SEVERITIES.map((sev) => (
            <option key={sev} value={sev}>
              {sev}
            </option>
          ))}
        </select>

        <select
          aria-label="Filter by event type"
          value={eventType}
          onChange={(e) => setEventType(e.target.value as TelemetryEventType | "")}
          className="rounded-md border border-border bg-surface px-3 py-1.5 text-xs text-slate-200 focus:border-blue-500 focus:outline-none"
        >
          <option value="">All types</option>
          {EVENT_TYPES.map((t) => (
            <option key={t} value={t}>
              {t}
            </option>
          ))}
        </select>

        <input
          type="search"
          aria-label="Search log messages"
          value={search}
          onChange={(e) => setSearch(e.target.value)}
          placeholder="Search message..."
          className="w-56 rounded-md border border-border bg-surface px-3 py-1.5 text-xs text-slate-100 placeholder-slate-500 focus:border-blue-500 focus:outline-none"
        />

        <input
          type="text"
          aria-label="Filter by trace ID"
          value={traceFilter}
          onChange={(e) => setTraceFilter(e.target.value)}
          placeholder="Exact trace_id..."
          className="w-52 rounded-md border border-border bg-surface px-3 py-1.5 font-mono text-xs text-slate-100 placeholder-slate-500 focus:border-blue-500 focus:outline-none"
        />
      </div>

      {(error || traceError) && (
        <div
          role="alert"
          className="rounded-md border border-red-900/60 bg-red-950/40 px-3 py-2 text-xs text-red-300"
        >
          {error ?? traceError}
        </div>
      )}

      <div className="overflow-hidden rounded-lg border border-border bg-surface">
        <table className="w-full text-left text-xs">
          <thead className="border-b border-border bg-panel/60 text-slate-400">
            <tr>
              <th className="px-4 py-2.5 font-medium">Timestamp</th>
              <th className="px-4 py-2.5 font-medium">Severity</th>
              <th className="px-4 py-2.5 font-medium">Service</th>
              <th className="px-4 py-2.5 font-medium">Message</th>
              <th className="px-4 py-2.5 font-medium text-right">Trace</th>
            </tr>
          </thead>
          <tbody className="divide-y divide-border">
            {loading ? (
              <tr>
                <td colSpan={5} className="px-4 py-8 text-center text-slate-500">
                  Loading telemetry events...
                </td>
              </tr>
            ) : events.length === 0 ? (
              <tr>
                <td colSpan={5} className="px-4 py-8 text-center text-slate-500">
                  No telemetry events match your current filters.
                </td>
              </tr>
            ) : (
              events.map((ev) => (
                <tr key={ev.id} className="transition-colors hover:bg-panel/40">
                  <td className="px-4 py-2.5 font-mono text-[11px] tabular-nums text-slate-400 whitespace-nowrap">
                    {new Date(ev.occurred_at).toLocaleTimeString([], {
                      hour: "2-digit",
                      minute: "2-digit",
                      second: "2-digit"
                    })}
                  </td>
                  <td className="px-4 py-2.5 whitespace-nowrap">
                    <span
                      className={`inline-block rounded border px-1.5 py-0.5 font-mono text-[10px] uppercase ${SEVERITY_STYLES[ev.severity]}`}
                    >
                      {ev.severity}
                    </span>
                  </td>
                  <td className="px-4 py-2.5 font-mono text-[11px] text-slate-300 whitespace-nowrap">
                    {serviceById.get(ev.service_id) ?? ev.service_id.slice(0, 8)}
                  </td>
                  <td className="px-4 py-2.5 text-slate-200 max-w-md truncate">{ev.message}</td>
                  <td className="px-4 py-2.5 text-right whitespace-nowrap">
                    {ev.trace_id ? (
                      <button
                        type="button"
                        onClick={() => void openTraceDrawer(ev.trace_id!)}
                        className="inline-flex items-center gap-1 rounded border border-border bg-canvas px-2 py-0.5 font-mono text-[11px] text-blue-400 transition-colors hover:border-blue-500/60 hover:text-blue-300"
                      >
                        <GitCommitHorizontal className="h-3 w-3" />
                        {ev.trace_id.slice(0, 10)}
                      </button>
                    ) : (
                      <span className="text-slate-600">—</span>
                    )}
                  </td>
                </tr>
              ))
            )}
          </tbody>
        </table>
      </div>

      {(activeTrace || traceLoading) &&
        createPortal(
          <div className="fixed inset-0 z-40 flex justify-end bg-black/60 animate-backdrop-in">
            <div
              role="dialog"
              aria-modal="true"
              aria-label="Trace timeline"
              className="h-full w-full max-w-xl border-l border-border bg-surface p-6 overflow-y-auto animate-drawer-in"
            >
              <div className="flex items-center justify-between border-b border-border pb-3">
                <div className="min-w-0">
                  <h2 className="text-sm font-semibold text-slate-100">Trace Timeline</h2>
                  {activeTrace && (
                    <p className="truncate font-mono text-[11px] text-slate-400">
                      {activeTrace.trace_id}
                    </p>
                  )}
                </div>
                <button
                  type="button"
                  aria-label="Close trace timeline"
                  onClick={() => setActiveTrace(null)}
                  className="rounded p-1 text-slate-400 hover:bg-panel hover:text-slate-200"
                >
                  <X className="h-4 w-4" />
                </button>
              </div>

              {traceLoading || !activeTrace ? (
                <p className="mt-6 text-xs text-slate-500">Loading correlated spans...</p>
              ) : (
                <div className="mt-4 space-y-4">
                  <div className="flex items-center gap-4 text-xs text-slate-400">
                    <span>
                      Events:{" "}
                      <strong className="font-mono text-slate-200">{activeTrace.event_count}</strong>
                    </span>
                    <span>
                      Services:{" "}
                      <strong className="font-mono text-slate-200">
                        {activeTrace.services_involved.length}
                      </strong>
                    </span>
                  </div>

                  <ol className="space-y-3 border-l border-border pl-4">
                    {activeTrace.events.map((ev) => (
                      <li
                        key={ev.id}
                        className="rounded-md border border-border bg-canvas p-3 text-xs space-y-1.5"
                      >
                        <div className="flex items-center justify-between gap-2">
                          <div className="flex items-center gap-2">
                            <span
                              className={`rounded border px-1.5 py-0.5 font-mono text-[10px] uppercase ${SEVERITY_STYLES[ev.severity]}`}
                            >
                              {ev.severity}
                            </span>
                            <span className="font-mono text-slate-200">
                              {serviceById.get(ev.service_id) ?? ev.service_id.slice(0, 8)}
                            </span>
                          </div>
                          <span className="font-mono text-[11px] tabular-nums text-slate-500">
                            {new Date(ev.occurred_at).toLocaleTimeString([], {
                              hour: "2-digit",
                              minute: "2-digit",
                              second: "2-digit"
                            })}
                          </span>
                        </div>
                        <p className="text-slate-200">{ev.message}</p>
                        {Object.keys(ev.attributes).length > 0 && (
                          <pre className="overflow-x-auto rounded bg-surface px-2 py-1.5 font-mono text-[11px] text-slate-400">
                            {JSON.stringify(ev.attributes, null, 2)}
                          </pre>
                        )}
                      </li>
                    ))}
                  </ol>
                </div>
              )}
            </div>
          </div>,
          document.body
        )}
    </div>
  );
}
