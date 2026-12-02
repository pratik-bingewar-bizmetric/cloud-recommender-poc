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
} from "@/types";

import { describeAuthFailure } from "./authErrors";

const API_BASE_URL =
  process.env.NEXT_PUBLIC_API_URL ||
  (typeof window !== "undefined" ? "/api/v1" : "http://127.0.0.1:8000/api/v1");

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

async function appFetch(input: RequestInfo | URL, init?: RequestInit): Promise<Response> {
  const finish = globalLoadingManager.startRequest();
  try {
    const res = await fetch(input, init);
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
} from "@/types";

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
  workload_assumptions?: WorkloadAssumptions;
  safety_buffer_percentage?: string;
  metric_window_days?: number;
}): Promise<SubscriptionOrProjectAnalysis> {
  const res = await appFetch(`${API_BASE_URL}/inventory/aws/analyze`, {
    method: "POST",
    headers: { "Content-Type": "application/json" },
    body: JSON.stringify({
      scope_id: payload.scope_id || null,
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

export async function listConnections(): Promise<import("@/types").CloudConnection[]> {
  const res = await appFetch(`${API_BASE_URL}/connections`, {
    method: "GET",
    headers: { "Content-Type": "application/json" },
  });
  return handleResponse<import("@/types").CloudConnection[]>(res);
}

export async function validateConnection(
  payload: import("@/types").ValidateConnectionRequest
): Promise<import("@/types").ConnectionValidationResponse> {
  const res = await appFetch(`${API_BASE_URL}/connections/validate`, {
    method: "POST",
    headers: { "Content-Type": "application/json" },
    body: JSON.stringify(payload),
  });
  return handleResponse<import("@/types").ConnectionValidationResponse>(res);
}

export async function createConnection(
  payload: import("@/types").CreateConnectionRequest
): Promise<import("@/types").CloudConnection> {
  const res = await appFetch(`${API_BASE_URL}/connections`, {
    method: "POST",
    headers: { "Content-Type": "application/json" },
    body: JSON.stringify(payload),
  });
  return handleResponse<import("@/types").CloudConnection>(res);
}

// ----------------------------------------------------------------------------
// Token Economics & AI Consumption Telemetry API
// ----------------------------------------------------------------------------

export async function getTokenEconomics(
  payload: MonitoringQueryRequest,
  signal?: AbortSignal
): Promise<import("@/types").TokenEconomicsSummary> {
  const res = await appFetch(`${API_BASE_URL}/monitoring/token-economics`, {
    method: "POST",
    headers: { "Content-Type": "application/json" },
    body: JSON.stringify(payload),
    signal,
  });
  return handleResponse<import("@/types").TokenEconomicsSummary>(res);
}

// ----------------------------------------------------------------------------
// Resource Configuration & Scope Selection APIs
// ----------------------------------------------------------------------------

export async function discoverScopes(
  connectionId: string,
  provider = "azure"
): Promise<import("@/types").ScopeDiscoveryResponse> {
  const res = await appFetch(
    `${API_BASE_URL}/configuration/scopes/discover?connection_id=${encodeURIComponent(connectionId)}&provider=${encodeURIComponent(provider)}`,
    {
      method: "GET",
      headers: { "Content-Type": "application/json" },
    }
  );
  return handleResponse<import("@/types").ScopeDiscoveryResponse>(res);
}

export async function getConfiguration(
  connectionId: string
): Promise<import("@/types").ResourceConfigurationResponse | null> {
  const res = await appFetch(
    `${API_BASE_URL}/configuration?connection_id=${encodeURIComponent(connectionId)}`,
    {
      method: "GET",
      headers: { "Content-Type": "application/json" },
    }
  );
  if (res.status === 404) return null;
  return handleResponse<import("@/types").ResourceConfigurationResponse>(res);
}

export async function saveConfiguration(
  data: import("@/types").ResourceConfigurationCreate
): Promise<import("@/types").ResourceConfigurationResponse> {
  const res = await appFetch(`${API_BASE_URL}/configuration`, {
    method: "POST",
    headers: { "Content-Type": "application/json" },
    body: JSON.stringify(data),
  });
  return handleResponse<import("@/types").ResourceConfigurationResponse>(res);
}

export async function getConfigurationStatus(
  connectionId: string
): Promise<import("@/types").ConfigurationStatusResponse> {
  const res = await appFetch(
    `${API_BASE_URL}/configuration/status?connection_id=${encodeURIComponent(connectionId)}`,
    {
      method: "GET",
      headers: { "Content-Type": "application/json" },
    }
  );
  return handleResponse<import("@/types").ConfigurationStatusResponse>(res);
}

export async function checkIngestionReadiness(
  connectionId: string
): Promise<import("@/types").IngestionReadinessResponse> {
  const res = await appFetch(
    `${API_BASE_URL}/ingestion/readiness?connection_id=${encodeURIComponent(connectionId)}`,
    {
      method: "GET",
      headers: { "Content-Type": "application/json" },
    }
  );
  return handleResponse<import("@/types").IngestionReadinessResponse>(res);
}

export async function triggerIngestionRun(
  connectionId: string,
  triggeredBy = "operator"
): Promise<import("@/types").IngestionRunResponse> {
  const res = await appFetch(`${API_BASE_URL}/ingestion/runs`, {
    method: "POST",
    headers: { "Content-Type": "application/json" },
    body: JSON.stringify({ connection_id: connectionId, triggered_by: triggeredBy }),
  });
  return handleResponse<import("@/types").IngestionRunResponse>(res);
}

export async function listIngestionRuns(
  connectionId: string,
  limit = 10
): Promise<import("@/types").IngestionRunSummaryResponse[]> {
  const res = await appFetch(
    `${API_BASE_URL}/ingestion/runs?connection_id=${encodeURIComponent(connectionId)}&limit=${limit}`,
    {
      method: "GET",
      headers: { "Content-Type": "application/json" },
    }
  );
  return handleResponse<import("@/types").IngestionRunSummaryResponse[]>(res);
}

export async function retryIngestionRun(
  runId: string
): Promise<import("@/types").IngestionRunResponse> {
  const res = await appFetch(`${API_BASE_URL}/ingestion/runs/${encodeURIComponent(runId)}/retry`, {
    method: "POST",
    headers: { "Content-Type": "application/json" },
  });
  return handleResponse<import("@/types").IngestionRunResponse>(res);
}

// ----------------------------------------------------------------------------
// Databricks Multi-Workspace APIs
// ----------------------------------------------------------------------------

export async function listDatabricksConnections(): Promise<import("@/types").DatabricksConnection[]> {
  const res = await appFetch(`${API_BASE_URL}/databricks/connections`, {
    method: "GET",
    headers: { "Content-Type": "application/json" },
  });
  return handleResponse<import("@/types").DatabricksConnection[]>(res);
}

export async function getDatabricksConnection(
  connectionId: string
): Promise<import("@/types").DatabricksConnection> {
  const res = await appFetch(`${API_BASE_URL}/databricks/connections/${encodeURIComponent(connectionId)}`, {
    method: "GET",
    headers: { "Content-Type": "application/json" },
  });
  return handleResponse<import("@/types").DatabricksConnection>(res);
}

export async function testDatabricksConnection(
  connectionId: string
): Promise<import("@/types").DatabricksConnectionTestResponse> {
  const res = await appFetch(`${API_BASE_URL}/databricks/connections/${encodeURIComponent(connectionId)}/test`, {
    method: "POST",
    headers: { "Content-Type": "application/json" },
  });
  return handleResponse<import("@/types").DatabricksConnectionTestResponse>(res);
}

export async function getWorkspaceDiscovery(
  connectionId: string
): Promise<import("@/types").DatabricksWorkspaceDiscovery> {
  const res = await appFetch(`${API_BASE_URL}/databricks/connections/${encodeURIComponent(connectionId)}/discovery`, {
    method: "GET",
    headers: { "Content-Type": "application/json" },
  });
  return handleResponse<import("@/types").DatabricksWorkspaceDiscovery>(res);
}

export async function refreshWorkspaceDiscovery(
  connectionId: string
): Promise<import("@/types").DatabricksWorkspaceDiscovery> {
  const res = await appFetch(
    `${API_BASE_URL}/databricks/connections/${encodeURIComponent(connectionId)}/discovery/refresh`,
    {
      method: "POST",
      headers: { "Content-Type": "application/json" },
    }
  );
  return handleResponse<import("@/types").DatabricksWorkspaceDiscovery>(res);
}

export async function getWorkspaceHealth(
  connectionId: string
): Promise<import("@/types").DatabricksConnectionHealth> {
  const res = await appFetch(`${API_BASE_URL}/databricks/connections/${encodeURIComponent(connectionId)}/health`, {
    method: "GET",
    headers: { "Content-Type": "application/json" },
  });
  return handleResponse<import("@/types").DatabricksConnectionHealth>(res);
}

export async function getWorkspaceCategoryResources(
  connectionId: string,
  category: string,
  limit = 50,
  offset = 0,
  forceRefresh = false,
  jobId?: number,
  pageToken?: string
): Promise<import("@/types").DatabricksCategoryPageResponse> {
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
  return handleResponse<import("@/types").DatabricksCategoryPageResponse>(res);
}

export async function getWorkspaceUnityCatalog(
  connectionId: string,
  catalogName?: string,
  includePermissions = true,
  forceRefresh = false
): Promise<import("@/types").UnityCatalogMetadataResponse> {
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
  return handleResponse<import("@/types").UnityCatalogMetadataResponse>(res);
}

export async function getWorkspaceSystemTables(
  connectionId: string,
  forceRefresh = false
): Promise<import("@/types").SystemTablesMetadataResponse> {
  const params = new URLSearchParams({ force_refresh: String(forceRefresh) });
  const res = await appFetch(
    `${API_BASE_URL}/databricks/connections/${encodeURIComponent(connectionId)}/system-tables?${params.toString()}`,
    {
      method: "GET",
      headers: { "Content-Type": "application/json" },
    }
  );
  return handleResponse<import("@/types").SystemTablesMetadataResponse>(res);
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
): Promise<import("@/types").LiveQueryHistoryResponse> {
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
  return handleResponse<import("@/types").LiveQueryHistoryResponse>(res);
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
): Promise<import("@/types").ExecutiveOverviewData> {
  const params = new URLSearchParams({ connection_id: connectionId, period });
  if (environment) params.append("environment", environment);
  if (workspaceId) params.append("workspace_id", workspaceId);
  if (resourceId) params.append("resource_id", resourceId);
  if (resourceType) params.append("resource_type", resourceType);
  const res = await appFetch(`${API_BASE_URL}/finops/overview?${params.toString()}`, {
    method: "GET",
    headers: { "Content-Type": "application/json" },
  });
  return handleResponse<import("@/types").ExecutiveOverviewData>(res);
}

export async function getFinOpsCostExplorer(
  connectionId = "databricks-azure-dev",
  workspaceId?: string,
  resourceId?: string,
  resourceType?: string
): Promise<import("@/types").CostExplorerData> {
  const params = new URLSearchParams({ connection_id: connectionId });
  if (workspaceId) params.append("workspace_id", workspaceId);
  if (resourceId) params.append("resource_id", resourceId);
  if (resourceType) params.append("resource_type", resourceType);
  const res = await appFetch(`${API_BASE_URL}/finops/cost-explorer?${params.toString()}`, {
    method: "GET",
    headers: { "Content-Type": "application/json" },
  });
  return handleResponse<import("@/types").CostExplorerData>(res);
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
): Promise<import("@/types").QueryHistoryData> {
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
  return handleResponse<import("@/types").QueryHistoryData>(res);
}

export async function getFinOpsSystemTables(
  connectionId = "databricks-azure-dev",
  workspaceId?: string
): Promise<import("@/types").SystemTablesExplorerData> {
  const params = new URLSearchParams({ connection_id: connectionId });
  if (workspaceId) params.append("workspace_id", workspaceId);
  const res = await appFetch(`${API_BASE_URL}/finops/system-tables?${params.toString()}`, {
    method: "GET",
    headers: { "Content-Type": "application/json" },
  });
  return handleResponse<import("@/types").SystemTablesExplorerData>(res);
}

export async function getFinOpsCostAllocation(
  connectionId = "databricks-azure-dev",
  workspaceId?: string,
  resourceId?: string,
  resourceType?: string
): Promise<import("@/types").CostAllocationData> {
  const params = new URLSearchParams({ connection_id: connectionId });
  if (workspaceId) params.append("workspace_id", workspaceId);
  if (resourceId) params.append("resource_id", resourceId);
  if (resourceType) params.append("resource_type", resourceType);
  const res = await appFetch(`${API_BASE_URL}/finops/cost-allocation?${params.toString()}`, {
    method: "GET",
    headers: { "Content-Type": "application/json" },
  });
  return handleResponse<import("@/types").CostAllocationData>(res);
}

export async function getFinOpsComputeWarehouses(
  connectionId = "databricks-azure-dev",
  workspaceId?: string,
  resourceId?: string,
  resourceType?: string
): Promise<import("@/types").ComputeWarehousesData> {
  const params = new URLSearchParams({ connection_id: connectionId });
  if (workspaceId) params.append("workspace_id", workspaceId);
  if (resourceId) params.append("resource_id", resourceId);
  if (resourceType) params.append("resource_type", resourceType);
  const res = await appFetch(`${API_BASE_URL}/finops/compute-warehouses?${params.toString()}`, {
    method: "GET",
    headers: { "Content-Type": "application/json" },
  });
  return handleResponse<import("@/types").ComputeWarehousesData>(res);
}

export async function getFinOpsAiEconomics(
  connectionId = "databricks-azure-dev",
  workspaceId?: string,
  resourceId?: string,
  resourceType?: string
): Promise<import("@/types").AiEconomicsData> {
  const params = new URLSearchParams({ connection_id: connectionId });
  if (workspaceId) params.append("workspace_id", workspaceId);
  if (resourceId) params.append("resource_id", resourceId);
  if (resourceType) params.append("resource_type", resourceType);
  const res = await appFetch(`${API_BASE_URL}/finops/ai-economics?${params.toString()}`, {
    method: "GET",
    headers: { "Content-Type": "application/json" },
  });
  return handleResponse<import("@/types").AiEconomicsData>(res);
}

export async function getFinOpsDataStorage(
  connectionId = "databricks-azure-dev",
  workspaceId?: string,
  resourceId?: string,
  resourceType?: string
): Promise<import("@/types").DataStorageData> {
  const params = new URLSearchParams({ connection_id: connectionId });
  if (workspaceId) params.append("workspace_id", workspaceId);
  if (resourceId) params.append("resource_id", resourceId);
  if (resourceType) params.append("resource_type", resourceType);
  const res = await appFetch(`${API_BASE_URL}/finops/data-storage?${params.toString()}`, {
    method: "GET",
    headers: { "Content-Type": "application/json" },
  });
  return handleResponse<import("@/types").DataStorageData>(res);
}

export async function getFinOpsNetworkCloud(
  connectionId = "databricks-azure-dev",
  workspaceId?: string,
  resourceId?: string,
  resourceType?: string
): Promise<import("@/types").NetworkCloudData> {
  const params = new URLSearchParams({ connection_id: connectionId });
  if (workspaceId) params.append("workspace_id", workspaceId);
  if (resourceId) params.append("resource_id", resourceId);
  if (resourceType) params.append("resource_type", resourceType);
  const res = await appFetch(`${API_BASE_URL}/finops/network-cloud?${params.toString()}`, {
    method: "GET",
    headers: { "Content-Type": "application/json" },
  });
  return handleResponse<import("@/types").NetworkCloudData>(res);
}

export async function getFinOpsOptimizationAdvisor(
  connectionId = "databricks-azure-dev",
  workspaceId?: string,
  resourceId?: string,
  resourceType?: string
): Promise<import("@/types").OptimizationAdvisorData> {
  const params = new URLSearchParams({ connection_id: connectionId });
  if (workspaceId) params.append("workspace_id", workspaceId);
  if (resourceId) params.append("resource_id", resourceId);
  if (resourceType) params.append("resource_type", resourceType);
  const res = await appFetch(`${API_BASE_URL}/finops/optimization-advisor?${params.toString()}`, {
    method: "GET",
    headers: { "Content-Type": "application/json" },
  });
  return handleResponse<import("@/types").OptimizationAdvisorData>(res);
}

export async function recordFinOpsRecommendationAction(
  decisionId: string,
  action: string,
  notes?: string
): Promise<import("@/types").FinOpsDecisionItem> {
  const res = await appFetch(`${API_BASE_URL}/finops/optimization-advisor/${encodeURIComponent(decisionId)}/action`, {
    method: "POST",
    headers: { "Content-Type": "application/json" },
    body: JSON.stringify({ action, notes }),
  });
  return handleResponse<import("@/types").FinOpsDecisionItem>(res);
}

export async function getFinOpsForecastBudgets(
  connectionId = "databricks-azure-dev",
  workspaceId?: string,
  resourceId?: string,
  resourceType?: string
): Promise<import("@/types").ForecastBudgetsData> {
  const params = new URLSearchParams({ connection_id: connectionId });
  if (workspaceId) params.append("workspace_id", workspaceId);
  if (resourceId) params.append("resource_id", resourceId);
  if (resourceType) params.append("resource_type", resourceType);
  const res = await appFetch(`${API_BASE_URL}/finops/forecast-budgets?${params.toString()}`, {
    method: "GET",
    headers: { "Content-Type": "application/json" },
  });
  return handleResponse<import("@/types").ForecastBudgetsData>(res);
}

export async function simulateFinOpsScenario(
  computeSavePct: number,
  tokenSavePct: number,
  growthPct: number
): Promise<import("@/types").ScenarioSimulationResult> {
  const res = await appFetch(`${API_BASE_URL}/finops/forecast-budgets/simulate`, {
    method: "POST",
    headers: { "Content-Type": "application/json" },
    body: JSON.stringify({
      compute_save_pct: computeSavePct,
      token_save_pct: tokenSavePct,
      growth_pct: growthPct,
    }),
  });
  return handleResponse<import("@/types").ScenarioSimulationResult>(res);
}

export async function getFinOpsAnomalyDetection(
  connectionId = "databricks-azure-dev",
  workspaceId?: string,
  resourceId?: string,
  resourceType?: string
): Promise<import("@/types").AnomalyDetectionData> {
  const params = new URLSearchParams({ connection_id: connectionId });
  if (workspaceId) params.append("workspace_id", workspaceId);
  if (resourceId) params.append("resource_id", resourceId);
  if (resourceType) params.append("resource_type", resourceType);
  const res = await appFetch(`${API_BASE_URL}/finops/anomaly-detection?${params.toString()}`, {
    method: "GET",
    headers: { "Content-Type": "application/json" },
  });
  return handleResponse<import("@/types").AnomalyDetectionData>(res);
}

export async function getFinOpsGovernancePolicies(
  connectionId = "databricks-azure-dev",
  workspaceId?: string,
  resourceId?: string,
  resourceType?: string
): Promise<import("@/types").GovernancePoliciesData> {
  const params = new URLSearchParams({ connection_id: connectionId });
  if (workspaceId) params.append("workspace_id", workspaceId);
  if (resourceId) params.append("resource_id", resourceId);
  if (resourceType) params.append("resource_type", resourceType);
  const res = await appFetch(`${API_BASE_URL}/finops/governance-policies?${params.toString()}`, {
    method: "GET",
    headers: { "Content-Type": "application/json" },
  });
  return handleResponse<import("@/types").GovernancePoliciesData>(res);
}

export async function getFinOpsShowbackChargeback(
  connectionId = "databricks-azure-dev",
  workspaceId?: string,
  resourceId?: string,
  resourceType?: string
): Promise<import("@/types").ShowbackChargebackData> {
  const params = new URLSearchParams({ connection_id: connectionId });
  if (workspaceId) params.append("workspace_id", workspaceId);
  if (resourceId) params.append("resource_id", resourceId);
  if (resourceType) params.append("resource_type", resourceType);
  const res = await appFetch(`${API_BASE_URL}/finops/showback-chargeback?${params.toString()}`, {
    method: "GET",
    headers: { "Content-Type": "application/json" },
  });
  return handleResponse<import("@/types").ShowbackChargebackData>(res);
}

export async function getFinOpsWorkloadEconomics(
  connectionId = "databricks-azure-dev",
  workspaceId?: string,
  resourceId?: string,
  resourceType?: string
): Promise<import("@/types").WorkloadEconomicsData> {
  const params = new URLSearchParams({ connection_id: connectionId });
  if (workspaceId) params.append("workspace_id", workspaceId);
  if (resourceId) params.append("resource_id", resourceId);
  if (resourceType) params.append("resource_type", resourceType);
  const res = await appFetch(`${API_BASE_URL}/finops/workload-economics?${params.toString()}`, {
    method: "GET",
    headers: { "Content-Type": "application/json" },
  });
  return handleResponse<import("@/types").WorkloadEconomicsData>(res);
}

export async function getFinOpsReportsAudit(
  connectionId = "databricks-azure-dev",
  workspaceId?: string,
  resourceId?: string,
  resourceType?: string
): Promise<import("@/types").ReportsAuditData> {
  const params = new URLSearchParams({ connection_id: connectionId });
  if (workspaceId) params.append("workspace_id", workspaceId);
  if (resourceId) params.append("resource_id", resourceId);
  if (resourceType) params.append("resource_type", resourceType);
  const res = await appFetch(`${API_BASE_URL}/finops/reports-audit?${params.toString()}`, {
    method: "GET",
    headers: { "Content-Type": "application/json" },
  });
  return handleResponse<import("@/types").ReportsAuditData>(res);
}

export async function getFinOpsSettingsIntegrations(
  connectionId = "databricks-azure-dev",
  workspaceId?: string,
  resourceId?: string,
  resourceType?: string
): Promise<import("@/types").SettingsIntegrationsData> {
  const params = new URLSearchParams({ connection_id: connectionId });
  if (workspaceId) params.append("workspace_id", workspaceId);
  if (resourceId) params.append("resource_id", resourceId);
  if (resourceType) params.append("resource_type", resourceType);
  const res = await appFetch(`${API_BASE_URL}/finops/settings-integrations?${params.toString()}`, {
    method: "GET",
    headers: { "Content-Type": "application/json" },
  });
  return handleResponse<import("@/types").SettingsIntegrationsData>(res);
}

export async function getFinOpsCanonicalKpi(
  metricId: string,
  connectionId = "databricks-azure-dev",
  workspaceId?: string,
  resourceId?: string,
  resourceType?: string
): Promise<import("@/types").CanonicalKpiResponse> {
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
  return handleResponse<import("@/types").CanonicalKpiResponse>(res);
}

// ============================================================================
// Milestone 3H: Live Databricks Financial Ingestion & Reconciliation Client
// ============================================================================

export async function getFinOpsIngestionStatus(
  connectionId = "databricks-azure-dev"
): Promise<import("@/types").BillingIngestionStatusResponse> {
  const params = new URLSearchParams({ connection_id: connectionId });
  const res = await appFetch(`${API_BASE_URL}/finops/ingestion/status?${params.toString()}`, {
    method: "GET",
    headers: { "Content-Type": "application/json" },
  });
  return handleResponse<import("@/types").BillingIngestionStatusResponse>(res);
}

export async function getFinOpsIngestionRuns(
  connectionId = "databricks-azure-dev",
  workspaceId?: string,
  limit = 20
): Promise<import("@/types").BillingIngestionRunResponse[]> {
  const params = new URLSearchParams({ connection_id: connectionId, limit: String(limit) });
  if (workspaceId) params.append("workspace_id", workspaceId);
  const res = await appFetch(`${API_BASE_URL}/finops/ingestion/runs?${params.toString()}`, {
    method: "GET",
    headers: { "Content-Type": "application/json" },
  });
  return handleResponse<import("@/types").BillingIngestionRunResponse[]>(res);
}

export async function validateFinOpsIngestion(
  workspaceId = "642006393507276",
  warehouseId = "05ed10a52697a344"
): Promise<import("@/types").IngestionValidateResponse> {
  const params = new URLSearchParams({ workspace_id: workspaceId, warehouse_id: warehouseId });
  const res = await appFetch(`${API_BASE_URL}/finops/ingestion/validate?${params.toString()}`, {
    method: "POST",
    headers: { "Content-Type": "application/json" },
  });
  return handleResponse<import("@/types").IngestionValidateResponse>(res);
}

export async function previewFinOpsIngestion(
  workspaceId = "642006393507276",
  limit = 10
): Promise<import("@/types").IngestionPreviewResponse> {
  const params = new URLSearchParams({ workspace_id: workspaceId, limit: String(limit) });
  const res = await appFetch(`${API_BASE_URL}/finops/ingestion/preview?${params.toString()}`, {
    method: "POST",
    headers: { "Content-Type": "application/json" },
  });
  return handleResponse<import("@/types").IngestionPreviewResponse>(res);
}

export async function runFinOpsIngestion(
  payload: import("@/types").IngestionRunCreateRequest
): Promise<import("@/types").BillingIngestionRunResponse> {
  const res = await appFetch(`${API_BASE_URL}/finops/ingestion/run`, {
    method: "POST",
    headers: { "Content-Type": "application/json" },
    body: JSON.stringify(payload),
  });
  return handleResponse<import("@/types").BillingIngestionRunResponse>(res);
}

export async function getFinOpsBillingSummary(
  connectionId = "databricks-azure-dev",
  workspaceId?: string,
  resourceId?: string
): Promise<import("@/types").BillingSummaryResponse> {
  const params = new URLSearchParams({ connection_id: connectionId });
  if (workspaceId) params.append("workspace_id", workspaceId);
  if (resourceId) params.append("resource_id", resourceId);
  const res = await appFetch(`${API_BASE_URL}/finops/billing/summary?${params.toString()}`, {
    method: "GET",
    headers: { "Content-Type": "application/json" },
  });
  return handleResponse<import("@/types").BillingSummaryResponse>(res);
}

export async function getFinOpsBillingUsage(
  connectionId = "databricks-azure-dev",
  workspaceId?: string,
  resourceId?: string,
  recordType?: string,
  limit = 50,
  offset = 0
): Promise<{ total: number; offset: number; limit: number; records: import("@/types").BillingUsageRecord[] }> {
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
): Promise<{ total: number; records: import("@/types").BillingPriceRecord[] }> {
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
): Promise<import("@/types").BillingReconciliationResponse> {
  const params = new URLSearchParams({ connection_id: connectionId });
  if (workspaceId) params.append("workspace_id", workspaceId);
  const res = await appFetch(`${API_BASE_URL}/finops/billing/reconciliation?${params.toString()}`, {
    method: "GET",
    headers: { "Content-Type": "application/json" },
  });
  return handleResponse<import("@/types").BillingReconciliationResponse>(res);
}

export async function getFinOpsAiAnalysis(
  moduleId: string,
  connectionId = "databricks-azure-dev",
  workspaceId = "642006393507276",
  resourceId?: string,
  resourceType?: string
): Promise<import("@/types").FinOpsAiAnalysis> {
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
  return handleResponse<import("@/types").FinOpsAiAnalysis>(res);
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
}): Promise<import("@/types").AwsTestConnectionResponse> {
  const res = await appFetch(`${API_BASE_URL}/aws/connections/test`, {
    method: "POST",
    headers: { "Content-Type": "application/json" },
    body: JSON.stringify(data),
  });
  return handleResponse<import("@/types").AwsTestConnectionResponse>(res);
}

export async function getAwsAccount(): Promise<import("@/types").AwsAccountIdentity> {
  const res = await appFetch(`${API_BASE_URL}/aws/account`, {
    method: "GET",
    headers: { "Content-Type": "application/json" },
  });
  return handleResponse<import("@/types").AwsAccountIdentity>(res);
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
  region?: string;
  category?: string;
  skip?: number;
  limit?: number;
}): Promise<import("@/types").AwsDiscoveryResponse> {
  const searchParams = new URLSearchParams();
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
  return handleResponse<import("@/types").AwsDiscoveryResponse>(res);
}

export async function getAwsServicesStatus(): Promise<{ account_id: string; services: import("@/types").AwsServiceStatus[] }> {
  const res = await appFetch(`${API_BASE_URL}/aws/services/status`, {
    method: "GET",
    headers: { "Content-Type": "application/json" },
  });
  return handleResponse<{ account_id: string; services: import("@/types").AwsServiceStatus[] }>(res);
}

export async function getAwsFindings(): Promise<{ account_id: string; total_findings: number; findings: import("@/types").AwsFindingItem[] }> {
  const res = await appFetch(`${API_BASE_URL}/aws/findings`, {
    method: "GET",
    headers: { "Content-Type": "application/json" },
  });
  return handleResponse<{ account_id: string; total_findings: number; findings: import("@/types").AwsFindingItem[] }>(res);
}

export async function getAwsCostSummary(
  metric?: import("@/types").AwsCostMetricType,
  connectionId?: string
): Promise<import("@/types").AwsCostSummary> {
  const sp = new URLSearchParams();
  if (metric) sp.append("metric", metric);
  if (connectionId) sp.append("connection_id", connectionId);
  const qs = sp.toString();
  const res = await appFetch(`${API_BASE_URL}/aws/cost/summary${qs ? `?${qs}` : ""}`, {
    method: "GET",
    headers: { "Content-Type": "application/json" },
  });
  return handleResponse<import("@/types").AwsCostSummary>(res);
}

export async function getAwsCostTrend(
  startDate: string,
  endDate: string,
  metric?: import("@/types").AwsCostMetricType,
  granularity: "DAILY" | "MONTHLY" = "DAILY"
): Promise<import("@/types").AwsCostRecord[]> {
  const sp = new URLSearchParams({ start_date: startDate, end_date: endDate, granularity });
  if (metric) sp.append("metric", metric);
  const res = await appFetch(`${API_BASE_URL}/aws/cost/trend?${sp.toString()}`, {
    method: "GET",
    headers: { "Content-Type": "application/json" },
  });
  return handleResponse<import("@/types").AwsCostRecord[]>(res);
}

export async function getAwsCostBreakdown(
  startDate: string,
  endDate: string,
  dimension: string = "SERVICE",
  metric?: import("@/types").AwsCostMetricType
): Promise<import("@/types").AwsCostBreakdownItem[]> {
  const sp = new URLSearchParams({ start_date: startDate, end_date: endDate, dimension });
  if (metric) sp.append("metric", metric);
  const res = await appFetch(`${API_BASE_URL}/aws/cost/breakdown?${sp.toString()}`, {
    method: "GET",
    headers: { "Content-Type": "application/json" },
  });
  return handleResponse<import("@/types").AwsCostBreakdownItem[]>(res);
}

export async function getAwsCostForecast(
  startDate: string,
  endDate: string,
  metric?: import("@/types").AwsCostMetricType
): Promise<import("@/types").AwsCostForecast | null> {
  const sp = new URLSearchParams({ start_date: startDate, end_date: endDate });
  if (metric) sp.append("metric", metric);
  const res = await appFetch(`${API_BASE_URL}/aws/cost/forecast?${sp.toString()}`, {
    method: "GET",
    headers: { "Content-Type": "application/json" },
  });
  return handleResponse<import("@/types").AwsCostForecast | null>(res);
}

export async function getAwsMetricsSummary(
  lookbackHours: number = 24
): Promise<import("@/types").AwsResourceUtilizationSummary> {
  const res = await appFetch(`${API_BASE_URL}/aws/metrics/summary?lookback_hours=${lookbackHours}`, {
    method: "GET",
    headers: { "Content-Type": "application/json" },
  });
  return handleResponse<import("@/types").AwsResourceUtilizationSummary>(res);
}

export async function getAwsIndividualResourceMetrics(
  resourceId: string,
  lookbackHours: number = 24,
  region: string = "eu-north-1",
  resourceType: string = "AWS::Lambda::Function"
): Promise<import("@/types").AwsResourceMetricSeries[]> {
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
  return handleResponse<import("@/types").AwsResourceMetricSeries[]>(res);
}

export async function getAwsPricingEstimate(
  resourceType: string = "AWS::EC2::Instance",
  region: string = "eu-north-1",
  resourceName: string = "default-resource"
): Promise<import("@/types").AwsPricingEstimate> {
  const sp = new URLSearchParams({ resource_type: resourceType, region, resource_name: resourceName });
  const res = await appFetch(`${API_BASE_URL}/aws/pricing/estimate?${sp.toString()}`, {
    method: "GET",
    headers: { "Content-Type": "application/json" },
  });
  return handleResponse<import("@/types").AwsPricingEstimate>(res);
}

export async function getAwsCurReadiness(
  bucket: string = "finops-cost-reports-435305479688"
): Promise<import("@/types").AwsCurReadiness> {
  const sp = new URLSearchParams({ bucket });
  const res = await appFetch(`${API_BASE_URL}/aws/cur/readiness?${sp.toString()}`, {
    method: "GET",
    headers: { "Content-Type": "application/json" },
  });
  return handleResponse<import("@/types").AwsCurReadiness>(res);
}

export async function getAwsSyncHealth(): Promise<import("@/types").AwsSyncHealthStatus> {
  const res = await appFetch(`${API_BASE_URL}/aws/sync/health`, {
    method: "GET",
    headers: { "Content-Type": "application/json" },
  });
  return handleResponse<import("@/types").AwsSyncHealthStatus>(res);
}

export async function previewAwsSync(
  request: import("@/types").AwsSyncPreviewRequest
): Promise<import("@/types").AwsSyncPreviewResponse> {
  const res = await appFetch(`${API_BASE_URL}/aws/sync/preview`, {
    method: "POST",
    headers: { "Content-Type": "application/json" },
    body: JSON.stringify(request),
  });
  return handleResponse<import("@/types").AwsSyncPreviewResponse>(res);
}

export async function approveAndRunAwsSync(
  token: import("@/types").AwsSyncApprovalToken
): Promise<import("@/types").AwsSyncRunResult> {
  const res = await appFetch(`${API_BASE_URL}/aws/sync/approve-and-run`, {
    method: "POST",
    headers: { "Content-Type": "application/json" },
    body: JSON.stringify(token),
  });
  return handleResponse<import("@/types").AwsSyncRunResult>(res);
}

export async function getAwsSyncHistory(): Promise<import("@/types").AwsSyncRunResult[]> {
  const res = await appFetch(`${API_BASE_URL}/aws/sync/history`, {
    method: "GET",
    headers: { "Content-Type": "application/json" },
  });
  return handleResponse<import("@/types").AwsSyncRunResult[]>(res);
}

export async function getDatabricksJobIntelligence(
  connectionId: string,
  runsLimit: number = 10,
  refresh: boolean = false
): Promise<import("@/types").DatabricksJobIntelligenceResponse> {
  const res = await appFetch(
    `${API_BASE_URL}/databricks/connections/${encodeURIComponent(connectionId)}/jobs-intelligence?runs_limit=${runsLimit}&refresh=${refresh}`,
    {
      method: "GET",
      headers: { "Content-Type": "application/json" },
    }
  );
  return handleResponse<import("@/types").DatabricksJobIntelligenceResponse>(res);
}

export async function refreshDatabricksJobIntelligence(
  connectionId: string,
  runsLimit: number = 10
): Promise<import("@/types").DatabricksJobIntelligenceResponse> {
  const res = await appFetch(
    `${API_BASE_URL}/databricks/connections/${encodeURIComponent(connectionId)}/jobs-intelligence/refresh?runs_limit=${runsLimit}`,
    {
      method: "POST",
      headers: { "Content-Type": "application/json" },
    }
  );
  return handleResponse<import("@/types").DatabricksJobIntelligenceResponse>(res);
}

export async function getDatabricksSourceIntelligence(
  connectionId: string,
  jobId?: string
): Promise<import("@/types").DatabricksSourceIntelligenceResponse> {
  const qs = jobId ? `?job_id=${encodeURIComponent(jobId)}` : "";
  const res = await appFetch(
    `${API_BASE_URL}/databricks/connections/${encodeURIComponent(connectionId)}/source-intelligence${qs}`,
    {
      method: "GET",
      headers: { "Content-Type": "application/json" },
    }
  );
  return handleResponse<import("@/types").DatabricksSourceIntelligenceResponse>(res);
}

export async function refreshDatabricksSourceIntelligence(
  connectionId: string,
  includeStandaloneSample: boolean = true
): Promise<import("@/types").DatabricksSourceIntelligenceResponse> {
  const res = await appFetch(
    `${API_BASE_URL}/databricks/connections/${encodeURIComponent(connectionId)}/source-intelligence/refresh?include_standalone_sample=${includeStandaloneSample}`,
    {
      method: "POST",
      headers: { "Content-Type": "application/json" },
    }
  );
  return handleResponse<import("@/types").DatabricksSourceIntelligenceResponse>(res);
}

export async function getDatabricksComputePerformance(
  connectionId: string,
  jobId?: string
): Promise<import("@/types").DatabricksComputePerformanceResponse> {
  const query = jobId ? `?job_id=${encodeURIComponent(jobId)}` : "";
  const res = await appFetch(
    `${API_BASE_URL}/databricks/connections/${encodeURIComponent(connectionId)}/compute-performance${query}`,
    { method: "GET", headers: { "Content-Type": "application/json" } }
  );
  return handleResponse<import("@/types").DatabricksComputePerformanceResponse>(res);
}

export async function refreshDatabricksComputePerformance(
  connectionId: string
): Promise<import("@/types").DatabricksComputePerformanceResponse> {
  const res = await appFetch(
    `${API_BASE_URL}/databricks/connections/${encodeURIComponent(connectionId)}/compute-performance/refresh`,
    { method: "POST", headers: { "Content-Type": "application/json" } }
  );
  return handleResponse<import("@/types").DatabricksComputePerformanceResponse>(res);
}

export async function getDatabricksCostAnalysis(
  connectionId: string,
  jobId?: string
): Promise<import("@/types").DatabricksCostAnalysisResponse> {
  const query = jobId ? `?job_id=${encodeURIComponent(jobId)}` : "";
  const res = await appFetch(
    `${API_BASE_URL}/databricks/connections/${encodeURIComponent(connectionId)}/cost-analysis${query}`,
    { method: "GET", headers: { "Content-Type": "application/json" } }
  );
  return handleResponse<import("@/types").DatabricksCostAnalysisResponse>(res);
}

export async function getDatabricksOptimizationRecommendations(
  connectionId: string,
  jobId?: string
): Promise<import("@/types").DatabricksOptimizationAnalysisResponse> {
  const query = jobId ? `?job_id=${encodeURIComponent(jobId)}` : "";
  const res = await appFetch(
    `${API_BASE_URL}/databricks/connections/${encodeURIComponent(connectionId)}/optimization-recommendations${query}`,
    { method: "GET", headers: { "Content-Type": "application/json" } }
  );
  return handleResponse<import("@/types").DatabricksOptimizationAnalysisResponse>(res);
}

// ============================================================================
// Phase D9: Multi-Cloud Workload Optimization & Enterprise Access Requests
// ============================================================================

export async function listNormalizedWorkloads(params?: {
  provider?: string;
  connection_id?: string;
}): Promise<{
  workloads: import("@/types/accessRequests").NormalizedWorkloadSummary[];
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
): Promise<import("@/types/accessRequests").WorkloadPermissionsResponse> {
  const res = await appFetch(
    `${API_BASE_URL}/workload-optimization/workloads/${encodeURIComponent(workloadIdOrKey)}/permissions`,
    { method: "GET", headers: { "Content-Type": "application/json" } }
  );
  return handleResponse(res);
}

export async function checkWorkloadAccess(
  workloadIdOrKey: string,
  payload: { connection_id: string; workspace_id?: string | null; provider?: string | null }
): Promise<import("@/types/accessRequests").WorkloadPermissionsResponse> {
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
}): Promise<import("@/types/accessRequests").AccessRequestListResponse> {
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
): Promise<import("@/types/accessRequests").AccessRequestDetail> {
  const res = await appFetch(
    `${API_BASE_URL}/access-requests/${encodeURIComponent(requestId)}`,
    { method: "GET", headers: { "Content-Type": "application/json" } }
  );
  return handleResponse(res);
}

export async function createAccessRequest(
  payload: import("@/types/accessRequests").AccessRequestCreateRequest
): Promise<import("@/types/accessRequests").AccessRequestDetail> {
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
): Promise<import("@/types/accessRequests").AccessRequestDetail> {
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
): Promise<import("@/types/accessRequests").AccessRequestDetail> {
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
): Promise<import("@/types/accessRequests").AccessRequestDetail> {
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
): Promise<import("@/types/accessRequests").AccessRequestDetail> {
  const res = await appFetch(
    `${API_BASE_URL}/access-requests/${encodeURIComponent(requestId)}/remind`,
    { method: "POST", headers: { "Content-Type": "application/json" } }
  );
  return handleResponse(res);
}

export async function cancelAccessRequest(
  requestId: string,
  reason?: string
): Promise<import("@/types/accessRequests").AccessRequestDetail> {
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
): Promise<import("@/types/accessRequests").AccessRequestRevalidateResponse> {
  const res = await appFetch(
    `${API_BASE_URL}/access-requests/${encodeURIComponent(requestId)}/revalidate`,
    { method: "POST", headers: { "Content-Type": "application/json" } }
  );
  return handleResponse(res);
}

export async function generateDatabricksOptimizationRecommendations(
  connectionId: string,
  forceRegenerate = false
): Promise<import("@/types").DatabricksOptimizationAnalysisResponse> {
  const res = await appFetch(
    `${API_BASE_URL}/databricks/connections/${encodeURIComponent(connectionId)}/optimization-recommendations/generate`,
    {
      method: "POST",
      headers: { "Content-Type": "application/json" },
      body: JSON.stringify({ force_regenerate: forceRegenerate }),
    }
  );
  return handleResponse<import("@/types").DatabricksOptimizationAnalysisResponse>(res);
}

// ============================================================================
// Phase D9: Multi-Cloud Workload Optimization & Enterprise Access Requests
// ============================================================================

export async function listNormalizedWorkloads(params?: {
  provider?: string;
  connection_id?: string;
}): Promise<{
  workloads: import("@/types/accessRequests").NormalizedWorkloadSummary[];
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
): Promise<import("@/types/accessRequests").WorkloadPermissionsResponse> {
  const res = await appFetch(
    `${API_BASE_URL}/workload-optimization/workloads/${encodeURIComponent(workloadIdOrKey)}/permissions`,
    { method: "GET", headers: { "Content-Type": "application/json" } }
  );
  return handleResponse(res);
}

export async function checkWorkloadAccess(
  workloadIdOrKey: string,
  payload: { connection_id: string; workspace_id?: string | null; provider?: string | null }
): Promise<import("@/types/accessRequests").WorkloadPermissionsResponse> {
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
}): Promise<import("@/types/accessRequests").AccessRequestListResponse> {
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
): Promise<import("@/types/accessRequests").AccessRequestDetail> {
  const res = await appFetch(
    `${API_BASE_URL}/access-requests/${encodeURIComponent(requestId)}`,
    { method: "GET", headers: { "Content-Type": "application/json" } }
  );
  return handleResponse(res);
}

export async function createAccessRequest(
  payload: import("@/types/accessRequests").AccessRequestCreateRequest
): Promise<import("@/types/accessRequests").AccessRequestDetail> {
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
): Promise<import("@/types/accessRequests").AccessRequestDetail> {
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
): Promise<import("@/types/accessRequests").AccessRequestDetail> {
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
): Promise<import("@/types/accessRequests").AccessRequestDetail> {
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
): Promise<import("@/types/accessRequests").AccessRequestDetail> {
  const res = await appFetch(
    `${API_BASE_URL}/access-requests/${encodeURIComponent(requestId)}/remind`,
    { method: "POST", headers: { "Content-Type": "application/json" } }
  );
  return handleResponse(res);
}

export async function cancelAccessRequest(
  requestId: string,
  reason?: string
): Promise<import("@/types/accessRequests").AccessRequestDetail> {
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
): Promise<import("@/types/accessRequests").AccessRequestRevalidateResponse> {
  const res = await appFetch(
    `${API_BASE_URL}/access-requests/${encodeURIComponent(requestId)}/revalidate`,
    { method: "POST", headers: { "Content-Type": "application/json" } }
  );
  return handleResponse(res);
}
// ============================================================================
// Phase D9: Multi-Cloud Workload Optimization & Enterprise Access Requests
// ============================================================================

export async function listNormalizedWorkloads(params?: {
  provider?: string;
  connection_id?: string;
}): Promise<{
  workloads: import("@/types/accessRequests").NormalizedWorkloadSummary[];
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
): Promise<import("@/types/accessRequests").WorkloadPermissionsResponse> {
  const res = await appFetch(
    `${API_BASE_URL}/workload-optimization/workloads/${encodeURIComponent(workloadIdOrKey)}/permissions`,
    { method: "GET", headers: { "Content-Type": "application/json" } }
  );
  return handleResponse(res);
}

export async function checkWorkloadAccess(
  workloadIdOrKey: string,
  payload: { connection_id: string; workspace_id?: string | null; provider?: string | null }
): Promise<import("@/types/accessRequests").WorkloadPermissionsResponse> {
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
}): Promise<import("@/types/accessRequests").AccessRequestListResponse> {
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
): Promise<import("@/types/accessRequests").AccessRequestDetail> {
  const res = await appFetch(
    `${API_BASE_URL}/access-requests/${encodeURIComponent(requestId)}`,
    { method: "GET", headers: { "Content-Type": "application/json" } }
  );
  return handleResponse(res);
}

export async function createAccessRequest(
  payload: import("@/types/accessRequests").AccessRequestCreateRequest
): Promise<import("@/types/accessRequests").AccessRequestDetail> {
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
): Promise<import("@/types/accessRequests").AccessRequestDetail> {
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
): Promise<import("@/types/accessRequests").AccessRequestDetail> {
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
): Promise<import("@/types/accessRequests").AccessRequestDetail> {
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
): Promise<import("@/types/accessRequests").AccessRequestDetail> {
  const res = await appFetch(
    `${API_BASE_URL}/access-requests/${encodeURIComponent(requestId)}/remind`,
    { method: "POST", headers: { "Content-Type": "application/json" } }
  );
  return handleResponse(res);
}

export async function cancelAccessRequest(
  requestId: string,
  reason?: string
): Promise<import("@/types/accessRequests").AccessRequestDetail> {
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
): Promise<import("@/types/accessRequests").AccessRequestRevalidateResponse> {
  const res = await appFetch(
    `${API_BASE_URL}/access-requests/${encodeURIComponent(requestId)}/revalidate`,
    { method: "POST", headers: { "Content-Type": "application/json" } }
  );
  return handleResponse(res);
}

export async function enrichDatabricksOptimizationRecommendations(
  connectionId: string,
  payload: {
    analysis_mode: "metadata_only" | "source_assisted";
    model?: string;
    human_approved: boolean;
    approval_note?: string;
  }
): Promise<import("@/types").DatabricksOptimizationAnalysisResponse> {
  const res = await appFetch(
    `${API_BASE_URL}/databricks/connections/${encodeURIComponent(connectionId)}/optimization-recommendations/enrich`,
    {
      method: "POST",
      headers: { "Content-Type": "application/json" },
      body: JSON.stringify(payload),
    }
  );
  return handleResponse<import("@/types").DatabricksOptimizationAnalysisResponse>(res);
}

// ============================================================================
// Phase D9: Multi-Cloud Workload Optimization & Enterprise Access Requests
// ============================================================================

export async function listNormalizedWorkloads(params?: {
  provider?: string;
  connection_id?: string;
}): Promise<{
  workloads: import("@/types/accessRequests").NormalizedWorkloadSummary[];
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
): Promise<import("@/types/accessRequests").WorkloadPermissionsResponse> {
  const res = await appFetch(
    `${API_BASE_URL}/workload-optimization/workloads/${encodeURIComponent(workloadIdOrKey)}/permissions`,
    { method: "GET", headers: { "Content-Type": "application/json" } }
  );
  return handleResponse(res);
}

export async function checkWorkloadAccess(
  workloadIdOrKey: string,
  payload: { connection_id: string; workspace_id?: string | null; provider?: string | null }
): Promise<import("@/types/accessRequests").WorkloadPermissionsResponse> {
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
}): Promise<import("@/types/accessRequests").AccessRequestListResponse> {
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
): Promise<import("@/types/accessRequests").AccessRequestDetail> {
  const res = await appFetch(
    `${API_BASE_URL}/access-requests/${encodeURIComponent(requestId)}`,
    { method: "GET", headers: { "Content-Type": "application/json" } }
  );
  return handleResponse(res);
}

export async function createAccessRequest(
  payload: import("@/types/accessRequests").AccessRequestCreateRequest
): Promise<import("@/types/accessRequests").AccessRequestDetail> {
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
): Promise<import("@/types/accessRequests").AccessRequestDetail> {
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
): Promise<import("@/types/accessRequests").AccessRequestDetail> {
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
): Promise<import("@/types/accessRequests").AccessRequestDetail> {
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
): Promise<import("@/types/accessRequests").AccessRequestDetail> {
  const res = await appFetch(
    `${API_BASE_URL}/access-requests/${encodeURIComponent(requestId)}/remind`,
    { method: "POST", headers: { "Content-Type": "application/json" } }
  );
  return handleResponse(res);
}

export async function cancelAccessRequest(
  requestId: string,
  reason?: string
): Promise<import("@/types/accessRequests").AccessRequestDetail> {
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
): Promise<import("@/types/accessRequests").AccessRequestRevalidateResponse> {
  const res = await appFetch(
    `${API_BASE_URL}/access-requests/${encodeURIComponent(requestId)}/revalidate`,
    { method: "POST", headers: { "Content-Type": "application/json" } }
  );
  return handleResponse(res);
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
): Promise<import("@/types").DatabricksOptimizationRoadmapResponse> {
  const query = jobId ? `?job_id=${encodeURIComponent(jobId)}` : "";
  const res = await appFetch(
    `${API_BASE_URL}/databricks/connections/${encodeURIComponent(connectionId)}/optimization-roadmap${query}`,
    { method: "GET", headers: { "Content-Type": "application/json" } }
  );
  return handleResponse<import("@/types").DatabricksOptimizationRoadmapResponse>(res);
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
): Promise<import("@/types").DatabricksOptimizationAnalysisResponse> {
  const res = await appFetch(
    `${API_BASE_URL}/databricks/connections/${encodeURIComponent(connectionId)}/jobs/${encodeURIComponent(jobId)}/optimize`,
    {
      method: "POST",
      headers: { "Content-Type": "application/json" },
      body: JSON.stringify(payload),
    }
  );
  return handleResponse<import("@/types").DatabricksOptimizationAnalysisResponse>(res);
}

// ============================================================================
// Phase D9: Multi-Cloud Workload Optimization & Enterprise Access Requests
// ============================================================================

export async function listNormalizedWorkloads(params?: {
  provider?: string;
  connection_id?: string;
}): Promise<{
  workloads: import("@/types/accessRequests").NormalizedWorkloadSummary[];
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
): Promise<import("@/types/accessRequests").WorkloadPermissionsResponse> {
  const res = await appFetch(
    `${API_BASE_URL}/workload-optimization/workloads/${encodeURIComponent(workloadIdOrKey)}/permissions`,
    { method: "GET", headers: { "Content-Type": "application/json" } }
  );
  return handleResponse(res);
}

export async function checkWorkloadAccess(
  workloadIdOrKey: string,
  payload: { connection_id: string; workspace_id?: string | null; provider?: string | null }
): Promise<import("@/types/accessRequests").WorkloadPermissionsResponse> {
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
}): Promise<import("@/types/accessRequests").AccessRequestListResponse> {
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
): Promise<import("@/types/accessRequests").AccessRequestDetail> {
  const res = await appFetch(
    `${API_BASE_URL}/access-requests/${encodeURIComponent(requestId)}`,
    { method: "GET", headers: { "Content-Type": "application/json" } }
  );
  return handleResponse(res);
}

export async function createAccessRequest(
  payload: import("@/types/accessRequests").AccessRequestCreateRequest
): Promise<import("@/types/accessRequests").AccessRequestDetail> {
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
): Promise<import("@/types/accessRequests").AccessRequestDetail> {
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
): Promise<import("@/types/accessRequests").AccessRequestDetail> {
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
): Promise<import("@/types/accessRequests").AccessRequestDetail> {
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
): Promise<import("@/types/accessRequests").AccessRequestDetail> {
  const res = await appFetch(
    `${API_BASE_URL}/access-requests/${encodeURIComponent(requestId)}/remind`,
    { method: "POST", headers: { "Content-Type": "application/json" } }
  );
  return handleResponse(res);
}

export async function cancelAccessRequest(
  requestId: string,
  reason?: string
): Promise<import("@/types/accessRequests").AccessRequestDetail> {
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
): Promise<import("@/types/accessRequests").AccessRequestRevalidateResponse> {
  const res = await appFetch(
    `${API_BASE_URL}/access-requests/${encodeURIComponent(requestId)}/revalidate`,
    { method: "POST", headers: { "Content-Type": "application/json" } }
  );
  return handleResponse(res);
}

