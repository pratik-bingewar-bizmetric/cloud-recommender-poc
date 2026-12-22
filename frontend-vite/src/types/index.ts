export type CloudProvider = "azure" | "aws" | "gcp";

export type ServiceCategory =
  | "compute"
  | "database"
  | "storage"
  | "networking"
  | "security"
  | "monitoring"
  | "ai_ml"
  | "integration";

export type WorkloadCategory =
  | "web_app"
  | "microservices"
  | "batch_processing"
  | "data_pipeline"
  | "ai_inference"
  | "event_driven"
  | "api_service"
  | "e_commerce";

export interface ClarifyingQuestion {
  id: string;
  category: string;
  question: string;
  rationale: string;
  options: string[];
  default_answer?: string;
  impact_on_architecture?: string;
}

export interface ClarifyingAnswer {
  question_id: string;
  selected_option: string;
}

export interface WorkloadAssumptions {
  customer_count: number;
  monthly_active_users: number;
  requests_per_user_per_day: number;
  peak_rps: number;
  db_storage_gb: number;
  blob_storage_gb: number;
  monthly_egress_gb: number;
  ai_support_monthly_tokens: number;
  target_sla_percentage: number;
  ha_required: boolean;
  backup_retention_days: number;
  target_region: string;
}

export interface WorkloadProfile {
  id: string;
  name: string;
  category: WorkloadCategory;
  description: string;
  expected_monthly_active_users?: number;
  expected_requests_per_second?: number;
  target_availability_percentage: number;
  storage_volume_gb: number;
  monthly_data_egress_gb: number;
  target_regions: string[];
  estimation_assumptions: Record<string, string>;
}

export type ComponentPricingStatus =
  | "verified"
  | "provisional"
  | "bundled"
  | "unpriced";

export interface ArchitectureComponent {
  component_id: string;
  category: ServiceCategory;
  service_id: string;
  service_name: string;
  sku_or_tier: string;
  quantity: number;
  monthly_cost: string; // Decimal string (e.g. "134.32")
  region?: string;
  workload_quantity?: string | null;
  workload_unit?: string | null;
  dependencies: string[];
  rationale: string;
  security_considerations?: string | null;
  reliability_considerations?: string | null;
  scaling_considerations?: string | null;
  pricing_assumptions?: string | null;
  known_risks: string[];
  missing_price_warning?: string | null;
  pricing_status?: ComponentPricingStatus;
}

export interface CostBreakdown {
  compute: string;
  database: string;
  storage: string;
  networking: string;
  ai: string;
  other: string;
  subtotal: string;
  verified_subtotal?: string;
  safety_buffer_amount: string;
  total_monthly: string;
  total_five_month: string;
  total_annual: string;
  is_complete?: boolean;
  estimate_status?: "complete" | "incomplete" | string;
  unpriced_component_count?: number;
  unpriced_service_ids?: string[];
}

export interface TradeOffDimension {
  score: number;
  assessment: string;
}

export interface TradeOffAssessment {
  cost_efficiency: TradeOffDimension;
  security_compliance: TradeOffDimension;
  reliability_resilience: TradeOffDimension;
  scalability_performance: TradeOffDimension;
  operational_complexity: TradeOffDimension;
  summary: string;
}

export interface PricingReference {
  provider: CloudProvider;
  service_id: string;
  meter_or_sku_id: string;
  rate: string;
  unit_description: string;
  monthly_workload_quantity?: string;
  source_url?: string;
  source_api_or_url?: string;
  retrieval_timestamp: string;
  provenance_source?: string;
  service_name?: string | null;
  product_name?: string | null;
  sku_name?: string | null;
  meter_name?: string | null;
  arm_region_name?: string | null;
  tier_minimum_units?: number | null;
  pricing_tier_or_notes?: string | null;
}

export interface RecommendationReport {
  id: string;
  workload_profile_id: string;
  provider: CloudProvider;
  currency: string;
  status: string;
  architecture_description: string;
  components: ArchitectureComponent[];
  cost_breakdown: CostBreakdown;
  pricing_provenance: PricingReference[];
  trade_offs: TradeOffAssessment;
  assumptions: string[];
  limitations: string[];
  mermaid_diagram: string;
  generated_at: string;
  created_at: string;
}

export interface RequirementsAnalysisResponse {
  workload_profile: WorkloadProfile;
  clarifying_questions: ClarifyingQuestion[];
  workload_assumptions: WorkloadAssumptions;
  missing_critical_requirements: string[];
  ai_provider_used: string;
  status: string;
}

export interface CostSimulationResponse {
  cost_breakdown: CostBreakdown;
  components: ArchitectureComponent[];
  pricing_provenance: PricingReference[];
  missing_price_warnings: string[];
  assumptions?: string[];
  calculation_timestamp?: string;
}

export interface ApiErrorDetail {
  error_code?: string;
  message?: string;
  missing_variables?: string[];
  guidance?: string;
}

// Subscription & Project Hierarchy Types (Azure & GCP)
export interface HierarchyNode {
  node_id: string;
  name: string;
  node_type:
    | "azure_tenant"
    | "azure_management_group"
    | "azure_subscription"
    | "azure_resource_group"
    | "gcp_organization"
    | "gcp_folder"
    | "gcp_project";
  parent_id?: string | null;
  state_or_status: string;
  location?: string | null;
}

export interface ResourceRelationship {
  source_resource_id: string;
  target_resource_id: string;
  target_resource_name: string;
  relationship_type:
    | "verified_arm_hierarchy"
    | "verified_property_reference"
    | "verified_hosting_plan"
    | "inferred_co_located";
  is_verified: boolean;
  direction: "parent_to_child" | "hosted_on" | "depends_on" | "secures" | "co_located";
  evidence: string;
}

export interface ResourceWasteFinding {
  id: string;
  resource_id: string;
  resource_name: string;
  native_resource_type: string;
  provider: CloudProvider;
  scope_id: string;
  group_name: string;
  category:
    | "idle_compute"
    | "oversized_compute"
    | "stopped_compute"
    | "unattached_storage"
    | "stale_snapshot"
    | "unattached_ip"
    | "idle_database"
    | "overprovisioned_database"
    | "redundant_network"
    | "unutilized_service";
  severity: "critical" | "high" | "medium" | "low";
  title: string;
  description: string;
  evidence: string;
  metric_observed?: string | null;
  current_monthly_spend: string;
  potential_monthly_savings: string;
  spend_basis: "observed_billing" | "catalog_estimate" | "unpriced";
  confidence: "high" | "medium" | "provisional";
  remediation_recommendation: string;
  pre_remediation_considerations: string[];
  double_counting_prevention_note?: string | null;
}

export interface TechnicalDebtItem {
  id: string;
  resource_id: string;
  resource_name: string;
  native_resource_type: string;
  provider: CloudProvider;
  scope_id: string;
  group_name: string;
  debt_category:
    | "missing_monitoring"
    | "missing_backup"
    | "missing_tagging"
    | "legacy_runtime_or_os"
    | "legacy_sku"
    | "unrestricted_network"
    | "single_point_of_failure";
  severity: "critical" | "high" | "medium" | "low";
  title: string;
  description: string;
  evidence: string;
  remediation_steps: string[];
  architectural_risk: string;
}

export interface TelemetryCoverageSummary {
  metric_window_days: number;
  telemetry_source: string;
  monitored_resources_count: number;
  unmonitored_resources_count: number;
  coverage_percentage: string;
  last_telemetry_sync: string;
  is_cached: boolean;
  confidence_score: string;
  limitations_and_gaps: string[];
}

export interface DiscoveredResource {
  provider: CloudProvider;
  resource_id: string;
  resource_name: string;
  native_resource_type: string;
  canonical_service_id: string;
  service_category: ServiceCategory;
  region: string;
  sku_or_tier?: string | null;
  kind?: string | null;
  parent_scope_id: string;
  subscription_id?: string | null;
  resource_group?: string | null; // Strictly null for GCP
  project_id?: string | null; // Strictly null for Azure
  folder_id?: string | null;
  organization_id?: string | null;
  tags_or_labels: Record<string, string>;
  configuration: Record<string, unknown>;
  relationships: ResourceRelationship[];
  origin: "discovered" | "ai_proposed" | "mock_fixture";
  pricing_status: ComponentPricingStatus;
  estimated_monthly_cost: string;
  actual_monthly_spend?: string | null;
  workload_quantity?: string | null;
  workload_unit?: string | null;
  calculation_explanation: string;
  missing_price_warning?: string | null;
  pricing_reference?: PricingReference | null;
  discovery_timestamp: string;
  waste_findings?: ResourceWasteFinding[];
  technical_debt_items?: TechnicalDebtItem[];
}

export interface ScopeCostGroup {
  group_id: string;
  group_name: string;
  group_type: "azure_resource_group" | "gcp_service_domain" | "gcp_folder";
  location: string;
  resource_count: number;
  verified_monthly_subtotal: string;
  total_monthly: string;
  total_five_month: string;
  total_annual: string;
  unpriced_resource_count: number;
  is_complete: boolean;
  potential_monthly_savings?: string;
  waste_findings_count?: number;
  technical_debt_count?: number;
  critical_findings_count?: number;
  high_findings_count?: number;
  medium_findings_count?: number;
  low_findings_count?: number;
  resources: DiscoveredResource[];
}

export interface SubscriptionRecommendation {
  id: string;
  category:
    | "right_sizing"
    | "redundancy_consolidation"
    | "cost_optimization"
    | "resilience_security_observability"
    | "architecture_modernization";
  title: string;
  target_resource_ids: string[];
  target_resource_names: string[];
  evidence: string;
  rationale: string;
  estimated_monthly_impact: string;
  impact_type: "monthly_savings" | "cost_neutral" | "resilience_investment";
  assumptions: string[];
  limitations: string[];
}

export interface ProviderConnectionStatus {
  provider: CloudProvider;
  inventory_auth_ready: boolean;
  inventory_auth_method: string;
  pricing_api_ready: boolean;
  pricing_api_source: string;
  authorized_scopes_count: number;
  status_message: string;
  access_limitations: string[];
}

export interface CloudScopeSummary {
  provider: CloudProvider;
  scope_id: string;
  display_name: string;
  tenant_or_org_id?: string | null;
  parent_scope_id?: string | null;
  state: string;
  data_source: "live_authenticated" | "mock_fixture";
}

export interface CostEvidence {
  estimated_total?: string | null;
  priced_subtotal?: string | null;
  priced_resource_count: number;
  unpriced_resource_count: number;
  unpriced_resource_types: string[];
  pricing_sources: string[];
  verification: "unavailable" | "assumption_based" | "partially_supported" | "estimated";
  notes: string[];
}

export interface SubscriptionOrProjectAnalysis {
  provider: CloudProvider;
  scope_id: string;
  scope_name: string;
  scope_type: "azure_subscription" | "gcp_project";
  tenant_or_org_id?: string | null;
  hierarchy_nodes: HierarchyNode[];
  data_source: "live_authenticated" | "ai_proposed" | "mock_fixture";
  spend_label: "estimated_public_list_pricing" | "actual_billed_spend" | "hybrid";
  actual_billed_monthly_spend?: string | null;
  resource_count: number;
  group_count: number;
  groups: ScopeCostGroup[];
  resources: DiscoveredResource[];
  cost_breakdown: CostBreakdown;
  /** U6.3: basis of the cost figures; estimated_total is null while any resource is unpriced. */
  cost_evidence?: CostEvidence | null;
  pricing_provenance: PricingReference[];
  architecture_mermaid: string;
  recommendations: SubscriptionRecommendation[];
  total_potential_monthly_savings?: string;
  total_potential_annual_savings?: string;
  waste_findings?: ResourceWasteFinding[];
  technical_debt_items?: TechnicalDebtItem[];
  telemetry_coverage?: TelemetryCoverageSummary | null;
  access_limitations: string[];
  assumptions: string[];
  completeness_warning?: string | null;
  analyzed_at: string;
}

export interface CrossCloudServiceMapping {
  capability: string;
  category: ServiceCategory;
  azure_service_id: string;
  azure_service_name: string;
  azure_sku: string;
  azure_monthly_cost: string;
  azure_pricing_status: string;
  gcp_service_id: string;
  gcp_service_name: string;
  gcp_sku: string;
  gcp_monthly_cost: string;
  gcp_pricing_status: string;
  monthly_delta_gcp_minus_azure: string;
  notes: string;
}

export interface MultiCloudComparisonRequest {
  workload_profile: {
    name: string;
    description: string;
    category: WorkloadCategory;
    target_traffic_rps: number;
    monthly_active_users: number;
    primary_region: string;
    cost_buffer_percentage?: string;
  };
  workload_assumptions: WorkloadAssumptions;
  clarifications?: ClarifyingAnswer[];
  azure_region?: string;
  gcp_region?: string;
}

export interface MultiCloudComparisonResponse {
  azure_report: RecommendationReport;
  gcp_report: RecommendationReport;
  service_mappings: CrossCloudServiceMapping[];
  azure_total_monthly: string;
  gcp_total_monthly: string;
  monthly_delta_gcp_minus_azure: string;
  annual_delta_gcp_minus_azure: string;
  cheaper_provider?: CloudProvider | null;
  comparison_assumptions: string[];
  trade_off_summary: string;
  generated_at: string;
}

// ----------------------------------------------------------------------------
// Centralized Monitoring, Telemetry & Historical Log Intelligence Types
// ----------------------------------------------------------------------------

export type TimeWindowPreset = "1h" | "24h" | "7d" | "30d" | "90d" | "custom";
export type MetricInterval = "1m" | "5m" | "15m" | "1h" | "1d";
export type LogSeverity = "critical" | "error" | "warning" | "informational" | "verbose";
export type AlertSeverity = "critical" | "high" | "medium" | "low" | "info";
/** "unknown" = a health signal exists but was not observed; "not_applicable" = the type has no health signal. */
export type ResourceHealthState =
  | "healthy"
  | "degraded"
  | "failing"
  | "unmonitored"
  | "stopped"
  | "unknown"
  | "not_applicable";

export interface MonitoringQueryRequest {
  provider: CloudProvider;
  scope_id: string;
  connection_id?: string | null;
  resource_id?: string | null;
  resource_group_filter?: string | null;
  time_window?: TimeWindowPreset;
  custom_start_time?: string | null;
  custom_end_time?: string | null;
  interval?: MetricInterval | null;
  force_refresh?: boolean;
}

export interface MetricDataPoint {
  timestamp: string;
  value: number;
  min_value?: number | null;
  max_value?: number | null;
  sample_count?: number;
}

export interface MetricSummary {
  avg?: number | null;
  max?: number | null;
  min?: number | null;
  current?: number | null;
  p95?: number | null;
}

export interface MetricTimeSeries {
  metric_name: string;
  display_name: string;
  unit: string;
  resource_id: string;
  resource_name: string;
  data_points: MetricDataPoint[];
  summary: MetricSummary;
}

export interface LogEntry {
  id: string;
  timestamp: string;
  severity: LogSeverity;
  resource_id: string;
  resource_name: string;
  service_type: string;
  operation_name: string;
  status: string;
  message: string;
  error_code?: string | null;
  caller?: string | null;
  correlation_id?: string | null;
  raw_details?: Record<string, unknown>;
}

export interface ActiveAlertItem {
  id: string;
  title: string;
  category:
    | "capacity_exhaustion"
    | "high_utilization"
    | "elevated_error_rate"
    | "elevated_latency"
    | "service_failure"
    | "connection_saturation"
    | "unhealthy_replica"
    | "security_risk"
    | "unmonitored_service";
  severity: AlertSeverity;
  affected_resource_id: string;
  affected_resource_name: string;
  hierarchy_path: string;
  status: "active" | "resolved" | "acknowledged";
  observation_window: string;
  supporting_evidence: string;
  threshold_rule: string;
  confidence: "high" | "medium" | "provisional";
  urgency: "urgent" | "action_required" | "informational";
  first_observed: string;
  last_observed: string;
  recommendation: string;
  remediation_steps: string[];
}

export type ResourceKind =
  | "infrastructure_resource"
  | "api_service"
  | "configuration_metadata"
  | "security_credential";

export interface ResourceHealthRecord {
  resource_id: string;
  resource_name: string;
  native_type: string;
  health_state: ResourceHealthState;
  summary: string;
  reason?: string | null;
  last_checked: string;
  telemetry_source: string;
  resource_kind?: ResourceKind;
  /** U6.3 canonical inventory fields (nullable: absent evidence is never defaulted). */
  group_id?: string | null;
  region?: string | null;
  resource_category?: string | null;
  parent_scope_id?: string | null;
  lifecycle_state?: string | null;
  health_evidence?: "observed" | "inferred" | "none" | "not_applicable";
  tags?: Record<string, string>;
  pricing_status?: "verified" | "provisional" | "bundled" | "unpriced" | null;
  estimated_monthly_cost?: string | null;
  inventory_observed_at?: string | null;
}

export interface MonitoringKPIStrip {
  total_resources: number;
  infrastructure_resources_count?: number;
  api_services_count?: number;
  configuration_records_count?: number;
  healthy_count: number;
  unknown_health_count?: number;
  not_applicable_health_count?: number;
  observed_health_count?: number;
  degraded_count: number;
  failing_count: number;
  unmonitored_count: number;
  active_alerts_count: number;
  error_event_count: number;
  error_rate_percentage?: string | null;
  telemetry_coverage_percentage: string;
  observed_monthly_spend?: string | null;
  /** Null when any resource lacks pricing evidence (the total would be incomplete). */
  estimated_monthly_cost: string | null;
  priced_subtotal?: string | null;
  priced_resource_count?: number;
  unpriced_resource_count?: number;
  potential_monthly_savings: string;
  technical_debt_items_count: number;
}

export interface ResourceGroupMonitoringSummary {
  group_id: string;
  group_name: string;
  resource_count: number;
  healthy_count: number;
  unknown_health_count?: number;
  failing_count: number;
  active_alerts_count: number;
  region?: string | null;
  category?: string | null;
  unpriced_resource_count?: number;
  total_monthly_cost: string | null;
  potential_monthly_savings: string;
  telemetry_coverage_pct: string;
}

export interface RecurringErrorSummary {
  error_signature: string;
  error_code?: string | null;
  affected_resources: string[];
  frequency: number;
  first_seen: string;
  last_seen: string;
  severity: LogSeverity;
}

export interface MonitoringOverviewResponse {
  provider: CloudProvider;
  scope_id: string;
  scope_name: string;
  time_window: string;
  aggregation_interval: string;
  start_time: string;
  end_time: string;
  query_timestamp: string;
  is_live: boolean;
  data_source: string;
  telemetry_source: string;
  kpis: MonitoringKPIStrip;
  cpu_utilization_series: MetricTimeSeries[];
  memory_utilization_series: MetricTimeSeries[];
  error_rate_series: MetricTimeSeries[];
  active_alerts: ActiveAlertItem[];
  recent_failures: LogEntry[];
  recurring_errors: RecurringErrorSummary[];
  health_records: ResourceHealthRecord[];
  resource_groups_summary: ResourceGroupMonitoringSummary[];
  limitations_and_gaps: string[];
}

export interface ResourceCostAndUtilization {
  monthly_cost?: string | number;
  currency?: string;
  utilization_summary?: string | number;
  waste_identified?: boolean;
  savings_potential?: string | number;
  [key: string]: string | number | boolean | undefined;
}

export interface ResourceDetailMonitoringResponse {
  resource: DiscoveredResource;
  health: ResourceHealthRecord;
  time_window: string;
  aggregation_interval: string;
  start_time: string;
  end_time: string;
  metrics: MetricTimeSeries[];
  logs: LogEntry[];
  alerts: ActiveAlertItem[];
  dependencies: Array<{
    target_id: string;
    target_name: string;
    target_type: string;
    relation: string;
    status: string;
    latency_ms?: number;
  }>;
  cost_and_utilization: ResourceCostAndUtilization;
  waste_findings: ResourceWasteFinding[];
  technical_debt_items: TechnicalDebtItem[];
  limitations: string[];
}

export interface LogSearchRequest {
  provider: CloudProvider;
  scope_id: string;
  query?: string | null;
  severity?: LogSeverity | null;
  resource_id?: string | null;
  time_window?: TimeWindowPreset;
  page?: number;
  page_size?: number;
}

export interface LogSearchResponse {
  total_matched: number;
  page_size: number;
  logs: LogEntry[];
  recurring_summaries: RecurringErrorSummary[];
  query_window: string;
  limitations: string[];
}

export interface MonitoringProbe {
  name: string;
  endpoint: string;
  /** AVAILABLE | NO_DATA | ACCESS_DENIED | UNAVAILABLE | ERROR | NOT_PROBED */
  status: string;
  http_status: number | null;
  record_count: number | null;
  required_permission: string;
  message: string | null;
}

export interface MonitoringSourceStatus {
  status: string;
  is_live: boolean;
  capabilities: string[];
  /** Never stated: the monitoring APIs do not report retention. */
  retention_days: number | null;
  probes?: MonitoringProbe[];
  auth_method?: string;
  last_checked?: string;
  message?: string | null;
}

export interface MonitoringSourcesResponse {
  azure_monitor: MonitoringSourceStatus;
  gcp_monitoring: MonitoringSourceStatus;
  policy: string;
}

export type ConnectionStatus =
  | "connected"
  | "ready_to_connect"
  | "connecting"
  | "validating_access"
  | "discovering_scope"
  | "auth_failed"
  | "permission_denied"
  | "scope_not_found"
  | "simulation_fixture";

export interface ServiceIntegration {
  service_type: "arm" | "databricks" | "fabric" | "gcp_core";
  display_name: string;
  status: "connected" | "ready_to_connect" | "standby" | "unauthorized" | "not_configured";
  auth_method: string;
  capabilities: string[];
  details?: string;
}

export interface CloudConnection {
  id: string;
  name: string;
  provider: CloudProvider;
  scope_id: string;
  display_name: string;
  tenant_or_org_id?: string | null;
  auth_method: string;
  status: ConnectionStatus;
  last_verified_at?: string | null;
  is_live: boolean;
  capabilities: string[];
  access_limitations: string[];
  service_integrations?: ServiceIntegration[];
  /** 'owned' = created by the signed-in user (persistent, encrypted); otherwise organization. */
  ownership?: "owned" | "organization";
  /** Per-integration validation results (owned connections). */
  integrations?: ConnectionIntegrationStatus[];
  warnings?: string[];
}

export type IntegrationState =
  | "connected"
  | "permission_denied"
  | "not_configured"
  | "unavailable"
  | "error";

export interface ConnectionIntegrationStatus {
  integration: "resource_manager" | "cost_management" | "monitor" | "databricks" | "fabric" | string;
  state: IntegrationState;
  message?: string | null;
  required_permission?: string | null;
  details?: Record<string, unknown>;
}

export interface ValidateConnectionRequest {
  connection_id?: string | null;
  provider: CloudProvider;
  scope_id: string;
}

export interface ConnectionValidationResponse {
  success: boolean;
  connection_id: string;
  provider: CloudProvider;
  scope_id: string;
  scope_name: string;
  status: ConnectionStatus;
  details: string;
  discovered_resource_count: number;
  discovered_resource_groups: string[];
  permissions_verified: string[];
  is_live: boolean;
  latency_ms: number;
  validated_at: string;
}

export interface CreateConnectionRequest {
  provider: CloudProvider;
  /** Azure: service_principal (default), azure_cli (local development only) or managed_identity. */
  auth_method?: "service_principal" | "azure_cli" | "managed_identity";
  name: string;
  scope_id: string;
  azure_tenant_id?: string;
  azure_client_id?: string;
  azure_client_secret?: string;
  databricks_workspace_url?: string;
  databricks_workspace_id?: string;
  fabric_workspace_id?: string;
  gcp_project_id?: string;
  gcp_service_account_json?: string;
  gcp_access_token?: string;
  aws_account_id?: string;
  aws_auth_method?: "access_keys" | "profile" | "assume_role" | "workload_identity";
  aws_region?: string;
  aws_profile?: string;
  aws_role_arn?: string;
  aws_external_id?: string;
  aws_access_key_id?: string;
  aws_secret_access_key?: string;
  aws_session_token?: string;
}

export interface AwsServiceStatus {
  service: string;
  service_name: string;
  status: "SUCCESS" | "PERMISSION_DENIED" | "SERVICE_UNAVAILABLE" | "AUTHENTICATION_FAILED";
  api_endpoint: string;
  required_role_or_permission: string;
  message: string;
  details?: Record<string, unknown>;
}

export interface AwsAccountIdentity {
  account_id: string;
  arn: string;
  user_id: string;
  account_alias?: string | null;
  default_region: string;
  auth_method: string;
}

export interface AwsResourceItem {
  resource_id: string;
  resource_name: string;
  resource_type: string;
  category: string;
  account_id: string;
  region: string;
  state?: string | null;
  details?: Record<string, unknown>;
  metadata?: Record<string, unknown>;
}

export type AwsEvidenceClassification =
  | "VERIFIED_LIVE"
  | "VERIFIED_MOCK"
  | "INFERRED"
  | "NOT_VERIFIED";

export interface AwsFindingItem {
  finding_id?: string;
  id?: string;
  category: string;
  severity: "CRITICAL" | "HIGH" | "MEDIUM" | "LOW" | "INFORMATIONAL";
  title: string;
  description: string;
  affected_resource_id?: string;
  resource_id?: string;
  account_id?: string;
  region?: string;
  source_api?: string;
  evidence: Record<string, unknown>;
  relevant_source_fields?: Record<string, unknown>;
  remediation_recommendation?: string;
  remediation_guidance?: string;
  detected_at?: string;
  observed_at?: string;
  verified_status?: string;
  verification_status?: AwsEvidenceClassification | string;
  evidence_classification?: AwsEvidenceClassification;
}

export type AwsCostMetricType =
  | "UnblendedCost"
  | "AmortizedCost"
  | "NetUnblendedCost"
  | "NetAmortizedCost";

export interface AwsCostRecord {
  start_date: string;
  end_date: string;
  amount: number;
  currency: string;
  metric_type?: AwsCostMetricType;
  is_estimated?: boolean;
}

export interface AwsCostBreakdownItem {
  key: string;
  amount: number;
  percentage: number;
  unit: string;
}

export interface AwsCostForecast {
  forecast_amount: number;
  prediction_interval_lower_bound?: number | null;
  prediction_interval_upper_bound?: number | null;
  start_date: string;
  end_date: string;
  currency: string;
  confidence_level?: number;
  is_prediction_interval_symmetric?: boolean;
}

export interface AwsCostSummary {
  account_id: string;
  metric_type: AwsCostMetricType;
  currency: string;
  current_month_to_date_cost?: number | null;
  previous_month_cost?: number | null;
  comparable_previous_month_to_date_cost?: number | null;
  month_over_month_percentage_change?: number | null;
  forecast?: AwsCostForecast | null;
  daily_trend: AwsCostRecord[];
  monthly_trend: AwsCostRecord[];
  top_services: AwsCostBreakdownItem[];
  region_breakdown: AwsCostBreakdownItem[];
  tag_breakdown: AwsCostBreakdownItem[];
  data_availability: string;
  is_estimated?: boolean;
  is_partial?: boolean;
  truncation_reason?: string | null;
  actual_cost_period_start?: string | null;
  actual_cost_period_end?: string | null;
  forecast_period_start?: string | null;
  forecast_period_end?: string | null;
  notes: string[];
  observed_at: string;
}

export interface AwsMetricDataPoint {
  timestamp: string;
  value: number;
  unit: string;
  statistic: string;
}

export interface AwsResourceMetricSeries {
  resource_id: string;
  resource_type: string;
  metric_name: string;
  namespace: string;
  unit: string;
  data_points: AwsMetricDataPoint[];
  latest_value?: number | null;
  average_value?: number | null;
  peak_value?: number | null;
  period_seconds?: number;
  status: "AVAILABLE" | "NO_DATA" | "PERMISSION_REQUIRED" | "INSTRUMENTATION_REQUIRED" | string;
  notes?: string | null;
}

export interface AwsResourceUtilizationSummary {
  account_id: string;
  region: string;
  observed_at: string;
  resources_metrics: AwsResourceMetricSeries[];
  total_metrics_evaluated: number;
  instrumentation_required_count: number;
}

export interface AwsPricingEstimate {
  service: string;
  resource_type: string;
  sku?: string | null;
  region: string;
  pricing_location: string;
  instance_type_or_tier?: string | null;
  hourly_rate: number;
  monthly_estimated_rate: number;
  pricing_unit: string;
  currency: string;
  observation_timestamp: string;
  is_list_price: boolean;
  pricing_source: string;
}

export interface AwsSyncPreviewRequest {
  connection_id?: string;
  account_id?: string;
  regions?: string[];
  services?: string[];
  start_date: string;
  end_date: string;
  estimated_lambda_count?: number;
  estimated_ec2_count?: number;
}

export interface AwsSyncPreviewResponse {
  account_id: string;
  connection_id: string;
  selected_regions: string[];
  selected_services: string[];
  approved_operations?: string[];
  start_date: string;
  end_date: string;
  max_cost_explorer_requests: number;
  max_cloudwatch_queries: number;
  max_total_requests: number;
  estimated_api_cost_usd: number;
  recommended_budget_usd: number;
  expected_data_coverage: string;
  warning_notice: string;
  pricing_verification_date?: string;
  pricing_source?: string;
}

export interface AwsSyncApprovalToken {
  token_id: string;
  tenant_id: string;
  user_id: string;
  connection_id: string;
  account_id: string;
  operation?: string;
  approved_budget_usd: number;
  max_requests: number;
  max_metric_queries?: number;
  regions?: string[];
  approved_regions?: string[];
  approved_services?: string[];
  approved_operations?: string[];
  start_date: string;
  end_date: string;
  estimated_cost_usd?: number;
  expires_at_epoch: number;
  plan_hash?: string;
  canonical_plan?: Record<string, unknown>;
  signature: string;
}

export interface AwsSyncRunResult {
  run_id: string;
  token_id: string;
  status: "COMPLETED" | "BUDGET_EXHAUSTED" | "FAILED" | string;
  account_id: string;
  executed_requests: number;
  max_budget_requests: number;
  actual_api_cost_usd: number;
  started_at: string;
  completed_at: string;
  services_synced: string[];
  error_message?: string | null;
}

export interface AwsCurReadiness {
  account_id: string;
  has_cur: boolean;
  has_data_exports: boolean;
  destination_bucket?: string | null;
  bucket_region?: string | null;
  bucket_accessible: boolean;
  report_name?: string | null;
  report_format?: string | null;
  delivery_frequency?: string | null;
  status: "CONFIGURED" | "NOT_CONFIGURED" | "PERMISSION_REQUIRED" | "DEFERRED" | string;
  notes: string[];
  bulk_ingestion_status: string;
}

export interface AwsSyncHealthStatus {
  account_id: string;
  last_sync_time?: string | null;
  last_sync_attempt: string;
  services_synced: string[];
  services_skipped: string[];
  services_failed: string[];
  data_freshness_status: string;
  data_coverage_percentage: number;
  chargeable_api_calls_executed: number;
}

export interface AwsDiscoveryResponse {
  account_id: string;
  identity?: AwsAccountIdentity | null;
  default_region: string;
  scanned_regions: string[];
  total_resources: number;
  resources: AwsResourceItem[];
  findings: AwsFindingItem[];
  monitoring?: Record<string, unknown> | null;
  services_status: AwsServiceStatus[];
  discovered_at: string;
}

export interface AwsTestConnectionResponse {
  success: boolean;
  account_id: string;
  arn?: string | null;
  default_region: string;
  overall_status: string;
  billing_status: string;
  services: AwsServiceStatus[];
  tested_at: string;
}

export interface UpdateConnectionRequest {
  name?: string;
  auth_method?: string;
  azure_client_id?: string;
  /** New client secret (rotation). Validated before it replaces the stored one. */
  azure_client_secret?: string;
  databricks_workspace_url?: string;
  databricks_workspace_id?: string;
  fabric_workspace_id?: string;
  aws_auth_method?: string;
  aws_access_key_id?: string;
  aws_secret_access_key?: string;
  aws_session_token?: string;
  aws_role_arn?: string;
  aws_external_id?: string;
  aws_region?: string;
  credential_expires_at?: string | null;
}

export type TokenDataStatus =
  | "live_telemetry"
  | "no_data_available"
  | "instrumentation_required"
  | "simulation_benchmark"
  | "unavailable_permission_required"
  | "pricing_catalog"
  | "provider_error"
  | "unsupported_metrics"
  | "no_eligible_resources";

export interface TokenUsageRecord {
  timestamp: string;
  provider: CloudProvider;
  subscription_id?: string | null;
  project_id?: string | null;
  resource_id: string;
  resource_name: string;
  resource_group: string;
  service_name?: string;
  model_name: string;
  model_id?: string | null;
  period_start?: string | null;
  period_end?: string | null;
  prompt_tokens: number;
  completion_tokens: number;
  provider_total_tokens?: number | null;
  normalized_total_tokens?: number;
  total_tokens: number;
  prompt_rate_per_million?: string | number | null;
  completion_rate_per_million?: string | number | null;
  estimated_cost_usd: string | number;
  currency?: string;
  telemetry_status?: TokenDataStatus;
  metric_source?: string;
  rate_meter_source?: string;
  pricing_source?: string;
  attribution_status?: "attributed_to_model" | "attributed_to_resource" | "unattributed" | string;
  last_updated?: string;
}

export interface TokenTrendPoint {
  timestamp: string;
  prompt_tokens: number;
  completion_tokens: number;
  total_tokens: number;
  estimated_cost_usd: string | number;
}

export interface ModelTokenBreakdown {
  model_name: string;
  provider: string;
  prompt_tokens: number;
  completion_tokens: number;
  total_tokens: number;
  prompt_rate_per_million: string | number;
  completion_rate_per_million: string | number;
  total_cost_usd: string | number;
  percentage_of_total: number;
}

export interface WorkloadTokenBreakdown {
  workload_or_group: string;
  resource_count: number;
  prompt_tokens?: number;
  completion_tokens?: number;
  total_tokens: number;
  total_cost_usd: string | number;
  percentage_of_total: number;
  pricing_source?: string;
  telemetry_status?: TokenDataStatus;
  attribution_status?: string;
}

export interface ServiceTokenBreakdown {
  service_name: string;
  resource_count: number;
  prompt_tokens: number;
  completion_tokens: number;
  total_tokens: number;
  total_cost_usd: string | number;
  percentage_of_total: number;
  pricing_source?: string;
  telemetry_status?: TokenDataStatus;
  attribution_status?: string;
}

export interface TokenEconomicsSummary {
  provider: CloudProvider;
  scope_id: string;
  scope_name: string;
  time_window: string;
  data_status: TokenDataStatus;
  status_message: string;
  total_tokens: number;
  prompt_tokens: number;
  completion_tokens: number;
  prompt_cost_usd?: string | number;
  completion_cost_usd?: string | number;
  estimated_cost_usd: string | number;
  unattributed_tokens: number;
  unattributed_percentage: number;
  active_models_count: number;
  discovered_ai_resources_count: number;
  discovered_ai_resources: string[];
  trend_points: TokenTrendPoint[];
  model_breakdowns: ModelTokenBreakdown[];
  workload_breakdowns: WorkloadTokenBreakdown[];
  service_breakdowns?: ServiceTokenBreakdown[];
  usage_records: TokenUsageRecord[];
  diagnostic_setup_guide: string[];
  generated_at: string;
}

export * from "./financials";
export * from "./navigation";

// ----------------------------------------------------------------------------
// Resource Configuration & Scope Selection Types
// ----------------------------------------------------------------------------

export type ScopeType =
  | "tenant"
  | "subscription"
  | "resource_group"
  | "resource"
  | "databricks_workspace"
  | "organization"
  | "folder"
  | "project"
  | "account";

export type SelectionState = "included" | "excluded" | "all_children";

export interface ScopeDiscoveryNode {
  id: string;
  name: string;
  scope_type: ScopeType | string;
  scope_identifier: string;
  parent_scope_identifier?: string | null;
  resource_type?: string | null;
  region?: string | null;
  is_leaf?: boolean;
  metadata?: Record<string, unknown>;
  children?: ScopeDiscoveryNode[];
}

export interface ScopeDiscoveryResponse {
  provider: CloudProvider | string;
  connection_id: string;
  tenant_or_org_id?: string | null;
  status:
    | "ready"
    | "permission_denied"
    | "unsupported"
    | "empty"
    | "authentication_required"
    | "error";
  /** live = from the cloud API; demo_fixture = fabricated demo data; none = nothing retrieved. */
  data_source?: "live" | "demo_fixture" | "none";
  status_message: string;
  last_discovered_at: string;
  tree: ScopeDiscoveryNode[];
  total_discovered_resources: number;
  databricks_workspaces_count: number;
}

export interface ConfiguredScopeItemCreate {
  scope_type: string;
  scope_identifier: string;
  parent_scope_identifier?: string | null;
  display_name: string;
  resource_type?: string | null;
  region?: string | null;
  selection_state: SelectionState;
  metadata?: Record<string, unknown>;
}

export interface ConfiguredScopeItemResponse {
  item_id: string;
  configuration_id: string;
  scope_type: string;
  scope_identifier: string;
  parent_scope_identifier?: string | null;
  display_name: string;
  resource_type?: string | null;
  region?: string | null;
  selection_state: SelectionState | string;
  metadata?: Record<string, unknown>;
  created_at: string;
  updated_at: string;
}

export interface ResourceConfigurationCreate {
  connection_id: string;
  provider: string;
  created_by?: string;
  scope_items: ConfiguredScopeItemCreate[];
}

export interface ResourceConfigurationResponse {
  configuration_id: string;
  connection_id: string;
  provider: string;
  configuration_version: number;
  active_status: string;
  created_by: string;
  created_at: string;
  updated_at: string;
  scope_items: ConfiguredScopeItemResponse[];
  total_items: number;
}

export interface EffectiveSelectionResponse {
  configuration_id: string;
  connection_id: string;
  provider: string;
  configuration_version: number;
  effective_resource_ids: string[];
  effective_subscriptions: string[];
  effective_resource_groups: string[];
  databricks_workspaces: Array<{
    resource_id: string;
    name: string;
    resource_group?: string;
    region?: string;
    workspace_url?: string;
    workspace_id?: string;
    pricing_tier?: string;
  }>;
  total_selected_resources: number;
}

export interface ConfigurationStatusResponse {
  connection_id: string;
  has_configuration: boolean;
  configuration_id?: string | null;
  configuration_version?: number | null;
  active_status?: string | null;
  selected_resource_count: number;
  databricks_workspaces_count: number;
  ingestion_readiness: "ready" | "not_configured" | "no_selection";
  updated_at?: string | null;
}

// ---------------------------------------------------------------------------
// Scope-Aware Ingestion & Enforcement Types
// ---------------------------------------------------------------------------

export type IngestionReadinessState =
  | "ready"
  | "not_configured"
  | "no_resources_selected"
  | "connection_error"
  | "permission_denied"
  | "configuration_invalid";

export type IngestionRunStatus =
  | "pending"
  | "running"
  | "completed"
  | "partial_failure"
  | "failed";

export type ResourceIngestionStatus = "success" | "failed" | "skipped";

export interface IngestionReadinessResponse {
  connection_id: string;
  provider: string;
  readiness_state: IngestionReadinessState;
  can_start_ingestion: boolean;
  has_configuration: boolean;
  configuration_id?: string | null;
  configuration_version?: number | null;
  selected_resource_count: number;
  selected_workspace_count: number;
  effective_resource_ids: string[];
  effective_workspace_ids: string[];
  details: string;
  missing_requirements: string[];
  checked_at: string;
}

export interface IngestionResourceStatusResponse {
  resource_id: string;
  resource_type?: string | null;
  region?: string | null;
  status: ResourceIngestionStatus;
  inventory_extracted: boolean;
  cost_extracted: boolean;
  metrics_extracted: boolean;
  extracted_records_count: number;
  error_message?: string | null;
}

export interface IngestionRunResponse {
  run_id: string;
  connection_id: string;
  provider: string;
  configuration_id: string;
  configuration_version: number;
  status: IngestionRunStatus;
  triggered_by: string;
  started_at: string;
  completed_at?: string | null;
  total_resources_scoped: number;
  successful_resources_count: number;
  failed_resources_count: number;
  error_message?: string | null;
  scope_snapshot: Record<string, unknown>;
  resource_statuses: IngestionResourceStatusResponse[];
}

export interface IngestionRunSummaryResponse {
  run_id: string;
  connection_id: string;
  provider: string;
  configuration_version: number;
  status: IngestionRunStatus;
  triggered_by: string;
  started_at: string;
  completed_at?: string | null;
  total_resources_scoped: number;
  successful_resources_count: number;
  failed_resources_count: number;
  error_message?: string | null;
}

// ---------------------------------------------------------------------------
// Databricks Workspace Connectivity & Discovery Types
// ---------------------------------------------------------------------------

export type DatabricksCloud = "azure" | "aws" | "gcp";

export type DatabricksResourceState =
  | "LIVE"
  | "NO_DATA"
  | "ACCESS_DENIED"
  | "AUTH_FAILED"
  | "UNAVAILABLE"
  | "NOT_SUPPORTED"
  | "PARTIAL";

export type CategoryDiscoveryStatus =
  | "available"
  | "permission_denied"
  | "auth_failed"
  | "unsupported"
  | "no_resources_found"
  | "connection_error"
  | "not_yet_discovered";

export type DatabricksConnectionStatus =
  | "ready_to_connect"
  | "connected"
  | "auth_failed"
  | "permission_denied"
  | "connection_error";

export interface DatabricksConnection {
  connection_id: string;
  workspace_id: string;
  workspace_name: string;
  workspace_url: string;
  cloud: DatabricksCloud;
  region?: string | null;
  auth_method: string;
  profile_name?: string | null;
  warehouse_id?: string | null;
  environment?: string | null;
  status: DatabricksConnectionStatus;
  last_connected_at?: string | null;
  last_error?: string | null;
  has_stored_token?: boolean;
  created_at: string;
  updated_at: string;
}

export type DatabricksAuthMethod = "databricks-cli" | "pat";

export interface DatabricksSqlWarehouseSummary {
  warehouse_id?: string | null;
  warehouse_name?: string | null;
  name?: string | null;
  state?: string | null;
  sql_available?: boolean;
  message?: string;
}

export interface DatabricksConnectionTestPayload {
  connection_id?: string;
  workspace_id?: string;
  workspace_name?: string;
  workspace_url: string;
  cloud: DatabricksCloud;
  auth_method: DatabricksAuthMethod;
  profile_name?: string;
  warehouse_id?: string;
  pat_token?: string;
  environment?: string;
}

export interface DatabricksConnectionUpsertPayload extends DatabricksConnectionTestPayload {
  workspace_id: string;
  workspace_name: string;
  save_preference?: "persistent" | "session";
}

export interface DatabricksCredentialUpdatePayload {
  auth_method: DatabricksAuthMethod;
  profile_name?: string;
  pat_token?: string;
  warehouse_id?: string;
  save_preference?: "persistent" | "session";
}

export interface CategoryDiscoveryResult {
  category: string;
  status: CategoryDiscoveryStatus;
  discovery_state?: DatabricksResourceState | null;
  resource_count: number;
  workspace_id?: string | null;
  source_api?: string | null;
  http_status?: number | null;
  error_code?: string | null;
  error_message?: string | null;
  empty_confirmed?: boolean | null;
  has_more?: boolean;
  next_page_token?: string | null;
  discovered_at?: string | null;
}

export interface DiscoveredResourceItem {
  id: string;
  name: string;
  resource_type: string;
  workspace_id: string;
  status?: string | null;
  creator?: string | null;
  source_api: string;
  metadata: Record<string, unknown>;
  discovered_at: string;
}

export interface DatabricksWorkspaceDiscovery {
  connection_id: string;
  workspace_id: string;
  workspace_name: string;
  workspace_url: string;
  cloud: DatabricksCloud;
  environment?: string | null;
  overall_status: "completed" | "partial_failure" | "failed";
  data_status?: DatabricksResourceState | null;
  categories: Record<string, CategoryDiscoveryResult>;
  resources: DiscoveredResourceItem[];
  total_resources_count: number;
  discovered_at: string;
}

export interface DatabricksConnectionTestResponse {
  connection_id: string;
  workspace_id: string;
  workspace_url: string;
  success: boolean;
  status: DatabricksConnectionStatus;
  current_user?: string | null;
  details: string;
  tested_at: string;
  auth_method?: string | null;
  warehouses?: DatabricksSqlWarehouseSummary[];
}

export interface DatabricksConnectionHealth {
  connection_id: string;
  workspace_id: string;
  cloud: DatabricksCloud;
  status: DatabricksConnectionStatus;
  authenticated_user?: string | null;
  auth_method?: string | null;
  last_error?: string | null;
  last_verified_at?: string | null;
  connection_state?:
    | "CONNECTED"
    | "DISCONNECTED"
    | "AUTHENTICATION_REQUIRED"
    | "ACCESS_DENIED"
    | "ERROR"
    | "NOT_CONFIGURED";
  workspace_name?: string | null;
  workspace_url?: string | null;
  environment?: string | null;
  last_connected_at?: string | null;
  last_discovery_at?: string | null;
  last_discovery_attempt_at?: string | null;
  discovery_stale?: boolean;
  refresh_interval_seconds?: number;
  sql_warehouse?: {
    warehouse_id?: string | null;
    warehouse_name?: string | null;
    state?: string | null;
    sql_available: boolean;
    message: string;
  } | null;
  categories_summary: Record<string, CategoryDiscoveryStatus>;
  resource_counts_by_type: Record<string, number>;
  capabilities: string[];
  limitations: string[];
}

export interface DatabricksCategoryPageResponse {
  connection_id: string;
  workspace_id: string;
  workspace_name: string;
  workspace_url: string;
  environment?: string | null;
  category: string;
  status: CategoryDiscoveryStatus;
  discovery_state: DatabricksResourceState;
  data_status?: DatabricksResourceState | null;
  source_api: string;
  retrieved_at: string;
  items: DiscoveredResourceItem[];
  total_returned: number;
  has_more: boolean;
  next_page_token?: string | null;
  empty_confirmed?: boolean | null;
  http_status?: number | null;
  error_code?: string | null;
  error_message?: string | null;
}

export interface UnityCatalogColumnItem {
  name: string;
  type_text: string;
  type_name?: string | null;
  nullable: boolean;
  comment?: string | null;
}

export interface UnityCatalogPermissionItem {
  principal: string;
  privileges: string[];
  inherited_from_type?: string | null;
  inherited_from_name?: string | null;
}

export interface UnityCatalogTableItem {
  catalog_name: string;
  schema_name: string;
  name: string;
  full_name: string;
  table_type?: string | null;
  data_source_format?: string | null;
  owner?: string | null;
  storage_location?: string | null;
  comment?: string | null;
  created_at?: string | null;
  updated_at?: string | null;
  properties?: Record<string, string>;
  columns: UnityCatalogColumnItem[];
  permissions: UnityCatalogPermissionItem[];
  permissions_status: DatabricksResourceState;
  permissions_error?: string | null;
}

export interface UnityCatalogSchemaItem {
  catalog_name: string;
  name: string;
  full_name: string;
  owner?: string | null;
  comment?: string | null;
  created_at?: string | null;
  updated_at?: string | null;
  tables: UnityCatalogTableItem[];
  tables_status: DatabricksResourceState;
  tables_error?: string | null;
}

export interface UnityCatalogCatalogItem {
  name: string;
  owner?: string | null;
  comment?: string | null;
  catalog_type?: string | null;
  created_at?: string | null;
  updated_at?: string | null;
  schemas: UnityCatalogSchemaItem[];
  schemas_status: DatabricksResourceState;
  schemas_error?: string | null;
}

export interface UnityCatalogMetadataResponse {
  connection_id: string;
  workspace_id: string;
  workspace_name?: string | null;
  workspace_url: string;
  environment?: string | null;
  status: CategoryDiscoveryStatus;
  discovery_state: DatabricksResourceState;
  data_status?: DatabricksResourceState | null;
  source_api: string;
  retrieved_at: string;
  catalogs: UnityCatalogCatalogItem[];
  total_catalogs: number;
  total_schemas: number;
  total_tables: number;
  has_more?: boolean;
  next_page_token?: string | null;
  http_status?: number | null;
  error_code?: string | null;
  error_message?: string | null;
}

export interface TypedSystemTableRegistryEntry {
  full_name: string;
  domain: string;
  exists: boolean;
  metadata_status: DatabricksResourceState;
  select_grant_verified?: boolean | null;
  column_types: Record<string, string>;
  warehouse_id?: string | null;
}

export interface LiveSystemTableItem {
  schema_name: string;
  table_name: string;
  full_name: string;
  domain?: string | null;
  table_type?: string | null;
  data_source_format?: string | null;
  owner?: string | null;
  comment?: string | null;
  columns_count: number;
  columns: UnityCatalogColumnItem[];
  effective_privileges: string[];
  schema_discovered: boolean;
  table_discovered: boolean;
  metadata_status: DatabricksResourceState;
  select_grant_verified?: boolean | null;
  note: string;
}

export interface SystemTablesMetadataResponse {
  connection_id: string;
  workspace_id: string;
  workspace_name?: string | null;
  workspace_url: string;
  environment?: string | null;
  status: CategoryDiscoveryStatus;
  discovery_state: DatabricksResourceState;
  data_status?: DatabricksResourceState | null;
  source_api: string;
  retrieved_at: string;
  target_schemas: string[];
  discovered_schemas: string[];
  missing_schemas: string[];
  tables: LiveSystemTableItem[];
  billing_ingestion_ready_tables?: TypedSystemTableRegistryEntry[];
  total_tables?: number;
  has_more?: boolean;
  next_page_token?: string | null;
  http_status?: number | null;
  error_code?: string | null;
  error_message?: string | null;
  sql_executed: boolean;
  compute_started: boolean;
}

export interface LiveQueryHistoryItem {
  query_id: string;
  status: string;
  warehouse_id?: string | null;
  statement_type?: string | null;
  query_source?: string | null;
  start_time?: string | null;
  end_time?: string | null;
  duration_ms?: number | null;
  rows_produced?: number | null;
  read_bytes?: number | null;
  executed_by_masked?: string | null;
  sql_summary: string;
  error_message?: string | null;
}

export interface LiveQueryHistoryResponse {
  connection_id: string;
  workspace_id: string;
  workspace_name?: string | null;
  workspace_url: string;
  environment?: string | null;
  status: CategoryDiscoveryStatus;
  discovery_state: DatabricksResourceState;
  data_status?: DatabricksResourceState | null;
  source_api: string;
  retrieved_at: string;
  records: LiveQueryHistoryItem[];
  total_returned: number;
  has_next_page: boolean;
  next_page_token?: string | null;
  empty_confirmed?: boolean | null;
  http_status?: number | null;
  error_code?: string | null;
  error_message?: string | null;
  sql_executed: boolean;
  compute_started: boolean;
}

// -------------------------------------------------------------
// FinOps Command Center 15-Module Types
// -------------------------------------------------------------

export type FinOpsModule =
  | "overview"
  | "cost"
  | "allocation"
  | "compute"
  | "ai"
  | "data"
  | "network"
  | "recommend"
  | "forecast"
  | "anomaly"
  | "governance"
  | "chargeback"
  | "workloads"
  | "reports"
  | "settings";

export type KpiAvailabilityStatus =
  | "AVAILABLE"
  | "PARTIAL"
  | "NO_DATA"
  | "PERMISSION_DENIED"
  | "UNSUPPORTED"
  | "STALE"
  | "ERROR"
  | "LIVE"
  | "CALCULATED"
  | "BASELINE"
  | "ESTIMATED"
  | "BLOCKED_PENDING_APPROVAL"
  | "STOPPED_WAREHOUSE"
  | "UNAVAILABLE"
  | "SOURCE_UNAVAILABLE"
  | "NOT_AUTHORIZED"
  | "NO_DATA_AVAILABLE"
  | "INSUFFICIENT_HISTORY"
  | "NOT_ATTRIBUTABLE";

/** Provenance of one dashboard section: where it came from and what unblocks it. */
export interface FinOpsSectionProvenance {
  classification: KpiAvailabilityStatus;
  source: string;
  message?: string | null;
  requirement?: string | null;
  retrieved_at?: string | null;
  record_count?: number | null;
}

export type FinOpsProvenanceMap = Record<string, FinOpsSectionProvenance>;

export interface FinOpsKpiMetric {
  value: number | null;
  formatted_value: string;
  unit: string;
  currency?: string | null;
  metric_id?: string | null;
  period_start?: string | null;
  period_end?: string | null;
  comparison_value?: number | null;
  change_absolute?: number | null;
  change_percentage?: number | null;
  delta_label?: string | null;
  is_favorable?: boolean | null;
  status: KpiAvailabilityStatus;
  data_freshness: string;
  source: string;
  workspace_id: string;
  resource_type?: string | null;
  resource_id?: string | null;
  data_source?: string | null;
  last_refreshed?: string | null;
  aggregation_method?: string | null;
  formula?: string | null;
  record_count?: number | null;
  caveats?: string | null;
  configuration_version: number;
  calculation_version: string;
  coverage: number;
  limitations?: string | null;
  reason?: string | null;
}

export interface CanonicalKpiResponse {
  metric_id: string;
  metric: FinOpsKpiMetric;
}

export interface FinOpsDecisionItem {
  id: string;
  priority: number;
  title: string;
  description: string;
  estimated_savings_monthly: number | null;
  formatted_savings: string;
  impact: string;
  status: string;
  confidence_pct: number;
  effort: string;
  owner: string;
  evidence: string;
  category?: string;
  resource_name?: string;
  resource_id?: string;
  finding?: string;
  current_cost?: string;
  potential_savings_range?: string;
  verified_realized_savings?: number;
  formatted_realized_savings?: string;
  performance_impact?: string;
  risk?: string;
  complexity?: string;
  validation_method?: string;
  lifecycle_stage?: string;
  calculation_methodology?: string;
  recommended_action?: string;
  source_timestamp?: string;
  savings_status?: KpiAvailabilityStatus;
}

export interface ExecutiveOverviewData {
  kpis: Record<string, FinOpsKpiMetric>;
  provenance?: FinOpsProvenanceMap;
  spend_trend: Array<{ day: string; actual: number | null; forecast: number | null; budget_pace: number | null }>;
  spend_composition: Array<{ family: string; share: number; amount: number; color: string }>;
  top_cost_drivers: Array<{
    driver: string;
    workspace_owner: string;
    spend: number;
    formatted_spend: string;
    change: string;
    signal: string;
  }>;
  decisions_requiring_attention: FinOpsDecisionItem[];
  global_filters: Record<string, unknown>;
}

export interface CostExplorerData {
  kpis: Record<string, FinOpsKpiMetric>;
  provenance?: FinOpsProvenanceMap;
  daily_trend: Array<{ date: string; cost: number; dbu: number }>;
  cost_by_product_family: Array<{ product: string; cost: number; share: number }>;
  billing_ledger: Array<{
    date: string;
    product: string;
    sku: string;
    workspace: string;
    usage_qty: number;
    unit: string;
    list_cost: number;
    effective_cost: number;
    owner_tag: string;
    allocation_status: string;
  }>;
}

export interface CostAllocationData {
  kpis: Record<string, FinOpsKpiMetric>;
  provenance?: FinOpsProvenanceMap;
  spend_by_bu: Array<{ business_unit: string; spend: number }>;
  allocation_completeness: Record<string, number>;
  rulebook: Array<{
    priority: number;
    rule_name: string;
    match_condition: string;
    allocation_target: string;
    method: string;
    status: string;
  }>;
}

export interface ComputeWarehousesData {
  kpis: Record<string, FinOpsKpiMetric>;
  provenance?: FinOpsProvenanceMap;
  clusters: Array<{
    cluster_id: string;
    name: string;
    type: string;
    owner: string;
    node_profile: string;
    runtime_hrs: number | null;
    cpu_utilization: string;
    dbu_mtd: number | null;
    cost_mtd: number | null;
    state: string;
    finding: string;
  }>;
  warehouses: Array<{
    warehouse_id: string;
    name: string;
    warehouse_class: string;
    size: string;
    uptime: string;
    avg_utilization: string;
    queue_p95: string;
    auto_stop_mins: number | null;
    cost_mtd: number | null;
    state: string;
    recommendation: string;
  }>;
  jobs: Array<{
    job_id: string;
    name: string;
    runs: number | null;
    success_rate: string;
    retries: number | null;
    avg_duration: string;
    dbu_per_run: number | null;
    cost_per_run: number | null;
    cost_per_tb: number | null;
    signal: string;
  }>;
  heatmap_utilization: number[];
}

export interface AiEconomicsData {
  kpis: Record<string, FinOpsKpiMetric>;
  provenance?: FinOpsProvenanceMap;
  token_consumption_by_model: Array<{ model: string; tokens: number; spend: number }>;
  token_cost_drivers: Array<{ driver: string; amount: string; is_deduction: boolean }>;
  model_economics: Array<{
    model_name: string;
    serving_mode: string;
    input_tokens: string;
    output_tokens: string;
    cached_tokens: string;
    requests: string;
    cost_mtd: number;
    avg_latency: string;
    cost_per_1k_output: string;
  }>;
  serving_endpoints: Array<{
    endpoint_name: string;
    model: string;
    serving_type: string;
    requests_per_day: string;
    capacity_utilization: string;
    p95_latency: string;
    availability: string;
    monthly_cost: number | null;
    action: string;
  }>;
  genie_scorecard: Array<{
    space_name: string;
    business_owner: string;
    questions: number;
    answer_rate: string;
    warehouse: string;
    spend: number;
    cost_per_success: string;
    quality_score: number;
  }>;
  agents: Array<{
    agent_name: string;
    runs: number;
    success_rate: string;
    avg_steps: number;
    llm_cost: number;
    tool_cost: number;
    total_cost: number;
    cost_per_success: string;
    outcome: string;
  }>;
  training: Array<{
    experiment_name: string;
    workload: string;
    compute_hrs: string;
    runs: number;
    artifact_storage: string;
    spend: number | null;
    quality_lift: string;
    decision: string;
  }>;
  unit_economics: Array<Record<string, string>>;
}

export interface DataStorageData {
  kpis: Record<string, FinOpsKpiMetric>;
  provenance?: FinOpsProvenanceMap;
  storage_tiers: Array<{ tier: string; share: number; tb: number }>;
  lifecycle_opportunities: Array<{ opportunity: string; metric: string }>;
  tables: Array<{
    catalog_schema_table: string;
    storage_type: string;
    size: string;
    last_read: string;
    retention: string;
    growth_month: string;
    monthly_cost: number | null;
    recommendation: string;
  }>;
}

export interface NetworkCloudData {
  kpis: Record<string, FinOpsKpiMetric>;
  provenance?: FinOpsProvenanceMap;
  components: Array<{
    provider: string;
    service: string;
    resource: string;
    region: string;
    usage_driver: string;
    cost_mtd: number | null;
    allocation: string;
    opportunity: string;
  }>;
}

export interface OptimizationAdvisorData {
  kpis: Record<string, FinOpsKpiMetric>;
  provenance?: FinOpsProvenanceMap;
  recommendations: FinOpsDecisionItem[];
}

export interface ScenarioSimulationResult {
  baseline_spend: number | null;
  adjusted_spend: number | null;
  formatted_spend: string;
  savings_vs_baseline: number | null;
  delta_label: string;
  is_favorable: boolean | null;
  budget_variance: number | null;
  status?: KpiAvailabilityStatus;
  message?: string | null;
}

export interface ForecastBudgetsData {
  kpis: Record<string, FinOpsKpiMetric>;
  provenance?: FinOpsProvenanceMap;
  budget_burn: Array<{ day: string; actual: number; budget: number }>;
  budget_controls: Array<{
    budget_scope: string;
    owner: string;
    budget: number;
    actual: number | null;
    forecast: number | null;
    threshold: string;
    burn_pct: number | null;
    status: string;
  }>;
  default_scenario: ScenarioSimulationResult;
}

export interface AnomalyItemData {
  id: string;
  detected: string;
  severity: string;
  signal: string;
  resource: string;
  baseline: string;
  observed: string;
  estimated_impact: string;
  likely_cause: string;
  evidence_detail: string;
  resource_type?: string;
  workspace_id?: string;
  metric?: string;
  absolute_deviation?: string;
  percentage_deviation?: string;
  detection_methodology?: string;
  confidence?: string;
  status?: string;
  root_cause_hypotheses?: string[];
  ai_explanation?: string;
  recommended_action?: string;
  potential_savings?: string;
  verification_procedure?: string;
  historical_trend?: Array<{ date: string; spend: number }>;
  sku_contribution?: Array<{ sku: string; pct: number; amount: string }>;
  related_workloads?: string[];
}

export interface FinOpsAiOpportunity {
  title: string;
  description: string;
  resource_id?: string;
  estimated_savings: string;
  effort?: string;
  risk?: string;
  confidence_pct?: number;
}

export interface FinOpsAiAnalysis {
  module_id: string;
  workspace_id: string;
  executive_summary: string;
  important_findings: string[];
  cost_drivers: string[];
  unusual_changes: string[];
  optimization_opportunities: FinOpsAiOpportunity[];
  expected_savings: string;
  risk_assessment: string;
  data_quality_warnings: string[];
  suggested_investigations: string[];
  confidence_score: number;
  source_references: string[];
  analysis_timestamp: string;
  is_ai_live: boolean;
}

export interface AnomalyDetectionData {
  kpis: Record<string, FinOpsKpiMetric>;
  provenance?: FinOpsProvenanceMap;
  anomalies: AnomalyItemData[];
}

export interface GovernancePoliciesData {
  kpis: Record<string, FinOpsKpiMetric>;
  provenance?: FinOpsProvenanceMap;
  policies: Array<{
    policy_name: string;
    scope: string;
    control: string;
    enforcement: string;
    owner: string;
    exceptions: number | null;
    status: string;
  }>;
  checklist: Array<{ label: string; checked: boolean }>;
  workflow_steps: string[];
}

export interface ShowbackChargebackData {
  kpis: Record<string, FinOpsKpiMetric>;
  provenance?: FinOpsProvenanceMap;
  statements: Array<{
    business_unit: string;
    direct_compute: number;
    ai_tokens: number;
    storage: number | null;
    shared_allocation: number | null;
    total: number;
    budget_variance: string;
    trend: string;
  }>;
}

export interface WorkloadEconomicsData {
  kpis: Record<string, FinOpsKpiMetric>;
  provenance?: FinOpsProvenanceMap;
  workloads: Array<{
    workload: string;
    workload_type: string;
    owner: string;
    monthly_spend: number | null;
    volume: string;
    unit_cost: string;
    sla_quality: string;
    business_outcome: string;
    efficiency_trend: string;
  }>;
}

export interface ReportsAuditData {
  report_packs: Array<{
    report_id: string;
    title: string;
    subtitle: string;
    format: string;
  }>;
  audit_events: Array<{
    timestamp: string;
    actor: string;
    event: string;
    resource: string;
    before: string;
    after: string;
    approval_ref: string;
  }>;
}

export interface SettingsIntegrationsData {
  connected_sources: Array<{
    source_name: string;
    status: string;
    last_verified: string;
    details: string;
  }>;
  pipeline_health: Array<{ metric_name: string; metric_value: string }>;
  rate_cards: Array<{
    provider: string;
    sku_family: string;
    region: string;
    list_rate: string;
    contract_rate: string;
    discount: string;
    effective_date: string;
    source: string;
  }>;
  system_tables_readiness: {
    catalog: string;
    schemas_verified: string[];
    key_tables: Array<{ name: string; columns_count: number; status: string }>;
    sql_execution_state: string;
    sql_execution_note: string;
  };
}

export interface QueryHistoryItem {
  query_id: string;
  start_time: string;
  duration_ms: number;
  duration_formatted: string;
  status: string;
  warehouse_id: string;
  warehouse_name: string;
  rows_produced?: number | null;
  bytes_read?: number | null;
  bytes_written?: number | null;
  end_time?: string | null;
  user: string;
  sql_statement: string;
  query_type: string;
  cost_correlation_dbu?: number | null;
  error_message?: string | null;
}

export interface QueryHistoryData {
  records: QueryHistoryItem[];
  total_count: number;
  duration_histogram: Array<{ bucket: string; count: number; percentage: number }>;
  status_distribution: Array<{ status: string; count: number; percentage: number; color?: string }>;
  daily_volume: Array<{ date: string; queries: number; avg_duration_ms: number }>;
  active_filters: Record<string, unknown>;
  has_next_page?: boolean;
  next_page_token?: string | null;
  provenance?: FinOpsSectionProvenance | null;
}

export interface SystemTableItem {
  table_name: string;
  catalog: string;
  schema_name: string;
  description: string;
  status: string;
  columns_count: number;
  columns: Array<{ name: string; type: string; comment?: string }>;
  row_count?: number | null;
  latest_record_time?: string | null;
  query_duration_ms?: number | null;
  notes: string;
  sample_records: Array<Record<string, unknown>>;
}

export interface SystemTablesExplorerData {
  tables: SystemTableItem[];
  catalog_status: string;
  warehouse_state: string;
  governance_model: string;
}

// --- Milestone 3H: Live Databricks Financial Ingestion & Reconciliation Types ---

export interface BillingUsageRecord {
  record_id: string;
  workspace_id: string;
  account_id?: string | null;
  sku_name: string;
  cloud: string;
  usage_start_time: string;
  usage_end_time: string;
  usage_date: string;
  usage_unit: string;
  usage_quantity: number;
  /** Lossless decimal text of usage_quantity (source precision). */
  usage_quantity_exact?: string;
  record_type: string;
  ingestion_date?: string | null;
  billing_origin_product?: string | null;
  product_features?: Record<string, unknown>;
  usage_metadata?: Record<string, unknown>;
  custom_tags?: Record<string, string>;
  identity_metadata?: Record<string, unknown>;
  effective_cost?: number | null;
  pricing_matched: boolean;
  currency?: string | null;
  /** METERED_USAGE | LIST_PRICE_ESTIMATE | AZURE_INVOICED */
  cost_basis?: string;
  match_status?: string;
  price_tier?: string | null;
  resource_type?: string | null;
  resource_id?: string | null;
}

export interface BillingPriceRecord {
  sku_name: string;
  cloud: string;
  currency_code: string;
  account_id?: string | null;
  usage_unit?: string;
  price_default?: number | null;
  price_promotional?: number | null;
  price_effective_list?: number | null;
  /** Selected list rate (effective_list, else default); null when the source gave neither. */
  price_per_unit: number | null;
  pricing_unit: string;
  price_tier?: string | null;
  price_start_time: string;
  price_end_time?: string | null;
}

export interface BillingIngestionStatusResponse {
  connection_status: string;
  warehouse_status: string;
  warehouse_id: string;
  warehouse_name: string;
  system_tables_status: string;
  last_successful_ingestion?: string | null;
  total_usage_records_ingested: number;
  total_dbu_consumed: number;
  active_configuration_version: number;
  next_action: string;
}

export interface IngestionRunCreateRequest {
  workspace_id?: string;
  start_date?: string;
  end_date?: string;
  is_approved?: boolean;
  limit?: number;
}

export interface BillingIngestionRunResponse {
  run_id: string;
  workspace_id: string;
  source_table: string;
  requested_period_start: string;
  requested_period_end: string;
  started_at: string;
  completed_at?: string | null;
  status: string;
  extracted_count: number;
  inserted_count: number;
  duplicate_count: number;
  retraction_count: number;
  error_count: number;
  error_message?: string | null;
  approval_request?: Record<string, unknown> | null;
}

export interface BillingSummaryResponse {
  workspace_id: string;
  resource_id?: string | null;
  total_dbu: number;
  net_dbu: number;
  retraction_dbu: number;
  total_spend_verified?: number | null;
  /** True only when every DBU row was priced; false = partial estimate. */
  spend_complete?: boolean | null;
  pricing_coverage_pct?: number | null;
  /** METERED_USAGE | LIST_PRICE_ESTIMATE | AZURE_INVOICED */
  cost_basis?: string;
  currency: string | null;
  /** Priced spend per currency; currencies are never merged or converted. */
  spend_by_currency?: Array<{ currency: string; spend: number }>;
  /** False when the last rate-card extract was incomplete; null if none ran. */
  price_card_complete?: boolean | null;
  dbu_by_product: Array<Record<string, unknown>>;
  dbu_by_sku: Array<Record<string, unknown>>;
  daily_trend: Array<Record<string, unknown>>;
  matched_pricing_count: number;
  unmatched_pricing_count: number;
  data_status: string;
  last_refreshed: string;
}

export interface BillingReconciliationResponse {
  workspace_id: string;
  usage_record_count: number;
  price_record_count: number;
  matched_records_count: number;
  unmatched_records_count: number;
  retraction_records_count: number;
  gross_dbu: number;
  retraction_dbu: number;
  net_dbu: number;
  /** null when nothing is priced or when several currencies are present. */
  gross_cost: number | null;
  net_cost: number | null;
  currency: string | null;
  /** Per-currency totals; currencies are never merged or converted. */
  cost_by_currency?: Array<{ currency: string; gross_cost: number; net_cost: number }>;
  cost_basis?: string;
  reconciliation_status: string;
  checks?: Array<{ name: string; passed: boolean; detail: string }>;
  audit_notes: string[];
}

export interface IngestionPreviewResponse {
  workspace_id: string;
  period_start: string;
  period_end: string;
  source: string;
  preview_records: BillingUsageRecord[];
  total_available_in_preview: number;
  status: string;
}

export interface IngestionValidateResponse {
  valid: boolean;
  workspace_id: string;
  warehouse_id: string;
  warehouse_name?: string;
  warehouse_state: string;
  system_tables_ready: boolean;
  allowed_tables?: string[];
  query_plan_preview?: string;
  expected_result_size?: string;
  expected_operational_cost?: string;
  approval_status?: string;
  duplicate_handling?: string;
  can_run?: boolean;
  diagnostic_messages: string[];
}

// ============================================================================
// Databricks Job, Task & Execution Intelligence (Phase D3)
// ============================================================================

export interface DatabricksTaskDefinition {
  task_key: string;
  task_type: string;
  description?: string | null;
  depends_on: string[];
  target_reference?: string | null;
  source_type?: string | null;
  source_status: string;
  cluster_mode?: string | null;
  cluster_id?: string | null;
  new_cluster_node_type?: string | null;
  new_cluster_num_workers?: number | null;
  timeout_seconds?: number | null;
  max_retries?: number | null;
  min_retry_interval_millis?: number | null;
}

export interface DatabricksTaskRunDetail {
  task_run_id: string;
  task_key: string;
  task_type: string;
  run_duration_seconds: number;
  execution_duration_seconds: number;
  setup_duration_seconds: number;
  cleanup_duration_seconds: number;
  state: string;
  result_state?: string | null;
  start_time?: string | null;
  end_time?: string | null;
  attempt: number;
  sanitized_error?: string | null;
  error_type?: string | null;
}

export interface DatabricksJobRunSummary {
  run_id: string;
  job_id: string;
  run_name?: string | null;
  run_type: string;
  creator_user_name?: string | null;
  state: string;
  result_state?: string | null;
  start_time?: string | null;
  end_time?: string | null;
  run_duration_seconds: number;
  execution_duration_seconds: number;
  setup_duration_seconds: number;
  cleanup_duration_seconds: number;
  task_count: number;
  tasks_succeeded: number;
  tasks_failed: number;
  tasks: DatabricksTaskRunDetail[];
  sanitized_error?: string | null;
}

export interface DatabricksJobPerformanceMetrics {
  sample_runs_count: number;
  successful_runs_count: number;
  failed_runs_count: number;
  success_rate_percent: number;
  mean_duration_seconds: number;
  median_duration_seconds: number;
  p90_duration_seconds: number;
  min_duration_seconds: number;
  max_duration_seconds: number;
  last_run_at?: string | null;
  last_run_status?: string | null;
}

export interface DatabricksOptimizationEvidenceContract {
  workload_category: string;
  job_complexity: string;
  has_all_purpose_cluster: boolean;
  has_fixed_size_cluster: boolean;
  is_spot_eligible: boolean;
  retry_policy_risk: boolean;
  long_running_outlier: boolean;
  failure_frequency_risk: boolean;
  evidence_signals: string[];
}

export interface DatabricksJobInventoryItem {
  job_id: string;
  job_name: string;
  workspace_id: string;
  cloud: string;
  creator_user_name?: string | null;
  created_time?: string | null;
  schedule_quartz_expression?: string | null;
  schedule_timezone?: string | null;
  schedule_paused?: boolean | null;
  max_concurrent_runs: number;
  timeout_seconds?: number | null;
  tags: Record<string, string>;
  tasks: DatabricksTaskDefinition[];
  task_count: number;
  dag_depth: number;
  history_status?: string;
  has_more_runs?: boolean;
  coverage_note?: string | null;
  performance_metrics: DatabricksJobPerformanceMetrics;
  recent_runs: DatabricksJobRunSummary[];
  evidence: DatabricksOptimizationEvidenceContract;
}

export interface DatabricksJobIntelligenceResponse {
  workspace_id: string;
  workspace_url: string;
  cloud: string;
  retrieved_at: string;
  total_jobs: number;
  jobs: DatabricksJobInventoryItem[];
  observation_window_runs_per_job: number;
  data_source?: string;
  persistence_verified?: boolean;
  sampling_notes: string;
}

// ============================================================================
// Databricks Source Code Intelligence (Phase D4)
// ============================================================================

export interface DatabricksSourceComplexityMetrics {
  source_lines: number;
  executable_code_lines: number;
  notebook_cell_count: number;
  function_count: number;
  class_count: number;
  conditional_branches: number;
  loop_count: number;
  nested_loop_depth: number;
  import_dependencies: number;
  spark_transformation_count: number;
  spark_action_count: number;
  sql_statement_count: number;
  join_count: number;
  udf_usage_count: number;
  external_dependencies_count: number;
  static_analysis_coverage: string;
}

export interface DatabricksSourceDependencies {
  notebook_references: string[];
  dbutils_notebook_runs: string[];
  python_imports: string[];
  sql_table_references: string[];
  read_write_paths: string[];
  external_service_references: string[];
  shared_utility_modules: string[];
  configured_libraries: string[];
  cross_task_dependencies: string[];
  unresolved_dynamic_references: string[];
}

export interface DatabricksSourceFinding {
  finding_id: string;
  workspace_id: string;
  job_id: string;
  task_key: string;
  source_object_id?: string | null;
  source_path?: string | null;
  source_hash_or_revision?: string | null;
  language: string;
  rule_id: string;
  finding_category: string;
  severity: "high" | "medium" | "low" | "info";
  source_location: string;
  sanitized_evidence: string;
  observed_pattern: string;
  potential_impact: string;
  proposed_improvement: string;
  applicability_conditions: string;
  confidence: "high" | "medium" | "low";
  confidence_rationale: string;
  missing_evidence?: string | null;
  estimated_implementation_effort?: string | null;
  validation_approach: string;
  retrieval_timestamp: string;
}

export interface DatabricksSourceRecord {
  tenant_id: string;
  connection_id: string;
  workspace_id: string;
  job_id: string;
  job_name?: string | null;
  task_key: string;
  source_type: string;
  original_path?: string | null;
  normalized_path?: string | null;
  workspace_object_id?: string | null;
  source_language?: string | null;
  git_repository_url?: string | null;
  git_branch?: string | null;
  git_commit_sha?: string | null;
  source_revision?: string | null;
  sha256_content_hash?: string | null;
  source_size_bytes?: number | null;
  last_modified_timestamp?: string | null;
  retrieval_timestamp: string;
  accessibility_status: string;
  source_association_evidence: string;
  historical_revision_availability: boolean;
  is_standalone_validation_sample: boolean;
  analyzer_version: string;
  error_detail?: string | null;
  complexity_metrics: DatabricksSourceComplexityMetrics;
  dependencies: DatabricksSourceDependencies;
  findings: DatabricksSourceFinding[];
  finding_count: number;
}

export interface DatabricksSourceIntelligenceSummary {
  total_jobs: number;
  total_tasks: number;
  discovered_source_references: number;
  accessible_source_references: number;
  restricted_source_references: number;
  not_found_source_references: number;
  unsupported_source_references: number;
  unavailable_source_references: number;
  analyzed_source_references: number;
  total_findings: number;
  source_coverage_percent: number;
  coverage_denominator: number;
  coverage_by_language: Record<string, number>;
  job_level_source_status: string;
  last_analysis_timestamp?: string | null;
}

export interface DatabricksSourceIntelligenceResponse {
  connection_id: string;
  workspace_id: string;
  workspace_url: string;
  data_source: string;
  persistence_verified: boolean;
  retrieved_at: string;
  summary: DatabricksSourceIntelligenceSummary;
  records: DatabricksSourceRecord[];
  standalone_validation_sample?: DatabricksSourceRecord | null;
  limitations: string[];
}

// ============================================================================
// Databricks Compute & Cost Intelligence (Phase D5)
// ============================================================================

export interface DatabricksComputeResourceSnapshot {
  workspace_id: string;
  job_id?: string | null;
  job_name?: string | null;
  task_key?: string | null;
  run_id?: string | null;
  cluster_id?: string | null;
  compute_name?: string | null;
  compute_type: string;
  runtime_version?: string | null;
  driver_node_type?: string | null;
  worker_node_type?: string | null;
  fixed_worker_count?: number | null;
  autoscale_min_workers?: number | null;
  autoscale_max_workers?: number | null;
  cloud_provider: string;
  region?: string | null;
  availability_zone?: string | null;
  spot_policy: string;
  on_demand_fallback?: boolean | null;
  auto_termination_minutes?: number | null;
  photon_enabled?: boolean | null;
  performance_target?: string | null;
  instance_pool_id?: string | null;
  compute_policy_id?: string | null;
  is_historical_run_compute: boolean;
  observed_at: string;
}

export interface DatabricksComputeUtilizationObservation {
  workspace_id: string;
  cluster_id?: string | null;
  job_id?: string | null;
  run_id?: string | null;
  observation_window: string;
  telemetry_status: string;
  status_reason: string;
  cpu_utilization_pct?: number | null;
  memory_utilization_pct?: number | null;
  freshness_at?: string | null;
}

export interface DatabricksComputePerformanceResponse {
  connection_id: string;
  workspace_id: string;
  workspace_url: string;
  data_source: string;
  persistence_verified: boolean;
  retrieved_at: string;
  total_compute_snapshots: number;
  serverless_count: number;
  automated_job_compute_count: number;
  all_purpose_count: number;
  sql_warehouse_count: number;
  unknown_compute_count?: number;
  unique_physical_compute_count?: number;
  telemetry_coverage: string;
  telemetry_note: string;
  snapshots: DatabricksComputeResourceSnapshot[];
  utilization_observations: DatabricksComputeUtilizationObservation[];
}

export interface DatabricksCostAttributionRecord {
  workspace_id: string;
  job_id?: string | null;
  job_name?: string | null;
  task_key?: string | null;
  run_id?: string | null;
  sku_name?: string | null;
  attribution_priority: string;
  cost_status: string;
  dbu_quantity?: string | number | null;
  catalog_estimated_cost_usd?: string | number | null;
  invoiced_cost_usd?: string | number | null;
  cloud_infra_cost_usd?: string | number | null;
  shared_allocated_cost_usd?: string | number | null;
  unattributed_cost_usd?: string | number | null;
  currency: string;
  methodology: string;
  confidence: string;
  limitations?: string | null;
}

export interface DatabricksCostAnalysisResponse {
  connection_id: string;
  workspace_id: string;
  workspace_url: string;
  data_source: string;
  persistence_verified: boolean;
  retrieved_at: string;
  billing_coverage: string;
  pricing_coverage: string;
  approval_required_for_live_sql: boolean;
  warehouse_id?: string | null;
  warehouse_state?: string | null;
  total_dbu_quantity?: string | number | null;
  total_catalog_estimated_cost_usd?: string | number | null;
  total_invoiced_cost_usd?: string | number | null;
  total_cloud_infra_cost_usd?: string | number | null;
  total_unattributed_cost_usd?: string | number | null;
  attributions: DatabricksCostAttributionRecord[];
  limitations: string[];
}

export type DatabricksComplexityLevel =
  | "Small"
  | "Medium"
  | "Large"
  | "Insufficient evidence";

export interface DatabricksComplexityDimensionScore {
  dimension: string;
  score?: number | null;
  max_score: number;
  available: boolean;
  basis: string;
}

export interface DatabricksJobComplexityAssessment {
  job_id: string;
  job_name: string;
  complexity_level: DatabricksComplexityLevel;
  total_score?: number | null;
  max_possible_score: number;
  scoring_version: string;
  is_preliminary: boolean;
  preliminary_reason?: string | null;
  evidence_completeness: number;
  dimensions: DatabricksComplexityDimensionScore[];
  missing_signals: string[];
  assessed_at: string;
}

export interface DatabricksEvidenceReference {
  source_layer: "D3" | "D4" | "D5";
  entity_type: string;
  entity_id: string;
  summary: string;
  observed_at?: string | null;
}

export interface DatabricksCodeComparison {
  file_path: string;
  before_snippet: string;
  after_snippet: string;
  language: string;
  is_redacted: boolean;
  source_hash?: string | null;
}

export interface DatabricksOptimizationRecommendation {
  recommendation_id: string;
  rule_id: string;
  title: string;
  category: string;
  priority: "Critical" | "High" | "Medium" | "Low";
  confidence_score: number;
  source_type: "deterministic" | "ai_enriched";
  job_id?: string | null;
  job_name?: string | null;
  complexity_level?: DatabricksComplexityLevel | null;
  evidence_summary: string;
  evidence_references: DatabricksEvidenceReference[];
  affected_tasks: string[];
  affected_clusters: string[];
  affected_paths: string[];
  problem_statement: string;
  proposed_change: string;
  implementation_steps: string[];
  code_comparison?: DatabricksCodeComparison | null;
  estimated_monthly_savings_usd?: number | null;
  savings_basis: string;
  estimated_runtime_change?: string | null;
  assumptions: string[];
  risks_and_tradeoffs: string[];
  implementation_effort: "Low" | "Medium" | "High";
  requires_human_approval: boolean;
  validation_steps: string[];
  rollback_plan: string;
  analysis_mode: "deterministic_only" | "metadata_only" | "source_assisted";
  provider?: string | null;
  model?: string | null;
  prompt_version?: string | null;
  rule_version: string;
  evidence_version: string;
  cache_key: string;
  cache_hit: boolean;
  generated_at: string;
}

export interface DatabricksGroqReadinessStatus {
  provider: string;
  configured: boolean;
  llm_enabled: boolean;
  source_ai_enabled: boolean;
  model: string;
  base_url: string;
  reasoning_effort: string;
  allowed_models: string[];
  live_inference_ready: boolean;
  blocking_reasons: string[];
}

export interface DatabricksAiInvocationRecord {
  invocation_id: string;
  provider: string;
  model: string;
  analysis_mode: "deterministic_only" | "metadata_only" | "source_assisted";
  prompt_version: string;
  cache_key: string;
  cache_hit: boolean;
  status: string;
  prompt_tokens?: number | null;
  completion_tokens?: number | null;
  total_tokens?: number | null;
  latency_ms?: number | null;
  error_message?: string | null;
  created_at: string;
}

export interface DatabricksOptimizationSummaryMetrics {
  total_recommendations: number;
  deterministic_count: number;
  ai_enriched_count: number;
  critical_or_high_count: number;
  jobs_assessed: number;
  complexity_distribution: Record<string, number>;
  standalone_samples_excluded: number;
  estimated_monthly_savings_usd?: number | null;
  savings_availability_note: string;
}

export interface DatabricksOptimizationAnalysisResponse {
  connection_id: string;
  workspace_id: string;
  workspace_name: string;
  cloud: string;
  analysis_status: "ready" | "not_generated" | "partial_evidence";
  rule_version: string;
  scoring_version: string;
  evidence_version: string;
  groq_readiness: DatabricksGroqReadinessStatus;
  summary: DatabricksOptimizationSummaryMetrics;
  complexity_assessments: DatabricksJobComplexityAssessment[];
  recommendations: DatabricksOptimizationRecommendation[];
  recent_invocations: DatabricksAiInvocationRecord[];
  generated_at?: string | null;
  data_source: "persisted" | "generated_now" | "ai_enriched_now";
  limitations: string[];
}

export interface DatabricksRoadmapItem {
  recommendation_id: string;
  rule_id: string;
  title: string;
  job_id?: string | null;
  job_name?: string | null;
  category: string;
  priority: "Critical" | "High" | "Medium" | "Low";
  implementation_effort: "Low" | "Medium" | "High";
  complexity_level?: DatabricksComplexityLevel | null;
  roi_rank_score: number;
  estimated_monthly_savings_usd?: number | null;
  savings_methodology: string;
  assumptions: string[];
  requires_human_approval: boolean;
  validation_steps: string[];
}

export interface DatabricksRoadmapPhase {
  phase_id: "phase_1_quick_wins" | "phase_2_compute_reliability" | "phase_3_code_modernization";
  phase_name: string;
  target_window: string;
  description: string;
  item_count: number;
  estimated_monthly_savings_usd?: number | null;
  items: DatabricksRoadmapItem[];
}

export interface DatabricksFinancialBenefitsSummary {
  billing_telemetry_available: boolean;
  pricing_telemetry_available: boolean;
  total_estimated_monthly_savings_usd?: number | null;
  total_estimated_annual_savings_usd?: number | null;
  non_fabrication_notice: string;
  methodology: string;
  assumptions: string[];
}

export interface DatabricksOptimizationRoadmapResponse {
  connection_id: string;
  workspace_id: string;
  workspace_name: string;
  cloud: string;
  roadmap_version: string;
  analysis_status: "ready" | "not_generated";
  financial_benefits: DatabricksFinancialBenefitsSummary;
  phases: DatabricksRoadmapPhase[];
  total_items: number;
  generated_at?: string | null;
  data_source: "persisted" | "computed_from_persisted";
}




