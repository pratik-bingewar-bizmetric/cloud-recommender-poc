/**
 * Pure derivations for the Configuration summary (U6.1B). Nothing here invents a value: whatever
 * is not known is null so the UI renders NULL with a reason.
 */
import type { AwsDiscoveryResponse, AwsResourceItem, CloudConnection } from "../types";

export type PermissionHealthState = "verified" | "partial" | "denied" | "authentication_required" | "unknown";

export interface PermissionHealth {
  state: PermissionHealthState;
  label: string;
  detail: string;
}

/**
 * Permission health comes only from the connection status and the per-integration validation results.
 * A successful authentication alone is NOT proof of correct, read-only IAM permissions, and the
 * application-level read-only validators are not an IAM verification, so that case stays "unknown".
 */
export function permissionHealth(conn: Pick<CloudConnection, "status" | "integrations"> | null | undefined): PermissionHealth {
  if (!conn) return { state: "unknown", label: "Unknown", detail: "No active connection." };
  if (conn.status === "auth_failed") {
    return { state: "authentication_required", label: "Authentication required", detail: "The last verification failed authentication." };
  }
  if (conn.status === "permission_denied") {
    return { state: "denied", label: "Access denied", detail: "The last verification was denied by the provider." };
  }
  const integrations = conn.integrations ?? [];
  if (integrations.length > 0) {
    const ok = integrations.filter((i) => i.state === "connected").length;
    if (ok === integrations.length) {
      return { state: "verified", label: "Verified", detail: `${ok} of ${integrations.length} checked integrations connected.` };
    }
    if (ok > 0) {
      return { state: "partial", label: "Partially available", detail: `${ok} of ${integrations.length} checked integrations connected.` };
    }
    return { state: "denied", label: "Access denied", detail: "None of the checked integrations is connected." };
  }
  return {
    state: "unknown",
    label: "Unknown",
    detail: "Authentication succeeded, but permissions have not been independently verified.",
  };
}

export interface DataSourceAvailability {
  available: number | null;
  total: number | null;
}

/** Count of connected data-source integrations; null (not 0) when nothing has been checked. */
export function dataSourceAvailability(
  conn: Pick<CloudConnection, "integrations"> | null | undefined,
  aws: Pick<AwsDiscoveryResponse, "services_status"> | null | undefined
): DataSourceAvailability {
  const integrations = conn?.integrations ?? [];
  if (integrations.length > 0) {
    return { available: integrations.filter((i) => i.state === "connected").length, total: integrations.length };
  }
  const services = aws?.services_status ?? [];
  if (services.length > 0) {
    return { available: services.filter((s) => s.status === "SUCCESS").length, total: services.length };
  }
  return { available: null, total: null };
}

export interface CompositionSegment {
  label: string;
  value: number;
}

/** Resource composition from actual discovered resources; empty when there is no evidence. */
export function resourceComposition(resources: ReadonlyArray<Pick<AwsResourceItem, "category" | "resource_type">> | null | undefined): CompositionSegment[] {
  if (!resources || resources.length === 0) return [];
  const counts = new Map<string, number>();
  for (const r of resources) {
    const key = (r.category || r.resource_type || "other").trim() || "other";
    counts.set(key, (counts.get(key) ?? 0) + 1);
  }
  return Array.from(counts, ([label, value]) => ({ label, value })).sort((a, b) => b.value - a.value);
}

export type DiscoveryState = "loading" | "complete" | "not_run" | "failed";

export function discoveryState(input: { loading: boolean; failed: boolean; hasResult: boolean }): DiscoveryState {
  if (input.loading) return "loading";
  if (input.failed) return "failed";
  return input.hasResult ? "complete" : "not_run";
}
