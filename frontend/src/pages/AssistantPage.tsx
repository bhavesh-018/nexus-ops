import { useEffect, useState, type FormEvent } from "react";
import { AlertCircle, CheckCircle2, ChevronDown, ChevronRight, Send, TerminalSquare } from "lucide-react";

import { askAssistant } from "../api/ai";
import { ApiError } from "../api/client";
import { listIncidents } from "../api/incidents";
import { listServices } from "../api/services";
import { useAuth } from "../hooks/useAuth";
import type { AssistantAskResponse, Incident, Service } from "../types/api";

const STARTER_PROMPTS = [
  "Which services currently have active incidents or threshold breaches?",
  "Summarize recent error logs and probable failure causes.",
  "Are there any database connection pool or latency issues right now?"
];

export function AssistantPage() {
  const { loading: authLoading } = useAuth();
  const [services, setServices] = useState<Service[]>([]);
  const [incidents, setIncidents] = useState<Incident[]>([]);
  const [serviceId, setServiceId] = useState("");
  const [incidentId, setIncidentId] = useState("");
  const [question, setQuestion] = useState("");
  const [asking, setAsking] = useState(false);
  const [error, setError] = useState<string | null>(null);
  const [history, setHistory] = useState<AssistantAskResponse[]>([]);
  const [openCitations, setOpenCitations] = useState<Record<string, boolean>>({});

  useEffect(() => {
    if (authLoading) return;
    let cancelled = false;
    void Promise.all([listServices(), listIncidents({ limit: 30 })])
      .then(([svcList, incList]) => {
        if (!cancelled) {
          setServices(svcList);
          setIncidents(incList);
        }
      })
      .catch(() => {
        // user can still ask workspace-wide questions
      });
    return () => {
      cancelled = true;
    };
  }, [authLoading]);

  async function submitQuestion(text: string) {
    const trimmed = text.trim();
    if (trimmed.length < 3 || asking) return;
    setAsking(true);
    setError(null);
    try {
      const response = await askAssistant({
        question: trimmed,
        service_id: serviceId || null,
        incident_id: incidentId || null
      });
      setHistory((prev) => [...prev, response]);
      setQuestion("");
    } catch (err) {
      setError(err instanceof ApiError ? err.message : "Failed to query operations assistant");
    } finally {
      setAsking(false);
    }
  }

  function handleSubmit(e: FormEvent) {
    e.preventDefault();
    void submitQuestion(question);
  }

  function toggleCitation(key: string) {
    setOpenCitations((prev) => ({ ...prev, [key]: !prev[key] }));
  }

  return (
    <div className="space-y-5 animate-fade-up">
      <div className="flex flex-wrap items-end justify-between gap-4">
        <div>
          <h1 className="text-lg font-semibold tracking-[-0.015em] text-slate-100">
            Operations Assistant
          </h1>
          <p className="mt-0.5 text-xs text-slate-400">
            Query live service health, metrics, logs, distributed traces, and incident history with source citations.
          </p>
        </div>
      </div>

      <div className="flex flex-wrap items-center gap-2.5">
        <select
          aria-label="Scope to service"
          value={serviceId}
          onChange={(e) => setServiceId(e.target.value)}
          className="rounded-md border border-border bg-surface px-3 py-1.5 text-xs text-slate-200 focus:border-blue-500 focus:outline-none"
        >
          <option value="">All services (workspace-wide)</option>
          {services.map((svc) => (
            <option key={svc.id} value={svc.id}>
              {svc.name} ({svc.environment})
            </option>
          ))}
        </select>

        <select
          aria-label="Scope to incident"
          value={incidentId}
          onChange={(e) => setIncidentId(e.target.value)}
          className="max-w-sm rounded-md border border-border bg-surface px-3 py-1.5 text-xs text-slate-200 focus:border-blue-500 focus:outline-none"
        >
          <option value="">No specific incident</option>
          {incidents.map((inc) => (
            <option key={inc.id} value={inc.id}>
              [{inc.severity}] {inc.title}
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

      <div className="rounded-lg border border-border bg-surface p-5 space-y-5">
        {history.length === 0 ? (
          <div className="py-6 text-center space-y-4">
            <div className="mx-auto flex h-8 w-8 items-center justify-center rounded-md border border-border bg-panel text-slate-300">
              <TerminalSquare className="h-4 w-4" />
            </div>
            <div className="space-y-1">
              <p className="text-sm font-medium text-slate-200">
                Evidence-grounded operations Q&amp;A
              </p>
              <p className="text-xs text-slate-500">
                Every response cites the exact read-only platform tools queried for your organization.
              </p>
            </div>

            <div className="flex flex-wrap justify-center gap-2 pt-1">
              {STARTER_PROMPTS.map((prompt) => (
                <button
                  key={prompt}
                  type="button"
                  disabled={asking}
                  onClick={() => void submitQuestion(prompt)}
                  className="rounded-md border border-border bg-canvas px-3 py-1.5 text-xs text-slate-300 transition-colors hover:border-slate-500 hover:text-white disabled:opacity-50"
                >
                  {prompt}
                </button>
              ))}
            </div>
          </div>
        ) : (
          <div className="space-y-5">
            {history.map((turn, turnIdx) => (
              <div key={`${turn.question}-${turnIdx}`} className="space-y-3 border-b border-border pb-5 last:border-b-0 last:pb-0">
                <div className="flex justify-end">
                  <div className="max-w-2xl rounded-lg border border-border bg-panel px-3.5 py-2 text-xs text-slate-100">
                    {turn.question}
                  </div>
                </div>

                <div className="rounded-lg border border-border bg-canvas p-4 space-y-3">
                  <div className="flex flex-wrap items-center justify-between gap-2">
                    <div className="flex items-center gap-2">
                      <TerminalSquare className="h-3.5 w-3.5 text-slate-400" />
                      <span className="text-xs font-medium text-slate-200">Operations Console</span>
                      {turn.evidence_backed ? (
                        <span className="inline-flex items-center gap-1 rounded border border-emerald-900/70 bg-emerald-950/40 px-1.5 py-0.5 text-[10px] font-medium text-emerald-300">
                          <CheckCircle2 className="h-2.5 w-2.5" />
                          Evidence-backed
                        </span>
                      ) : (
                        <span className="inline-flex items-center gap-1 rounded border border-amber-900/70 bg-amber-950/40 px-1.5 py-0.5 text-[10px] font-medium text-amber-300">
                          <AlertCircle className="h-2.5 w-2.5" />
                          Limited telemetry
                        </span>
                      )}
                    </div>
                    <span className="rounded border border-border bg-surface px-1.5 py-0.5 font-mono text-[10px] text-slate-400">
                      {turn.llm_provider}
                    </span>
                  </div>

                  <p className="text-xs leading-relaxed text-slate-200">{turn.answer}</p>

                  {turn.citations.length > 0 && (
                    <div className="space-y-1.5 pt-1">
                      <p className="text-[10px] font-medium uppercase tracking-wider text-slate-500">
                        Tool Citations ({turn.citations.length})
                      </p>
                      <div className="space-y-1.5">
                        {turn.citations.map((cit, citIdx) => {
                          const key = `${turnIdx}-${citIdx}`;
                          const hasDetails = Object.keys(cit.details).length > 0;
                          const isOpen = Boolean(openCitations[key]);
                          return (
                            <div
                              key={key}
                              className="rounded border border-border bg-surface px-2.5 py-2 text-xs space-y-1"
                            >
                              <div className="flex items-center justify-between gap-2">
                                <div className="min-w-0 flex items-center gap-2">
                                  <span className="shrink-0 font-mono text-[11px] text-blue-400">
                                    {cit.tool}
                                  </span>
                                  <span className="truncate text-slate-300">{cit.summary}</span>
                                </div>
                                {hasDetails && (
                                  <button
                                    type="button"
                                    onClick={() => toggleCitation(key)}
                                    className="shrink-0 inline-flex items-center gap-0.5 text-[11px] text-slate-400 hover:text-slate-200"
                                  >
                                    {isOpen ? (
                                      <ChevronDown className="h-3 w-3" />
                                    ) : (
                                      <ChevronRight className="h-3 w-3" />
                                    )}
                                    Data
                                  </button>
                                )}
                              </div>
                              {hasDetails && isOpen && (
                                <pre className="overflow-x-auto rounded bg-canvas px-2 py-1.5 font-mono text-[11px] text-slate-400">
                                  {JSON.stringify(cit.details, null, 2)}
                                </pre>
                              )}
                            </div>
                          );
                        })}
                      </div>
                    </div>
                  )}

                  {turn.suggested_followups.length > 0 && (
                    <div className="flex flex-wrap gap-1.5 pt-1">
                      {turn.suggested_followups.map((follow) => (
                        <button
                          key={follow}
                          type="button"
                          disabled={asking}
                          onClick={() => void submitQuestion(follow)}
                          className="rounded border border-border bg-surface px-2 py-1 text-[11px] text-slate-400 transition-colors hover:border-slate-500 hover:text-slate-200 disabled:opacity-50"
                        >
                          {follow}
                        </button>
                      ))}
                    </div>
                  )}
                </div>
              </div>
            ))}
          </div>
        )}

        <form onSubmit={handleSubmit} className="flex gap-2 border-t border-border pt-4">
          <input
            type="text"
            aria-label="Ask operations question"
            value={question}
            onChange={(e) => setQuestion(e.target.value)}
            placeholder="Ask about service health, active incidents, error logs, or latency spikes..."
            className="flex-1 rounded-md border border-border bg-canvas px-3 py-2 text-xs text-slate-100 placeholder-slate-500 focus:border-blue-500 focus:outline-none"
          />
          <button
            type="submit"
            disabled={asking || question.trim().length < 3}
            className="inline-flex items-center gap-1.5 rounded-md bg-blue-600 px-3.5 py-2 text-xs font-medium text-white transition-colors hover:bg-blue-500 disabled:opacity-50"
          >
            <Send className="h-3.5 w-3.5" />
            {asking ? "Querying..." : "Ask"}
          </button>
        </form>
      </div>
    </div>
  );
}
