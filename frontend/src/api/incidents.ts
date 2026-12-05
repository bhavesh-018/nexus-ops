import type {
  Incident,
  IncidentCreate,
  IncidentDetail,
  IncidentEvent,
  IncidentNoteCreate,
  IncidentStatus,
  IncidentUpdate,
  ServiceHealth,
  Severity
} from "../types/api";
import { apiRequest } from "./client";

export async function listIncidents(params?: {
  status?: IncidentStatus;
  severity?: Severity;
  service_id?: string;
  limit?: number;
  offset?: number;
}): Promise<Incident[]> {
  const qs = new URLSearchParams();
  if (params?.status) qs.set("status", params.status);
  if (params?.severity) qs.set("severity", params.severity);
  if (params?.service_id) qs.set("service_id", params.service_id);
  if (params?.limit) qs.set("limit", String(params.limit));
  if (params?.offset) qs.set("offset", String(params.offset));
  const query = qs.toString() ? `?${qs.toString()}` : "";
  return apiRequest<Incident[]>(`/api/v1/incidents${query}`);
}

export async function getIncidentDetail(incidentId: string): Promise<IncidentDetail> {
  return apiRequest<IncidentDetail>(`/api/v1/incidents/${encodeURIComponent(incidentId)}`);
}

export async function createIncident(payload: IncidentCreate): Promise<Incident> {
  return apiRequest<Incident>("/api/v1/incidents", {
    method: "POST",
    body: JSON.stringify(payload)
  });
}

export async function updateIncident(
  incidentId: string,
  payload: IncidentUpdate
): Promise<Incident> {
  return apiRequest<Incident>(`/api/v1/incidents/${encodeURIComponent(incidentId)}`, {
    method: "PATCH",
    body: JSON.stringify(payload)
  });
}

export async function addIncidentNote(
  incidentId: string,
  payload: IncidentNoteCreate
): Promise<IncidentEvent> {
  return apiRequest<IncidentEvent>(`/api/v1/incidents/${encodeURIComponent(incidentId)}/events`, {
    method: "POST",
    body: JSON.stringify(payload)
  });
}

export async function getServiceHealth(serviceId: string): Promise<ServiceHealth> {
  return apiRequest<ServiceHealth>(`/api/v1/services/${encodeURIComponent(serviceId)}/health`);
}
