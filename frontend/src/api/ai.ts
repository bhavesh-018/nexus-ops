import type {
  AssistantAskRequest,
  AssistantAskResponse,
  InvestigationReport
} from "../types/api";
import { apiRequest } from "./client";

export async function triggerInvestigation(incidentId: string): Promise<InvestigationReport> {
  return apiRequest<InvestigationReport>(
    `/api/v1/incidents/${encodeURIComponent(incidentId)}/investigate`,
    { method: "POST" }
  );
}

export async function listIncidentInvestigations(
  incidentId: string
): Promise<InvestigationReport[]> {
  return apiRequest<InvestigationReport[]>(
    `/api/v1/incidents/${encodeURIComponent(incidentId)}/investigations`
  );
}

export async function getInvestigationReport(reportId: string): Promise<InvestigationReport> {
  return apiRequest<InvestigationReport>(
    `/api/v1/investigations/${encodeURIComponent(reportId)}`
  );
}

export async function askAssistant(
  payload: AssistantAskRequest
): Promise<AssistantAskResponse> {
  return apiRequest<AssistantAskResponse>("/api/v1/assistant/ask", {
    method: "POST",
    body: JSON.stringify(payload)
  });
}
