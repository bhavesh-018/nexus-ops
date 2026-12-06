export type Role = "viewer" | "operator" | "admin";
export type Environment = "development" | "staging" | "production";
export type Tier = "tier1" | "tier2" | "tier3";
export type ServiceStatus = "unknown" | "healthy" | "degraded" | "down";
export type MetricName =
  | "cpu_percent"
  | "memory_percent"
  | "network_in_bytes"
  | "network_out_bytes"
  | "latency_p95_ms"
  | "error_rate_percent"
  | "availability_percent";
export type Operator = "gt" | "gte" | "lt" | "lte";
export type Severity = "info" | "warning" | "critical";

export interface TokenPair {
  access_token: string;
  refresh_token: string;
  token_type: string;
  expires_in: number;
}

export interface RegisterRequest {
  organization_name: string;
  email: string;
  password: string;
  full_name: string;
}

export interface LoginRequest {
  email: string;
  password: string;
}

export interface User {
  id: string;
  organization_id: string;
  email: string;
  full_name: string;
  role: Role;
  is_active: boolean;
  created_at: string;
}

export interface UserCreate {
  email: string;
  password: string;
  full_name: string;
  role: Role;
}

export interface Service {
  id: string;
  organization_id: string;
  name: string;
  slug: string;
  environment: Environment;
  tier: Tier;
  status: ServiceStatus;
  health_url: string | null;
  metadata: Record<string, unknown>;
  created_at: string;
  updated_at: string;
}

export interface ServiceCreate {
  name: string;
  environment: Environment;
  tier: Tier;
  health_url?: string | null;
  metadata?: Record<string, unknown>;
}

export interface ServiceUpdate {
  name?: string;
  environment?: Environment;
  tier?: Tier;
  health_url?: string | null;
  metadata?: Record<string, unknown>;
}

export interface MonitoringConfig {
  id: string;
  service_id: string;
  metric_name: MetricName;
  operator: Operator;
  threshold_value: number;
  window_seconds: number;
  severity: Severity;
  enabled: boolean;
}

export interface MonitoringConfigCreate {
  metric_name: MetricName;
  operator: Operator;
  threshold_value: number;
  window_seconds: number;
  severity: Severity;
  enabled?: boolean;
}

export interface MonitoringConfigUpdate {
  operator?: Operator;
  threshold_value?: number;
  window_seconds?: number;
  enabled?: boolean;
}

export interface AuditLog {
  id: string;
  actor_id: string | null;
  action: string;
  resource_type: string;
  resource_id: string | null;
  details: Record<string, unknown>;
  ip_address: string | null;
  created_at: string;
}

export type TelemetryEventType = "log" | "trace" | "alert";
export type LogSeverity = "debug" | "info" | "warning" | "error" | "critical";

export interface TelemetryEvent {
  id: string;
  service_id: string;
  event_type: TelemetryEventType;
  severity: LogSeverity;
  trace_id: string | null;
  message: string;
  attributes: Record<string, unknown>;
  occurred_at: string;
}

export interface TelemetryEventCreate {
  service_id: string;
  event_type?: TelemetryEventType;
  severity?: LogSeverity;
  trace_id?: string | null;
  message: string;
  attributes?: Record<string, unknown>;
  occurred_at?: string;
}

export interface MetricPoint {
  id: number;
  service_id: string;
  name: string;
  value: number;
  labels: Record<string, unknown>;
  recorded_at: string;
}

export interface MetricCreate {
  service_id: string;
  name: string;
  value: number;
  labels?: Record<string, unknown>;
  recorded_at?: string;
}

export interface MetricSummary {
  service_id: string;
  name: string;
  count: number;
  min: number;
  max: number;
  avg: number;
  latest: number;
}

export interface TraceTimeline {
  trace_id: string;
  event_count: number;
  services_involved: string[];
  events: TelemetryEvent[];
}

export type IncidentStatus = "open" | "investigating" | "mitigated" | "resolved";
export type IncidentEventType =
  | "created"
  | "threshold_breached"
  | "status_changed"
  | "assigned"
  | "note_added";

export interface Incident {
  id: string;
  organization_id: string;
  service_id: string;
  assigned_to: string | null;
  title: string;
  severity: Severity;
  status: IncidentStatus;
  dedup_key: string | null;
  started_at: string;
  resolved_at: string | null;
}

export interface IncidentEvent {
  id: string;
  incident_id: string;
  event_type: IncidentEventType;
  description: string;
  payload: Record<string, unknown>;
  created_at: string;
}

export interface IncidentDetail extends Incident {
  events: IncidentEvent[];
}

export interface IncidentCreate {
  service_id: string;
  title: string;
  severity?: Severity;
  description?: string | null;
}

export interface IncidentUpdate {
  status?: IncidentStatus;
  severity?: Severity;
  assigned_to?: string | null;
  note?: string | null;
}

export interface IncidentNoteCreate {
  description: string;
  payload?: Record<string, unknown>;
}

export interface ServiceHealth {
  service_id: string;
  status: ServiceStatus;
  active_incidents: number;
  updated_at: string;
  cache_hit: boolean;
}

export type LiveEventType =
  | "ws.connected"
  | "pong"
  | "incident.created"
  | "incident.updated"
  | "service.health_updated"
  | "investigation.completed";

export interface LiveEvent {
  type: LiveEventType | string;
  organization_id?: string;
  ts?: string;
  data?: Record<string, unknown>;
}

export interface EvidenceItem {
  observation_id: string;
  tool: string;
  finding: string;
  details?: Record<string, unknown>;
}

export interface RecommendedActionItem {
  title: string;
  reason: string;
  risk_level?: string;
  requires_approval: boolean;
}

export interface InvestigationReport {
  id: string;
  incident_id: string;
  summary: string;
  affected_services: string[];
  timeline: Array<{ timestamp?: string; source?: string; summary?: string }>;
  probable_root_cause: string;
  supporting_evidence: EvidenceItem[];
  confidence_score: number;
  recommended_actions: RecommendedActionItem[];
  evidence_verified: boolean;
  tool_calls_count: number;
  reflection_retries: number;
  llm_provider: string;
  created_at: string;
}

export interface AssistantAskRequest {
  question: string;
  service_id?: string | null;
  incident_id?: string | null;
}

export interface AssistantCitation {
  tool: string;
  summary: string;
  details: Record<string, unknown>;
}

export interface AssistantAskResponse {
  question: string;
  answer: string;
  evidence_backed: boolean;
  citations: AssistantCitation[];
  suggested_followups: string[];
  llm_provider: string;
}

export type DependencyProtocol = "http" | "grpc" | "sql" | "kafka" | "redis" | "queue";
export type DependencyCriticality = "hard" | "soft";

export interface ServiceDependency {
  id: string;
  source_service_id: string;
  target_service_id: string;
  protocol: DependencyProtocol;
  criticality: DependencyCriticality;
  created_at: string;
}

export interface DependencyCreate {
  source_service_id: string;
  target_service_id: string;
  protocol?: DependencyProtocol;
  criticality?: DependencyCriticality;
}

export interface GraphServiceNode {
  id: string;
  name: string;
  slug: string;
  environment: Environment;
  tier: Tier;
  status: ServiceStatus;
  active_incidents: number;
  impacted_by_dependency: boolean;
  impact_reason: string | null;
}

export interface BlastRadiusReport {
  root_service_id: string;
  root_service_name: string;
  root_status: ServiceStatus;
  impacted_service_ids: string[];
  impacted_service_names: string[];
}

export interface DependencyGraph {
  nodes: GraphServiceNode[];
  edges: ServiceDependency[];
  blast_radius: BlastRadiusReport[];
}

export type KnowledgeDocType = "runbook" | "architecture" | "postmortem";

export interface IncidentResolutionCreate {
  root_cause_confirmed: string;
  resolution_summary: string;
  steps_taken?: string[];
}

export interface IncidentResolution {
  id: string;
  incident_id: string;
  incident_title: string | null;
  service_id: string | null;
  service_name: string | null;
  severity: string | null;
  root_cause_confirmed: string;
  resolution_summary: string;
  steps_taken: string[];
  similarity_score: number | null;
  created_at: string;
}

export interface KnowledgeDocumentCreate {
  title: string;
  doc_type: KnowledgeDocType;
  content: string;
  metadata?: Record<string, unknown>;
}

export interface KnowledgeDocument {
  id: string;
  organization_id: string;
  title: string;
  doc_type: KnowledgeDocType;
  content: string;
  metadata: Record<string, unknown>;
  similarity_score: number | null;
  created_at: string;
}
