import type { DependencyCreate, DependencyGraph, ServiceDependency } from "../types/api";
import { apiRequest } from "./client";

export async function getDependencyGraph(): Promise<DependencyGraph> {
  return apiRequest<DependencyGraph>("/api/v1/dependencies/graph");
}

export async function createDependency(payload: DependencyCreate): Promise<ServiceDependency> {
  return apiRequest<ServiceDependency>("/api/v1/dependencies", {
    method: "POST",
    body: JSON.stringify(payload)
  });
}

export async function deleteDependency(dependencyId: string): Promise<void> {
  return apiRequest<void>(`/api/v1/dependencies/${encodeURIComponent(dependencyId)}`, {
    method: "DELETE"
  });
}
