import { useCallback, useEffect, useState, type FormEvent } from "react";
import { createPortal } from "react-dom";
import { BookOpen, History, Plus, Search, Trash2, X } from "lucide-react";

import { ApiError } from "../api/client";
import {
  createKnowledgeDocument,
  deleteKnowledgeDocument,
  searchHistoricalIncidents,
  searchKnowledgeDocuments
} from "../api/knowledge";
import { useAuth } from "../hooks/useAuth";
import type {
  IncidentResolution,
  KnowledgeDocType,
  KnowledgeDocument
} from "../types/api";

type TabKey = "incidents" | "knowledge";
const DOC_TYPES: KnowledgeDocType[] = ["runbook", "architecture", "postmortem"];

export function HistoryKnowledgePage() {
  const { user, loading: authLoading } = useAuth();
  const canOperate = user?.role === "operator" || user?.role === "admin";

  const [tab, setTab] = useState<TabKey>("incidents");
  const [queryInput, setQueryInput] = useState("");
  const [activeQuery, setActiveQuery] = useState("");
  const [docTypeFilter, setDocTypeFilter] = useState<KnowledgeDocType | "">("");

  const [resolutions, setResolutions] = useState<IncidentResolution[]>([]);
  const [documents, setDocuments] = useState<KnowledgeDocument[]>([]);
  const [loading, setLoading] = useState(true);
  const [error, setError] = useState<string | null>(null);

  // Portaled Add Knowledge Document drawer
  const [drawerOpen, setDrawerOpen] = useState(false);
  const [docTitle, setDocTitle] = useState("");
  const [docType, setDocType] = useState<KnowledgeDocType>("runbook");
  const [docContent, setDocContent] = useState("");
  const [saving, setSaving] = useState(false);
  const [drawerError, setDrawerError] = useState<string | null>(null);

  const loadData = useCallback(async () => {
    if (authLoading) return;
    setLoading(true);
    setError(null);
    try {
      const [hist, docs] = await Promise.all([
        searchHistoricalIncidents({ q: activeQuery || undefined, limit: 30 }),
        searchKnowledgeDocuments({
          q: activeQuery || undefined,
          doc_type: docTypeFilter || undefined,
          limit: 30
        })
      ]);
      setResolutions(hist);
      setDocuments(docs);
    } catch (err) {
      setError(err instanceof ApiError ? err.message : "Failed to load historical knowledge");
    } finally {
      setLoading(false);
    }
  }, [authLoading, activeQuery, docTypeFilter]);

  useEffect(() => {
    void loadData();
  }, [loadData]);

  function handleSearch(e: FormEvent) {
    e.preventDefault();
    setActiveQuery(queryInput.trim());
  }

  function clearSearch() {
    setQueryInput("");
    setActiveQuery("");
  }

  async function handleCreateDoc(e: FormEvent) {
    e.preventDefault();
    if (!canOperate || docTitle.trim().length < 3 || docContent.trim().length < 10) return;
    setSaving(true);
    setDrawerError(null);
    try {
      await createKnowledgeDocument({
        title: docTitle.trim(),
        doc_type: docType,
        content: docContent.trim()
      });
      setDrawerOpen(false);
      setDocTitle("");
      setDocType("runbook");
      setDocContent("");
      setTab("knowledge");
      await loadData();
    } catch (err) {
      setDrawerError(err instanceof ApiError ? err.message : "Failed to save knowledge document");
    } finally {
      setSaving(false);
    }
  }

  async function handleDeleteDoc(docId: string) {
    if (!canOperate) return;
    if (!window.confirm("Delete this knowledge document from pgvector?")) return;
    try {
      await deleteKnowledgeDocument(docId);
      await loadData();
    } catch (err) {
      setError(err instanceof ApiError ? err.message : "Failed to delete document");
    }
  }

  return (
    <div className="space-y-5 animate-fade-up">
      <div className="flex flex-wrap items-end justify-between gap-4">
        <div>
          <h1 className="text-xl font-semibold tracking-tight text-slate-100">
            Historical Intelligence &amp; Runbooks
          </h1>
          <p className="mt-1 text-sm text-slate-400">
            Semantic <code className="font-mono text-slate-300">pgvector</code> search across confirmed incident RCAs, postmortems, and operational runbooks.
          </p>
        </div>

        {canOperate && (
          <button
            type="button"
            onClick={() => {
              setDrawerError(null);
              setDrawerOpen(true);
            }}
            className="inline-flex items-center gap-1.5 rounded-md bg-blue-600 px-3 py-1.5 text-xs font-medium text-white transition-colors hover:bg-blue-500"
          >
            <Plus className="h-3.5 w-3.5" />
            Add document
          </button>
        )}
      </div>

      <form onSubmit={handleSearch} className="flex flex-wrap items-center gap-2">
        <div className="relative flex-1 min-w-[260px]">
          <Search className="pointer-events-none absolute left-3 top-2.5 h-3.5 w-3.5 text-slate-500" />
          <input
            type="search"
            aria-label="Semantic search query"
            value={queryInput}
            onChange={(e) => setQueryInput(e.target.value)}
            placeholder="Semantic search (e.g., postgres connection pool exhausted, 504 upstream timeout)..."
            className="w-full rounded-md border border-border bg-surface pl-8 pr-3 py-2 text-xs text-slate-100 placeholder-slate-500 focus:border-blue-500 focus:outline-none"
          />
        </div>
        <button
          type="submit"
          className="rounded-md border border-border bg-panel px-3.5 py-2 text-xs font-medium text-slate-200 transition-colors hover:border-slate-500 hover:text-white"
        >
          Search vectors
        </button>
        {activeQuery && (
          <button
            type="button"
            onClick={clearSearch}
            className="rounded-md border border-border bg-canvas px-2.5 py-2 text-xs text-slate-400 hover:text-slate-200"
          >
            Clear
          </button>
        )}
      </form>

      <div className="flex flex-wrap items-center justify-between gap-3 border-b border-border pb-3">
        <div role="tablist" aria-label="Knowledge views" className="flex items-center gap-1.5">
          <button
            type="button"
            role="tab"
            aria-selected={tab === "incidents"}
            onClick={() => setTab("incidents")}
            className={`inline-flex items-center gap-1.5 rounded-md px-3 py-1.5 text-xs font-medium transition-colors ${
              tab === "incidents"
                ? "border border-border bg-panel text-slate-100"
                : "border border-transparent text-slate-400 hover:text-slate-200"
            }`}
          >
            <History className="h-3.5 w-3.5" />
            Confirmed Resolutions
            <span className="font-mono text-[11px] tabular-nums text-slate-400">
              ({resolutions.length})
            </span>
          </button>

          <button
            type="button"
            role="tab"
            aria-selected={tab === "knowledge"}
            onClick={() => setTab("knowledge")}
            className={`inline-flex items-center gap-1.5 rounded-md px-3 py-1.5 text-xs font-medium transition-colors ${
              tab === "knowledge"
                ? "border border-border bg-panel text-slate-100"
                : "border border-transparent text-slate-400 hover:text-slate-200"
            }`}
          >
            <BookOpen className="h-3.5 w-3.5" />
            Runbooks &amp; Docs
            <span className="font-mono text-[11px] tabular-nums text-slate-400">
              ({documents.length})
            </span>
          </button>
        </div>

        {tab === "knowledge" && (
          <select
            aria-label="Filter by document type"
            value={docTypeFilter}
            onChange={(e) => setDocTypeFilter(e.target.value as KnowledgeDocType | "")}
            className="rounded-md border border-border bg-surface px-2.5 py-1.5 text-xs text-slate-200 focus:border-blue-500 focus:outline-none"
          >
            <option value="">All types</option>
            {DOC_TYPES.map((t) => (
              <option key={t} value={t}>
                {t}
              </option>
            ))}
          </select>
        )}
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
        <div className="rounded-lg border border-border bg-surface px-4 py-10 text-center text-xs text-slate-500">
          Searching embedded knowledge...
        </div>
      ) : tab === "incidents" ? (
        resolutions.length === 0 ? (
          <div className="rounded-lg border border-border bg-surface px-4 py-10 text-center space-y-1.5">
            <History className="mx-auto h-5 w-5 text-slate-600" />
            <p className="text-xs font-medium text-slate-300">No confirmed incident resolutions yet</p>
            <p className="text-[11px] text-slate-500">
              Open any incident in Incidents and record a confirmed RCA to embed it into pgvector for future investigations.
            </p>
          </div>
        ) : (
          <div className="space-y-3">
            {resolutions.map((res) => (
              <article
                key={res.id}
                className="rounded-lg border border-border bg-surface p-4 space-y-3"
              >
                <div className="flex flex-wrap items-start justify-between gap-2">
                  <div className="min-w-0 space-y-0.5">
                    <h2 className="text-sm font-semibold text-slate-100">
                      {res.incident_title ?? "Resolved Incident"}
                    </h2>
                    <p className="font-mono text-[11px] text-slate-500">
                      {res.service_name ?? "unknown service"}
                      {res.severity ? ` · ${res.severity}` : ""} · Recorded{" "}
                      {new Date(res.created_at).toLocaleString()}
                    </p>
                  </div>
                  {res.similarity_score !== null && (
                    <span className="shrink-0 rounded border border-blue-900/70 bg-blue-950/40 px-2 py-0.5 font-mono text-[11px] tabular-nums text-blue-300">
                      {Math.round(res.similarity_score * 100)}% match
                    </span>
                  )}
                </div>

                <div className="grid grid-cols-1 gap-3 md:grid-cols-2">
                  <div className="rounded-md border border-border bg-canvas p-3 space-y-1">
                    <p className="text-[10px] font-medium uppercase tracking-wider text-slate-500">
                      Confirmed Root Cause
                    </p>
                    <p className="text-xs text-slate-200">{res.root_cause_confirmed}</p>
                  </div>
                  <div className="rounded-md border border-border bg-canvas p-3 space-y-1">
                    <p className="text-[10px] font-medium uppercase tracking-wider text-slate-500">
                      Resolution Summary
                    </p>
                    <p className="text-xs text-slate-200">{res.resolution_summary}</p>
                  </div>
                </div>

                {res.steps_taken.length > 0 && (
                  <div className="space-y-1">
                    <p className="text-[10px] font-medium uppercase tracking-wider text-slate-500">
                      Steps Taken
                    </p>
                    <ol className="list-decimal list-inside space-y-0.5 text-xs text-slate-300">
                      {res.steps_taken.map((step, idx) => (
                        <li key={`${res.id}-step-${idx}`}>{step}</li>
                      ))}
                    </ol>
                  </div>
                )}
              </article>
            ))}
          </div>
        )
      ) : documents.length === 0 ? (
        <div className="rounded-lg border border-border bg-surface px-4 py-10 text-center space-y-1.5">
          <BookOpen className="mx-auto h-5 w-5 text-slate-600" />
          <p className="text-xs font-medium text-slate-300">No knowledge documents stored yet</p>
          <p className="text-[11px] text-slate-500">
            Add operational runbooks, architecture notes, or postmortems so the AI agent retrieves them via pgvector.
          </p>
        </div>
      ) : (
        <div className="space-y-3">
          {documents.map((doc) => (
            <article
              key={doc.id}
              className="rounded-lg border border-border bg-surface p-4 space-y-2.5"
            >
              <div className="flex items-start justify-between gap-3">
                <div className="min-w-0 space-y-1">
                  <div className="flex flex-wrap items-center gap-2">
                    <span className="rounded border border-border bg-panel px-1.5 py-0.5 font-mono text-[10px] uppercase text-slate-300">
                      {doc.doc_type}
                    </span>
                    <h2 className="text-sm font-semibold text-slate-100">{doc.title}</h2>
                  </div>
                  <p className="font-mono text-[11px] text-slate-500">
                    Added {new Date(doc.created_at).toLocaleString()}
                  </p>
                </div>

                <div className="flex items-center gap-2 shrink-0">
                  {doc.similarity_score !== null && (
                    <span className="rounded border border-blue-900/70 bg-blue-950/40 px-2 py-0.5 font-mono text-[11px] tabular-nums text-blue-300">
                      {Math.round(doc.similarity_score * 100)}% match
                    </span>
                  )}
                  {canOperate && (
                    <button
                      type="button"
                      aria-label={`Delete ${doc.title}`}
                      onClick={() => void handleDeleteDoc(doc.id)}
                      className="rounded p-1 text-slate-500 hover:bg-panel hover:text-rose-300"
                    >
                      <Trash2 className="h-3.5 w-3.5" />
                    </button>
                  )}
                </div>
              </div>
              <p className="whitespace-pre-wrap text-xs leading-relaxed text-slate-300">
                {doc.content}
              </p>
            </article>
          ))}
        </div>
      )}

      {drawerOpen &&
        canOperate &&
        createPortal(
          <div className="fixed inset-0 z-40 flex justify-end bg-black/60 animate-backdrop-in">
            <div
              role="dialog"
              aria-modal="true"
              aria-label="Add knowledge document"
              className="h-full w-full max-w-md overflow-y-auto border-l border-border bg-surface p-6 animate-drawer-in"
            >
              <div className="flex items-center justify-between border-b border-border pb-3">
                <h2 className="text-sm font-semibold text-slate-100">Add Knowledge Document</h2>
                <button
                  type="button"
                  aria-label="Close knowledge drawer"
                  onClick={() => setDrawerOpen(false)}
                  className="rounded p-1 text-slate-400 hover:bg-panel hover:text-slate-200"
                >
                  <X className="h-4 w-4" />
                </button>
              </div>

              {drawerError && (
                <div
                  role="alert"
                  className="mt-4 rounded-md border border-red-900/60 bg-red-950/40 px-3 py-2 text-xs text-red-300"
                >
                  {drawerError}
                </div>
              )}

              <form onSubmit={handleCreateDoc} className="mt-4 space-y-4">
                <div>
                  <label htmlFor="doc-title" className="block text-xs font-medium text-slate-300">
                    Title
                  </label>
                  <input
                    id="doc-title"
                    type="text"
                    required
                    minLength={3}
                    maxLength={250}
                    value={docTitle}
                    onChange={(e) => setDocTitle(e.target.value)}
                    placeholder="e.g., Payment DB Connection Pool Runbook"
                    className="mt-1 w-full rounded-md border border-border bg-canvas px-3 py-2 text-xs text-slate-100 placeholder-slate-500 focus:border-blue-500 focus:outline-none"
                  />
                </div>

                <div>
                  <label htmlFor="doc-type" className="block text-xs font-medium text-slate-300">
                    Document type
                  </label>
                  <select
                    id="doc-type"
                    value={docType}
                    onChange={(e) => setDocType(e.target.value as KnowledgeDocType)}
                    className="mt-1 w-full rounded-md border border-border bg-canvas px-3 py-2 text-xs text-slate-100 focus:border-blue-500 focus:outline-none"
                  >
                    {DOC_TYPES.map((t) => (
                      <option key={t} value={t}>
                        {t}
                      </option>
                    ))}
                  </select>
                </div>

                <div>
                  <label htmlFor="doc-content" className="block text-xs font-medium text-slate-300">
                    Content
                  </label>
                  <textarea
                    id="doc-content"
                    rows={8}
                    required
                    minLength={10}
                    value={docContent}
                    onChange={(e) => setDocContent(e.target.value)}
                    placeholder="Diagnostic checks, mitigation procedures, or architecture details embedded into pgvector..."
                    className="mt-1 w-full rounded-md border border-border bg-canvas px-3 py-2 text-xs text-slate-100 placeholder-slate-500 focus:border-blue-500 focus:outline-none"
                  />
                </div>

                <div className="flex justify-end gap-2 pt-2">
                  <button
                    type="button"
                    onClick={() => setDrawerOpen(false)}
                    className="rounded-md border border-border bg-panel px-3 py-1.5 text-xs font-medium text-slate-300 hover:text-white"
                  >
                    Cancel
                  </button>
                  <button
                    type="submit"
                    disabled={saving || docTitle.trim().length < 3 || docContent.trim().length < 10}
                    className="rounded-md bg-blue-600 px-3 py-1.5 text-xs font-medium text-white transition-colors hover:bg-blue-500 disabled:opacity-50"
                  >
                    {saving ? "Embedding..." : "Save & embed"}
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
