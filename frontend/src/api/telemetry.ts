import type {
  LogSeverity,
  MetricCreate,
  MetricPoint,
  MetricSummary,
  TelemetryEvent,
  TelemetryEventCreate,
  TelemetryEventType,
  TraceTimeline
} from "../types/api";
import { apiRequest } from "./client";

export async function listTelemetryEvents(params?: {
  service_id?: string;
  event_type?: TelemetryEventType;
  severity?: LogSeverity;
  trace_id?: string;
  search?: string;
  since?: string;
  until?: string;
  limit?: number;
  offset?: number;
}): Promise<TelemetryEvent[]> {
  const qs = new URLSearchParams();
  if (params?.service_id) qs.set("service_id", params.service_id);
  if (params?.event_type) qs.set("event_type", params.event_type);
  if (params?.severity) qs.set("severity", params.severity);
  if (params?.trace_id) qs.set("trace_id", params.trace_id);
  if (params?.search) qs.set("search", params.search);
  if (params?.since) qs.set("since", params.since);
  if (params?.until) qs.set("until", params.until);
  if (params?.limit) qs.set("limit", String(params.limit));
  if (params?.offset) qs.set("offset", String(params.offset));
  const query = qs.toString() ? `?${qs.toString()}` : "";
  return apiRequest<TelemetryEvent[]>(`/api/v1/telemetry/events${query}`);
}

export async function ingestTelemetryEvents(
  events: TelemetryEventCreate[]
): Promise<TelemetryEvent[]> {
  return apiRequest<TelemetryEvent[]>("/api/v1/telemetry/events", {
    method: "POST",
    body: JSON.stringify({ events })
  });
}

export async function getTraceTimeline(traceId: string): Promise<TraceTimeline> {
  return apiRequest<TraceTimeline>(`/api/v1/telemetry/traces/${encodeURIComponent(traceId)}`);
}

export async function listMetrics(params?: {
  service_id?: string;
  name?: string;
  since?: string;
  until?: string;
  limit?: number;
}): Promise<MetricPoint[]> {
  const qs = new URLSearchParams();
  if (params?.service_id) qs.set("service_id", params.service_id);
  if (params?.name) qs.set("name", params.name);
  if (params?.since) qs.set("since", params.since);
  if (params?.until) qs.set("until", params.until);
  if (params?.limit) qs.set("limit", String(params.limit));
  const query = qs.toString() ? `?${qs.toString()}` : "";
  return apiRequest<MetricPoint[]>(`/api/v1/telemetry/metrics${query}`);
}

export async function ingestMetrics(metrics: MetricCreate[]): Promise<MetricPoint[]> {
  return apiRequest<MetricPoint[]>("/api/v1/telemetry/metrics", {
    method: "POST",
    body: JSON.stringify({ metrics })
  });
}

export async function summarizeMetrics(
  serviceId: string,
  params?: { since?: string; until?: string }
): Promise<MetricSummary[]> {
  const qs = new URLSearchParams({ service_id: serviceId });
  if (params?.since) qs.set("since", params.since);
  if (params?.until) qs.set("until", params.until);
  return apiRequest<MetricSummary[]>(`/api/v1/telemetry/metrics/summary?${qs.toString()}`);
}
