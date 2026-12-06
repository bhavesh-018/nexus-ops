import type { GraphServiceNode, ServiceDependency } from "../types/api";

const COLUMN_GAP = 290;
const ROW_GAP = 128;

/**
 * Deterministic layered layout: callers on the left, their dependencies to the right.
 * column(n) = 0 when nothing calls n, else 1 + max(column(caller)). Cycles are cut safely.
 */
export function computeLayeredLayout(
  nodes: GraphServiceNode[],
  edges: ServiceDependency[]
): Map<string, { x: number; y: number }> {
  const ids = new Set(nodes.map((n) => n.id));
  const callersOf = new Map<string, string[]>();
  for (const edge of edges) {
    if (!ids.has(edge.source_service_id) || !ids.has(edge.target_service_id)) continue;
    const list = callersOf.get(edge.target_service_id) ?? [];
    list.push(edge.source_service_id);
    callersOf.set(edge.target_service_id, list);
  }

  const memo = new Map<string, number>();
  const visiting = new Set<string>();
  function column(id: string): number {
    const cached = memo.get(id);
    if (cached !== undefined) return cached;
    if (visiting.has(id)) return 0; // cycle guard
    visiting.add(id);
    const callers = callersOf.get(id) ?? [];
    const col = callers.length === 0 ? 0 : 1 + Math.max(...callers.map(column));
    visiting.delete(id);
    memo.set(id, col);
    return col;
  }

  const byColumn = new Map<number, GraphServiceNode[]>();
  for (const node of nodes) {
    const col = column(node.id);
    const list = byColumn.get(col) ?? [];
    list.push(node);
    byColumn.set(col, list);
  }

  const positions = new Map<string, { x: number; y: number }>();
  for (const [col, list] of byColumn) {
    list.sort((a, b) => a.name.localeCompare(b.name));
    list.forEach((node, idx) => {
      positions.set(node.id, { x: col * COLUMN_GAP, y: idx * ROW_GAP });
    });
  }
  return positions;
}

/** Services that break if `serviceId` fails: reverse BFS along hard edges (callers of callers). */
export function upstreamBlastRadius(serviceId: string, edges: ServiceDependency[]): Set<string> {
  const hardCallers = new Map<string, string[]>();
  for (const edge of edges) {
    if (edge.criticality !== "hard") continue;
    const list = hardCallers.get(edge.target_service_id) ?? [];
    list.push(edge.source_service_id);
    hardCallers.set(edge.target_service_id, list);
  }
  const impacted = new Set<string>();
  const queue = [serviceId];
  while (queue.length > 0) {
    const current = queue.shift() as string;
    for (const caller of hardCallers.get(current) ?? []) {
      if (caller !== serviceId && !impacted.has(caller)) {
        impacted.add(caller);
        queue.push(caller);
      }
    }
  }
  return impacted;
}
