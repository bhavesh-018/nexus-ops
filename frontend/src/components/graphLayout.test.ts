import { describe, expect, it } from "vitest";

import type { GraphServiceNode, ServiceDependency } from "../types/api";
import { computeLayeredLayout, upstreamBlastRadius } from "./graphLayout";

function makeNode(id: string, name: string): GraphServiceNode {
  return {
    id,
    name,
    slug: name.toLowerCase(),
    environment: "production",
    tier: "tier1",
    status: "healthy",
    active_incidents: 0,
    impacted_by_dependency: false,
    impact_reason: null
  };
}

function makeEdge(
  id: string,
  source: string,
  target: string,
  criticality: "hard" | "soft" = "hard"
): ServiceDependency {
  return {
    id,
    source_service_id: source,
    target_service_id: target,
    protocol: "http",
    criticality,
    created_at: "2026-12-06T10:00:00Z"
  };
}

describe("graphLayout", () => {
  it("places callers to the left of their downstream targets and handles cycles safely", () => {
    const nodes = [
      makeNode("ord", "Order Service"),
      makeNode("pay", "Payment Service"),
      makeNode("db", "Postgres DB")
    ];
    const edges = [
      makeEdge("e1", "ord", "pay", "hard"),
      makeEdge("e2", "pay", "db", "hard")
    ];

    const pos = computeLayeredLayout(nodes, edges);
    expect(pos.get("ord")!.x).toBeLessThan(pos.get("pay")!.x);
    expect(pos.get("pay")!.x).toBeLessThan(pos.get("db")!.x);

    // Cycle safety: should terminate cleanly without stack overflow
    const cycleEdges = [
      makeEdge("c1", "ord", "pay", "hard"),
      makeEdge("c2", "pay", "ord", "hard")
    ];
    const cyclePos = computeLayeredLayout(nodes.slice(0, 2), cycleEdges);
    expect(cyclePos.size).toBe(2);
  });

  it("propagates upstream blast radius transitively along hard edges only", () => {
    const edges = [
      makeEdge("e1", "pay", "db", "hard"),
      makeEdge("e2", "ord", "pay", "hard"),
      makeEdge("e3", "notif", "ord", "soft")
    ];

    const impacted = upstreamBlastRadius("db", edges);
    expect(impacted.has("pay")).toBe(true);
    expect(impacted.has("ord")).toBe(true);
    expect(impacted.has("notif")).toBe(false);
    expect(impacted.has("db")).toBe(false);
  });
});
