import { useCallback, useEffect, useMemo, useState } from "react";
import { Activity, ExternalLink, RefreshCw, Zap } from "lucide-react";
import { Link } from "react-router-dom";
import {
  Area,
  AreaChart,
  CartesianGrid,
  ResponsiveContainer,
  Tooltip,
  XAxis,
  YAxis
} from "recharts";

import { ApiError } from "../api/client";
import { listServices } from "../api/services";
import {
  ingestMetrics,
  ingestTelemetryEvents,
  listMetrics,
  summarizeMetrics
} from "../api/telemetry";
import { StatusBadge } from "../components/StatusBadge";
import { useAuth } from "../hooks/useAuth";
import type { MetricPoint, MetricSummary, Service } from "../types/api";

const DEFAULT_METRICS = [
  "latency_p95_ms",
  "error_rate_percent",
  "cpu_percent",
  "memory_percent",
  "db_pool_active_connections"
];

type TimeWindow = "15m" | "1h" | "24h" | "all";

function windowToSince(window: TimeWindow): string | undefined {
  if (window === "all") return undefined;
  const minutes = window === "15m" ? 15 : window === "1h" ? 60 : 1440;
  return new Date(Date.now() - minutes * 60_000).toISOString();
}

function formatMetricValue(name: string, value: number): string {
  if (name.endsWith("_ms")) return `${value.toFixed(1)} ms`;
  if (name.endsWith("_percent")) return `${value.toFixed(1)}%`;
  return value.toFixed(2);
}

export function MonitoringPage() {
  const { user, loading: authLoading } = useAuth();
  const canIngest = user?.role === "admin" || user?.role === "operator";

  const [services, setServices] = useState<Service[]>([]);
  const [selectedServiceId, setSelectedServiceId] = useState<string>("");
  const [selectedMetric, setSelectedMetric] = useState<string>("latency_p95_ms");
  const [windowRange, setWindowRange] = useState<TimeWindow>("1h");

  const [summaries, setSummaries] = useState<MetricSummary[]>([]);
  const [points, setPoints] = useState<MetricPoint[]>([]);
  const [loading, setLoading] = useState(true);
  const [emitting, setEmitting] = useState(false);
  const [error, setError] = useState<string | null>(null);
  const [notice, setNotice] = useState<string | null>(null);

  useEffect(() => {
    if (authLoading) return;
    let cancelled = false;
    async function loadCatalog() {
      try {
        const list = await listServices();
        if (!cancelled) {
          setServices(list);
          if (list.length > 0) {
            setSelectedServiceId((prev) => prev || list[0].id);
          } else {
            setLoading(false);
          }
        }
      } catch (err) {
        if (!cancelled) {
          setError(err instanceof ApiError ? err.message : "Failed to load services");
          setLoading(false);
        }
      }
    }
    void loadCatalog();
    return () => {
      cancelled = true;
    };
  }, [authLoading]);

  const loadTelemetry = useCallback(async () => {
    if (!selectedServiceId) return;
    setLoading(true);
    setError(null);
    try {
      const since = windowToSince(windowRange);
      const [summaryRows, metricRows] = await Promise.all([
        summarizeMetrics(selectedServiceId, { since }),
        listMetrics({
          service_id: selectedServiceId,
          name: selectedMetric,
          since,
          limit: 120
        })
      ]);
      setSummaries(summaryRows);
      setPoints(metricRows);
    } catch (err) {
      setError(err instanceof ApiError ? err.message : "Failed to load metrics");
    } finally {
      setLoading(false);
    }
  }, [selectedServiceId, selectedMetric, windowRange]);

  useEffect(() => {
    void loadTelemetry();
  }, [loadTelemetry]);

  const availableMetrics = useMemo(() => {
    const names = new Set(DEFAULT_METRICS);
    for (const s of summaries) names.add(s.name);
    return Array.from(names);
  }, [summaries]);

  const activeSummary = useMemo(
    () => summaries.find((s) => s.name === selectedMetric) ?? null,
    [summaries, selectedMetric]
  );

  const selectedService = useMemo(
    () => services.find((s) => s.id === selectedServiceId) ?? null,
    [services, selectedServiceId]
  );

  const chartData = useMemo(() => {
    return [...points]
      .reverse()
      .map((pt) => ({
        time: new Date(pt.recorded_at).toLocaleTimeString([], {
          hour: "2-digit",
          minute: "2-digit",
          second: "2-digit"
        }),
        value: Number(pt.value.toFixed(2))
      }));
  }, [points]);

  async function handleEmitSampleBurst() {
    if (!selectedServiceId) return;
    setEmitting(true);
    setError(null);
    setNotice(null);
    try {
      const now = Date.now();
      const traceId = Array.from({ length: 32 }, () =>
        Math.floor(Math.random() * 16).toString(16)
      ).join("");

      const latencySeries = [42, 48, 55, 118, 290, 640, 1120, 410, 95, 58];
      const errorSeries = [0.2, 0.3, 0.4, 1.8, 6.5, 18.4, 24.0, 9.2, 1.5, 0.4];
      const cpuSeries = [28, 31, 34, 46, 62, 79, 86, 68, 41, 33];
      const poolSeries = [3, 4, 5, 11, 16, 20, 20, 14, 6, 4];

      const metricBatch = latencySeries.flatMap((_, idx) => {
        const ts = new Date(now - (latencySeries.length - 1 - idx) * 30_000).toISOString();
        return [
          {
            service_id: selectedServiceId,
            name: "latency_p95_ms",
            value: latencySeries[idx],
            recorded_at: ts
          },
          {
            service_id: selectedServiceId,
            name: "error_rate_percent",
            value: errorSeries[idx],
            recorded_at: ts
          },
          {
            service_id: selectedServiceId,
            name: "cpu_percent",
            value: cpuSeries[idx],
            recorded_at: ts
          },
          {
            service_id: selectedServiceId,
            name: "db_pool_active_connections",
            value: poolSeries[idx],
            recorded_at: ts
          }
        ];
      });

      const eventBatch = [
        {
          service_id: selectedServiceId,
          event_type: "log" as const,
          severity: "info" as const,
          trace_id: traceId,
          message: "Incoming request received; acquiring database connection",
          attributes: { pool_active: 16, pool_max: 20 },
          occurred_at: new Date(now - 90_000).toISOString()
        },
        {
          service_id: selectedServiceId,
          event_type: "log" as const,
          severity: "warning" as const,
          trace_id: traceId,
          message: "Elevated latency detected on checkout query (640ms)",
          attributes: { latency_ms: 640 },
          occurred_at: new Date(now - 60_000).toISOString()
        },
        {
          service_id: selectedServiceId,
          event_type: "log" as const,
          severity: "error" as const,
          trace_id: traceId,
          message: "Database connection pool exhausted: 20/20 connections active",
          attributes: { fault: "db_exhaustion", status_code: 503 },
          occurred_at: new Date(now - 30_000).toISOString()
        }
      ];

      await Promise.all([ingestMetrics(metricBatch), ingestTelemetryEvents(eventBatch)]);
      setNotice(`Emitted 40 metric samples and 3 correlated logs (trace ${traceId.slice(0, 12)}...).`);
      await loadTelemetry();
    } catch (err) {
      setError(err instanceof ApiError ? err.message : "Failed to emit sample telemetry");
    } finally {
      setEmitting(false);
    }
  }

  return (
    <div className="space-y-6 animate-fade-up">
      <div className="flex flex-wrap items-end justify-between gap-4">
        <div>
          <h1 className="text-xl font-semibold tracking-tight text-slate-100">
            Infrastructure Monitoring
          </h1>
          <p className="mt-1 text-sm text-slate-400">
            Time-series performance metrics and live Prometheus/Grafana links.
          </p>
        </div>

        <div className="flex flex-wrap items-center gap-2">
          <a
            href="http://localhost:9090"
            target="_blank"
            rel="noreferrer"
            className="inline-flex items-center gap-1.5 rounded-md border border-border bg-surface px-2.5 py-1.5 text-xs text-slate-300 transition-colors hover:bg-panel hover:text-white"
          >
            Prometheus
            <ExternalLink className="h-3 w-3 text-slate-500" />
          </a>
          <a
            href="http://localhost:3000"
            target="_blank"
            rel="noreferrer"
            className="inline-flex items-center gap-1.5 rounded-md border border-border bg-surface px-2.5 py-1.5 text-xs text-slate-300 transition-colors hover:bg-panel hover:text-white"
          >
            Grafana
            <ExternalLink className="h-3 w-3 text-slate-500" />
          </a>
          {canIngest && selectedServiceId && (
            <button
              type="button"
              disabled={emitting}
              onClick={() => void handleEmitSampleBurst()}
              className="inline-flex items-center gap-1.5 rounded-md bg-blue-600 px-3 py-1.5 text-xs font-medium text-white transition-colors hover:bg-blue-500 disabled:opacity-50"
            >
              <Zap className="h-3.5 w-3.5" />
              {emitting ? "Emitting..." : "Emit sample burst"}
            </button>
          )}
        </div>
      </div>

      {services.length === 0 && !loading ? (
        <div className="rounded-lg border border-border bg-surface px-6 py-12 text-center">
          <Activity className="mx-auto h-6 w-6 text-slate-500" />
          <p className="mt-2 text-sm font-medium text-slate-200">No services registered yet</p>
          <p className="mt-1 text-xs text-slate-500">
            Register a service first to collect and visualize its metrics.
          </p>
          <Link
            to="/services"
            className="mt-4 inline-flex items-center rounded-md bg-blue-600 px-3 py-1.5 text-xs font-medium text-white hover:bg-blue-500"
          >
            Go to Services
          </Link>
        </div>
      ) : (
        <>
          <div className="flex flex-wrap items-center justify-between gap-3">
            <div className="flex flex-wrap items-center gap-3">
              <select
                aria-label="Select service"
                value={selectedServiceId}
                onChange={(e) => setSelectedServiceId(e.target.value)}
                className="rounded-md border border-border bg-surface px-3 py-1.5 text-xs text-slate-100 focus:border-blue-500 focus:outline-none"
              >
                {services.map((svc) => (
                  <option key={svc.id} value={svc.id}>
                    {svc.name} ({svc.environment})
                  </option>
                ))}
              </select>

              <select
                aria-label="Select metric"
                value={selectedMetric}
                onChange={(e) => setSelectedMetric(e.target.value)}
                className="rounded-md border border-border bg-surface px-3 py-1.5 font-mono text-xs text-slate-100 focus:border-blue-500 focus:outline-none"
              >
                {availableMetrics.map((m) => (
                  <option key={m} value={m}>
                    {m}
                  </option>
                ))}
              </select>

              {selectedService && <StatusBadge status={selectedService.status} />}
            </div>

            <div className="flex items-center gap-2">
              <div
                role="group"
                aria-label="Time window"
                className="inline-flex rounded-md border border-border bg-surface p-0.5 text-xs"
              >
                {(["15m", "1h", "24h", "all"] as TimeWindow[]).map((w) => (
                  <button
                    key={w}
                    type="button"
                    onClick={() => setWindowRange(w)}
                    className={`rounded px-2.5 py-1 font-mono transition-colors ${
                      windowRange === w
                        ? "bg-panel text-slate-100"
                        : "text-slate-400 hover:text-slate-200"
                    }`}
                  >
                    {w}
                  </button>
                ))}
              </div>

              <button
                type="button"
                aria-label="Refresh metrics"
                onClick={() => void loadTelemetry()}
                className="rounded-md border border-border bg-surface p-1.5 text-slate-400 transition-colors hover:bg-panel hover:text-slate-200"
              >
                <RefreshCw className="h-3.5 w-3.5" />
              </button>
            </div>
          </div>

          {error && (
            <div
              role="alert"
              className="rounded-md border border-red-900/60 bg-red-950/40 px-3 py-2 text-xs text-red-300"
            >
              {error}
            </div>
          )}

          {notice && (
            <div className="rounded-md border border-border bg-panel px-3 py-2 text-xs text-slate-300">
              {notice}{" "}
              <Link to="/logs" className="text-blue-400 hover:underline">
                View in Logs &amp; Traces →
              </Link>
            </div>
          )}

          <div className="grid grid-cols-2 gap-3 lg:grid-cols-4">
            {[
              {
                label: "Latest",
                value: activeSummary
                  ? formatMetricValue(selectedMetric, activeSummary.latest)
                  : "—"
              },
              {
                label: "Average",
                value: activeSummary ? formatMetricValue(selectedMetric, activeSummary.avg) : "—"
              },
              {
                label: "Peak (Max)",
                value: activeSummary ? formatMetricValue(selectedMetric, activeSummary.max) : "—"
              },
              {
                label: "Samples",
                value: activeSummary ? String(activeSummary.count) : "0"
              }
            ].map((card) => (
              <div
                key={card.label}
                className="rounded-lg border border-border bg-surface p-4 transition-colors hover:border-slate-600"
              >
                <p className="text-xs font-medium text-slate-400">{card.label}</p>
                <p className="mt-2 font-mono text-2xl font-semibold tabular-nums text-slate-100">
                  {loading ? "—" : card.value}
                </p>
              </div>
            ))}
          </div>

          <section className="rounded-lg border border-border bg-surface p-5">
            <div className="mb-4 flex items-center justify-between">
              <div>
                <h2 className="font-mono text-sm font-medium text-slate-100">{selectedMetric}</h2>
                <p className="text-xs text-slate-500">
                  {selectedService?.name ?? "Service"} · {chartData.length} points in window
                </p>
              </div>
            </div>

            {chartData.length === 0 ? (
              <div className="flex h-64 flex-col items-center justify-center rounded-md border border-dashed border-border bg-canvas text-center px-4">
                <p className="text-xs font-medium text-slate-300">
                  No metric samples recorded for <span className="font-mono">{selectedMetric}</span>
                </p>
                <p className="mt-1 text-xs text-slate-500">
                  {canIngest
                    ? 'Click "Emit sample burst" above or POST to /api/v1/telemetry/metrics.'
                    : "Waiting for telemetry ingestion from monitored services."}
                </p>
              </div>
            ) : (
              <div className="h-64 w-full">
                <ResponsiveContainer width="100%" height="100%">
                  <AreaChart data={chartData} margin={{ top: 8, right: 12, left: 0, bottom: 0 }}>
                    <CartesianGrid stroke="#1e2532" strokeDasharray="3 3" vertical={false} />
                    <XAxis
                      dataKey="time"
                      stroke="#64748b"
                      tick={{ fill: "#94a3b8", fontSize: 11 }}
                      tickLine={false}
                      axisLine={{ stroke: "#252b36" }}
                    />
                    <YAxis
                      stroke="#64748b"
                      tick={{ fill: "#94a3b8", fontSize: 11 }}
                      tickLine={false}
                      axisLine={false}
                      width={48}
                    />
                    <Tooltip
                      contentStyle={{
                        backgroundColor: "#11141b",
                        border: "1px solid #252b36",
                        borderRadius: "6px",
                        fontSize: "12px",
                        color: "#e2e8f0"
                      }}
                    />
                    <Area
                      type="monotone"
                      dataKey="value"
                      stroke="#3b82f6"
                      strokeWidth={1.75}
                      fill="#2563eb"
                      fillOpacity={0.12}
                      isAnimationActive={false}
                    />
                  </AreaChart>
                </ResponsiveContainer>
              </div>
            )}
          </section>

          {summaries.length > 0 && (
            <section className="overflow-hidden rounded-lg border border-border bg-surface">
              <div className="border-b border-border px-4 py-3">
                <h2 className="text-sm font-medium text-slate-200">All Metric Summaries</h2>
              </div>
              <table className="w-full text-left text-xs">
                <thead className="border-b border-border bg-panel/60 text-slate-400">
                  <tr>
                    <th className="px-4 py-2 font-medium">Metric</th>
                    <th className="px-4 py-2 font-medium text-right">Latest</th>
                    <th className="px-4 py-2 font-medium text-right">Avg</th>
                    <th className="px-4 py-2 font-medium text-right">Min</th>
                    <th className="px-4 py-2 font-medium text-right">Max</th>
                    <th className="px-4 py-2 font-medium text-right">Samples</th>
                  </tr>
                </thead>
                <tbody className="divide-y divide-border font-mono tabular-nums">
                  {summaries.map((row) => (
                    <tr
                      key={row.name}
                      onClick={() => setSelectedMetric(row.name)}
                      className={`cursor-pointer transition-colors hover:bg-panel/60 ${
                        row.name === selectedMetric ? "bg-panel/40 text-slate-100" : "text-slate-300"
                      }`}
                    >
                      <td className="px-4 py-2.5">{row.name}</td>
                      <td className="px-4 py-2.5 text-right">{formatMetricValue(row.name, row.latest)}</td>
                      <td className="px-4 py-2.5 text-right">{formatMetricValue(row.name, row.avg)}</td>
                      <td className="px-4 py-2.5 text-right text-slate-400">
                        {formatMetricValue(row.name, row.min)}
                      </td>
                      <td className="px-4 py-2.5 text-right text-slate-400">
                        {formatMetricValue(row.name, row.max)}
                      </td>
                      <td className="px-4 py-2.5 text-right text-slate-400">{row.count}</td>
                    </tr>
                  ))}
                </tbody>
              </table>
            </section>
          )}
        </>
      )}
    </div>
  );
}
