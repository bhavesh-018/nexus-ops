import { Handle, Position, type Node, type NodeProps } from "@xyflow/react";
import { AlertTriangle } from "lucide-react";

import type { GraphServiceNode, ServiceStatus } from "../types/api";

export type NodeHighlight = "root" | "impacted" | "selected" | "dimmed" | "none";

export type ServiceNodeData = {
  service: GraphServiceNode;
  highlight: NodeHighlight;
};

export type ServiceFlowNode = Node<ServiceNodeData, "service">;

const STATUS_DOT: Record<ServiceStatus, string> = {
  healthy: "bg-emerald-500",
  degraded: "bg-amber-500",
  down: "bg-rose-500",
  unknown: "bg-slate-500"
};

const STATUS_TEXT: Record<ServiceStatus, string> = {
  healthy: "text-emerald-400",
  degraded: "text-amber-400",
  down: "text-rose-400",
  unknown: "text-slate-400"
};

const HIGHLIGHT_BORDER: Record<NodeHighlight, string> = {
  root: "border-rose-500/80",
  impacted: "border-amber-500/70",
  selected: "border-blue-500",
  dimmed: "border-border",
  none: "border-border"
};

export function ServiceNodeCard({ data }: NodeProps<ServiceFlowNode>) {
  const { service, highlight } = data;
  return (
    <div
      className={`w-[200px] rounded-md border bg-surface px-3 py-2.5 text-left transition-opacity duration-150 ${
        HIGHLIGHT_BORDER[highlight]
      } ${highlight === "dimmed" ? "opacity-40" : "opacity-100"}`}
    >
      <Handle type="target" position={Position.Left} className="!h-1.5 !w-1.5 !border-0 !bg-slate-500" />
      <div className="flex items-center justify-between gap-2">
        <p className="truncate text-xs font-medium text-slate-100">{service.name}</p>
        <span className={`h-1.5 w-1.5 shrink-0 rounded-full ${STATUS_DOT[service.status]}`} />
      </div>
      <p className="mt-0.5 font-mono text-[10px] text-slate-500">
        {service.environment} · {service.tier}
      </p>
      <div className="mt-1.5 flex items-center justify-between gap-2">
        <span className={`font-mono text-[10px] uppercase ${STATUS_TEXT[service.status]}`}>
          {service.status === "unknown" ? "no telemetry" : service.status}
        </span>
        {service.active_incidents > 0 && (
          <span className="inline-flex items-center gap-1 font-mono text-[10px] tabular-nums text-amber-400">
            <AlertTriangle className="h-2.5 w-2.5" />
            {service.active_incidents}
          </span>
        )}
      </div>
      {service.impacted_by_dependency && (
        <p className="mt-1.5 rounded border border-amber-900/60 bg-amber-950/30 px-1.5 py-0.5 text-[10px] text-amber-300">
          Impacted via dependency
        </p>
      )}
      <Handle type="source" position={Position.Right} className="!h-1.5 !w-1.5 !border-0 !bg-slate-500" />
    </div>
  );
}
