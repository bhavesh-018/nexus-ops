import { useState } from "react";
import { AlertCircle, CheckCircle2, ChevronDown, ChevronRight, ShieldAlert, Sparkles } from "lucide-react";

import type { InvestigationReport } from "../types/api";

interface InvestigationPanelProps {
  reports: InvestigationReport[];
  loading: boolean;
  running: boolean;
  error: string | null;
  canOperate: boolean;
  onRunInvestigation: () => void;
}

export function InvestigationPanel({
  reports,
  loading,
  running,
  error,
  canOperate,
  onRunInvestigation
}: InvestigationPanelProps) {
  const [selectedIndex, setSelectedIndex] = useState(0);
  const [expandedObs, setExpandedObs] = useState<Record<string, boolean>>({});

  const safeIndex = selectedIndex < reports.length ? selectedIndex : 0;
  const report = reports[safeIndex] ?? null;

  function toggleEvidence(obsId: string) {
    setExpandedObs((prev) => ({ ...prev, [obsId]: !prev[obsId] }));
  }

  return (
    <section
      aria-label="AI Investigation"
      className="rounded-md border border-border bg-canvas p-4 space-y-4"
    >
      <div className="flex flex-wrap items-center justify-between gap-2">
        <div className="flex items-center gap-2">
          <Sparkles className="h-3.5 w-3.5 text-blue-400" />
          <h3 className="text-xs font-semibold uppercase tracking-wider text-slate-300">
            AI Root-Cause Investigation
          </h3>
        </div>

        <div className="flex items-center gap-2">
          {reports.length > 1 && (
            <select
              aria-label="Select investigation run"
              value={safeIndex}
              onChange={(e) => setSelectedIndex(Number(e.target.value))}
              className="rounded border border-border bg-surface px-2 py-1 font-mono text-[11px] text-slate-300 focus:border-blue-500 focus:outline-none"
            >
              {reports.map((rep, idx) => (
                <option key={rep.id} value={idx}>
                  Run #{reports.length - idx} · {new Date(rep.created_at).toLocaleTimeString()}
                </option>
              ))}
            </select>
          )}

          {canOperate && (
            <button
              type="button"
              disabled={running}
              onClick={onRunInvestigation}
              className="inline-flex items-center gap-1.5 rounded-md bg-blue-600 px-2.5 py-1.5 text-xs font-medium text-white transition-colors hover:bg-blue-500 disabled:opacity-50"
            >
              <Sparkles className="h-3 w-3" />
              {running ? "Investigating..." : report ? "Re-run AI Investigation" : "Run AI Investigation"}
            </button>
          )}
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

      {loading ? (
        <p className="text-xs text-slate-500">Loading AI investigation reports...</p>
      ) : !report ? (
        <div className="rounded border border-dashed border-border bg-surface/50 px-3.5 py-5 text-center space-y-1">
          <p className="text-xs font-medium text-slate-300">No AI investigation run yet</p>
          <p className="text-[11px] text-slate-500">
            {canOperate
              ? "Run the LangGraph agent to inspect live health, metrics, logs, traces, and history."
              : "An operator or admin can trigger an AI root-cause investigation for this incident."}
          </p>
        </div>
      ) : (
        <div className="space-y-4">
          <div className="flex flex-wrap items-center justify-between gap-2">
            {report.evidence_verified ? (
              <span className="inline-flex items-center gap-1.5 rounded border border-emerald-900/70 bg-emerald-950/40 px-2 py-0.5 text-[11px] font-medium text-emerald-300">
                <CheckCircle2 className="h-3 w-3" />
                Verified by tool evidence
              </span>
            ) : (
              <span className="inline-flex items-center gap-1.5 rounded border border-amber-900/70 bg-amber-950/40 px-2 py-0.5 text-[11px] font-medium text-amber-300">
                <AlertCircle className="h-3 w-3" />
                Unconfirmed hypothesis
              </span>
            )}

            <div className="flex flex-wrap items-center gap-3 font-mono text-[11px] text-slate-400">
              <span>
                Confidence:{" "}
                <strong className="tabular-nums text-slate-200">
                  {Math.round(report.confidence_score * 100)}%
                </strong>
              </span>
              <span>
                Tools: <strong className="tabular-nums text-slate-200">{report.tool_calls_count}</strong>
              </span>
              {report.reflection_retries > 0 && (
                <span>
                  Retries: <strong className="tabular-nums text-slate-200">{report.reflection_retries}</strong>
                </span>
              )}
              <span className="rounded border border-border bg-surface px-1.5 py-0.5 text-[10px] text-slate-400">
                {report.llm_provider}
              </span>
            </div>
          </div>

          <div className="h-1.5 w-full overflow-hidden rounded-full bg-panel">
            <div
              className={`h-full transition-all duration-300 ${
                report.evidence_verified ? "bg-emerald-500" : "bg-amber-500"
              }`}
              style={{ width: `${Math.max(4, Math.round(report.confidence_score * 100))}%` }}
            />
          </div>

          <div className="rounded-md border border-border bg-surface p-3 space-y-1.5">
            <p className="text-[11px] font-medium uppercase tracking-wider text-slate-400">
              Probable Root Cause
            </p>
            <p className="text-xs leading-relaxed text-slate-100">{report.probable_root_cause}</p>
            <p className="text-[11px] text-slate-400">{report.summary}</p>
          </div>

          <div className="space-y-2">
            <div className="flex items-center justify-between">
              <p className="text-[11px] font-medium uppercase tracking-wider text-slate-400">
                Supporting Evidence
              </p>
              <span className="font-mono text-[11px] tabular-nums text-slate-500">
                {report.supporting_evidence.length} citation(s)
              </span>
            </div>

            {report.supporting_evidence.length === 0 ? (
              <p className="text-xs text-slate-500">
                No corroborating runtime telemetry observations were cited.
              </p>
            ) : (
              <ul className="space-y-2">
                {report.supporting_evidence.map((ev, idx) => {
                  const key = `${ev.observation_id}-${idx}`;
                  const hasDetails = ev.details && Object.keys(ev.details).length > 0;
                  const isOpen = Boolean(expandedObs[key]);
                  return (
                    <li
                      key={key}
                      className="rounded-md border border-border bg-surface p-2.5 text-xs space-y-1.5"
                    >
                      <div className="flex items-center justify-between gap-2">
                        <div className="flex items-center gap-1.5">
                          <span className="rounded border border-border bg-canvas px-1.5 py-0.5 font-mono text-[10px] text-blue-300">
                            {ev.observation_id}
                          </span>
                          <span className="font-mono text-[11px] text-slate-300">{ev.tool}</span>
                        </div>
                        {hasDetails && (
                          <button
                            type="button"
                            onClick={() => toggleEvidence(key)}
                            className="inline-flex items-center gap-0.5 text-[11px] text-slate-400 hover:text-slate-200"
                          >
                            {isOpen ? (
                              <ChevronDown className="h-3 w-3" />
                            ) : (
                              <ChevronRight className="h-3 w-3" />
                            )}
                            Details
                          </button>
                        )}
                      </div>
                      <p className="text-slate-200">{ev.finding}</p>
                      {hasDetails && isOpen && (
                        <pre className="overflow-x-auto rounded bg-canvas px-2 py-1.5 font-mono text-[11px] text-slate-400">
                          {JSON.stringify(ev.details, null, 2)}
                        </pre>
                      )}
                    </li>
                  );
                })}
              </ul>
            )}
          </div>

          {report.recommended_actions.length > 0 && (
            <div className="space-y-2">
              <p className="text-[11px] font-medium uppercase tracking-wider text-slate-400">
                Recommended Actions
              </p>
              <ul className="space-y-2">
                {report.recommended_actions.map((act, idx) => (
                  <li
                    key={`${act.title}-${idx}`}
                    className="rounded-md border border-border bg-surface p-2.5 text-xs space-y-1"
                  >
                    <div className="flex items-center justify-between gap-2">
                      <p className="font-medium text-slate-100">{act.title}</p>
                      <span className="shrink-0 inline-flex items-center gap-1 rounded border border-border bg-canvas px-1.5 py-0.5 font-mono text-[10px] text-slate-300">
                        <ShieldAlert className="h-2.5 w-2.5 text-amber-400" />
                        Approval required
                      </span>
                    </div>
                    <p className="text-[11px] text-slate-400">{act.reason}</p>
                  </li>
                ))}
              </ul>
            </div>
          )}
        </div>
      )}
    </section>
  );
}
