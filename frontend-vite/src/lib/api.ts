import { globalLoadingManager } from "./loadingManager";
import { normalizePricePage, normalizeUsagePage } from "./billing";

import {
  ApiErrorDetail,
  ArchitectureComponent,
  ClarifyingAnswer,
  CloudConnection,
  CostSimulationResponse,
  LogSearchRequest,
  LogSearchResponse,
  MonitoringOverviewResponse,
  MonitoringQueryRequest,
  MonitoringSourcesResponse,
  RecommendationReport,
  RequirementsAnalysisResponse,
  ResourceDetailMonitoringResponse,
  WorkloadAssumptions,
  UpdateConnectionRequest,
  WorkloadProfile,
} from "../types";

import { describeAuthFailure } from "./authErrors";

const configuredApiUrl = import.meta.env.VITE_API_URL;
const API_BASE_URL =
  typeof window !== "undefined"
    ? configuredApiUrl &&
      !configuredApiUrl.startsWith("http://localhost:8000") &&
      !configuredApiUrl.startsWith("http://127.0.0.1:8000")
      ? configuredApiUrl
      : "/api/v1"
    : configuredApiUrl || "http://127.0.0.1:8000/api/v1";

export class ApiError extends Error {
  status: number;
  detail: ApiErrorDetail;

  constructor(status: number, detail: ApiErrorDetail, message?: string) {
    super(message || detail.message || `API request failed with status ${status}`);
    this.name = "ApiError";
    this.status = status;
    this.detail = detail;
  }
}

const DEFAULT_FETCH_TIMEOUT_MS = 30_000;
const inFlightGets = new Map<string, Promise<Response>>();

interface AppFetchInit extends RequestInit {
  timeoutMs?: number;
}

async function appFetch(input: RequestInfo | URL, init?: AppFetchInit): Promise<Response> {
  const finish = globalLoadingManager.startRequest();
  const method = (init?.method || "GET").toUpperCase();
  const timeoutMs = init?.timeoutMs ?? DEFAULT_FETCH_TIMEOUT_MS;
  const callerSignal = init?.signal;
  const urlKey = typeof input === "string" ? input : input instanceof URL ? input.toString() : input.url;

  const runFetch = async (withTimeoutSignal?: AbortSignal): Promise<Response> => {
    const headers = new Headers(init?.headers);
    if (
      typeof document !== "undefined" &&
      ["POST", "PUT", "PATCH", "DELETE"].includes(method) &&
      !headers.has("X-CSRF-Token")
    ) {
      const m = document.cookie.match(/(?:^|; )finops_csrf=([^;]*)/);
      if (m?.[1]) {
        headers.set("X-CSRF-Token", decodeURIComponent(m[1]));
      }
    }
    return fetch(input, {
      ...init,
      headers,
      signal: withTimeoutSignal,
      credentials: init?.credentials ?? "include",
    });
  };

  try {
    let res: Response;
    if (method === "GET") {
      let shared = inFlightGets.get(urlKey);
      if (!shared) {
        const controller = new AbortController();
        const timer =
          timeoutMs > 0
            ? setTimeout(() => controller.abort(new DOMException("Request timed out", "TimeoutError")), timeoutMs)
            : null;
        shared = runFetch(controller.signal).finally(() => {
          if (timer !== null) clearTimeout(timer);
          inFlightGets.delete(urlKey);
        });
        inFlightGets.set(urlKey, shared);
      }

      if (callerSignal) {
        if (callerSignal.aborted) {
          throw callerSignal.reason ?? new DOMException("Aborted", "AbortError");
        }
        const raw = await new Promise<Response>((resolve, reject) => {
          const onAbort = () => reject(callerSignal.reason ?? new DOMException("Aborted", "AbortError"));
          callerSignal.addEventListener("abort", onAbort, { once: true });
          shared!.then(
            (r) => {
              callerSignal.removeEventListener("abort", onAbort);
              resolve(r);
            },
            (err) => {
              callerSignal.removeEventListener("abort", onAbort);
              reject(err);
            },
          );
        });
        res = raw.clone();
      } else {
        const raw = await shared;
        res = raw.clone();
      }
    } else {
      const controller = new AbortController();
      const onCallerAbort = () => controller.abort(callerSignal?.reason);
      if (callerSignal) {
        if (callerSignal.aborted) {
          throw callerSignal.reason ?? new DOMException("Aborted", "AbortError");
        }
        callerSignal.addEventListener("abort", onCallerAbort, { once: true });
      }
      const timer =
        timeoutMs > 0
          ? setTimeout(() => controller.abort(new DOMException("Request timed out", "TimeoutError")), timeoutMs)
          : null;
      try {
        res = await runFetch(controller.signal);
      } finally {
        if (timer !== null) clearTimeout(timer);
        callerSignal?.removeEventListener("abort", onCallerAbort);
      }
    }

    if (!res.ok) {
      globalLoadingManager.finishRequest(true, `HTTP ${res.status}`);
    } else {
      finish();
    }
    return res;
  } catch (err) {
    globalLoadingManager.finishRequest(true, err instanceof Error ? err.message : "Request failed");
    throw err;
  }
}

async function handleResponse<T>(res: Response): Promise<T> {
  if (!res.ok) {
    let detail: ApiErrorDetail = {};
    try {
      const data = await res.json();
      if (data.error && data.error.message && typeof data.error.message === "object") {
        detail = data.error.message;
      } else if (data.detail && typeof data.detail === "object") {
        detail = data.detail;
      } else if (typeof data.detail === "string") {
        detail = { message: data.detail };
      } else if (data.error && typeof data.error.message === "string") {
        detail = { message: data.error.message };
      }
    } catch {
      detail = { message: res.statusText };
    }
    // 401/403 get an explicit, actionable explanation instead of a bare status.
    throw new ApiError(res.status, detail, describeAuthFailure(res.status, detail.message) ?? undefined);
  }
  return res.json() as Promise<T>;
}

/** Edit / reconnect / rotate the credential of one of YOUR connections (validated before saving). */
export async function updateConnection(
  connectionId: string,
  payload: UpdateConnectionRequest
): Promise<CloudConnection> {
  const res = await appFetch(`${API_BASE_URL}/connections/${encodeURIComponent(connectionId)}`, {
    method: "PATCH",
    headers: { "Content-Type": "application/json" },
    body: JSON.stringify(payload),
  });
  return handleResponse<CloudConnection>(res);
}

/** Re-validate one of your connections with its stored credential. */
export async function revalidateConnection(connectionId: string): Promise<CloudConnection> {
  const res = await appFetch(
    `${API_BASE_URL}/connections/${encodeURIComponent(connectionId)}/validate`,
    { method: "POST", headers: { "Content-Type": "application/json" } }
  );
  return handleResponse<CloudConnection>(res);
}

/** Delete one of your connections and its stored credential. */
export async function deleteConnection(connectionId: string): Promise<void> {
  const res = await appFetch(`${API_BASE_URL}/connections/${encodeURIComponent(connectionId)}`, {
    method: "DELETE",
  });
  if (res.status === 204) return;
  await handleResponse<unknown>(res);
}

/** Generate a tenant-bound unique ExternalId for AWS Cross-Account AssumeRole onboarding. */
export async function generateAwsExternalId(): Promise<{
  external_id: string;
  platform_principal_arn: string | null;
  tenant_id: string;
  generated_at: string;
}> {
  const res = await appFetch(`${API_BASE_URL}/connections/aws/external-id`, {
    method: "POST",
    headers: { "Content-Type": "application/json" },
  });
  return handleResponse(res);
}

/** Atomically validate and rotate stored credentials for a connection. */
export async function rotateConnectionCredentials(
  connectionId: string,
  payload: Record<string, unknown>
): Promise<Record<string, unknown>> {
  const res = await appFetch(
    `${API_BASE_URL}/connections/${encodeURIComponent(connectionId)}/rotate`,
    {
      method: "POST",
      headers: { "Content-Type": "application/json" },
      body: JSON.stringify(payload),
    }
  );
  return handleResponse(res);
}

/** Disable a connection and pause background ingestion. */
export async function disableConnection(connectionId: string): Promise<Record<string, unknown>> {
  const res = await appFetch(
    `${API_BASE_URL}/connections/${encodeURIComponent(connectionId)}/disable`,
    { method: "POST", headers: { "Content-Type": "application/json" } }
  );
  return handleResponse(res);
}

/** Re-enable a previously disabled connection. */
export async function enableConnection(connectionId: string): Promise<Record<string, unknown>> {
  const res = await appFetch(
    `${API_BASE_URL}/connections/${encodeURIComponent(connectionId)}/enable`,
    { method: "POST", headers: { "Content-Type": "application/json" } }
  );
  return handleResponse(res);
}

/** Archive a connection while preserving historical records. */
export async function archiveConnection(connectionId: string): Promise<Record<string, unknown>> {
  const res = await appFetch(
    `${API_BASE_URL}/connections/${encodeURIComponent(connectionId)}/archive`,
    { method: "POST", headers: { "Content-Type": "application/json" } }
  );
  return handleResponse(res);
}

export async function checkBackendHealth(): Promise<{ status: string }> {
  const rootUrl = API_BASE_URL.replace(/\/api\/v1\/?$/, "");
  const res = await appFetch(`${rootUrl}/health`);
  return handleResponse<{ status: string }>(res);
}

export async function analyzeRequirements(
  idea: string,
  targetRegion: string = "eastus",
  customerPreset?: number
): Promise<RequirementsAnalysisResponse> {
  const res = await appFetch(`${API_BASE_URL}/analysis/requirements`, {
    method: "POST",
    headers: { "Content-Type": "application/json" },
    body: JSON.stringify({
      idea,
      target_region: targetRegion,
      customer_preset: customerPreset,
    }),
  });
  return handleResponse<RequirementsAnalysisResponse>(res);
}

export async function generateArchitecture(
  workloadProfile: WorkloadProfile,
  workloadAssumptions: WorkloadAssumptions,
  clarifications: ClarifyingAnswer[],
  targetRegion: string = "eastus"
): Promise<RecommendationReport> {
  const res = await appFetch(`${API_BASE_URL}/architecture/generate`, {
    method: "POST",
    headers: { "Content-Type": "application/json" },
    body: JSON.stringify({
      workload_profile: {
        name: workloadProfile.name,
        category: workloadProfile.category,
        description: workloadProfile.description,
        expected_monthly_active_users: workloadProfile.expected_monthly_active_users,
        expected_requests_per_second: workloadProfile.expected_requests_per_second,
        target_availability_percentage: workloadProfile.target_availability_percentage,
        storage_volume_gb: workloadProfile.storage_volume_gb,
        monthly_data_egress_gb: workloadProfile.monthly_data_egress_gb,
        target_regions: workloadProfile.target_regions,
        estimation_assumptions: workloadProfile.estimation_assumptions,
      },
      workload_assumptions: workloadAssumptions,
      clarifications,
      target_region: targetRegion,
    }),
  });
  return handleResponse<RecommendationReport>(res);
}

export async function simulatePricing(
  components: ArchitectureComponent[],
  workloadAssumptions: WorkloadAssumptions,
  targetRegion: string = "eastus",
  safetyBufferPercentage: string = "15.00"
): Promise<CostSimulationResponse> {
  const res = await appFetch(`${API_BASE_URL}/pricing/simulate`, {
    method: "POST",
    headers: { "Content-Type": "application/json" },
    body: JSON.stringify({
      components,
      workload_assumptions: workloadAssumptions,
      target_region: targetRegion,
      safety_buffer_percentage: safetyBufferPercentage,
    }),
  });
  return handleResponse<CostSimulationResponse>(res);
}

// Subscription & Project Inventory API Methods
import type {
  CloudScopeSummary,
  MultiCloudComparisonRequest,
  MultiCloudComparisonResponse,
  ProviderConnectionStatus,
  SubscriptionOrProjectAnalysis,
} from "../types";

export async function getProvidersStatus(): Promise<ProviderConnectionStatus[]> {
  const res = await appFetch(`${API_BASE_URL}/inventory/providers/status`);
  return handleResponse<ProviderConnectionStatus[]>(res);
}

export async function listAzureSubscriptions(): Promise<CloudScopeSummary[]> {
  const res = await appFetch(`${API_BASE_URL}/inventory/azure/subscriptions`);
  return handleResponse<CloudScopeSummary[]>(res);
}

export type AzureDiscoveryStatus =
  | "OK"
  | "EMPTY"
  | "UNAUTHENTICATED"
  | "FORBIDDEN"
  | "NOT_FOUND"
  | "ERROR";

export interface AzureDiscoveryMeta {
  subscription_id: string;
  subscription_state: string | null;
  status: AzureDiscoveryStatus;
  status_message: string;
  http_status: number | null;
  page_count: number;
  auth_method: string;
  retrieved_at: string | null;
  last_success_at: string | null;
  stale: boolean;
}

export interface AzureResourceGroupItem {
  id: string;
  name: string;
  subscription_id: string;
  location: string | null;
  provisioning_state: string | null;
  managed_by: string | null;
  tags: Record<string, string>;
}

export interface AzureResourceGroupsResponse extends AzureDiscoveryMeta {
  count: number | null;
  items: AzureResourceGroupItem[];
}

export interface AzureResourceItem {
  id: string;
  name: string;
  type: string;
  subscription_id: string;
  resource_group: string | null;
  location: string | null;
  kind: string | null;
  provisioning_state: string | null;
  tags: Record<string, string>;
}

export interface AzureResourcesResponse extends AzureDiscoveryMeta {
  resource_group: string | null;
  count: number | null;
  items: AzureResourceItem[];
}

/** Real ARM resource groups of a subscription (all pages). Never fabricated: failures carry a status. */
export async function listAzureResourceGroups(subscriptionId: string): Promise<AzureResourceGroupsResponse> {
  const res = await appFetch(
    `${API_BASE_URL}/inventory/azure/subscriptions/${encodeURIComponent(subscriptionId)}/resource-groups`
  );
  return handleResponse<AzureResourceGroupsResponse>(res);
}

/** Real ARM resource inventory of a subscription or one resource group (all pages). */
export async function listAzureResources(
  subscriptionId: string,
  resourceGroup?: string
): Promise<AzureResourcesResponse> {
  const qs = resourceGroup ? `?resource_group=${encodeURIComponent(resourceGroup)}` : "";
  const res = await appFetch(
    `${API_BASE_URL}/inventory/azure/subscriptions/${encodeURIComponent(subscriptionId)}/resources${qs}`
  );
  return handleResponse<AzureResourcesResponse>(res);
}

export async function analyzeAzureSubscription(payload: {
  scope_id?: string | null;
  resource_group_filter?: string | null;
  workload_assumptions?: WorkloadAssumptions;
  safety_buffer_percentage?: string;
  metric_window_days?: number;
  refresh_telemetry?: boolean;
}): Promise<SubscriptionOrProjectAnalysis> {
  const res = await appFetch(`${API_BASE_URL}/inventory/azure/analyze`, {
    method: "POST",
    headers: { "Content-Type": "application/json" },
    body: JSON.stringify({
      scope_id: payload.scope_id || null,
      resource_group_filter: payload.resource_group_filter || null,
      workload_assumptions: payload.workload_assumptions,
      safety_buffer_percentage: payload.safety_buffer_percentage || "0.00",
      metric_window_days: payload.metric_window_days ?? 30,
      refresh_telemetry: payload.refresh_telemetry ?? false,
    }),
  });
  return handleResponse<SubscriptionOrProjectAnalysis>(res);
}

export async function listGcpProjects(): Promise<CloudScopeSummary[]> {
  const res = await appFetch(`${API_BASE_URL}/inventory/gcp/projects`);
  return handleResponse<CloudScopeSummary[]>(res);
}

export async function listAwsAccounts(): Promise<CloudScopeSummary[]> {
  const res = await appFetch(`${API_BASE_URL}/inventory/aws/accounts`);
  return handleResponse<CloudScopeSummary[]>(res);
}

export async function analyzeAwsAccount(payload: {
  scope_id?: string | null;
  connection_id?: string | null;
  workload_assumptions?: WorkloadAssumptions;
  safety_buffer_percentage?: string;
  metric_window_days?: number;
}): Promise<SubscriptionOrProjectAnalysis> {
  const res = await appFetch(`${API_BASE_URL}/inventory/aws/analyze`, {
    method: "POST",
    headers: { "Content-Type": "application/json" },
    body: JSON.stringify({
      scope_id: payload.scope_id || null,
      connection_id: payload.connection_id || null,
      workload_assumptions: payload.workload_assumptions,
      safety_buffer_percentage: payload.safety_buffer_percentage || "10.0",
      metric_window_days: payload.metric_window_days ?? 30,
    }),
  });
  return handleResponse<SubscriptionOrProjectAnalysis>(res);
}

export async function analyzeGcpProject(payload: {
  scope_id?: string | null;
  workload_assumptions?: WorkloadAssumptions;
  safety_buffer_percentage?: string;
  metric_window_days?: number;
  refresh_telemetry?: boolean;
}): Promise<SubscriptionOrProjectAnalysis> {
  const res = await appFetch(`${API_BASE_URL}/inventory/gcp/analyze`, {
    method: "POST",
    headers: { "Content-Type": "application/json" },
    body: JSON.stringify({
      scope_id: payload.scope_id || null,
      workload_assumptions: payload.workload_assumptions,
      safety_buffer_percentage: payload.safety_buffer_percentage || "0.00",
      metric_window_days: payload.metric_window_days ?? 30,
      refresh_telemetry: payload.refresh_telemetry ?? false,
    }),
  });
  return handleResponse<SubscriptionOrProjectAnalysis>(res);
}

export async function compareMultiCloud(
  payload: MultiCloudComparisonRequest
): Promise<MultiCloudComparisonResponse> {
  const res = await appFetch(`${API_BASE_URL}/inventory/compare`, {
    method: "POST",
    headers: { "Content-Type": "application/json" },
    body: JSON.stringify(payload),
  });
  return handleResponse<MultiCloudComparisonResponse>(res);
}

// ----------------------------------------------------------------------------
// Centralized Monitoring, Telemetry, and Log Intelligence API
// ----------------------------------------------------------------------------

export async function getMonitoringOverview(
  payload: MonitoringQueryRequest,
  signal?: AbortSignal
): Promise<MonitoringOverviewResponse> {
  const res = await appFetch(`${API_BASE_URL}/monitoring/overview`, {
    method: "POST",
    headers: { "Content-Type": "application/json" },
    body: JSON.stringify(payload),
    signal,
  });
  return handleResponse<MonitoringOverviewResponse>(res);
}

export async function getResourceMonitoringDetail(
  payload: MonitoringQueryRequest
): Promise<ResourceDetailMonitoringResponse> {
  const res = await appFetch(`${API_BASE_URL}/monitoring/resource`, {
    method: "POST",
    headers: { "Content-Type": "application/json" },
    body: JSON.stringify(payload),
  });
  return handleResponse<ResourceDetailMonitoringResponse>(res);
}

export async function searchMonitoringLogs(
  payload: LogSearchRequest
): Promise<LogSearchResponse> {
  const res = await appFetch(`${API_BASE_URL}/monitoring/logs`, {
    method: "POST",
    headers: { "Content-Type": "application/json" },
    body: JSON.stringify(payload),
  });
  return handleResponse<LogSearchResponse>(res);
}

export async function getMonitoringSources(): Promise<MonitoringSourcesResponse> {
  const res = await appFetch(`${API_BASE_URL}/monitoring/sources`, {
    method: "GET",
    headers: { "Content-Type": "application/json" },
  });
  return handleResponse<MonitoringSourcesResponse>(res);
}

// ----------------------------------------------------------------------------
// Cloud Provider Connections Lifecycle API
// ----------------------------------------------------------------------------

export async function listConnections(): Promise<import("../types").CloudConnection[]> {
  const res = await appFetch(`${API_BASE_URL}/connections`, {
    method: "GET",
    headers: { "Content-Type": "application/json" },
  });
  return handleResponse<import("../types").CloudConnection[]>(res);
}

export async function validateConnection(
  payload: import("../types").ValidateConnectionRequest
): Promise<import("../types").ConnectionValidationResponse> {
  const controller = new AbortController();
  const timeoutId = setTimeout(() => controller.abort(), 25000);
  try {
    const res = await appFetch(`${API_BASE_URL}/connections/validate`, {
      method: "POST",
      headers: { "Content-Type": "application/json" },
      body: JSON.stringify(payload),
      signal: controller.signal,
    });
    return handleResponse<import("../types").ConnectionValidationResponse>(res);
  } catch (err) {
    if (err instanceof DOMException && err.name === "AbortError") {
      throw new Error("Validation probe timed out after 25 seconds.");
    }
    if (err instanceof TypeError && /fetch/i.test(err.message)) {
      throw new Error(
        "Unable to reach the validation service. Confirm the backend is running and retry."
      );
    }
    throw err;
  } finally {
    clearTimeout(timeoutId);
  }
}

export async function createConnection(
  payload: import("../types").CreateConnectionRequest
): Promise<import("../types").CloudConnection> {
  const res = await appFetch(`${API_BASE_URL}/connections`, {
    method: "POST",
    headers: { "Content-Type": "application/json" },
    body: JSON.stringify(payload),
  });
  return handleResponse<import("../types").CloudConnection>(res);
}

// ----------------------------------------------------------------------------
// Token Economics & AI Consumption Telemetry API
// ----------------------------------------------------------------------------

export async function getTokenEconomics(
  payload: MonitoringQueryRequest,
  signal?: AbortSignal
): Promise<import("../types").TokenEconomicsSummary> {
  const res = await appFetch(`${API_BASE_URL}/monitoring/token-economics`, {
    method: "POST",
    headers: { "Content-Type": "application/json" },
    body: JSON.stringify(payload),
    signal,
  });
  return handleResponse<import("../types").TokenEconomicsSummary>(res);
}

// ----------------------------------------------------------------------------
// Resource Configuration & Scope Selection APIs
// ----------------------------------------------------------------------------

export async function discoverScopes(
  connectionId: string,
  provider = "azure"
): Promise<import("../types").ScopeDiscoveryResponse> {
  const res = await appFetch(
    `${API_BASE_URL}/configuration/scopes/discover?connection_id=${encodeURIComponent(connectionId)}&provider=${encodeURIComponent(provider)}`,
    {
      method: "GET",
      headers: { "Content-Type": "application/json" },
    }
  );
  return handleResponse<import("../types").ScopeDiscoveryResponse>(res);
}

export async function getConfiguration(
  connectionId: string
): Promise<import("../types").ResourceConfigurationResponse | null> {
  const res = await appFetch(
    `${API_BASE_URL}/configuration?connection_id=${encodeURIComponent(connectionId)}`,
    {
      method: "GET",
      headers: { "Content-Type": "application/json" },
    }
  );
  if (res.status === 404) return null;
  return handleResponse<import("../types").ResourceConfigurationResponse>(res);
}

export async function saveConfiguration(
  data: import("../types").ResourceConfigurationCreate
): Promise<import("../types").ResourceConfigurationResponse> {
  const res = await appFetch(`${API_BASE_URL}/configuration`, {
    method: "POST",
    headers: { "Content-Type": "application/json" },
    body: JSON.stringify(data),
  });
  return handleResponse<import("../types").ResourceConfigurationResponse>(res);
}

export async function getConfigurationStatus(
  connectionId: string
): Promise<import("../types").ConfigurationStatusResponse> {
  const res = await appFetch(
    `${API_BASE_URL}/configuration/status?connection_id=${encodeURIComponent(connectionId)}`,
    {
      method: "GET",
      headers: { "Content-Type": "application/json" },
    }
  );
  return handleResponse<import("../types").ConfigurationStatusResponse>(res);
}

export async function checkIngestionReadiness(
  connectionId: string
): Promise<import("../types").IngestionReadinessResponse> {
  const res = await appFetch(
    `${API_BASE_URL}/ingestion/readiness?connection_id=${encodeURIComponent(connectionId)}`,
    {
      method: "GET",
      headers: { "Content-Type": "application/json" },
    }
  );
  return handleResponse<import("../types").IngestionReadinessResponse>(res);
}

export async function triggerIngestionRun(
  connectionId: string,
  triggeredBy = "operator"
): Promise<import("../types").IngestionRunResponse> {
  const res = await appFetch(`${API_BASE_URL}/ingestion/runs`, {
    method: "POST",
    headers: { "Content-Type": "application/json" },
    body: JSON.stringify({ connection_id: connectionId, triggered_by: triggeredBy }),
  });
  return handleResponse<import("../types").IngestionRunResponse>(res);
}

export async function listIngestionRuns(
  connectionId: string,
  limit = 10
): Promise<import("../types").IngestionRunSummaryResponse[]> {
  const res = await appFetch(
    `${API_BASE_URL}/ingestion/runs?connection_id=${encodeURIComponent(connectionId)}&limit=${limit}`,
    {
      method: "GET",
      headers: { "Content-Type": "application/json" },
    }
  );
  return handleResponse<import("../types").IngestionRunSummaryResponse[]>(res);
}

export async function retryIngestionRun(
  runId: string
): Promise<import("../types").IngestionRunResponse> {
  const res = await appFetch(`${API_BASE_URL}/ingestion/runs/${encodeURIComponent(runId)}/retry`, {
    method: "POST",
    headers: { "Content-Type": "application/json" },
  });
  return handleResponse<import("../types").IngestionRunResponse>(res);
}

// ----------------------------------------------------------------------------
// Databricks Multi-Workspace APIs
// ----------------------------------------------------------------------------

export async function listDatabricksConnections(): Promise<import("../types").DatabricksConnection[]> {
  const res = await appFetch(`${API_BASE_URL}/databricks/connections`, {
    method: "GET",
    headers: { "Content-Type": "application/json" },
  });
  return handleResponse<import("../types").DatabricksConnection[]>(res);
}

export async function getDatabricksConnection(
  connectionId: string
): Promise<import("../types").DatabricksConnection> {
  const res = await appFetch(`${API_BASE_URL}/databricks/connections/${encodeURIComponent(connectionId)}`, {
    method: "GET",
    headers: { "Content-Type": "application/json" },
  });
  return handleResponse<import("../types").DatabricksConnection>(res);
}

export async function testDatabricksConnection(
  connectionId: string
): Promise<import("../types").DatabricksConnectionTestResponse> {
  const res = await appFetch(`${API_BASE_URL}/databricks/connections/${encodeURIComponent(connectionId)}/test`, {
    method: "POST",
    headers: { "Content-Type": "application/json" },
  });
  return handleResponse<import("../types").DatabricksConnectionTestResponse>(res);
}

export async function testDatabricksConnectionPayload(
  payload: import("../types").DatabricksConnectionTestPayload
): Promise<import("../types").DatabricksConnectionTestResponse> {
  const res = await appFetch(`${API_BASE_URL}/databricks/connections/test`, {
    method: "POST",
    headers: { "Content-Type": "application/json" },
    body: JSON.stringify(payload),
    timeoutMs: 25_000,
  });
  return handleResponse<import("../types").DatabricksConnectionTestResponse>(res);
}

export async function saveDatabricksConnection(
  payload: import("../types").DatabricksConnectionUpsertPayload
): Promise<import("../types").DatabricksConnection> {
  const res = await appFetch(`${API_BASE_URL}/databricks/connections`, {
    method: "POST",
    headers: { "Content-Type": "application/json" },
    body: JSON.stringify(payload),
  });
  return handleResponse<import("../types").DatabricksConnection>(res);
}

export async function updateDatabricksCredentials(
  connectionId: string,
  payload: import("../types").DatabricksCredentialUpdatePayload
): Promise<import("../types").DatabricksConnection> {
  const res = await appFetch(
    `${API_BASE_URL}/databricks/connections/${encodeURIComponent(connectionId)}/credentials`,
    {
      method: "PUT",
      headers: { "Content-Type": "application/json" },
      body: JSON.stringify(payload),
    }
  );
  return handleResponse<import("../types").DatabricksConnection>(res);
}

export async function getWorkspaceDiscovery(
  connectionId: string
): Promise<import("../types").DatabricksWorkspaceDiscovery> {
  const res = await appFetch(`${API_BASE_URL}/databricks/connections/${encodeURIComponent(connectionId)}/discovery`, {
    method: "GET",
    headers: { "Content-Type": "application/json" },
  });
  return handleResponse<import("../types").DatabricksWorkspaceDiscovery>(res);
}

export async function refreshWorkspaceDiscovery(
  connectionId: string
): Promise<import("../types").DatabricksWorkspaceDiscovery> {
  const res = await appFetch(
    `${API_BASE_URL}/databricks/connections/${encodeURIComponent(connectionId)}/discovery/refresh`,
    {
      method: "POST",
      headers: { "Content-Type": "application/json" },
    }
  );
  return handleResponse<import("../types").DatabricksWorkspaceDiscovery>(res);
}

export async function getWorkspaceHealth(
  connectionId: string
): Promise<import("../types").DatabricksConnectionHealth> {
  const res = await appFetch(`${API_BASE_URL}/databricks/connections/${encodeURIComponent(connectionId)}/health`, {
    method: "GET",
    headers: { "Content-Type": "application/json" },
  });
  return handleResponse<import("../types").DatabricksConnectionHealth>(res);
}

export async function getWorkspaceCategoryResources(
  connectionId: string,
  category: string,
  limit = 50,
  offset = 0,
  forceRefresh = false,
  jobId?: number,
  pageToken?: string
): Promise<import("../types").DatabricksCategoryPageResponse> {
  const params = new URLSearchParams({
    limit: String(limit),
    offset: String(offset),
    force_refresh: String(forceRefresh),
  });
  if (jobId) params.append("job_id", String(jobId));
  if (pageToken) params.append("page_token", pageToken);
  const res = await appFetch(
    `${API_BASE_URL}/databricks/connections/${encodeURIComponent(connectionId)}/categories/${encodeURIComponent(category)}?${params.toString()}`,
    {
      method: "GET",
      headers: { "Content-Type": "application/json" },
    }
  );
  return handleResponse<import("../types").DatabricksCategoryPageResponse>(res);
}

export async function getWorkspaceUnityCatalog(
  connectionId: string,
  catalogName?: string,
  includePermissions = true,
  forceRefresh = false
): Promise<import("../types").UnityCatalogMetadataResponse> {
  const params = new URLSearchParams({
    include_permissions: String(includePermissions),
    force_refresh: String(forceRefresh),
  });
  if (catalogName) params.append("catalog_name", catalogName);
  const res = await appFetch(
    `${API_BASE_URL}/databricks/connections/${encodeURIComponent(connectionId)}/unity-catalog?${params.toString()}`,
    {
      method: "GET",
      headers: { "Content-Type": "application/json" },
    }
  );
  return handleResponse<import("../types").UnityCatalogMetadataResponse>(res);
}

export async function getWorkspaceSystemTables(
  connectionId: string,
  forceRefresh = false
): Promise<import("../types").SystemTablesMetadataResponse> {
  const params = new URLSearchParams({ force_refresh: String(forceRefresh) });
  const res = await appFetch(
    `${API_BASE_URL}/databricks/connections/${encodeURIComponent(connectionId)}/system-tables?${params.toString()}`,
    {
      method: "GET",
      headers: { "Content-Type": "application/json" },
    }
  );
  return handleResponse<import("../types").SystemTablesMetadataResponse>(res);
}

export async function getWorkspaceQueryHistory(
  connectionId: string,
  options?: {
    warehouseId?: string;
    status?: string;
    startTimeMs?: number;
    endTimeMs?: number;
    querySource?: string;
    maxResults?: number;
    pageToken?: string;
  }
): Promise<import("../types").LiveQueryHistoryResponse> {
  const params = new URLSearchParams();
  if (options?.warehouseId) params.append("warehouse_id", options.warehouseId);
  if (options?.status && options.status !== "all") params.append("status", options.status);
  if (options?.startTimeMs !== undefined && options.startTimeMs !== null) {
    params.append("start_time_ms", String(options.startTimeMs));
  }
  if (options?.endTimeMs !== undefined && options.endTimeMs !== null) {
    params.append("end_time_ms", String(options.endTimeMs));
  }
  if (options?.querySource && options.querySource !== "all") {
    params.append("query_source", options.querySource);
  }
  if (options?.maxResults) params.append("max_results", String(options.maxResults));
  if (options?.pageToken) params.append("page_token", options.pageToken);
  const qs = params.toString();
  const res = await appFetch(
    `${API_BASE_URL}/databricks/connections/${encodeURIComponent(connectionId)}/query-history${qs ? `?${qs}` : ""}`,
    {
      method: "GET",
      headers: { "Content-Type": "application/json" },
    }
  );
  return handleResponse<import("../types").LiveQueryHistoryResponse>(res);
}

// ----------------------------------------------------------------------------
// Milestone 3B/3D: FinOps Command Center 15-Module API Functions
// ----------------------------------------------------------------------------

export async function getFinOpsOverview(
  connectionId = "databricks-azure-dev",
  period = "month",
  environment?: string,
  workspaceId?: string,
  resourceId?: string,
  resourceType?: string
): Promise<import("../types").ExecutiveOverviewData> {
  const params = new URLSearchParams({ connection_id: connectionId, period });
  if (environment) params.append("environment", environment);
  if (workspaceId) params.append("workspace_id", workspaceId);
  if (resourceId) params.append("resource_id", resourceId);
  if (resourceType) params.append("resource_type", resourceType);
  const res = await appFetch(`${API_BASE_URL}/finops/overview?${params.toString()}`, {
    method: "GET",
    headers: { "Content-Type": "application/json" },
  });
  return handleResponse<import("../types").ExecutiveOverviewData>(res);
}

export async function getFinOpsCostExplorer(
  connectionId = "databricks-azure-dev",
  workspaceId?: string,
  resourceId?: string,
  resourceType?: string
): Promise<import("../types").CostExplorerData> {
  const params = new URLSearchParams({ connection_id: connectionId });
  if (workspaceId) params.append("workspace_id", workspaceId);
  if (resourceId) params.append("resource_id", resourceId);
  if (resourceType) params.append("resource_type", resourceType);
  const res = await appFetch(`${API_BASE_URL}/finops/cost-explorer?${params.toString()}`, {
    method: "GET",
    headers: { "Content-Type": "application/json" },
  });
  return handleResponse<import("../types").CostExplorerData>(res);
}

export async function getFinOpsQueryHistory(
  connectionId = "databricks-azure-dev",
  workspaceId?: string,
  warehouseId?: string,
  user?: string,
  status?: string,
  limit = 50,
  pageToken?: string | null,
  startTimeMs?: number | null,
  endTimeMs?: number | null
): Promise<import("../types").QueryHistoryData> {
  const params = new URLSearchParams({ connection_id: connectionId, limit: String(limit) });
  if (pageToken) params.append("page_token", pageToken);
  if (startTimeMs != null) params.append("start_time_ms", String(startTimeMs));
  if (endTimeMs != null) params.append("end_time_ms", String(endTimeMs));
  if (workspaceId) params.append("workspace_id", workspaceId);
  if (warehouseId) params.append("warehouse_id", warehouseId);
  if (user) params.append("user", user);
  if (status) params.append("status", status);
  const res = await appFetch(`${API_BASE_URL}/finops/query-history?${params.toString()}`, {
    method: "GET",
    headers: { "Content-Type": "application/json" },
  });
  return handleResponse<import("../types").QueryHistoryData>(res);
}

export async function getFinOpsSystemTables(
  connectionId = "databricks-azure-dev",
  workspaceId?: string
): Promise<import("../types").SystemTablesExplorerData> {
  const params = new URLSearchParams({ connection_id: connectionId });
  if (workspaceId) params.append("workspace_id", workspaceId);
  const res = await appFetch(`${API_BASE_URL}/finops/system-tables?${params.toString()}`, {
    method: "GET",
    headers: { "Content-Type": "application/json" },
  });
  return handleResponse<import("../types").SystemTablesExplorerData>(res);
}

export async function getFinOpsCostAllocation(
  connectionId = "databricks-azure-dev",
  workspaceId?: string,
  resourceId?: string,
  resourceType?: string
): Promise<import("../types").CostAllocationData> {
  const params = new URLSearchParams({ connection_id: connectionId });
  if (workspaceId) params.append("workspace_id", workspaceId);
  if (resourceId) params.append("resource_id", resourceId);
  if (resourceType) params.append("resource_type", resourceType);
  const res = await appFetch(`${API_BASE_URL}/finops/cost-allocation?${params.toString()}`, {
    method: "GET",
    headers: { "Content-Type": "application/json" },
  });
  return handleResponse<import("../types").CostAllocationData>(res);
}

export async function getFinOpsComputeWarehouses(
  connectionId = "databricks-azure-dev",
  workspaceId?: string,
  resourceId?: string,
  resourceType?: string
): Promise<import("../types").ComputeWarehousesData> {
  const params = new URLSearchParams({ connection_id: connectionId });
  if (workspaceId) params.append("workspace_id", workspaceId);
  if (resourceId) params.append("resource_id", resourceId);
  if (resourceType) params.append("resource_type", resourceType);
  const res = await appFetch(`${API_BASE_URL}/finops/compute-warehouses?${params.toString()}`, {
    method: "GET",
    headers: { "Content-Type": "application/json" },
  });
  return handleResponse<import("../types").ComputeWarehousesData>(res);
}

export async function getFinOpsAiEconomics(
  connectionId = "databricks-azure-dev",
  workspaceId?: string,
  resourceId?: string,
  resourceType?: string
): Promise<import("../types").AiEconomicsData> {
  const params = new URLSearchParams({ connection_id: connectionId });
  if (workspaceId) params.append("workspace_id", workspaceId);
  if (resourceId) params.append("resource_id", resourceId);
  if (resourceType) params.append("resource_type", resourceType);
  const res = await appFetch(`${API_BASE_URL}/finops/ai-economics?${params.toString()}`, {
    method: "GET",
    headers: { "Content-Type": "application/json" },
  });
  return handleResponse<import("../types").AiEconomicsData>(res);
}

export async function getFinOpsDataStorage(
  connectionId = "databricks-azure-dev",
  workspaceId?: string,
  resourceId?: string,
  resourceType?: string
): Promise<import("../types").DataStorageData> {
  const params = new URLSearchParams({ connection_id: connectionId });
  if (workspaceId) params.append("workspace_id", workspaceId);
  if (resourceId) params.append("resource_id", resourceId);
  if (resourceType) params.append("resource_type", resourceType);
  const res = await appFetch(`${API_BASE_URL}/finops/data-storage?${params.toString()}`, {
    method: "GET",
    headers: { "Content-Type": "application/json" },
  });
  return handleResponse<import("../types").DataStorageData>(res);
}

export async function getFinOpsNetworkCloud(
  connectionId = "databricks-azure-dev",
  workspaceId?: string,
  resourceId?: string,
  resourceType?: string
): Promise<import("../types").NetworkCloudData> {
  const params = new URLSearchParams({ connection_id: connectionId });
  if (workspaceId) params.append("workspace_id", workspaceId);
  if (resourceId) params.append("resource_id", resourceId);
  if (resourceType) params.append("resource_type", resourceType);
  const res = await appFetch(`${API_BASE_URL}/finops/network-cloud?${params.toString()}`, {
    method: "GET",
    headers: { "Content-Type": "application/json" },
  });
  return handleResponse<import("../types").NetworkCloudData>(res);
}

export async function getFinOpsOptimizationAdvisor(
  connectionId = "databricks-azure-dev",
  workspaceId?: string,
  resourceId?: string,
  resourceType?: string
): Promise<import("../types").OptimizationAdvisorData> {
  const params = new URLSearchParams({ connection_id: connectionId });
  if (workspaceId) params.append("workspace_id", workspaceId);
  if (resourceId) params.append("resource_id", resourceId);
  if (resourceType) params.append("resource_type", resourceType);
  const res = await appFetch(`${API_BASE_URL}/finops/optimization-advisor?${params.toString()}`, {
    method: "GET",
    headers: { "Content-Type": "application/json" },
  });
  return handleResponse<import("../types").OptimizationAdvisorData>(res);
}

export async function recordFinOpsRecommendationAction(
  decisionId: string,
  action: string,
  notes?: string
): Promise<import("../types").FinOpsDecisionItem> {
  const res = await appFetch(`${API_BASE_URL}/finops/optimization-advisor/${encodeURIComponent(decisionId)}/action`, {
    method: "POST",
    headers: { "Content-Type": "application/json" },
    body: JSON.stringify({ action, notes }),
  });
  return handleResponse<import("../types").FinOpsDecisionItem>(res);
}

export async function getFinOpsForecastBudgets(
  connectionId = "databricks-azure-dev",
  workspaceId?: string,
  resourceId?: string,
  resourceType?: string
): Promise<import("../types").ForecastBudgetsData> {
  const params = new URLSearchParams({ connection_id: connectionId });
  if (workspaceId) params.append("workspace_id", workspaceId);
  if (resourceId) params.append("resource_id", resourceId);
  if (resourceType) params.append("resource_type", resourceType);
  const res = await appFetch(`${API_BASE_URL}/finops/forecast-budgets?${params.toString()}`, {
    method: "GET",
    headers: { "Content-Type": "application/json" },
  });
  return handleResponse<import("../types").ForecastBudgetsData>(res);
}

export async function simulateFinOpsScenario(
  computeSavePct: number,
  tokenSavePct: number,
  growthPct: number
): Promise<import("../types").ScenarioSimulationResult> {
  const res = await appFetch(`${API_BASE_URL}/finops/forecast-budgets/simulate`, {
    method: "POST",
    headers: { "Content-Type": "application/json" },
    body: JSON.stringify({
      compute_save_pct: computeSavePct,
      token_save_pct: tokenSavePct,
      growth_pct: growthPct,
    }),
  });
  return handleResponse<import("../types").ScenarioSimulationResult>(res);
}

export async function getFinOpsAnomalyDetection(
  connectionId = "databricks-azure-dev",
  workspaceId?: string,
  resourceId?: string,
  resourceType?: string
): Promise<import("../types").AnomalyDetectionData> {
  const params = new URLSearchParams({ connection_id: connectionId });
  if (workspaceId) params.append("workspace_id", workspaceId);
  if (resourceId) params.append("resource_id", resourceId);
  if (resourceType) params.append("resource_type", resourceType);
  const res = await appFetch(`${API_BASE_URL}/finops/anomaly-detection?${params.toString()}`, {
    method: "GET",
    headers: { "Content-Type": "application/json" },
  });
  return handleResponse<import("../types").AnomalyDetectionData>(res);
}

export async function getFinOpsGovernancePolicies(
  connectionId = "databricks-azure-dev",
  workspaceId?: string,
  resourceId?: string,
  resourceType?: string
): Promise<import("../types").GovernancePoliciesData> {
  const params = new URLSearchParams({ connection_id: connectionId });
  if (workspaceId) params.append("workspace_id", workspaceId);
  if (resourceId) params.append("resource_id", resourceId);
  if (resourceType) params.append("resource_type", resourceType);
  const res = await appFetch(`${API_BASE_URL}/finops/governance-policies?${params.toString()}`, {
    method: "GET",
    headers: { "Content-Type": "application/json" },
  });
  return handleResponse<import("../types").GovernancePoliciesData>(res);
}

export async function getFinOpsShowbackChargeback(
  connectionId = "databricks-azure-dev",
  workspaceId?: string,
  resourceId?: string,
  resourceType?: string
): Promise<import("../types").ShowbackChargebackData> {
  const params = new URLSearchParams({ connection_id: connectionId });
  if (workspaceId) params.append("workspace_id", workspaceId);
  if (resourceId) params.append("resource_id", resourceId);
  if (resourceType) params.append("resource_type", resourceType);
  const res = await appFetch(`${API_BASE_URL}/finops/showback-chargeback?${params.toString()}`, {
    method: "GET",
    headers: { "Content-Type": "application/json" },
  });
  return handleResponse<import("../types").ShowbackChargebackData>(res);
}

export async function getFinOpsWorkloadEconomics(
  connectionId = "databricks-azure-dev",
  workspaceId?: string,
  resourceId?: string,
  resourceType?: string
): Promise<import("../types").WorkloadEconomicsData> {
  const params = new URLSearchParams({ connection_id: connectionId });
  if (workspaceId) params.append("workspace_id", workspaceId);
  if (resourceId) params.append("resource_id", resourceId);
  if (resourceType) params.append("resource_type", resourceType);
  const res = await appFetch(`${API_BASE_URL}/finops/workload-economics?${params.toString()}`, {
    method: "GET",
    headers: { "Content-Type": "application/json" },
  });
  return handleResponse<import("../types").WorkloadEconomicsData>(res);
}

export async function getFinOpsReportsAudit(
  connectionId = "databricks-azure-dev",
  workspaceId?: string,
  resourceId?: string,
  resourceType?: string
): Promise<import("../types").ReportsAuditData> {
  const params = new URLSearchParams({ connection_id: connectionId });
  if (workspaceId) params.append("workspace_id", workspaceId);
  if (resourceId) params.append("resource_id", resourceId);
  if (resourceType) params.append("resource_type", resourceType);
  const res = await appFetch(`${API_BASE_URL}/finops/reports-audit?${params.toString()}`, {
    method: "GET",
    headers: { "Content-Type": "application/json" },
  });
  return handleResponse<import("../types").ReportsAuditData>(res);
}

export async function getFinOpsSettingsIntegrations(
  connectionId = "databricks-azure-dev",
  workspaceId?: string,
  resourceId?: string,
  resourceType?: string
): Promise<import("../types").SettingsIntegrationsData> {
  const params = new URLSearchParams({ connection_id: connectionId });
  if (workspaceId) params.append("workspace_id", workspaceId);
  if (resourceId) params.append("resource_id", resourceId);
  if (resourceType) params.append("resource_type", resourceType);
  const res = await appFetch(`${API_BASE_URL}/finops/settings-integrations?${params.toString()}`, {
    method: "GET",
    headers: { "Content-Type": "application/json" },
  });
  return handleResponse<import("../types").SettingsIntegrationsData>(res);
}

export async function getFinOpsCanonicalKpi(
  metricId: string,
  connectionId = "databricks-azure-dev",
  workspaceId?: string,
  resourceId?: string,
  resourceType?: string
): Promise<import("../types").CanonicalKpiResponse> {
  const params = new URLSearchParams({ connection_id: connectionId });
  if (workspaceId) params.append("workspace_id", workspaceId);
  if (resourceId) params.append("resource_id", resourceId);
  if (resourceType) params.append("resource_type", resourceType);
  const res = await appFetch(
    `${API_BASE_URL}/finops/kpis/${encodeURIComponent(metricId)}?${params.toString()}`,
    {
      method: "GET",
      headers: { "Content-Type": "application/json" },
    }
  );
  return handleResponse<import("../types").CanonicalKpiResponse>(res);
}

// ============================================================================
// Milestone 3H: Live Databricks Financial Ingestion & Reconciliation Client
// ============================================================================

export async function getFinOpsIngestionStatus(
  connectionId = "databricks-azure-dev",
  workspaceId?: string
): Promise<import("../types").BillingIngestionStatusResponse> {
  const params = new URLSearchParams({ connection_id: connectionId });
  if (workspaceId) params.set("workspace_id", workspaceId);
  const res = await appFetch(`${API_BASE_URL}/finops/ingestion/status?${params.toString()}`, {
    method: "GET",
    headers: { "Content-Type": "application/json" },
  });
  return handleResponse<import("../types").BillingIngestionStatusResponse>(res);
}

export async function getFinOpsIngestionRuns(
  connectionId = "databricks-azure-dev",
  workspaceId?: string,
  limit = 20
): Promise<import("../types").BillingIngestionRunResponse[]> {
  const params = new URLSearchParams({ connection_id: connectionId, limit: String(limit) });
  if (workspaceId) params.append("workspace_id", workspaceId);
  const res = await appFetch(`${API_BASE_URL}/finops/ingestion/runs?${params.toString()}`, {
    method: "GET",
    headers: { "Content-Type": "application/json" },
  });
  return handleResponse<import("../types").BillingIngestionRunResponse[]>(res);
}

export async function validateFinOpsIngestion(
  workspaceId = "642006393507276",
  warehouseId = ""
): Promise<import("../types").IngestionValidateResponse> {
  const params = new URLSearchParams({ workspace_id: workspaceId, warehouse_id: warehouseId });
  const res = await appFetch(`${API_BASE_URL}/finops/ingestion/validate?${params.toString()}`, {
    method: "POST",
    headers: { "Content-Type": "application/json" },
  });
  return handleResponse<import("../types").IngestionValidateResponse>(res);
}

export async function previewFinOpsIngestion(
  workspaceId = "642006393507276",
  limit = 10
): Promise<import("../types").IngestionPreviewResponse> {
  const params = new URLSearchParams({ workspace_id: workspaceId, limit: String(limit) });
  const res = await appFetch(`${API_BASE_URL}/finops/ingestion/preview?${params.toString()}`, {
    method: "POST",
    headers: { "Content-Type": "application/json" },
  });
  return handleResponse<import("../types").IngestionPreviewResponse>(res);
}

export async function runFinOpsIngestion(
  payload: import("../types").IngestionRunCreateRequest
): Promise<import("../types").BillingIngestionRunResponse> {
  const res = await appFetch(`${API_BASE_URL}/finops/ingestion/run`, {
    method: "POST",
    headers: { "Content-Type": "application/json" },
    body: JSON.stringify(payload),
  });
  return handleResponse<import("../types").BillingIngestionRunResponse>(res);
}

export async function getFinOpsBillingSummary(
  connectionId = "databricks-azure-dev",
  workspaceId?: string,
  resourceId?: string
): Promise<import("../types").BillingSummaryResponse> {
  const params = new URLSearchParams({ connection_id: connectionId });
  if (workspaceId) params.append("workspace_id", workspaceId);
  if (resourceId) params.append("resource_id", resourceId);
  const res = await appFetch(`${API_BASE_URL}/finops/billing/summary?${params.toString()}`, {
    method: "GET",
    headers: { "Content-Type": "application/json" },
  });
  return handleResponse<import("../types").BillingSummaryResponse>(res);
}

export async function getFinOpsBillingUsage(
  connectionId = "databricks-azure-dev",
  workspaceId?: string,
  resourceId?: string,
  recordType?: string,
  limit = 50,
  offset = 0
): Promise<{ total: number; offset: number; limit: number; records: import("../types").BillingUsageRecord[] }> {
  const params = new URLSearchParams({
    connection_id: connectionId,
    limit: String(limit),
    offset: String(offset),
  });
  if (workspaceId) params.append("workspace_id", workspaceId);
  if (resourceId) params.append("resource_id", resourceId);
  if (recordType) params.append("record_type", recordType);
  params.append("envelope", "true");
  const res = await appFetch(`${API_BASE_URL}/finops/billing/usage?${params.toString()}`, {
    method: "GET",
    headers: { "Content-Type": "application/json" },
  });
  // Tolerates both the paginated envelope and a legacy bare list.
  return normalizeUsagePage(await handleResponse<unknown>(res), offset, limit);
}

export async function getFinOpsBillingPricing(
  connectionId = "databricks-azure-dev",
  skuName?: string,
  limit = 50
): Promise<{ total: number; records: import("../types").BillingPriceRecord[] }> {
  const params = new URLSearchParams({ connection_id: connectionId, limit: String(limit) });
  if (skuName) params.append("sku_name", skuName);
  params.append("envelope", "true");
  const res = await appFetch(`${API_BASE_URL}/finops/billing/pricing?${params.toString()}`, {
    method: "GET",
    headers: { "Content-Type": "application/json" },
  });
  return normalizePricePage(await handleResponse<unknown>(res));
}

export async function getFinOpsBillingReconciliation(
  connectionId = "databricks-azure-dev",
  workspaceId?: string
): Promise<import("../types").BillingReconciliationResponse> {
  const params = new URLSearchParams({ connection_id: connectionId });
  if (workspaceId) params.append("workspace_id", workspaceId);
  const res = await appFetch(`${API_BASE_URL}/finops/billing/reconciliation?${params.toString()}`, {
    method: "GET",
    headers: { "Content-Type": "application/json" },
  });
  return handleResponse<import("../types").BillingReconciliationResponse>(res);
}

export async function getFinOpsAiAnalysis(
  moduleId: string,
  connectionId = "databricks-azure-dev",
  workspaceId = "642006393507276",
  resourceId?: string,
  resourceType?: string
): Promise<import("../types").FinOpsAiAnalysis> {
  const params = new URLSearchParams({
    connection_id: connectionId,
    workspace_id: workspaceId,
  });
  if (resourceId) params.append("resource_id", resourceId);
  if (resourceType) params.append("resource_type", resourceType);
  const res = await appFetch(
    `${API_BASE_URL}/finops/ai-analysis/${encodeURIComponent(moduleId)}?${params.toString()}`,
    {
      method: "GET",
      headers: { "Content-Type": "application/json" },
    }
  );
  return handleResponse<import("../types").FinOpsAiAnalysis>(res);
}

export async function updateFinOpsAnomalyStatus(
  anomalyId: string,
  status: string
): Promise<{ anomaly_id: string; status: string; updated_at: string }> {
  const res = await appFetch(
    `${API_BASE_URL}/finops/anomalies/${encodeURIComponent(anomalyId)}/status`,
    {
      method: "POST",
      headers: { "Content-Type": "application/json" },
      body: JSON.stringify({ status }),
    }
  );
  return handleResponse<{ anomaly_id: string; status: string; updated_at: string }>(res);
}

// ---------------------------------------------------------------------------
// AWS Integration API Client
// ---------------------------------------------------------------------------

export async function testAwsConnection(data: {
  account_id: string;
  default_region?: string;
  auth_method?: string;
  access_key_id?: string;
  secret_access_key?: string;
  session_token?: string;
  profile?: string;
  role_arn?: string;
  external_id?: string;
}): Promise<import("../types").AwsTestConnectionResponse> {
  const res = await appFetch(`${API_BASE_URL}/aws/connections/test`, {
    method: "POST",
    headers: { "Content-Type": "application/json" },
    body: JSON.stringify(data),
  });
  return handleResponse<import("../types").AwsTestConnectionResponse>(res);
}

export async function getAwsAccount(): Promise<import("../types").AwsAccountIdentity> {
  const res = await appFetch(`${API_BASE_URL}/aws/account`, {
    method: "GET",
    headers: { "Content-Type": "application/json" },
  });
  return handleResponse<import("../types").AwsAccountIdentity>(res);
}

export async function getAwsRegions(params?: {
  all_regions?: boolean;
}): Promise<{ account_id: string; total_regions: number; regions: { region_name: string; opt_in_status: string }[] }> {
  const query = params?.all_regions ? "?all_regions=true" : "";
  const res = await appFetch(`${API_BASE_URL}/aws/regions${query}`, {
    method: "GET",
    headers: { "Content-Type": "application/json" },
  });
  return handleResponse<{ account_id: string; total_regions: number; regions: { region_name: string; opt_in_status: string }[] }>(res);
}

export async function getAwsResources(params?: {
  connection_id?: string;
  region?: string;
  category?: string;
  skip?: number;
  limit?: number;
}): Promise<import("../types").AwsDiscoveryResponse> {
  const searchParams = new URLSearchParams();
  if (params?.connection_id) searchParams.append("connection_id", params.connection_id);
  if (params?.region) searchParams.append("region", params.region);
  if (params?.category) searchParams.append("category", params.category);
  if (params?.skip !== undefined) searchParams.append("skip", String(params.skip));
  if (params?.limit !== undefined) searchParams.append("limit", String(params.limit));
  const qs = searchParams.toString();
  const url = `${API_BASE_URL}/aws/resources${qs ? `?${qs}` : ""}`;
  const res = await appFetch(url, {
    method: "GET",
    headers: { "Content-Type": "application/json" },
  });
  return handleResponse<import("../types").AwsDiscoveryResponse>(res);
}

export async function getAwsServicesStatus(): Promise<{ account_id: string; services: import("../types").AwsServiceStatus[] }> {
  const res = await appFetch(`${API_BASE_URL}/aws/services/status`, {
    method: "GET",
    headers: { "Content-Type": "application/json" },
  });
  return handleResponse<{ account_id: string; services: import("../types").AwsServiceStatus[] }>(res);
}

export async function getAwsFindings(): Promise<{ account_id: string; total_findings: number; findings: import("../types").AwsFindingItem[] }> {
  const res = await appFetch(`${API_BASE_URL}/aws/findings`, {
    method: "GET",
    headers: { "Content-Type": "application/json" },
  });
  return handleResponse<{ account_id: string; total_findings: number; findings: import("../types").AwsFindingItem[] }>(res);
}

export async function getAwsCostSummary(
  metric?: import("../types").AwsCostMetricType,
  connectionId?: string
): Promise<import("../types").AwsCostSummary> {
  const sp = new URLSearchParams();
  if (metric) sp.append("metric", metric);
  if (connectionId) sp.append("connection_id", connectionId);
  const qs = sp.toString();
  const res = await appFetch(`${API_BASE_URL}/aws/cost/summary${qs ? `?${qs}` : ""}`, {
    method: "GET",
    headers: { "Content-Type": "application/json" },
  });
  return handleResponse<import("../types").AwsCostSummary>(res);
}

export async function getAwsCostTrend(
  startDate: string,
  endDate: string,
  metric?: import("../types").AwsCostMetricType,
  granularity: "DAILY" | "MONTHLY" = "DAILY"
): Promise<import("../types").AwsCostRecord[]> {
  const sp = new URLSearchParams({ start_date: startDate, end_date: endDate, granularity });
  if (metric) sp.append("metric", metric);
  const res = await appFetch(`${API_BASE_URL}/aws/cost/trend?${sp.toString()}`, {
    method: "GET",
    headers: { "Content-Type": "application/json" },
  });
  return handleResponse<import("../types").AwsCostRecord[]>(res);
}

export async function getAwsCostBreakdown(
  startDate: string,
  endDate: string,
  dimension: string = "SERVICE",
  metric?: import("../types").AwsCostMetricType
): Promise<import("../types").AwsCostBreakdownItem[]> {
  const sp = new URLSearchParams({ start_date: startDate, end_date: endDate, dimension });
  if (metric) sp.append("metric", metric);
  const res = await appFetch(`${API_BASE_URL}/aws/cost/breakdown?${sp.toString()}`, {
    method: "GET",
    headers: { "Content-Type": "application/json" },
  });
  return handleResponse<import("../types").AwsCostBreakdownItem[]>(res);
}

export async function getAwsCostForecast(
  startDate: string,
  endDate: string,
  metric?: import("../types").AwsCostMetricType
): Promise<import("../types").AwsCostForecast | null> {
  const sp = new URLSearchParams({ start_date: startDate, end_date: endDate });
  if (metric) sp.append("metric", metric);
  const res = await appFetch(`${API_BASE_URL}/aws/cost/forecast?${sp.toString()}`, {
    method: "GET",
    headers: { "Content-Type": "application/json" },
  });
  return handleResponse<import("../types").AwsCostForecast | null>(res);
}

export async function getAwsMetricsSummary(
  lookbackHours: number = 24
): Promise<import("../types").AwsResourceUtilizationSummary> {
  const res = await appFetch(`${API_BASE_URL}/aws/metrics/summary?lookback_hours=${lookbackHours}`, {
    method: "GET",
    headers: { "Content-Type": "application/json" },
  });
  return handleResponse<import("../types").AwsResourceUtilizationSummary>(res);
}

export async function getAwsIndividualResourceMetrics(
  resourceId: string,
  lookbackHours: number = 24,
  region: string = "eu-north-1",
  resourceType: string = "AWS::Lambda::Function"
): Promise<import("../types").AwsResourceMetricSeries[]> {
  const sp = new URLSearchParams({
    lookback_hours: String(lookbackHours),
    region,
    resource_type: resourceType,
  });
  const res = await appFetch(
    `${API_BASE_URL}/aws/metrics/${encodeURIComponent(resourceId)}?${sp.toString()}`,
    {
      method: "GET",
      headers: { "Content-Type": "application/json" },
    }
  );
  return handleResponse<import("../types").AwsResourceMetricSeries[]>(res);
}

export async function getAwsPricingEstimate(
  resourceType: string = "AWS::EC2::Instance",
  region: string = "eu-north-1",
  resourceName: string = "default-resource"
): Promise<import("../types").AwsPricingEstimate> {
  const sp = new URLSearchParams({ resource_type: resourceType, region, resource_name: resourceName });
  const res = await appFetch(`${API_BASE_URL}/aws/pricing/estimate?${sp.toString()}`, {
    method: "GET",
    headers: { "Content-Type": "application/json" },
  });
  return handleResponse<import("../types").AwsPricingEstimate>(res);
}

export async function getAwsCurReadiness(
  bucket: string = "finops-cost-reports-435305479688"
): Promise<import("../types").AwsCurReadiness> {
  const sp = new URLSearchParams({ bucket });
  const res = await appFetch(`${API_BASE_URL}/aws/cur/readiness?${sp.toString()}`, {
    method: "GET",
    headers: { "Content-Type": "application/json" },
  });
  return handleResponse<import("../types").AwsCurReadiness>(res);
}

export async function getAwsSyncHealth(): Promise<import("../types").AwsSyncHealthStatus> {
  const res = await appFetch(`${API_BASE_URL}/aws/sync/health`, {
    method: "GET",
    headers: { "Content-Type": "application/json" },
  });
  return handleResponse<import("../types").AwsSyncHealthStatus>(res);
}

export async function previewAwsSync(
  request: import("../types").AwsSyncPreviewRequest
): Promise<import("../types").AwsSyncPreviewResponse> {
  const res = await appFetch(`${API_BASE_URL}/aws/sync/preview`, {
    method: "POST",
    headers: { "Content-Type": "application/json" },
    body: JSON.stringify(request),
  });
  return handleResponse<import("../types").AwsSyncPreviewResponse>(res);
}

export async function approveAndRunAwsSync(
  token: import("../types").AwsSyncApprovalToken
): Promise<import("../types").AwsSyncRunResult> {
  const res = await appFetch(`${API_BASE_URL}/aws/sync/approve-and-run`, {
    method: "POST",
    headers: { "Content-Type": "application/json" },
    body: JSON.stringify(token),
  });
  return handleResponse<import("../types").AwsSyncRunResult>(res);
}

export async function getAwsSyncHistory(): Promise<import("../types").AwsSyncRunResult[]> {
  const res = await appFetch(`${API_BASE_URL}/aws/sync/history`, {
    method: "GET",
    headers: { "Content-Type": "application/json" },
  });
  return handleResponse<import("../types").AwsSyncRunResult[]>(res);
}

export async function getDatabricksJobIntelligence(
  connectionId: string,
  runsLimit: number = 10,
  refresh: boolean = false
): Promise<import("../types").DatabricksJobIntelligenceResponse> {
  const res = await appFetch(
    `${API_BASE_URL}/databricks/connections/${encodeURIComponent(connectionId)}/jobs-intelligence?runs_limit=${runsLimit}&refresh=${refresh}`,
    {
      method: "GET",
      headers: { "Content-Type": "application/json" },
    }
  );
  return handleResponse<import("../types").DatabricksJobIntelligenceResponse>(res);
}

export async function refreshDatabricksJobIntelligence(
  connectionId: string,
  runsLimit: number = 10
): Promise<import("../types").DatabricksJobIntelligenceResponse> {
  const res = await appFetch(
    `${API_BASE_URL}/databricks/connections/${encodeURIComponent(connectionId)}/jobs-intelligence/refresh?runs_limit=${runsLimit}`,
    {
      method: "POST",
      headers: { "Content-Type": "application/json" },
    }
  );
  return handleResponse<import("../types").DatabricksJobIntelligenceResponse>(res);
}

export async function getDatabricksSourceIntelligence(
  connectionId: string,
  jobId?: string
): Promise<import("../types").DatabricksSourceIntelligenceResponse> {
  const qs = jobId ? `?job_id=${encodeURIComponent(jobId)}` : "";
  const res = await appFetch(
    `${API_BASE_URL}/databricks/connections/${encodeURIComponent(connectionId)}/source-intelligence${qs}`,
    {
      method: "GET",
      headers: { "Content-Type": "application/json" },
    }
  );
  return handleResponse<import("../types").DatabricksSourceIntelligenceResponse>(res);
}

export async function refreshDatabricksSourceIntelligence(
  connectionId: string,
  includeStandaloneSample: boolean = true
): Promise<import("../types").DatabricksSourceIntelligenceResponse> {
  const res = await appFetch(
    `${API_BASE_URL}/databricks/connections/${encodeURIComponent(connectionId)}/source-intelligence/refresh?include_standalone_sample=${includeStandaloneSample}`,
    {
      method: "POST",
      headers: { "Content-Type": "application/json" },
    }
  );
  return handleResponse<import("../types").DatabricksSourceIntelligenceResponse>(res);
}

export async function getDatabricksComputePerformance(
  connectionId: string,
  jobId?: string
): Promise<import("../types").DatabricksComputePerformanceResponse> {
  const query = jobId ? `?job_id=${encodeURIComponent(jobId)}` : "";
  const res = await appFetch(
    `${API_BASE_URL}/databricks/connections/${encodeURIComponent(connectionId)}/compute-performance${query}`,
    { method: "GET", headers: { "Content-Type": "application/json" } }
  );
  return handleResponse<import("../types").DatabricksComputePerformanceResponse>(res);
}

export async function refreshDatabricksComputePerformance(
  connectionId: string
): Promise<import("../types").DatabricksComputePerformanceResponse> {
  const res = await appFetch(
    `${API_BASE_URL}/databricks/connections/${encodeURIComponent(connectionId)}/compute-performance/refresh`,
    { method: "POST", headers: { "Content-Type": "application/json" } }
  );
  return handleResponse<import("../types").DatabricksComputePerformanceResponse>(res);
}

export async function getDatabricksCostAnalysis(
  connectionId: string,
  jobId?: string
): Promise<import("../types").DatabricksCostAnalysisResponse> {
  const query = jobId ? `?job_id=${encodeURIComponent(jobId)}` : "";
  const res = await appFetch(
    `${API_BASE_URL}/databricks/connections/${encodeURIComponent(connectionId)}/cost-analysis${query}`,
    { method: "GET", headers: { "Content-Type": "application/json" } }
  );
  return handleResponse<import("../types").DatabricksCostAnalysisResponse>(res);
}

export async function getDatabricksOptimizationRecommendations(
  connectionId: string,
  jobId?: string
): Promise<import("../types").DatabricksOptimizationAnalysisResponse> {
  const query = jobId ? `?job_id=${encodeURIComponent(jobId)}` : "";
  const res = await appFetch(
    `${API_BASE_URL}/databricks/connections/${encodeURIComponent(connectionId)}/optimization-recommendations${query}`,
    { method: "GET", headers: { "Content-Type": "application/json" } }
  );
  return handleResponse<import("../types").DatabricksOptimizationAnalysisResponse>(res);
}

export async function generateDatabricksOptimizationRecommendations(
  connectionId: string,
  forceRegenerate = false
): Promise<import("../types").DatabricksOptimizationAnalysisResponse> {
  const res = await appFetch(
    `${API_BASE_URL}/databricks/connections/${encodeURIComponent(connectionId)}/optimization-recommendations/generate`,
    {
      method: "POST",
      headers: { "Content-Type": "application/json" },
      body: JSON.stringify({ force_regenerate: forceRegenerate }),
    }
  );
  return handleResponse<import("../types").DatabricksOptimizationAnalysisResponse>(res);
}

export async function enrichDatabricksOptimizationRecommendations(
  connectionId: string,
  payload: {
    analysis_mode: "metadata_only" | "source_assisted";
    model?: string;
    human_approved: boolean;
    approval_note?: string;
  }
): Promise<import("../types").DatabricksOptimizationAnalysisResponse> {
  const res = await appFetch(
    `${API_BASE_URL}/databricks/connections/${encodeURIComponent(connectionId)}/optimization-recommendations/enrich`,
    {
      method: "POST",
      headers: { "Content-Type": "application/json" },
      body: JSON.stringify(payload),
    }
  );
  return handleResponse<import("../types").DatabricksOptimizationAnalysisResponse>(res);
}
// Phase N1 Cross-Platform Web Push & Notification APIs
export interface WebPushConfig {
  enabled: boolean;
  configured: boolean;
  public_key?: string | null;
  ttl_seconds: number;
  max_devices_per_user: number;
  supported_categories: string[];
}

export interface WebPushSubscriptionItem {
  id: string;
  device_label: string;
  browser_name?: string | null;
  os_name?: string | null;
  enabled: boolean;
  failure_count: number;
  last_push_status_code?: number | null;
  last_push_at?: string | null;
  created_at: string;
}

export interface WebPushTestResponse {
  event_id: string;
  status: "scheduled" | "dispatched" | "no_active_devices" | "push_disabled";
  scheduled_for: string;
  is_synthetic: boolean;
  accepted_devices: number;
  failed_devices: number;
  message: string;
}

export interface PersistedNotificationEvent {
  id: string;
  cloud_provider: string;
  connection_id?: string | null;
  workspace_or_resource_ref?: string | null;
  category: string;
  severity: string;
  title: string;
  body: string;
  internal_destination: string;
  is_synthetic: boolean;
  is_read: boolean;
  outbox_status: string;
  deliver_after: string;
  dispatched_at?: string | null;
  event_timestamp: string;
}

export interface NotificationPreferences {
  desktop_enabled: boolean;
  mobile_enabled: boolean;
  enabled_categories: string[];
  minimum_severity: "info" | "warning" | "high" | "critical";
  quiet_hours_start?: string | null;
  quiet_hours_end?: string | null;
  timezone: string;
}

export async function getPushConfig(): Promise<WebPushConfig> {
  const res = await appFetch(`${API_BASE_URL}/notifications/push/config`, {
    method: "GET",
    headers: { "Content-Type": "application/json" },
  });
  return handleResponse<WebPushConfig>(res);
}

export async function subscribePushDevice(payload: {
  endpoint: string;
  keys: { p256dh: string; auth: string };
  device_label: string;
  browser_name?: string;
  os_name?: string;
}): Promise<WebPushSubscriptionItem> {
  const res = await appFetch(`${API_BASE_URL}/notifications/push/subscribe`, {
    method: "POST",
    headers: { "Content-Type": "application/json" },
    body: JSON.stringify(payload),
  });
  return handleResponse<WebPushSubscriptionItem>(res);
}

export async function listPushSubscriptions(): Promise<{
  subscriptions: WebPushSubscriptionItem[];
}> {
  const res = await appFetch(`${API_BASE_URL}/notifications/push/subscriptions`, {
    method: "GET",
    headers: { "Content-Type": "application/json" },
  });
  return handleResponse<{ subscriptions: WebPushSubscriptionItem[] }>(res);
}

export async function deletePushSubscription(subscriptionId: string): Promise<void> {
  const res = await appFetch(
    `${API_BASE_URL}/notifications/push/subscriptions/${encodeURIComponent(subscriptionId)}`,
    { method: "DELETE" }
  );
  if (!res.ok) {
    throw new Error(`Failed to remove device (${res.status})`);
  }
}

export async function sendOrSchedulePushTest(payload: {
  delay_seconds: number;
  synthetic_spending_initial?: number;
  synthetic_budget?: number;
  synthetic_spending_after?: number;
}): Promise<WebPushTestResponse> {
  const res = await appFetch(`${API_BASE_URL}/notifications/push/test`, {
    method: "POST",
    headers: { "Content-Type": "application/json" },
    body: JSON.stringify(payload),
  });
  return handleResponse<WebPushTestResponse>(res);
}

export async function cancelScheduledPushTest(eventId: string): Promise<{ cancelled: boolean }> {
  const res = await appFetch(
    `${API_BASE_URL}/notifications/push/test/${encodeURIComponent(eventId)}/cancel`,
    { method: "POST", headers: { "Content-Type": "application/json" } }
  );
  return handleResponse<{ cancelled: boolean }>(res);
}

export async function getNotificationHistory(): Promise<{
  unread_count: number;
  items: PersistedNotificationEvent[];
}> {
  const res = await appFetch(`${API_BASE_URL}/notifications/history`, {
    method: "GET",
    headers: { "Content-Type": "application/json" },
  });
  return handleResponse<{ unread_count: number; items: PersistedNotificationEvent[] }>(res);
}

export async function getNotificationPreferences(): Promise<NotificationPreferences> {
  const res = await appFetch(`${API_BASE_URL}/notifications/preferences`, {
    method: "GET",
    headers: { "Content-Type": "application/json" },
  });
  return handleResponse<NotificationPreferences>(res);
}

export async function updateNotificationPreferences(
  patch: Partial<NotificationPreferences>
): Promise<NotificationPreferences> {
  const res = await appFetch(`${API_BASE_URL}/notifications/preferences`, {
    method: "PATCH",
    headers: { "Content-Type": "application/json" },
    body: JSON.stringify(patch),
  });
  return handleResponse<NotificationPreferences>(res);
}

export async function markNotificationRead(id: string): Promise<void> {
  const res = await appFetch(
    `${API_BASE_URL}/notifications/${encodeURIComponent(id)}/read`,
    { method: "PATCH", headers: { "Content-Type": "application/json" } }
  );
  await handleResponse<{ read: boolean }>(res);
}

export async function markAllNotificationsRead(): Promise<void> {
  const res = await appFetch(`${API_BASE_URL}/notifications/read-all`, {
    method: "POST",
    headers: { "Content-Type": "application/json" },
  });
  await handleResponse<{ updated: number }>(res);
}

export async function getDatabricksOptimizationRoadmap(
  connectionId: string,
  jobId?: string
): Promise<import("../types").DatabricksOptimizationRoadmapResponse> {
  const query = jobId ? `?job_id=${encodeURIComponent(jobId)}` : "";
  const res = await appFetch(
    `${API_BASE_URL}/databricks/connections/${encodeURIComponent(connectionId)}/optimization-roadmap${query}`,
    { method: "GET", headers: { "Content-Type": "application/json" } }
  );
  return handleResponse<import("../types").DatabricksOptimizationRoadmapResponse>(res);
}

export async function optimizeSingleDatabricksJob(
  connectionId: string,
  jobId: string,
  payload: {
    use_ai: boolean;
    human_approved: boolean;
    approval_note?: string;
    force_refresh?: boolean;
  }
): Promise<import("../types").DatabricksOptimizationAnalysisResponse> {
  const res = await appFetch(
    `${API_BASE_URL}/databricks/connections/${encodeURIComponent(connectionId)}/jobs/${encodeURIComponent(jobId)}/optimize`,
    {
      method: "POST",
      headers: { "Content-Type": "application/json" },
      body: JSON.stringify(payload),
    }
  );
  return handleResponse<import("../types").DatabricksOptimizationAnalysisResponse>(res);
}

// ============================================================================
// Phase D9: Multi-Cloud Workload Optimization & Enterprise Access Requests
// ============================================================================

export async function listNormalizedWorkloads(params?: {
  provider?: string;
  connection_id?: string;
}): Promise<{
  workloads: import("../types/accessRequests").NormalizedWorkloadSummary[];
  total: number;
  last_synced_at?: string | null;
}> {
  const qs = new URLSearchParams();
  if (params?.provider) qs.append("provider", params.provider);
  if (params?.connection_id) qs.append("connection_id", params.connection_id);
  const query = qs.toString() ? `?${qs.toString()}` : "";
  const res = await appFetch(`${API_BASE_URL}/workload-optimization/workloads${query}`, {
    method: "GET",
    headers: { "Content-Type": "application/json" },
  });
  return handleResponse(res);
}

export async function getWorkloadPermissions(
  workloadIdOrKey: string
): Promise<import("../types/accessRequests").WorkloadPermissionsResponse> {
  const res = await appFetch(
    `${API_BASE_URL}/workload-optimization/workloads/${encodeURIComponent(workloadIdOrKey)}/permissions`,
    { method: "GET", headers: { "Content-Type": "application/json" } }
  );
  return handleResponse(res);
}

export async function checkWorkloadAccess(
  workloadIdOrKey: string,
  payload: { connection_id: string; workspace_id?: string | null; provider?: string | null }
): Promise<import("../types/accessRequests").WorkloadPermissionsResponse> {
  const res = await appFetch(
    `${API_BASE_URL}/workload-optimization/workloads/${encodeURIComponent(workloadIdOrKey)}/check-access`,
    {
      method: "POST",
      headers: { "Content-Type": "application/json" },
      body: JSON.stringify(payload),
    }
  );
  return handleResponse(res);
}

export async function listAccessRequests(params?: {
  status?: string;
  provider?: string;
  search?: string;
}): Promise<import("../types/accessRequests").AccessRequestListResponse> {
  const qs = new URLSearchParams();
  if (params?.status) qs.append("status", params.status);
  if (params?.provider) qs.append("provider", params.provider);
  if (params?.search) qs.append("search", params.search);
  const query = qs.toString() ? `?${qs.toString()}` : "";
  const res = await appFetch(`${API_BASE_URL}/access-requests${query}`, {
    method: "GET",
    headers: { "Content-Type": "application/json" },
  });
  return handleResponse(res);
}

export async function getAccessRequestDetail(
  requestId: string
): Promise<import("../types/accessRequests").AccessRequestDetail> {
  const res = await appFetch(
    `${API_BASE_URL}/access-requests/${encodeURIComponent(requestId)}`,
    { method: "GET", headers: { "Content-Type": "application/json" } }
  );
  return handleResponse(res);
}

export async function createAccessRequest(
  payload: import("../types/accessRequests").AccessRequestCreateRequest
): Promise<import("../types/accessRequests").AccessRequestDetail> {
  const res = await appFetch(`${API_BASE_URL}/access-requests`, {
    method: "POST",
    headers: { "Content-Type": "application/json" },
    body: JSON.stringify(payload),
  });
  return handleResponse(res);
}

export async function approveAccessRequest(
  requestId: string,
  comments?: string
): Promise<import("../types/accessRequests").AccessRequestDetail> {
  const res = await appFetch(
    `${API_BASE_URL}/access-requests/${encodeURIComponent(requestId)}/approve`,
    {
      method: "POST",
      headers: { "Content-Type": "application/json" },
      body: JSON.stringify({ comments: comments || null }),
    }
  );
  return handleResponse(res);
}

export async function rejectAccessRequest(
  requestId: string,
  comments?: string
): Promise<import("../types/accessRequests").AccessRequestDetail> {
  const res = await appFetch(
    `${API_BASE_URL}/access-requests/${encodeURIComponent(requestId)}/reject`,
    {
      method: "POST",
      headers: { "Content-Type": "application/json" },
      body: JSON.stringify({ comments: comments || null }),
    }
  );
  return handleResponse(res);
}

export async function requestMoreAccessInfo(
  requestId: string,
  comments: string
): Promise<import("../types/accessRequests").AccessRequestDetail> {
  const res = await appFetch(
    `${API_BASE_URL}/access-requests/${encodeURIComponent(requestId)}/request-information`,
    {
      method: "POST",
      headers: { "Content-Type": "application/json" },
      body: JSON.stringify({ comments }),
    }
  );
  return handleResponse(res);
}

export async function remindAccessRequest(
  requestId: string
): Promise<import("../types/accessRequests").AccessRequestDetail> {
  const res = await appFetch(
    `${API_BASE_URL}/access-requests/${encodeURIComponent(requestId)}/remind`,
    { method: "POST", headers: { "Content-Type": "application/json" } }
  );
  return handleResponse(res);
}

export async function cancelAccessRequest(
  requestId: string,
  reason?: string
): Promise<import("../types/accessRequests").AccessRequestDetail> {
  const res = await appFetch(
    `${API_BASE_URL}/access-requests/${encodeURIComponent(requestId)}/cancel`,
    {
      method: "POST",
      headers: { "Content-Type": "application/json" },
      body: JSON.stringify({ reason: reason || null }),
    }
  );
  return handleResponse(res);
}

export async function revalidateAccessRequest(
  requestId: string
): Promise<import("../types/accessRequests").AccessRequestRevalidateResponse> {
  const res = await appFetch(
    `${API_BASE_URL}/access-requests/${encodeURIComponent(requestId)}/revalidate`,
    { method: "POST", headers: { "Content-Type": "application/json" } }
  );
  return handleResponse(res);
}

// ----------------------------------------------------------------------------
// Microsoft Organizational SSO & One-Click Access Requests (Phase D9.3)
// ----------------------------------------------------------------------------

export async function getMicrosoftAccountStatus(): Promise<
  import("../types/accessRequests").MicrosoftAccountStatusResponse
> {
  const res = await appFetch(`${API_BASE_URL}/auth/microsoft/status`);
  return handleResponse(res);
}

export async function initiateMicrosoftLogin(payload: {
  return_to?: string | null;
  pending_request_context?: Record<string, unknown> | null;
}): Promise<import("../types/accessRequests").MicrosoftLoginInitResponse> {
  const res = await appFetch(`${API_BASE_URL}/auth/microsoft/login`, {
    method: "POST",
    headers: { "Content-Type": "application/json" },
    body: JSON.stringify(payload),
  });
  return handleResponse(res);
}

export async function disconnectMicrosoftAccount(): Promise<{ status: string; message: string }> {
  const res = await appFetch(`${API_BASE_URL}/auth/microsoft/disconnect`, {
    method: "POST",
    headers: { "Content-Type": "application/json" },
  });
  return handleResponse(res);
}

export async function oneClickAccessRequest(
  payload: import("../types/accessRequests").OneClickAccessRequestInput
): Promise<import("../types/accessRequests").AccessRequestDetail> {
  const res = await appFetch(`${API_BASE_URL}/access-requests/one-click`, {
    method: "POST",
    headers: { "Content-Type": "application/json" },
    body: JSON.stringify(payload),
  });
  return handleResponse(res);
}

export async function oneClickBatchAccessRequest(
  payload: import("../types/accessRequests").OneClickBatchAccessRequestInput
): Promise<import("../types/accessRequests").OneClickBatchResponse> {
  const res = await appFetch(`${API_BASE_URL}/access-requests/one-click-batch`, {
    method: "POST",
    headers: { "Content-Type": "application/json" },
    body: JSON.stringify(payload),
  });
  return handleResponse(res);
}

export async function retryAccessRequestEmail(
  requestId: string,
  useMicrosoftDelegated = false
): Promise<import("../types/accessRequests").AccessRequestDetail> {
  const res = await appFetch(
    `${API_BASE_URL}/access-requests/${encodeURIComponent(requestId)}/retry-email?use_microsoft_delegated=${useMicrosoftDelegated}`,
    { method: "POST", headers: { "Content-Type": "application/json" } }
  );
  return handleResponse(res);
}

// ----------------------------------------------------------------------------
// AWS Network Intelligence, Logs, CloudTrail & Bedrock Observability (D9.6.2A)
// ----------------------------------------------------------------------------

export async function getAwsNetworkIntelligence(
  connectionId: string,
  params?: { regions?: string; days?: number; refresh?: boolean }
): Promise<import("../types/awsObservability").AwsNetworkIntelligenceResponse> {
  const qs = new URLSearchParams({ connection_id: connectionId });
  if (params?.regions) qs.append("regions", params.regions);
  if (params?.days) qs.append("days", String(params.days));
  if (params?.refresh) qs.append("refresh", "true");
  const res = await appFetch(`${API_BASE_URL}/aws/observability/network?${qs.toString()}`);
  return handleResponse(res);
}

export async function getAwsLogsObservability(
  connectionId: string,
  params?: {
    regions?: string;
    logGroupName?: string;
    logStreamName?: string;
    startTime?: string;
    endTime?: string;
    searchQuery?: string;
    nextToken?: string;
    limit?: number;
  }
): Promise<import("../types/awsObservability").AwsLogsResponse> {
  const qs = new URLSearchParams({ connection_id: connectionId });
  if (params?.regions) qs.append("regions", params.regions);
  if (params?.logGroupName) qs.append("log_group_name", params.logGroupName);
  if (params?.logStreamName) qs.append("log_stream_name", params.logStreamName);
  if (params?.startTime) qs.append("start_time", params.startTime);
  if (params?.endTime) qs.append("end_time", params.endTime);
  if (params?.searchQuery) qs.append("search_query", params.searchQuery);
  if (params?.nextToken) qs.append("next_token", params.nextToken);
  if (params?.limit) qs.append("limit", String(params.limit));
  const res = await appFetch(`${API_BASE_URL}/aws/observability/logs?${qs.toString()}`);
  return handleResponse(res);
}

export async function getAwsCloudTrailEvents(
  connectionId: string,
  params?: { regions?: string; maxResults?: number }
): Promise<import("../types/awsObservability").AwsCloudTrailResponse> {
  const qs = new URLSearchParams({ connection_id: connectionId });
  if (params?.regions) qs.append("regions", params.regions);
  if (params?.maxResults) qs.append("max_results", String(params.maxResults));
  const res = await appFetch(`${API_BASE_URL}/aws/observability/cloudtrail?${qs.toString()}`);
  return handleResponse(res);
}

export async function getAwsBedrockObservability(
  connectionId: string,
  region = "eu-north-1"
): Promise<import("../types/awsObservability").AwsBedrockObservabilityResponse> {
  const qs = new URLSearchParams({ connection_id: connectionId, region });
  const res = await appFetch(`${API_BASE_URL}/aws/observability/bedrock?${qs.toString()}`);
  return handleResponse(res);
}

export async function getAwsDatabaseIntelligence(
  connectionId: string,
  opts?: { refresh?: boolean; includeMetrics?: boolean; regions?: string }
): Promise<import("../types/awsDatabases").AwsDatabaseIntelligenceResponse> {
  const qs = new URLSearchParams({
    connection_id: connectionId,
    refresh: String(Boolean(opts?.refresh)),
    include_metrics: String(Boolean(opts?.includeMetrics)),
  });
  if (opts?.regions) qs.append("regions", opts.regions);
  const res = await appFetch(`${API_BASE_URL}/aws/databases/intelligence?${qs.toString()}`);
  return handleResponse(res);
}

export async function getAwsGlueIntelligence(
  connectionId: string,
  opts?: { refresh?: boolean; regions?: string }
): Promise<import("../types/awsGlue").AwsGlueIntelligenceResponse> {
  const qs = new URLSearchParams({
    connection_id: connectionId,
    refresh: String(Boolean(opts?.refresh)),
  });
  if (opts?.regions) qs.append("regions", opts.regions);
  const res = await appFetch(`${API_BASE_URL}/aws/glue/intelligence?${qs.toString()}`);
  return handleResponse(res);
}

export async function getAwsComputeStorageIntelligence(
  connectionId: string,
  opts?: { refresh?: boolean; regions?: string }
): Promise<import("../types/awsComputeStorage").AwsComputeStorageLambdaResponse> {
  const qs = new URLSearchParams({
    connection_id: connectionId,
    refresh: String(Boolean(opts?.refresh)),
  });
  if (opts?.regions) qs.append("regions", opts.regions);
  const res = await appFetch(`${API_BASE_URL}/aws/compute-storage/intelligence?${qs.toString()}`);
  return handleResponse(res);
}

export async function getAwsAiTokenEconomics(
  connectionId: string,
  opts?: { refresh?: boolean; regions?: string; dateRange?: string; startDate?: string; endDate?: string }
): Promise<import("../types/awsTokenFinops").AwsAiTokenEconomicsResponse> {
  const qs = new URLSearchParams({
    connection_id: connectionId,
    refresh: String(Boolean(opts?.refresh)),
    date_range: opts?.dateRange || "auto",
  });
  if (opts?.regions) qs.append("regions", opts.regions);
  if (opts?.startDate) qs.append("start_date", opts.startDate);
  if (opts?.endDate) qs.append("end_date", opts.endDate);
  const res = await appFetch(`${API_BASE_URL}/aws/ai/token-economics?${qs.toString()}`);
  return handleResponse(res);
}

export async function getAwsAiWhatIf(
  connectionId: string,
  opts: {
    dateRange?: string;
    startDate?: string;
    endDate?: string;
    reductionPct: number;
    sourceModel?: string;
    targetModel?: string;
  }
): Promise<import("../types/awsTokenFinops").AwsSavingsScenario[]> {
  const qs = new URLSearchParams({
    connection_id: connectionId,
    date_range: opts.dateRange || "auto",
    reduction_pct: String(opts.reductionPct),
  });
  if (opts.startDate) qs.append("start_date", opts.startDate);
  if (opts.endDate) qs.append("end_date", opts.endDate);
  if (opts.sourceModel) qs.append("source_model", opts.sourceModel);
  if (opts.targetModel) qs.append("target_model", opts.targetModel);
  const res = await appFetch(`${API_BASE_URL}/aws/ai/optimization/what-if?${qs.toString()}`);
  return handleResponse(res);
}

export async function getAwsAiRecommendations(
  connectionId: string,
  opts: { dateRange?: string; startDate?: string; endDate?: string }
): Promise<import("../types/awsTokenFinops").AwsAiRecommendationsResponse> {
  const qs = new URLSearchParams({ connection_id: connectionId, date_range: opts.dateRange || "auto" });
  if (opts.startDate) qs.append("start_date", opts.startDate);
  if (opts.endDate) qs.append("end_date", opts.endDate);
  const res = await appFetch(`${API_BASE_URL}/aws/ai/recommendations?${qs.toString()}`);
  return handleResponse(res);
}

/** Explicit, user-authorized generation. Never called automatically on load or date change. */
export async function generateAwsAiRecommendations(body: {
  connection_id: string;
  date_range: string;
  start_date?: string;
  end_date?: string;
  approved: boolean;
  force?: boolean;
}): Promise<import("../types/awsTokenFinops").AwsAiRecommendationSet> {
  const res = await appFetch(`${API_BASE_URL}/aws/ai/recommendations/generate`, {
    method: "POST",
    headers: { "Content-Type": "application/json" },
    body: JSON.stringify(body),
  });
  return handleResponse(res);
}

export async function syncAwsAiBilling(body: {
  connection_id: string;
  start_date: string;
  end_date: string;
  granularity?: "MONTHLY" | "DAILY";
  approved: boolean;
}): Promise<Record<string, unknown>> {
  const res = await appFetch(`${API_BASE_URL}/aws/ai/billing/sync`, {
    method: "POST",
    headers: { "Content-Type": "application/json" },
    body: JSON.stringify(body),
  });
  return handleResponse(res);
}

// ── Phase 05.8-G: Customer Configurable Refresh & Universal Sync API ─────────

export type RefreshTriggerType =
  | "SCHEDULED"
  | "MANUAL_PAGE"
  | "MANUAL_TAB"
  | "LOGIN"
  | "INITIAL_BACKFILL"
  | "RETRY"
  | "RECONCILIATION";

export type RefreshMode = "ACTIVE_SESSION_ONLY" | "CONTINUOUS";

export type RefreshUiState =
  | "ACTIVE"
  | "REFRESHING"
  | "PAUSED_INACTIVE"
  | "PAUSED_MANUALLY"
  | "CATCHING_UP"
  | "FAILED"
  | "PERMISSION_BLOCKED";

export interface CustomerRefreshSettings {
  tenant_id: string;
  auto_refresh_enabled: boolean;
  default_interval_seconds: number;
  cost_billing_interval_seconds: number;
  token_telemetry_interval_seconds: number;
  dbu_interval_seconds: number;
  inventory_interval_seconds: number;
  metrics_interval_seconds: number;
  optimization_interval_seconds: number;
  refresh_on_login: boolean;
  refresh_mode: RefreshMode;
  heartbeat_interval_seconds: number;
  presence_timeout_seconds: number;
  hidden_grace_seconds: number;
  provider_overrides_json: Record<string, Record<string, number>>;
  connection_overrides_json: Record<string, Record<string, number>>;
  paused_until: string | null;
  data_publication_version: number;
  updated_at: string;
  effective_intervals: Record<string, number>;
  active_sessions_count: number;
  refresh_state: RefreshUiState;
  next_scheduled_refresh_at: string | null;
}

export interface CustomerRefreshSettingsUpdate {
  auto_refresh_enabled?: boolean;
  default_interval_seconds?: number;
  cost_billing_interval_seconds?: number;
  token_telemetry_interval_seconds?: number;
  dbu_interval_seconds?: number;
  inventory_interval_seconds?: number;
  metrics_interval_seconds?: number;
  optimization_interval_seconds?: number;
  refresh_on_login?: boolean;
  refresh_mode?: RefreshMode;
  provider_overrides_json?: Record<string, Record<string, number>>;
  connection_overrides_json?: Record<string, Record<string, number>>;
}

export interface RefreshTriggerPayload {
  provider?: string | null;
  connection_id?: string | null;
  workspace_id?: string | null;
  data_sources: string[];
  trigger_type: RefreshTriggerType;
  scope_key?: string;
  /** persisted_data: reload stored/derived data only (viewer+); provider_ingestion: enqueue
   * eligible provider work (FinOpsAnalyst/Admin). Defaults server-side to persisted_data. */
  refresh_kind?: "persisted_data" | "provider_ingestion";
}

export interface RefreshTriggerResponse {
  history_ids: string[];
  coalesced: boolean;
  status: string;
  data_publication_version: number;
  message: string;
  triggered_at: string;
  refresh_kind?: "persisted_data" | "provider_ingestion";
  enqueued_job_ids?: string[];
  approval_required_sources?: string[];
  not_provider_sources?: string[];
}

export interface RefreshHistoryItem {
  id: string;
  tenant_id: string;
  provider: string;
  connection_id: string;
  data_source: string;
  trigger_type: string;
  scheduled_at: string | null;
  started_at: string | null;
  completed_at: string | null;
  duration_ms: number | null;
  records_fetched: number;
  records_inserted: number;
  records_updated: number;
  duplicates_excluded: number;
  status: string;
  retry_count: number;
  error_detail: string | null;
}

export interface DataPublicationVersionResponse {
  tenant_id: string;
  data_publication_version: number;
  auto_refresh_enabled: boolean;
  refresh_mode: RefreshMode;
  refresh_state: RefreshUiState;
  active_sessions_count: number;
  paused_until: string | null;
  updated_at: string;
  next_scheduled_refresh_at: string | null;
}

export interface PresenceHeartbeatResponse {
  tenant_id: string;
  session_id: string;
  active_sessions_count: number;
  refresh_state: RefreshUiState;
  expires_at: string;
  login_catchup_triggered: boolean;
  data_publication_version: number;
  next_scheduled_refresh_at: string | null;
}

export async function getRefreshSettings(): Promise<CustomerRefreshSettings> {
  const res = await appFetch(`${API_BASE_URL}/refresh/settings`);
  return handleResponse(res);
}

export async function updateRefreshSettings(
  body: CustomerRefreshSettingsUpdate,
): Promise<CustomerRefreshSettings> {
  const res = await appFetch(`${API_BASE_URL}/refresh/settings`, {
    method: "PUT",
    headers: { "Content-Type": "application/json" },
    body: JSON.stringify(body),
  });
  return handleResponse(res);
}

export async function resetRefreshSettings(): Promise<CustomerRefreshSettings> {
  const res = await appFetch(`${API_BASE_URL}/refresh/settings/reset`, {
    method: "POST",
  });
  return handleResponse(res);
}

export async function pauseRefresh(pauseMinutes = 60): Promise<CustomerRefreshSettings> {
  const res = await appFetch(`${API_BASE_URL}/refresh/pause?pause_minutes=${pauseMinutes}`, {
    method: "POST",
  });
  return handleResponse(res);
}

export async function resumeRefresh(): Promise<CustomerRefreshSettings> {
  const res = await appFetch(`${API_BASE_URL}/refresh/resume`, {
    method: "POST",
  });
  return handleResponse(res);
}

export async function triggerScopedRefresh(
  body: RefreshTriggerPayload,
): Promise<RefreshTriggerResponse> {
  const res = await appFetch(`${API_BASE_URL}/refresh/trigger`, {
    method: "POST",
    headers: { "Content-Type": "application/json" },
    body: JSON.stringify(body),
  });
  return handleResponse(res);
}

export async function getRefreshHistory(params?: {
  provider?: string;
  connection_id?: string;
  data_source?: string;
  status?: string;
  limit?: number;
}): Promise<RefreshHistoryItem[]> {
  const qs = new URLSearchParams();
  if (params?.provider) qs.append("provider", params.provider);
  if (params?.connection_id) qs.append("connection_id", params.connection_id);
  if (params?.data_source) qs.append("data_source", params.data_source);
  if (params?.status) qs.append("status", params.status);
  if (params?.limit) qs.append("limit", String(params.limit));
  const query = qs.toString();
  const res = await appFetch(`${API_BASE_URL}/refresh/history${query ? `?${query}` : ""}`);
  return handleResponse(res);
}

export async function getPublicationVersion(): Promise<DataPublicationVersionResponse> {
  const res = await appFetch(`${API_BASE_URL}/refresh/version`);
  return handleResponse(res);
}

export async function sendPresenceHeartbeat(
  sessionId: string,
  visibilityState: "visible" | "hidden" | "closing" = "visible",
): Promise<PresenceHeartbeatResponse> {
  const res = await appFetch(`${API_BASE_URL}/refresh/presence/heartbeat`, {
    method: "POST",
    headers: { "Content-Type": "application/json" },
    body: JSON.stringify({ session_id: sessionId, visibility_state: visibilityState }),
    keepalive: visibilityState === "closing",
  });
  return handleResponse(res);
}

export async function sendPresenceLogout(sessionId: string): Promise<void> {
  const res = await appFetch(`${API_BASE_URL}/refresh/presence/logout`, {
    method: "POST",
    headers: { "Content-Type": "application/json" },
    body: JSON.stringify({ session_id: sessionId }),
  });
  await handleResponse(res);
}


