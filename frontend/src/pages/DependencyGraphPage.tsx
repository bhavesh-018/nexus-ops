import { useCallback, useEffect, useMemo, useState, type FormEvent } from "react";
import { createPortal } from "react-dom";
import {
  Background,
  Controls,
  MarkerType,
  ReactFlow,
  type Edge,
  type NodeMouseHandler
} from "@xyflow/react";
import "@xyflow/react/dist/style.css";
import { Network, Plus, RefreshCw, Trash2, X } from "lucide-react";
import { Link } from "react-router-dom";

import { ApiError } from "../api/client";
import { createDependency, deleteDependency, getDependencyGraph } from "../api/dependencies";
import { computeLayeredLayout, upstreamBlastRadius } from "../components/graphLayout";
import {
  ServiceNodeCard,
  type NodeHighlight,
  type ServiceFlowNode
} from "../components/ServiceNodeCard";
import { StatusBadge } from "../components/StatusBadge";
import { useAuth } from "../hooks/useAuth";
import { useLiveEvents } from "../hooks/useLiveEvents";
import type {
  DependencyCriticality,
  DependencyGraph,
  DependencyProtocol,
  GraphServiceNode
} from "../types/api";

const nodeTypes = { service: ServiceNodeCard };

const PROTOCOLS: DependencyProtocol[] = ["http", "grpc", "sql", "kafka", "redis", "queue"];

const EDGE_COLORS = {
  failing: "#f43f5e",
  hard: "#64748b",
  soft: "#475569",
  highlighted: "#3b82f6"
};

export function DependencyGraphPage() {
  const { user, loading: authLoading } = useAuth();
  const { subscribe } = useLiveEvents();
  const canOperate = user?.role === "operator" || user?.role === "admin";

  const [graph, setGraph] = useState<DependencyGraph | null>(null);
  const [loading, setLoading] = useState(true);
  const [error, setError] = useState<string | null>(null);
  const [selectedId, setSelectedId] = useState<string | null>(null);

  const [drawerOpen, setDrawerOpen] = useState(false);
  const [sourceId, setSourceId] = useState("");
  const [targetId, setTargetId] = useState("");
  const [protocol, setProtocol] = useState<DependencyProtocol>("http");
  const [criticality, setCriticality] = useState<DependencyCriticality>("hard");
  const [saving, setSaving] = useState(false);
  const [drawerError, setDrawerError] = useState<string | null>(null);

  const loadGraph = useCallback(async () => {
    if (authLoading) return;
    setError(null);
    try {
      setGraph(await getDependencyGraph());
    } catch (err) {
      setError(err instanceof ApiError ? err.message : "Failed to load dependency graph");
    } finally {
      setLoading(false);
    }
  }, [authLoading]);

  useEffect(() => {
    void loadGraph();
  }, [loadGraph]);

  // Service health changes (incidents opened/resolved) recolor the graph live.
  useEffect(() => {
    return subscribe((event) => {
      if (
        event.type === "incident.created" ||
        event.type === "incident.updated" ||
        event.type === "service.health_updated"
      ) {
        void loadGraph();
      }
    });
  }, [subscribe, loadGraph]);

  const nodeMap = useMemo(
    () => new Map((graph?.nodes ?? []).map((n) => [n.id, n])),
    [graph]
  );

  const selectedBlast = useMemo(
    () => (selectedId && graph ? upstreamBlastRadius(selectedId, graph.edges) : new Set<string>()),
    [selectedId, graph]
  );

  const rootIds = useMemo(
    () => new Set((graph?.blast_radius ?? []).map((b) => b.root_service_id)),
    [graph]
  );

  const flowNodes: ServiceFlowNode[] = useMemo(() => {
    if (!graph) return [];
    const positions = computeLayeredLayout(graph.nodes, graph.edges);
    return graph.nodes.map((svc) => {
      let highlight: NodeHighlight = "none";
      if (selectedId) {
        if (svc.id === selectedId) highlight = "selected";
        else if (selectedBlast.has(svc.id)) highlight = "impacted";
        else highlight = "dimmed";
      } else if (rootIds.has(svc.id)) {
        highlight = "root";
      } else if (svc.impacted_by_dependency) {
        highlight = "impacted";
      }
      return {
        id: svc.id,
        type: "service",
        position: positions.get(svc.id) ?? { x: 0, y: 0 },
        data: { service: svc, highlight }
      };
    });
  }, [graph, selectedId, selectedBlast, rootIds]);

  const flowEdges: Edge[] = useMemo(() => {
    if (!graph) return [];
    return graph.edges.map((edge) => {
      const target = nodeMap.get(edge.target_service_id);
      const targetFailing = target?.status === "down" || target?.status === "degraded";
      const isHard = edge.criticality === "hard";
      const onSelectedPath =
        selectedId !== null &&
        isHard &&
        (edge.target_service_id === selectedId || selectedBlast.has(edge.target_service_id)) &&
        selectedBlast.has(edge.source_service_id);

      let stroke = isHard ? EDGE_COLORS.hard : EDGE_COLORS.soft;
      if (targetFailing && isHard) stroke = EDGE_COLORS.failing;
      if (onSelectedPath) stroke = EDGE_COLORS.highlighted;

      return {
        id: edge.id,
        source: edge.source_service_id,
        target: edge.target_service_id,
        label: edge.protocol,
        animated: (targetFailing && isHard) || onSelectedPath,
        style: {
          stroke,
          strokeWidth: isHard ? 1.5 : 1,
          strokeDasharray: isHard ? undefined : "5 4"
        },
        labelStyle: { fill: "#94a3b8", fontSize: 10, fontFamily: "ui-monospace, monospace" },
        labelBgStyle: { fill: "#11141b" },
        labelBgPadding: [4, 2] as [number, number],
        markerEnd: { type: MarkerType.ArrowClosed, color: stroke, width: 14, height: 14 }
      };
    });
  }, [graph, nodeMap, selectedId, selectedBlast]);

  const onNodeClick: NodeMouseHandler<ServiceFlowNode> = useCallback((_, node) => {
    setSelectedId((prev) => (prev === node.id ? null : node.id));
  }, []);

  const selectedNode: GraphServiceNode | null = selectedId ? nodeMap.get(selectedId) ?? null : null;
  const downstream = useMemo(
    () => (graph && selectedId ? graph.edges.filter((e) => e.source_service_id === selectedId) : []),
    [graph, selectedId]
  );
  const upstream = useMemo(
    () => (graph && selectedId ? graph.edges.filter((e) => e.target_service_id === selectedId) : []),
    [graph, selectedId]
  );

  function openDrawer() {
    const first = graph?.nodes[0]?.id ?? "";
    const second = graph?.nodes[1]?.id ?? "";
    setSourceId(selectedId ?? first);
    setTargetId(selectedId && selectedId !== first ? first : second);
    setProtocol("http");
    setCriticality("hard");
    setDrawerError(null);
    setDrawerOpen(true);
  }

  async function handleCreate(e: FormEvent) {
    e.preventDefault();
    if (!sourceId || !targetId) return;
    if (sourceId === targetId) {
      setDrawerError("A service cannot depend on itself.");
      return;
    }
    setSaving(true);
    setDrawerError(null);
    try {
      await createDependency({
        source_service_id: sourceId,
        target_service_id: targetId,
        protocol,
        criticality
      });
      setDrawerOpen(false);
      await loadGraph();
    } catch (err) {
      setDrawerError(err instanceof ApiError ? err.message : "Failed to add dependency");
    } finally {
      setSaving(false);
    }
  }

  async function handleDelete(dependencyId: string) {
    if (!canOperate) return;
    if (!window.confirm("Remove this dependency edge?")) return;
    try {
      await deleteDependency(dependencyId);
      await loadGraph();
    } catch (err) {
      setError(err instanceof ApiError ? err.message : "Failed to remove dependency");
    }
  }

  const nodes = graph?.nodes ?? [];
  const edges = graph?.edges ?? [];
  const unhealthyCount = nodes.filter((n) => n.status === "down" || n.status === "degraded").length;
  const impactedCount = nodes.filter((n) => n.impacted_by_dependency).length;
  const kpis = [
    { label: "Services", value: nodes.length, note: "Graph nodes" },
    { label: "Dependencies", value: edges.length, note: "Directed edges" },
    { label: "Unhealthy", value: unhealthyCount, note: "Degraded or down" },
    { label: "Impacted Upstream", value: impactedCount, note: "Via hard dependencies" }
  ];

  return (
    <div className="space-y-5 animate-fade-up">
      <div className="flex flex-wrap items-end justify-between gap-4">
        <div>
          <h1 className="text-xl font-semibold tracking-tight text-slate-100">Dependency Graph</h1>
          <p className="mt-1 text-sm text-slate-400">
            Service call topology with live health and failure propagation along hard dependencies.
          </p>
        </div>
        <div className="flex items-center gap-2">
          <button
            type="button"
            onClick={() => void loadGraph()}
            className="inline-flex items-center gap-1.5 rounded-md border border-border bg-surface px-3 py-1.5 text-xs font-medium text-slate-200 transition-colors hover:bg-panel"
          >
            <RefreshCw className="h-3.5 w-3.5" />
            Refresh
          </button>
          {canOperate && nodes.length >= 2 && (
            <button
              type="button"
              onClick={openDrawer}
              className="inline-flex items-center gap-1.5 rounded-md bg-blue-600 px-3 py-1.5 text-xs font-medium text-white transition-colors hover:bg-blue-500"
            >
              <Plus className="h-3.5 w-3.5" />
              Add dependency
            </button>
          )}
        </div>
      </div>

      <div className="grid grid-cols-2 gap-3 lg:grid-cols-4">
        {kpis.map((item) => (
          <div key={item.label} className="rounded-lg border border-border bg-surface p-4">
            <p className="text-xs font-medium text-slate-400">{item.label}</p>
            <p className="mt-2 font-mono text-2xl font-semibold tabular-nums text-slate-100">
              {loading ? "—" : item.value}
            </p>
            <p className="mt-1 text-[11px] text-slate-500">{item.note}</p>
          </div>
        ))}
      </div>

      {error && (
        <div
          role="alert"
          className="rounded-md border border-red-900/60 bg-red-950/40 px-3 py-2 text-xs text-red-300"
        >
          {error}
        </div>
      )}

      {!loading && nodes.length === 0 ? (
        <div className="rounded-lg border border-border bg-surface px-4 py-12 text-center">
          <Network className="mx-auto h-6 w-6 text-slate-500" />
          <p className="mt-2 text-sm font-medium text-slate-300">No services registered yet</p>
          <p className="mt-1 text-xs text-slate-500">
            Register services first, then map how they call each other.
          </p>
          <Link
            to="/services"
            className="mt-4 inline-flex items-center rounded-md bg-blue-600 px-3 py-1.5 text-xs font-medium text-white hover:bg-blue-500"
          >
            Go to Services
          </Link>
        </div>
      ) : (
        <div className="grid grid-cols-1 gap-4 lg:grid-cols-[1fr_320px]">
          <section className="rounded-lg border border-border bg-surface">
            <div className="flex flex-wrap items-center gap-4 border-b border-border px-4 py-2.5 text-[11px] text-slate-400">
              <span className="inline-flex items-center gap-1.5">
                <span className="h-1.5 w-1.5 rounded-full bg-emerald-500" /> Healthy
              </span>
              <span className="inline-flex items-center gap-1.5">
                <span className="h-1.5 w-1.5 rounded-full bg-amber-500" /> Degraded
              </span>
              <span className="inline-flex items-center gap-1.5">
                <span className="h-1.5 w-1.5 rounded-full bg-rose-500" /> Down
              </span>
              <span className="inline-flex items-center gap-1.5">
                <span className="inline-block h-px w-5 bg-slate-500" /> Hard
              </span>
              <span className="inline-flex items-center gap-1.5">
                <span className="inline-block w-5 border-t border-dashed border-slate-500" /> Soft
              </span>
              <span className="ml-auto text-slate-500">Click a service to preview its blast radius</span>
            </div>
            <div className="h-[540px]" data-testid="dependency-graph-canvas">
              <ReactFlow
                nodes={flowNodes}
                edges={flowEdges}
                nodeTypes={nodeTypes}
                onNodeClick={onNodeClick}
                onPaneClick={() => setSelectedId(null)}
                nodesConnectable={false}
                fitView
                fitViewOptions={{ padding: 0.25 }}
                minZoom={0.3}
                maxZoom={1.75}
                colorMode="dark"
                style={{ background: "#0b0d11" }}
              >
                <Background color="#252b36" gap={20} size={1} />
                <Controls showInteractive={false} />
              </ReactFlow>
            </div>
            {!loading && edges.length === 0 && (
              <p className="border-t border-border px-4 py-2.5 text-[11px] text-slate-500">
                No dependency edges yet. Add one to map how failures propagate between services.
              </p>
            )}
          </section>

          <aside className="rounded-lg border border-border bg-surface p-4 space-y-4 text-xs">
            {selectedNode ? (
              <>
                <div className="flex items-start justify-between gap-2 border-b border-border pb-3">
                  <div className="min-w-0 space-y-1">
                    <h2 className="truncate text-sm font-semibold text-slate-100">{selectedNode.name}</h2>
                    <p className="font-mono text-[11px] text-slate-500">
                      {selectedNode.environment} · {selectedNode.tier} · {selectedNode.active_incidents}{" "}
                      active incident(s)
                    </p>
                    <StatusBadge status={selectedNode.status} />
                  </div>
                  <button
                    type="button"
                    aria-label="Clear selection"
                    onClick={() => setSelectedId(null)}
                    className="rounded p-1 text-slate-400 hover:bg-panel hover:text-slate-200"
                  >
                    <X className="h-3.5 w-3.5" />
                  </button>
                </div>

                {selectedNode.impact_reason && (
                  <p className="rounded border border-amber-900/60 bg-amber-950/30 px-2 py-1.5 text-[11px] text-amber-300">
                    {selectedNode.impact_reason}
                  </p>
                )}

                <div className="space-y-1.5">
                  <p className="text-[10px] font-medium uppercase tracking-wider text-slate-500">
                    Blast radius if this fails
                  </p>
                  {selectedBlast.size === 0 ? (
                    <p className="text-slate-500">No services hard-depend on it.</p>
                  ) : (
                    <ul className="space-y-1" aria-label="Selected blast radius">
                      {[...selectedBlast].map((id) => (
                        <li key={id} className="font-mono text-[11px] text-amber-300">
                          {nodeMap.get(id)?.name ?? id.slice(0, 8)}
                        </li>
                      ))}
                    </ul>
                  )}
                </div>

                <DependencyList
                  title="Depends on"
                  edges={downstream.map((e) => ({
                    id: e.id,
                    name: nodeMap.get(e.target_service_id)?.name ?? e.target_service_id.slice(0, 8),
                    protocol: e.protocol,
                    criticality: e.criticality
                  }))}
                  canOperate={canOperate}
                  onDelete={(id) => void handleDelete(id)}
                />
                <DependencyList
                  title="Called by"
                  edges={upstream.map((e) => ({
                    id: e.id,
                    name: nodeMap.get(e.source_service_id)?.name ?? e.source_service_id.slice(0, 8),
                    protocol: e.protocol,
                    criticality: e.criticality
                  }))}
                  canOperate={canOperate}
                  onDelete={(id) => void handleDelete(id)}
                />
              </>
            ) : (
              <>
                <h2 className="text-sm font-semibold text-slate-100">Active Blast Radius</h2>
                {(graph?.blast_radius ?? []).length === 0 ? (
                  <p className="text-slate-500">
                    {loading ? "Loading..." : "No degraded or down services. Blast radius is clear."}
                  </p>
                ) : (
                  <ul className="space-y-2.5" aria-label="Active blast radius">
                    {(graph?.blast_radius ?? []).map((report) => (
                      <li
                        key={report.root_service_id}
                        className="rounded-md border border-border bg-canvas p-2.5 space-y-1.5"
                      >
                        <div className="flex items-center justify-between gap-2">
                          <button
                            type="button"
                            onClick={() => setSelectedId(report.root_service_id)}
                            className="truncate font-medium text-slate-100 hover:text-blue-300"
                          >
                            {report.root_service_name}
                          </button>
                          <StatusBadge status={report.root_status} />
                        </div>
                        {report.impacted_service_names.length === 0 ? (
                          <p className="text-[11px] text-slate-500">No upstream services impacted.</p>
                        ) : (
                          <p className="text-[11px] text-amber-300">
                            Impacts: {report.impacted_service_names.join(", ")}
                          </p>
                        )}
                      </li>
                    ))}
                  </ul>
                )}
              </>
            )}
          </aside>
        </div>
      )}

      {drawerOpen &&
        canOperate &&
        createPortal(
          <div className="fixed inset-0 z-40 flex justify-end bg-black/60 animate-backdrop-in">
            <div
              role="dialog"
              aria-modal="true"
              aria-label="Add dependency"
              className="h-full w-full max-w-md overflow-y-auto border-l border-border bg-surface p-6 animate-drawer-in"
            >
              <div className="flex items-center justify-between border-b border-border pb-3">
                <h2 className="text-sm font-semibold text-slate-100">Add Dependency</h2>
                <button
                  type="button"
                  aria-label="Close add dependency drawer"
                  onClick={() => setDrawerOpen(false)}
                  className="rounded p-1 text-slate-400 hover:bg-panel hover:text-slate-200"
                >
                  <X className="h-4 w-4" />
                </button>
              </div>

              <p className="mt-3 text-[11px] text-slate-500">
                The caller depends on the callee. A <span className="text-slate-300">hard</span>{" "}
                dependency means the caller fails when the callee fails.
              </p>

              {drawerError && (
                <div
                  role="alert"
                  className="mt-4 rounded-md border border-red-900/60 bg-red-950/40 px-3 py-2 text-xs text-red-300"
                >
                  {drawerError}
                </div>
              )}

              <form onSubmit={handleCreate} className="mt-4 space-y-4">
                <SelectField label="Caller (depends on)" id="dep-source" value={sourceId} onChange={setSourceId}>
                  {nodes.map((n) => (
                    <option key={n.id} value={n.id}>
                      {n.name}
                    </option>
                  ))}
                </SelectField>
                <SelectField label="Callee (dependency)" id="dep-target" value={targetId} onChange={setTargetId}>
                  {nodes.map((n) => (
                    <option key={n.id} value={n.id}>
                      {n.name}
                    </option>
                  ))}
                </SelectField>
                <SelectField
                  label="Protocol"
                  id="dep-protocol"
                  value={protocol}
                  onChange={(v) => setProtocol(v as DependencyProtocol)}
                >
                  {PROTOCOLS.map((p) => (
                    <option key={p} value={p}>
                      {p}
                    </option>
                  ))}
                </SelectField>
                <SelectField
                  label="Criticality"
                  id="dep-criticality"
                  value={criticality}
                  onChange={(v) => setCriticality(v as DependencyCriticality)}
                >
                  <option value="hard">hard (caller fails with callee)</option>
                  <option value="soft">soft (caller degrades gracefully)</option>
                </SelectField>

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
                    disabled={saving || !sourceId || !targetId}
                    className="rounded-md bg-blue-600 px-3 py-1.5 text-xs font-medium text-white transition-colors hover:bg-blue-500 disabled:opacity-50"
                  >
                    {saving ? "Saving..." : "Save dependency"}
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

function SelectField({
  label,
  id,
  value,
  onChange,
  children
}: {
  label: string;
  id: string;
  value: string;
  onChange: (value: string) => void;
  children: React.ReactNode;
}) {
  return (
    <div>
      <label htmlFor={id} className="block text-xs font-medium text-slate-300">
        {label}
      </label>
      <select
        id={id}
        value={value}
        onChange={(e) => onChange(e.target.value)}
        className="mt-1 w-full rounded-md border border-border bg-canvas px-3 py-2 text-xs text-slate-100 focus:border-blue-500 focus:outline-none"
      >
        {children}
      </select>
    </div>
  );
}

function DependencyList({
  title,
  edges,
  canOperate,
  onDelete
}: {
  title: string;
  edges: Array<{ id: string; name: string; protocol: string; criticality: string }>;
  canOperate: boolean;
  onDelete: (id: string) => void;
}) {
  return (
    <div className="space-y-1.5">
      <p className="text-[10px] font-medium uppercase tracking-wider text-slate-500">
        {title} ({edges.length})
      </p>
      {edges.length === 0 ? (
        <p className="text-slate-500">None</p>
      ) : (
        <ul className="space-y-1">
          {edges.map((edge) => (
            <li
              key={edge.id}
              className="flex items-center justify-between gap-2 rounded border border-border bg-canvas px-2 py-1.5"
            >
              <div className="min-w-0">
                <p className="truncate text-slate-200">{edge.name}</p>
                <p className="font-mono text-[10px] text-slate-500">
                  {edge.protocol} · {edge.criticality}
                </p>
              </div>
              {canOperate && (
                <button
                  type="button"
                  aria-label={`Remove dependency ${edge.name}`}
                  onClick={() => onDelete(edge.id)}
                  className="rounded p-1 text-slate-500 hover:bg-panel hover:text-rose-300"
                >
                  <Trash2 className="h-3 w-3" />
                </button>
              )}
            </li>
          ))}
        </ul>
      )}
    </div>
  );
}
