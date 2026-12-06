import { useCallback, useEffect, useMemo, useState, type FormEvent } from "react";
import { createPortal } from "react-dom";
import { AlertTriangle, Plus, RefreshCw, Send, X } from "lucide-react";

import { listIncidentInvestigations, triggerInvestigation } from "../api/ai";
import { ApiError } from "../api/client";
import {
  addIncidentNote,
  createIncident,
  getIncidentDetail,
  listIncidents,
  updateIncident
} from "../api/incidents";
import { recordIncidentResolution } from "../api/knowledge";
import { listServices } from "../api/services";
import { InvestigationPanel } from "../components/InvestigationPanel";
import { useAuth } from "../hooks/useAuth";
import { useLiveEvents } from "../hooks/useLiveEvents";
import type {
  Incident,
  IncidentDetail,
  IncidentEventType,
  IncidentStatus,
  InvestigationReport,
  Service,
  Severity
} from "../types/api";

const STATUSES: IncidentStatus[] = ["open", "investigating", "mitigated", "resolved"];
const SEVERITIES: Severity[] = ["critical", "warning", "info"];

const SEVERITY_STYLES: Record<Severity, string> = {
  critical: "border-rose-900/70 bg-rose-950/50 text-rose-300",
  warning: "border-amber-900/70 bg-amber-950/40 text-amber-400",
  info: "border-border bg-panel text-slate-300"
};

const STATUS_STYLES: Record<IncidentStatus, { dot: string; text: string; label: string }> = {
  open: { dot: "bg-rose-500", text: "text-rose-300", label: "Open" },
  investigating: { dot: "bg-amber-500", text: "text-amber-300", label: "Investigating" },
  mitigated: { dot: "bg-blue-500", text: "text-blue-300", label: "Mitigated" },
  resolved: { dot: "bg-emerald-500", text: "text-emerald-400", label: "Resolved" }
};

const EVENT_LABELS: Record<IncidentEventType, string> = {
  created: "Created",
  threshold_breached: "Threshold Breached",
  status_changed: "Status Changed",
  assigned: "Assigned",
  note_added: "Note"
};

function IncidentStatusBadge({ status }: { status: IncidentStatus }) {
  const style = STATUS_STYLES[status];
  return (
    <span className="inline-flex items-center gap-1.5 rounded border border-border bg-canvas px-2 py-0.5 text-xs font-medium">
      <span className={`h-1.5 w-1.5 rounded-full ${style.dot}`} />
      <span className={style.text}>{style.label}</span>
    </span>
  );
}

function visiblePayload(payload: Record<string, unknown>): Record<string, unknown> {
  const entries = Object.entries(payload).filter(([key]) => key !== "actor_id");
  return Object.fromEntries(entries);
}

export function IncidentsPage() {
  const { user, loading: authLoading } = useAuth();
  const { subscribe } = useLiveEvents();
  const canOperate = user?.role === "operator" || user?.role === "admin";

  const [services, setServices] = useState<Service[]>([]);
  const [incidents, setIncidents] = useState<Incident[]>([]);
  const [loading, setLoading] = useState(true);
  const [error, setError] = useState<string | null>(null);

  const [serviceFilter, setServiceFilter] = useState("");
  const [statusFilter, setStatusFilter] = useState<IncidentStatus | "">("");
  const [severityFilter, setSeverityFilter] = useState<Severity | "">("");

  // Portaled incident detail & timeline drawer
  const [activeIncident, setActiveIncident] = useState<IncidentDetail | null>(null);
  const [detailLoading, setDetailLoading] = useState(false);
  const [detailError, setDetailError] = useState<string | null>(null);
  const [updatingStatus, setUpdatingStatus] = useState(false);
  const [noteText, setNoteText] = useState("");
  const [addingNote, setAddingNote] = useState(false);
  const [investigations, setInvestigations] = useState<InvestigationReport[]>([]);
  const [investigationsLoading, setInvestigationsLoading] = useState(false);
  const [runningInvestigation, setRunningInvestigation] = useState(false);
  const [investigationError, setInvestigationError] = useState<string | null>(null);
  const [resolutionFormOpen, setResolutionFormOpen] = useState(false);
  const [resRootCause, setResRootCause] = useState("");
  const [resSummary, setResSummary] = useState("");
  const [resSteps, setResSteps] = useState("");
  const [savingResolution, setSavingResolution] = useState(false);
  const [resolutionNotice, setResolutionNotice] = useState<string | null>(null);

  // Portaled manual incident creation drawer
  const [createOpen, setCreateOpen] = useState(false);
  const [createServiceId, setCreateServiceId] = useState("");
  const [createTitle, setCreateTitle] = useState("");
  const [createSeverity, setCreateSeverity] = useState<Severity>("warning");
  const [createDescription, setCreateDescription] = useState("");
  const [creating, setCreating] = useState(false);
  const [createError, setCreateError] = useState<string | null>(null);

  const serviceById = useMemo(
    () => new Map(services.map((s) => [s.id, s.name])),
    [services]
  );

  useEffect(() => {
    if (authLoading) return;
    let cancelled = false;
    void listServices()
      .then((list) => {
        if (!cancelled) {
          setServices(list);
          setCreateServiceId((prev) => prev || list[0]?.id || "");
        }
      })
      .catch(() => {
        // incidents fetch surfaces API errors
      });
    return () => {
      cancelled = true;
    };
  }, [authLoading]);

  const loadIncidents = useCallback(async () => {
    if (authLoading) return;
    setLoading(true);
    setError(null);
    try {
      const list = await listIncidents({
        service_id: serviceFilter || undefined,
        status: statusFilter || undefined,
        severity: severityFilter || undefined,
        limit: 100
      });
      setIncidents(list);
    } catch (err) {
      setError(err instanceof ApiError ? err.message : "Failed to load incidents");
    } finally {
      setLoading(false);
    }
  }, [authLoading, serviceFilter, statusFilter, severityFilter]);

  useEffect(() => {
    void loadIncidents();
  }, [loadIncidents]);

  const openDetailDrawer = useCallback(async (incidentId: string) => {
    setDetailLoading(true);
    setDetailError(null);
    setInvestigationError(null);
    setInvestigations([]);
    setInvestigationsLoading(true);
    setResolutionFormOpen(false);
    setResolutionNotice(null);
    setResRootCause("");
    setResSummary("");
    setResSteps("");
    setNoteText("");
    try {
      const [detail, reports] = await Promise.all([
        getIncidentDetail(incidentId),
        listIncidentInvestigations(incidentId).catch(() => [])
      ]);
      setActiveIncident(detail);
      setInvestigations(reports);
    } catch (err) {
      setDetailError(err instanceof ApiError ? err.message : "Unable to load incident details");
    } finally {
      setDetailLoading(false);
      setInvestigationsLoading(false);
    }
  }, []);

  // Refresh live when incident or investigation events arrive over /ws/live
  useEffect(() => {
    return subscribe((event) => {
      if (
        event.type !== "incident.created" &&
        event.type !== "incident.updated" &&
        event.type !== "investigation.completed"
      ) {
        return;
      }
      if (event.type !== "investigation.completed") {
        void loadIncidents();
      }
      const eventIncidentId = event.data?.incident_id;
      if (activeIncident && typeof eventIncidentId === "string" && eventIncidentId === activeIncident.id) {
        void Promise.all([
          getIncidentDetail(activeIncident.id),
          listIncidentInvestigations(activeIncident.id).catch(() => [])
        ])
          .then(([fresh, reports]) => {
            setActiveIncident(fresh);
            setInvestigations(reports);
          })
          .catch(() => {});
      }
    });
  }, [subscribe, loadIncidents, activeIncident]);

  async function handleRunInvestigation() {
    if (!activeIncident || !canOperate) return;
    setRunningInvestigation(true);
    setInvestigationError(null);
    try {
      const created = await triggerInvestigation(activeIncident.id);
      setInvestigations((prev) => [created, ...prev]);
      const freshDetail = await getIncidentDetail(activeIncident.id);
      setActiveIncident(freshDetail);
    } catch (err) {
      setInvestigationError(
        err instanceof ApiError ? err.message : "AI investigation failed to complete"
      );
    } finally {
      setRunningInvestigation(false);
    }
  }

  async function handleStatusTransition(nextStatus: IncidentStatus) {
    if (!activeIncident || !canOperate) return;
    setUpdatingStatus(true);
    setDetailError(null);
    try {
      await updateIncident(activeIncident.id, { status: nextStatus });
      const [freshDetail] = await Promise.all([
        getIncidentDetail(activeIncident.id),
        loadIncidents()
      ]);
      setActiveIncident(freshDetail);
    } catch (err) {
      setDetailError(err instanceof ApiError ? err.message : "Failed to update incident status");
    } finally {
      setUpdatingStatus(false);
    }
  }

  async function handleSeverityChange(nextSeverity: Severity) {
    if (!activeIncident || !canOperate || nextSeverity === activeIncident.severity) return;
    setUpdatingStatus(true);
    setDetailError(null);
    try {
      await updateIncident(activeIncident.id, { severity: nextSeverity });
      const [freshDetail] = await Promise.all([
        getIncidentDetail(activeIncident.id),
        loadIncidents()
      ]);
      setActiveIncident(freshDetail);
    } catch (err) {
      setDetailError(err instanceof ApiError ? err.message : "Failed to update severity");
    } finally {
      setUpdatingStatus(false);
    }
  }

  async function handleAddNote(e: FormEvent) {
    e.preventDefault();
    if (!activeIncident || !canOperate || !noteText.trim()) return;
    setAddingNote(true);
    setDetailError(null);
    try {
      const created = await addIncidentNote(activeIncident.id, {
        description: noteText.trim()
      });
      setActiveIncident((prev) =>
        prev ? { ...prev, events: [...prev.events, created] } : prev
      );
      setNoteText("");
    } catch (err) {
      setDetailError(err instanceof ApiError ? err.message : "Failed to add note");
    } finally {
      setAddingNote(false);
    }
  }

  async function handleRecordResolution(e: FormEvent) {
    e.preventDefault();
    if (!activeIncident || !canOperate) return;
    if (resRootCause.trim().length < 5 || resSummary.trim().length < 5) return;
    setSavingResolution(true);
    setDetailError(null);
    setResolutionNotice(null);
    try {
      const steps = resSteps
        .split("\n")
        .map((s) => s.trim())
        .filter(Boolean);
      await recordIncidentResolution(activeIncident.id, {
        root_cause_confirmed: resRootCause.trim(),
        resolution_summary: resSummary.trim(),
        steps_taken: steps
      });
      setResolutionFormOpen(false);
      setResolutionNotice("Confirmed RCA embedded into pgvector historical knowledge.");
      const [freshDetail] = await Promise.all([
        getIncidentDetail(activeIncident.id),
        loadIncidents()
      ]);
      setActiveIncident(freshDetail);
    } catch (err) {
      setDetailError(err instanceof ApiError ? err.message : "Failed to save confirmed resolution");
    } finally {
      setSavingResolution(false);
    }
  }

  async function handleCreateIncident(e: FormEvent) {
    e.preventDefault();
    if (!canOperate || !createServiceId || !createTitle.trim()) return;
    setCreating(true);
    setCreateError(null);
    try {
      const created = await createIncident({
        service_id: createServiceId,
        title: createTitle.trim(),
        severity: createSeverity,
        description: createDescription.trim() || undefined
      });
      setCreateOpen(false);
      setCreateTitle("");
      setCreateDescription("");
      setCreateSeverity("warning");
      await loadIncidents();
      await openDetailDrawer(created.id);
    } catch (err) {
      setCreateError(err instanceof ApiError ? err.message : "Failed to open incident");
    } finally {
      setCreating(false);
    }
  }

  const counts = useMemo(() => {
    let open = 0;
    let investigating = 0;
    let mitigated = 0;
    let resolved = 0;
    for (const inc of incidents) {
      if (inc.status === "open") open += 1;
      else if (inc.status === "investigating") investigating += 1;
      else if (inc.status === "mitigated") mitigated += 1;
      else if (inc.status === "resolved") resolved += 1;
    }
    return { open, investigating, mitigated, resolved };
  }, [incidents]);

  const kpis = [
    { label: "Open", value: counts.open, note: "Awaiting triage" },
    { label: "Investigating", value: counts.investigating, note: "Active root-cause work" },
    { label: "Mitigated", value: counts.mitigated, note: "Impact contained" },
    { label: "Resolved", value: counts.resolved, note: "Closed incidents" }
  ];

  const transitionActions: Array<{ label: string; next: IncidentStatus }> = useMemo(() => {
    if (!activeIncident) return [];
    switch (activeIncident.status) {
      case "open":
        return [
          { label: "Investigate", next: "investigating" },
          { label: "Mitigate", next: "mitigated" },
          { label: "Resolve", next: "resolved" }
        ];
      case "investigating":
        return [
          { label: "Mitigate", next: "mitigated" },
          { label: "Resolve", next: "resolved" }
        ];
      case "mitigated":
        return [
          { label: "Investigate", next: "investigating" },
          { label: "Resolve", next: "resolved" }
        ];
      case "resolved":
        return [{ label: "Reopen", next: "open" }];
    }
  }, [activeIncident]);

  return (
    <div className="space-y-5 animate-fade-up">
      <div className="flex flex-wrap items-end justify-between gap-4">
        <div>
          <h1 className="text-xl font-semibold tracking-tight text-slate-100">Incidents</h1>
          <p className="mt-1 text-sm text-slate-400">
            Live threshold alerts, manual incidents, lifecycle transitions, and chronological timelines.
          </p>
        </div>

        <div className="flex items-center gap-2">
          <button
            type="button"
            onClick={() => void loadIncidents()}
            className="inline-flex items-center gap-1.5 rounded-md border border-border bg-surface px-3 py-1.5 text-xs font-medium text-slate-200 transition-colors hover:bg-panel"
          >
            <RefreshCw className="h-3.5 w-3.5" />
            Refresh
          </button>

          {canOperate && (
            <button
              type="button"
              onClick={() => {
                setCreateError(null);
                setCreateOpen(true);
              }}
              className="inline-flex items-center gap-1.5 rounded-md bg-blue-600 px-3 py-1.5 text-xs font-medium text-white transition-colors hover:bg-blue-500"
            >
              <Plus className="h-3.5 w-3.5" />
              Open incident
            </button>
          )}
        </div>
      </div>

      <div className="grid grid-cols-2 gap-3 lg:grid-cols-4">
        {kpis.map((item) => (
          <div
            key={item.label}
            className="rounded-lg border border-border bg-surface p-4 transition-colors duration-150 hover:border-slate-600"
          >
            <p className="text-xs font-medium text-slate-400">{item.label}</p>
            <p className="mt-2 font-mono text-2xl font-semibold tabular-nums text-slate-100">
              {loading ? "—" : item.value}
            </p>
            <p className="mt-1 text-[11px] text-slate-500">{item.note}</p>
          </div>
        ))}
      </div>

      <div className="flex flex-wrap items-center gap-2.5">
        <select
          aria-label="Filter by service"
          value={serviceFilter}
          onChange={(e) => setServiceFilter(e.target.value)}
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
          aria-label="Filter by status"
          value={statusFilter}
          onChange={(e) => setStatusFilter(e.target.value as IncidentStatus | "")}
          className="rounded-md border border-border bg-surface px-3 py-1.5 text-xs text-slate-200 focus:border-blue-500 focus:outline-none"
        >
          <option value="">All statuses</option>
          {STATUSES.map((st) => (
            <option key={st} value={st}>
              {STATUS_STYLES[st].label}
            </option>
          ))}
        </select>

        <select
          aria-label="Filter by severity"
          value={severityFilter}
          onChange={(e) => setSeverityFilter(e.target.value as Severity | "")}
          className="rounded-md border border-border bg-surface px-3 py-1.5 text-xs text-slate-200 focus:border-blue-500 focus:outline-none"
        >
          <option value="">All severities</option>
          {SEVERITIES.map((sev) => (
            <option key={sev} value={sev}>
              {sev}
            </option>
          ))}
        </select>
      </div>

      {error && (
        <div
          role="alert"
          className="rounded-md border border-red-900/60 bg-red-950/40 px-3 py-2 text-xs text-red-300"
        >
          {error}
        </div>
      )}

      <div className="overflow-hidden rounded-lg border border-border bg-surface">
        <table className="w-full text-left text-xs">
          <thead className="border-b border-border bg-panel/60 text-slate-400">
            <tr>
              <th className="px-4 py-2.5 font-medium">Severity</th>
              <th className="px-4 py-2.5 font-medium">Incident</th>
              <th className="px-4 py-2.5 font-medium">Service</th>
              <th className="px-4 py-2.5 font-medium">Status</th>
              <th className="px-4 py-2.5 font-medium">Started</th>
              <th className="px-4 py-2.5 font-medium text-right">Details</th>
            </tr>
          </thead>
          <tbody className="divide-y divide-border">
            {loading ? (
              <tr>
                <td colSpan={6} className="px-4 py-8 text-center text-slate-500">
                  Loading incidents...
                </td>
              </tr>
            ) : incidents.length === 0 ? (
              <tr>
                <td colSpan={6} className="px-4 py-10 text-center">
                  <AlertTriangle className="mx-auto h-5 w-5 text-slate-600" />
                  <p className="mt-2 text-xs font-medium text-slate-300">
                    No incidents match your current filters
                  </p>
                  <p className="mt-1 text-[11px] text-slate-500">
                    Alerts triggered by monitoring thresholds or opened manually will appear here in real time.
                  </p>
                </td>
              </tr>
            ) : (
              incidents.map((inc) => (
                <tr
                  key={inc.id}
                  onClick={() => void openDetailDrawer(inc.id)}
                  className="cursor-pointer transition-colors hover:bg-panel/40"
                >
                  <td className="px-4 py-2.5 whitespace-nowrap">
                    <span
                      className={`inline-block rounded border px-1.5 py-0.5 font-mono text-[10px] uppercase ${SEVERITY_STYLES[inc.severity]}`}
                    >
                      {inc.severity}
                    </span>
                  </td>
                  <td className="px-4 py-2.5 max-w-md">
                    <p className="truncate font-medium text-slate-100">{inc.title}</p>
                    <p className="truncate font-mono text-[11px] text-slate-500">
                      {inc.dedup_key ? inc.dedup_key : "manual"}
                    </p>
                  </td>
                  <td className="px-4 py-2.5 font-mono text-[11px] text-slate-300 whitespace-nowrap">
                    {serviceById.get(inc.service_id) ?? inc.service_id.slice(0, 8)}
                  </td>
                  <td className="px-4 py-2.5 whitespace-nowrap">
                    <IncidentStatusBadge status={inc.status} />
                  </td>
                  <td className="px-4 py-2.5 font-mono text-[11px] tabular-nums text-slate-400 whitespace-nowrap">
                    {new Date(inc.started_at).toLocaleString()}
                  </td>
                  <td className="px-4 py-2.5 text-right whitespace-nowrap">
                    <button
                      type="button"
                      onClick={(e) => {
                        e.stopPropagation();
                        void openDetailDrawer(inc.id);
                      }}
                      className="rounded border border-border bg-canvas px-2.5 py-1 text-[11px] font-medium text-slate-300 transition-colors hover:border-slate-500 hover:text-white"
                    >
                      Inspect
                    </button>
                  </td>
                </tr>
              ))
            )}
          </tbody>
        </table>
      </div>

      {(activeIncident || detailLoading) &&
        createPortal(
          <div className="fixed inset-0 z-40 flex justify-end bg-black/60 animate-backdrop-in">
            <div
              role="dialog"
              aria-modal="true"
              aria-label="Incident details"
              className="h-full w-full max-w-xl border-l border-border bg-surface p-6 overflow-y-auto animate-drawer-in flex flex-col justify-between gap-6"
            >
              <div className="space-y-5">
                <div className="flex items-start justify-between gap-3 border-b border-border pb-4">
                  <div className="min-w-0 space-y-2">
                    <div className="flex flex-wrap items-center gap-2">
                      {activeIncident && (
                        <>
                          <span
                            className={`rounded border px-1.5 py-0.5 font-mono text-[10px] uppercase ${SEVERITY_STYLES[activeIncident.severity]}`}
                          >
                            {activeIncident.severity}
                          </span>
                          <IncidentStatusBadge status={activeIncident.status} />
                        </>
                      )}
                    </div>
                    <h2 className="text-base font-semibold text-slate-100">
                      {activeIncident ? activeIncident.title : "Loading incident..."}
                    </h2>
                    {activeIncident && (
                      <p className="font-mono text-[11px] text-slate-400">
                        {serviceById.get(activeIncident.service_id) ??
                          activeIncident.service_id.slice(0, 8)}{" "}
                        · Started {new Date(activeIncident.started_at).toLocaleString()}
                        {activeIncident.resolved_at &&
                          ` · Resolved ${new Date(activeIncident.resolved_at).toLocaleString()}`}
                      </p>
                    )}
                    {activeIncident?.dedup_key && (
                      <p className="font-mono text-[11px] text-slate-500">
                        Dedup key: {activeIncident.dedup_key}
                      </p>
                    )}
                  </div>
                  <button
                    type="button"
                    aria-label="Close incident details"
                    onClick={() => {
                      setActiveIncident(null);
                      setDetailError(null);
                    }}
                    className="rounded p-1 text-slate-400 hover:bg-panel hover:text-slate-200"
                  >
                    <X className="h-4 w-4" />
                  </button>
                </div>

                {detailError && (
                  <div
                    role="alert"
                    className="rounded-md border border-red-900/60 bg-red-950/40 px-3 py-2 text-xs text-red-300"
                  >
                    {detailError}
                  </div>
                )}

                {detailLoading || !activeIncident ? (
                  <p className="text-xs text-slate-500">Loading timeline events...</p>
                ) : (
                  <>
                    <div className="rounded-md border border-border bg-canvas p-3.5 space-y-3">
                      <div className="flex items-center justify-between gap-2">
                        <span className="text-[11px] font-medium uppercase tracking-wider text-slate-400">
                          Workflow Actions
                        </span>
                        {canOperate && (
                          <label className="flex items-center gap-2 text-xs text-slate-400">
                            <span>Severity</span>
                            <select
                              aria-label="Update severity"
                              value={activeIncident.severity}
                              disabled={updatingStatus}
                              onChange={(e) =>
                                void handleSeverityChange(e.target.value as Severity)
                              }
                              className="rounded border border-border bg-surface px-2 py-1 font-mono text-[11px] text-slate-200 focus:border-blue-500 focus:outline-none"
                            >
                              {SEVERITIES.map((sev) => (
                                <option key={sev} value={sev}>
                                  {sev}
                                </option>
                              ))}
                            </select>
                          </label>
                        )}
                      </div>

                      {canOperate ? (
                        <div className="space-y-3">
                          <div className="flex flex-wrap gap-2">
                            {transitionActions.map(({ label, next }) => (
                              <button
                                key={next}
                                type="button"
                                disabled={updatingStatus}
                                onClick={() => void handleStatusTransition(next)}
                                className={`rounded-md px-3 py-1.5 text-xs font-medium transition-colors disabled:opacity-50 ${
                                  next === "resolved"
                                    ? "bg-blue-600 text-white hover:bg-blue-500"
                                    : "border border-border bg-panel text-slate-200 hover:border-slate-500 hover:text-white"
                                }`}
                              >
                                {label}
                              </button>
                            ))}
                            <button
                              type="button"
                              onClick={() => setResolutionFormOpen((prev) => !prev)}
                              className="rounded-md border border-border bg-surface px-3 py-1.5 text-xs font-medium text-slate-300 transition-colors hover:border-slate-500 hover:text-white"
                            >
                              {resolutionFormOpen ? "Cancel RCA" : "Record Confirmed RCA"}
                            </button>
                          </div>

                          {resolutionNotice && (
                            <p className="rounded border border-emerald-900/70 bg-emerald-950/40 px-2.5 py-1.5 text-[11px] text-emerald-300">
                              {resolutionNotice}
                            </p>
                          )}

                          {resolutionFormOpen && (
                            <form
                              onSubmit={handleRecordResolution}
                              className="space-y-2.5 border-t border-border pt-3"
                            >
                              <div>
                                <label
                                  htmlFor="rca-root-cause"
                                  className="block text-[11px] font-medium text-slate-300"
                                >
                                  Confirmed Root Cause
                                </label>
                                <input
                                  id="rca-root-cause"
                                  type="text"
                                  required
                                  minLength={5}
                                  value={resRootCause}
                                  onChange={(e) => setResRootCause(e.target.value)}
                                  placeholder="e.g., PostgreSQL connection pool exhausted at 20/20"
                                  className="mt-1 w-full rounded border border-border bg-surface px-2.5 py-1.5 text-xs text-slate-100 placeholder-slate-500 focus:border-blue-500 focus:outline-none"
                                />
                              </div>
                              <div>
                                <label
                                  htmlFor="rca-summary"
                                  className="block text-[11px] font-medium text-slate-300"
                                >
                                  Resolution Summary
                                </label>
                                <textarea
                                  id="rca-summary"
                                  rows={2}
                                  required
                                  minLength={5}
                                  value={resSummary}
                                  onChange={(e) => setResSummary(e.target.value)}
                                  placeholder="How was the incident resolved and verified?"
                                  className="mt-1 w-full rounded border border-border bg-surface px-2.5 py-1.5 text-xs text-slate-100 placeholder-slate-500 focus:border-blue-500 focus:outline-none"
                                />
                              </div>
                              <div>
                                <label
                                  htmlFor="rca-steps"
                                  className="block text-[11px] font-medium text-slate-300"
                                >
                                  Steps Taken (one per line, optional)
                                </label>
                                <textarea
                                  id="rca-steps"
                                  rows={2}
                                  value={resSteps}
                                  onChange={(e) => setResSteps(e.target.value)}
                                  placeholder="Scaled PgBouncer pool to 60&#10;Verified p95 latency recovered"
                                  className="mt-1 w-full rounded border border-border bg-surface px-2.5 py-1.5 text-xs text-slate-100 placeholder-slate-500 focus:border-blue-500 focus:outline-none"
                                />
                              </div>
                              <div className="flex justify-end">
                                <button
                                  type="submit"
                                  disabled={
                                    savingResolution ||
                                    resRootCause.trim().length < 5 ||
                                    resSummary.trim().length < 5
                                  }
                                  className="rounded-md bg-blue-600 px-3 py-1.5 text-xs font-medium text-white hover:bg-blue-500 disabled:opacity-50"
                                >
                                  {savingResolution ? "Embedding..." : "Save & Embed RCA"}
                                </button>
                              </div>
                            </form>
                          )}
                        </div>
                      ) : (
                        <p className="text-xs text-slate-500">
                          Read-only access — operator or admin role required to update incident state.
                        </p>
                      )}
                    </div>

                    <InvestigationPanel
                      reports={investigations}
                      loading={investigationsLoading}
                      running={runningInvestigation}
                      error={investigationError}
                      canOperate={canOperate}
                      onRunInvestigation={() => void handleRunInvestigation()}
                    />

                    <div className="space-y-3">
                      <div className="flex items-center justify-between">
                        <h3 className="text-xs font-semibold uppercase tracking-wider text-slate-400">
                          Timeline
                        </h3>
                        <span className="font-mono text-[11px] tabular-nums text-slate-500">
                          {activeIncident.events.length}{" "}
                          {activeIncident.events.length === 1 ? "event" : "events"}
                        </span>
                      </div>

                      <ol className="space-y-3 border-l border-border pl-4">
                        {activeIncident.events.map((ev) => {
                          const extra = visiblePayload(ev.payload);
                          return (
                            <li
                              key={ev.id}
                              className="rounded-md border border-border bg-canvas p-3 text-xs space-y-1.5"
                            >
                              <div className="flex items-center justify-between gap-2">
                                <span className="rounded border border-border bg-panel px-1.5 py-0.5 font-mono text-[10px] uppercase text-slate-300">
                                  {EVENT_LABELS[ev.event_type] ?? ev.event_type}
                                </span>
                                <span className="font-mono text-[11px] tabular-nums text-slate-500">
                                  {new Date(ev.created_at).toLocaleTimeString([], {
                                    hour: "2-digit",
                                    minute: "2-digit",
                                    second: "2-digit"
                                  })}
                                </span>
                              </div>
                              <p className="text-slate-200">{ev.description}</p>
                              {Object.keys(extra).length > 0 && (
                                <pre className="overflow-x-auto rounded bg-surface px-2 py-1.5 font-mono text-[11px] text-slate-400">
                                  {JSON.stringify(extra, null, 2)}
                                </pre>
                              )}
                            </li>
                          );
                        })}
                      </ol>
                    </div>

                    {canOperate && (
                      <form onSubmit={handleAddNote} className="space-y-2 border-t border-border pt-4">
                        <label
                          htmlFor="incident-note"
                          className="block text-xs font-medium text-slate-300"
                        >
                          Add timeline note
                        </label>
                        <textarea
                          id="incident-note"
                          rows={3}
                          value={noteText}
                          onChange={(e) => setNoteText(e.target.value)}
                          placeholder="Record observations, mitigation steps, or handoff context..."
                          className="w-full rounded-md border border-border bg-canvas px-3 py-2 text-xs text-slate-100 placeholder-slate-500 focus:border-blue-500 focus:outline-none"
                        />
                        <div className="flex justify-end">
                          <button
                            type="submit"
                            disabled={addingNote || !noteText.trim()}
                            className="inline-flex items-center gap-1.5 rounded-md bg-blue-600 px-3 py-1.5 text-xs font-medium text-white transition-colors hover:bg-blue-500 disabled:opacity-50"
                          >
                            <Send className="h-3 w-3" />
                            {addingNote ? "Posting..." : "Add note"}
                          </button>
                        </div>
                      </form>
                    )}
                  </>
                )}
              </div>
            </div>
          </div>,
          document.body
        )}

      {createOpen &&
        canOperate &&
        createPortal(
          <div className="fixed inset-0 z-40 flex justify-end bg-black/60 animate-backdrop-in">
            <div
              role="dialog"
              aria-modal="true"
              aria-label="Open incident"
              className="h-full w-full max-w-md border-l border-border bg-surface p-6 overflow-y-auto animate-drawer-in"
            >
              <div className="flex items-center justify-between border-b border-border pb-3">
                <h2 className="text-sm font-semibold text-slate-100">Open Incident</h2>
                <button
                  type="button"
                  aria-label="Close open incident drawer"
                  onClick={() => setCreateOpen(false)}
                  className="rounded p-1 text-slate-400 hover:bg-panel hover:text-slate-200"
                >
                  <X className="h-4 w-4" />
                </button>
              </div>

              {createError && (
                <div
                  role="alert"
                  className="mt-4 rounded-md border border-red-900/60 bg-red-950/40 px-3 py-2 text-xs text-red-300"
                >
                  {createError}
                </div>
              )}

              <form onSubmit={handleCreateIncident} className="mt-4 space-y-4">
                <div>
                  <label htmlFor="inc-service" className="block text-xs font-medium text-slate-300">
                    Service
                  </label>
                  <select
                    id="inc-service"
                    required
                    value={createServiceId}
                    onChange={(e) => setCreateServiceId(e.target.value)}
                    className="mt-1 w-full rounded-md border border-border bg-canvas px-3 py-2 text-xs text-slate-100 focus:border-blue-500 focus:outline-none"
                  >
                    <option value="" disabled>
                      Select a service...
                    </option>
                    {services.map((svc) => (
                      <option key={svc.id} value={svc.id}>
                        {svc.name} ({svc.environment})
                      </option>
                    ))}
                  </select>
                </div>

                <div>
                  <label htmlFor="inc-title" className="block text-xs font-medium text-slate-300">
                    Title
                  </label>
                  <input
                    id="inc-title"
                    type="text"
                    required
                    minLength={3}
                    maxLength={300}
                    value={createTitle}
                    onChange={(e) => setCreateTitle(e.target.value)}
                    placeholder="e.g., Elevated checkout latency in payment-service"
                    className="mt-1 w-full rounded-md border border-border bg-canvas px-3 py-2 text-xs text-slate-100 placeholder-slate-500 focus:border-blue-500 focus:outline-none"
                  />
                </div>

                <div>
                  <label htmlFor="inc-severity" className="block text-xs font-medium text-slate-300">
                    Severity
                  </label>
                  <select
                    id="inc-severity"
                    value={createSeverity}
                    onChange={(e) => setCreateSeverity(e.target.value as Severity)}
                    className="mt-1 w-full rounded-md border border-border bg-canvas px-3 py-2 text-xs text-slate-100 focus:border-blue-500 focus:outline-none"
                  >
                    {SEVERITIES.map((sev) => (
                      <option key={sev} value={sev}>
                        {sev}
                      </option>
                    ))}
                  </select>
                </div>

                <div>
                  <label htmlFor="inc-desc" className="block text-xs font-medium text-slate-300">
                    Initial context (optional)
                  </label>
                  <textarea
                    id="inc-desc"
                    rows={3}
                    value={createDescription}
                    onChange={(e) => setCreateDescription(e.target.value)}
                    placeholder="Observed symptoms, affected endpoints, or customer impact..."
                    className="mt-1 w-full rounded-md border border-border bg-canvas px-3 py-2 text-xs text-slate-100 placeholder-slate-500 focus:border-blue-500 focus:outline-none"
                  />
                </div>

                <div className="flex justify-end gap-2 pt-2">
                  <button
                    type="button"
                    onClick={() => setCreateOpen(false)}
                    className="rounded-md border border-border bg-panel px-3 py-1.5 text-xs font-medium text-slate-300 hover:text-white"
                  >
                    Cancel
                  </button>
                  <button
                    type="submit"
                    disabled={creating || !createServiceId || createTitle.trim().length < 3}
                    className="rounded-md bg-blue-600 px-3 py-1.5 text-xs font-medium text-white transition-colors hover:bg-blue-500 disabled:opacity-50"
                  >
                    {creating ? "Opening..." : "Open incident"}
                  </button>
                </div>
              </form>
            </div>
          </div>,
          document.body
        )}
    </div>
  );
}
