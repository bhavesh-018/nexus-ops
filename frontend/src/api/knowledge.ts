import type {
  IncidentResolution,
  IncidentResolutionCreate,
  KnowledgeDocType,
  KnowledgeDocument,
  KnowledgeDocumentCreate
} from "../types/api";
import { apiRequest } from "./client";

export async function recordIncidentResolution(
  incidentId: string,
  payload: IncidentResolutionCreate
): Promise<IncidentResolution> {
  return apiRequest<IncidentResolution>(
    `/api/v1/incidents/${encodeURIComponent(incidentId)}/resolution`,
    {
      method: "POST",
      body: JSON.stringify(payload)
    }
  );
}

export async function searchHistoricalIncidents(params?: {
  q?: string;
  limit?: number;
}): Promise<IncidentResolution[]> {
  const qs = new URLSearchParams();
  if (params?.q?.trim()) qs.set("q", params.q.trim());
  if (params?.limit) qs.set("limit", String(params.limit));
  const query = qs.toString() ? `?${qs.toString()}` : "";
  return apiRequest<IncidentResolution[]>(`/api/v1/history/incidents${query}`);
}

export async function searchKnowledgeDocuments(params?: {
  q?: string;
  doc_type?: KnowledgeDocType;
  limit?: number;
}): Promise<KnowledgeDocument[]> {
  const qs = new URLSearchParams();
  if (params?.q?.trim()) qs.set("q", params.q.trim());
  if (params?.doc_type) qs.set("doc_type", params.doc_type);
  if (params?.limit) qs.set("limit", String(params.limit));
  const query = qs.toString() ? `?${qs.toString()}` : "";
  return apiRequest<KnowledgeDocument[]>(`/api/v1/knowledge${query}`);
}

export async function createKnowledgeDocument(
  payload: KnowledgeDocumentCreate
): Promise<KnowledgeDocument> {
  return apiRequest<KnowledgeDocument>("/api/v1/knowledge", {
    method: "POST",
    body: JSON.stringify(payload)
  });
}

export async function deleteKnowledgeDocument(documentId: string): Promise<void> {
  return apiRequest<void>(`/api/v1/knowledge/${encodeURIComponent(documentId)}`, {
    method: "DELETE"
  });
}
