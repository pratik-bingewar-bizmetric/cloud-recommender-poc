/**
 * Canonical Multi-Cloud Frontend Types & Compatibility Adapters.
 *
 * Implements strict parity with backend Pydantic schemas in
 * `cloud_recommender.schemas.canonical_models`.
 *
 * Provides compatibility mapping functions for legacy provider-specific responses.
 */

import { CloudProvider } from "@/types";

// ---------------------------------------------------------------------------
// 1. Enums & Common Primitives
// ---------------------------------------------------------------------------

export type CapabilityVerificationState =
  | "SUPPORTED"
  | "UNSUPPORTED"
  | "CONFIGURED"
  | "NOT_CONFIGURED"
  | "PERMISSION_GRANTED"
  | "PERMISSION_DENIED"
  | "UNKNOWN"
  | "NOT_VERIFIED"
  | "VERIFIED"
  | "STALE";

export type DataAvailabilityState =
  | "AVAILABLE"
  | "EMPTY"
  | "PARTIAL"
  | "PERMISSION_DENIED"
  | "NOT_SUPPORTED"
  | "NOT_CONFIGURED"
  | "NOT_VERIFIED"
  | "ERROR"
  | "STALE";

export type CloudScopeType = "subscription" | "account" | "project";

export type CloudOperationTier =
  | "READ_ONLY_FREE"
  | "READ_ONLY_CHARGEABLE"
  | "MUTATION_FORBIDDEN";

export type FindingSeverity = "critical" | "high" | "medium" | "low" | "informational";

export type EvidenceClassification =
  | "VERIFIED_LIVE"
  | "VERIFIED_MOCK"
  | "INFERRED"
  | "NOT_VERIFIED";

export type DataFreshnessStatus =
  | "LIVE"
  | "INGESTED_HISTORICAL"
  | "CACHED"
  | "ESTIMATED"
  | "APPROVAL_REQUIRED"
  | "SOURCE_UNAVAILABLE"
  | "NOT_AUTHORIZED"
  | "INSUFFICIENT_HISTORY"
  | "NOT_ATTRIBUTABLE";

// ---------------------------------------------------------------------------
// 2. Identity & Connection
// ---------------------------------------------------------------------------

export interface CanonicalCloudIdentity {
  provider: CloudProvider;
  cloud_account_id: string;
  cloud_org_id: string | null;
  arn_or_principal: string;
  user_id: string;
  display_name: string | null;
  default_region: string;
  auth_method: string;
}

export interface CanonicalIntegrationStatus {
  integration: "resource_manager" | "cost_management" | "monitor" | "databricks" | "fabric" | string;
  state: "connected" | "permission_denied" | "not_configured" | "unavailable" | string;
  message?: string | null;
  required_permission?: string | null;
  details?: Record<string, unknown>;
}

export interface CanonicalCloudConnection {
  id: string;
  name: string;
  provider: CloudProvider;
  scope_id: string;
  scope_type: CloudScopeType;
  display_name: string;
  app_tenant_id: string;
  cloud_org_id: string | null;
  cloud_account_id: string;
  auth_method: string;
  status: string;
  last_verified_at: string | null;
  is_live: boolean;
  capabilities: string[];
  access_limitations: string[];
  integrations: CanonicalIntegrationStatus[];
  warnings: string[];
}

// ---------------------------------------------------------------------------
// 3. Scope & Hierarchy
// ---------------------------------------------------------------------------

export interface CanonicalCloudScope {
  scope_id: string;
  scope_name: string;
  scope_type: CloudScopeType;
  provider: CloudProvider;
  cloud_org_id: string | null;
  regions: string[];
  status: string;
}

export interface CanonicalHierarchyNode {
  node_id: string;
  name: string;
  level_key: string;
  level_depth: number;
  parent_id?: string | null;
  status: string;
  location?: string | null;
}

export interface CanonicalScopeHierarchy {
  provider: CloudProvider;
  root_id: string;
  nodes: CanonicalHierarchyNode[];
}

// ---------------------------------------------------------------------------
// 4. Resources & Inventory
// ---------------------------------------------------------------------------

export interface CanonicalDiscoveredResource {
  canonical_id: string;
  native_id: string;
  name: string;
  provider: CloudProvider;
  scope_id: string;
  category: "compute" | "database" | "storage" | "networking" | "security" | "monitoring" | "ai_ml" | "integration" | string;
  native_type: string;
  region: string;
  availability_zone?: string | null;
  resource_group_or_tag_group?: string | null;
  status_or_state: string;
  tags: Record<string, string>;
  details: Record<string, unknown>;
  created_at?: string | null;
  last_scanned_at: string;
}

export interface CanonicalResourceRelationship {
  source_canonical_id: string;
  target_canonical_id: string;
  relationship_type: string;
  direction: "parent_to_child" | "hosted_on" | "depends_on" | "secures" | "co_located";
  is_verified: boolean;
  evidence: string;
}

export interface CanonicalResourceInventory {
  provider: CloudProvider;
  scope_id: string;
  scope_name: string;
  total_resources_count: number;
  resources: CanonicalDiscoveredResource[];
  relationships: CanonicalResourceRelationship[];
  scanned_at: string;
  availability_status: DataAvailabilityState;
  completeness_percentage?: number | null;
}

// ---------------------------------------------------------------------------
// 5. Service Catalog & Databases
// ---------------------------------------------------------------------------

export interface CanonicalServiceCatalogItem {
  service_key: string;
  provider: CloudProvider;
  category: string;
  display_name: string;
  native_service_code: string;
  is_serverless: boolean;
  supported_regions: string[];
}

export interface CanonicalDatabaseItem {
  canonical_id: string;
  name: string;
  provider: CloudProvider;
  scope_id: string;
  engine: string;
  version?: string | null;
  status: string;
  is_managed: boolean;
  storage_allocated_gb?: number | null;
  region: string;
}

export interface CanonicalAnalyticsWorkspaceAssociation {
  workspace_id: string;
  workspace_name: string;
  workspace_type: "databricks" | "fabric" | "synapse" | "bigquery" | "emr" | "redshift";
  provider: CloudProvider;
  scope_id: string;
  connection_id: string;
  workspace_url?: string | null;
  status: string;
}

// ---------------------------------------------------------------------------
// 6. Financial & Spend Models
// ---------------------------------------------------------------------------

export interface CanonicalFinancialCategoryItem {
  name: string;
  category_key: string;
  amount_usd: number;
  percentage_of_total: number;
  resource_count: number;
  description?: string | null;
}

export interface CanonicalFinOpsFinding {
  id: string;
  canonical_resource_id: string;
  resource_name: string;
  category: string;
  severity: FindingSeverity;
  title: string;
  description: string;
  evidence: string;
  current_monthly_spend: number | null;
  potential_monthly_savings: number | null;
  calculation_formula: string;
  pricing_source: string;
  confidence: "high" | "medium" | "low" | "provisional";
  evidence_classification: EvidenceClassification;
  remediation_recommendation?: string | null;
}

export interface CanonicalFinancialSummary {
  provider: CloudProvider;
  scope_id: string;
  scope_name: string;
  reporting_period: string;
  currency: "USD";
  data_provenance: "live_authenticated" | "verified_pricing_catalog" | "simulation_benchmark";
  pricing_source: string;
  rate_effective_date: string | null;
  last_updated: string;

  // Spend metrics
  actual_billed_monthly_spend: number | null;
  estimated_monthly_spend: number | null;
  spend_basis: "actual_billed" | "estimated_public_list" | "hybrid";
  spend_formula: string;

  // Savings metrics
  platform_executed_savings?: number;
  verified_realized_savings?: number | null;
  estimated_optimization_savings?: number | null;
  unverified_savings?: number | null;
  potential_monthly_savings: number | null;
  projected_annual_savings: number | null;
  realized_monthly_savings: number | null; // null if unverified
  savings_percentage_of_spend: number | null;
  findings_count: number;
  savings_formula: string;
  currency_status?: string;

  // Breakdowns
  categories: CanonicalFinancialCategoryItem[];
  findings: CanonicalFinOpsFinding[];
  unallocated_spend_usd: number;

  // Metadata
  included_resources_count: number | null;
  unmonitored_or_unpriced_count: number | null;
  assumptions: string[];
  limitations: string[];
}

// ---------------------------------------------------------------------------
// 7. Observability & Telemetry
// ---------------------------------------------------------------------------

export interface CanonicalMetricDataPoint {
  timestamp: string;
  value: number;
  min_value?: number | null;
  max_value?: number | null;
  sample_count: number;
}

export interface CanonicalMetricSummary {
  avg?: number | null;
  max?: number | null;
  min?: number | null;
  current?: number | null;
  p95?: number | null;
}

export interface CanonicalMetricTimeSeries {
  canonical_resource_id: string;
  metric_name: string;
  display_name: string;
  unit: string;
  datapoints: CanonicalMetricDataPoint[];
  summary: CanonicalMetricSummary;
}

export interface CanonicalResourceAlert {
  alert_id: string;
  canonical_resource_id: string;
  resource_name: string;
  severity: "critical" | "high" | "medium" | "low" | "info";
  name: string;
  description: string;
  state: string;
  triggered_at: string;
}

export interface CanonicalResourceLogEntry {
  timestamp: string;
  canonical_resource_id: string;
  severity: "critical" | "error" | "warning" | "informational" | "verbose";
  message: string;
  source_service: string;
}

export interface CanonicalMonitoringOverview {
  provider: CloudProvider;
  scope_id: string;
  time_window: string;
  total_resources_monitored: number;
  healthy_count: number;
  degraded_count: number;
  failing_count: number;
  unmonitored_count: number;
  sampled_metrics_count: number;
  active_alerts_count: number;
  error_logs_count: number;
  availability_status: DataAvailabilityState;
}

// ---------------------------------------------------------------------------
// 8. Optimization & Capabilities
// ---------------------------------------------------------------------------

export interface CanonicalOptimizationRecommendation {
  id: string;
  title: string;
  category: string;
  target_provider: CloudProvider;
  projected_monthly_savings_usd: number;
  implementation_effort: "low" | "medium" | "high";
  architectural_layer: string;
  details?: Record<string, unknown>;
}

export interface CanonicalKpiDrilldownMetadata {
  kpi_type: "spend" | "savings" | "annual_savings" | "realized_savings" | "resources" | "category" | "finding";
  kpi_label: string;
  total_value: number | null;
  unit: string;
  drilldown_target_view: string;
  applied_filters: Record<string, unknown>;
}

export interface CanonicalProviderCapabilities {
  provider: CloudProvider;
  connection_id: string;
  verification_state?: CapabilityVerificationState;
  service_capabilities?: Record<string, CapabilityVerificationState>;
  supported_by_provider: boolean;
  adapter_implemented: boolean;
  connection_configured: boolean;
  api_enabled: boolean;
  permission_available: boolean;
  workspace_attached: boolean;
  live_verified: boolean;
  data_available: boolean;
  data_freshness: DataFreshnessStatus;
  requires_chargeable_approval: boolean;
}

export interface CanonicalApprovalPlan {
  plan_id: string;
  account_id: string;
  region: string;
  target_service: string;
  target_resource_arn: string;
  operation_name: string;
  operation_tier: CloudOperationTier;
  max_requests: number;
  max_cost_usd: number;
  hmac_token?: string | null;
  status: string;
  created_at: string;
}

export interface CanonicalApiBudget {
  allocated_requests: number;
  executed_requests: number;
  max_monetary_budget_usd: number;
  spent_budget_usd: number;
}

export interface CanonicalApiError {
  error_code: string;
  message: string;
  provider?: CloudProvider | null;
  service?: string | null;
  http_status_code: number;
  actionable_remediation?: string | null;
  details?: Record<string, unknown>;
}

export interface ActiveCloudContext {
  app_tenant_id: string;
  authenticated_user_id: string;
  provider: CloudProvider;
  connection_id: string;
  scope_id: string;
  scope_type: CloudScopeType;
  selected_regions: string[];
  selected_zones: string[];
  associated_workspace_ids: string[];
  verified_capabilities: string[];
  context_version: number;
  request_generation: number;
}

// ---------------------------------------------------------------------------
// 9. Compatibility Adapters & Utility Functions
// ---------------------------------------------------------------------------

/**
 * Encodes a string segment losslessly for use inside a canonical URN using standard RFC 3986 percent-encoding.
 */
export function encodeUrnSegment(segment: string): string {
  if (!segment) return "none";
  return encodeURIComponent(segment.trim()).replace(
    /[!'()*]/g,
    (c) => "%" + c.charCodeAt(0).toString(16).toUpperCase()
  );
}

/**
 * Decodes an encoded canonical URN segment back to its exact native representation.
 */
export function decodeUrnSegment(encoded: string): string {
  if (!encoded || encoded === "none") return "";
  return decodeURIComponent(encoded);
}

/**
 * Builds a deterministic, collision-resistant, lossless canonical resource URN matching backend format.
 */
export function buildCanonicalResourceUrn(
  provider: CloudProvider,
  scopeId: string,
  nativeId: string,
  category: string = "compute",
  region?: string
): string {
  const cleanProvider = String(provider).toLowerCase();
  const cleanScope = encodeUrnSegment(scopeId);
  const cleanRegion = region && region.toLowerCase() !== "none" ? encodeUrnSegment(region) : "global";
  const cleanCategory = encodeUrnSegment(category).toLowerCase();
  const cleanNative = encodeUrnSegment(nativeId);

  return `urn:finops:res:${cleanProvider}:${cleanScope}:${cleanRegion}:${cleanCategory}:${cleanNative}`;
}

/**
 * Adapts legacy discovered resource items into the CanonicalDiscoveredResource contract.
 */
export function toCanonicalDiscoveredResource(
  raw: Record<string, unknown>,
  provider: CloudProvider,
  scopeId: string
): CanonicalDiscoveredResource {
  const nativeId = String(raw.resource_id || raw.id || raw.arn || raw.name || "");
  const name = String(raw.name || raw.resource_name || nativeId);
  const category = (raw.category as string) || "compute";
  const region = String(raw.region || raw.location || "global");

  return {
    canonical_id: buildCanonicalResourceUrn(provider, scopeId, nativeId, category, region),
    native_id: nativeId,
    name,
    provider,
    scope_id: scopeId,
    category,
    native_type: String(raw.resource_type || raw.type || raw.native_resource_type || "Unknown"),
    region,
    availability_zone: (raw.availability_zone as string) || null,
    resource_group_or_tag_group: (raw.resource_group as string) || (raw.group_name as string) || null,
    status_or_state: String(raw.state || raw.status || raw.provisioning_state || "unknown"),
    tags: (raw.tags as Record<string, string>) || {},
    details: (raw.details as Record<string, unknown>) || {},
    created_at: (raw.created_at as string) || null,
    last_scanned_at: (raw.last_scanned_at as string) || new Date().toISOString(),
  };
}

