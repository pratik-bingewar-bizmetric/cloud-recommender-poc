export type DatabaseDiscoveryStatus =
  | "DISCOVERED"
  | "NO_RESOURCES_IN_VERIFIED_SCOPE"
  | "ACCESS_RESTRICTED"
  | "UNSUPPORTED_REGION"
  | "API_ERROR"
  | "NOT_YET_VERIFIED";

export interface AwsDatabaseServiceRegionStatus {
  service: string;
  region: string;
  status: DatabaseDiscoveryStatus;
  resource_count: number;
  detail?: string | null;
}

export interface AwsDatabaseResourceItem {
  service: string;
  resource_type: string;
  resource_id: string;
  resource_name: string;
  resource_arn?: string | null;
  parent_resource_id?: string | null;
  region: string;
  status: string;
  tags: Array<Record<string, string>>;
  metadata: Record<string, unknown>;
}

export interface AwsRedshiftUsageLimitItem {
  usage_limit_id: string;
  resource_arn?: string | null;
  usage_type?: string | null;
  amount_rpu_hours?: number | null;
  period?: string | null;
  breach_action?: string | null;
}

export interface AwsDatabaseRecoveryPointItem {
  service: string;
  region: string;
  namespace_name?: string | null;
  item_type: "recovery_point" | "snapshot";
  item_id: string;
  status?: string | null;
  created_time?: string | null;
  total_size_mb?: number | null;
}

export interface AwsRedshiftMetricDescriptor {
  namespace: string;
  metric_name: string;
  dimensions: Record<string, string>;
  dimension_scope: "workgroup" | "namespace" | "database";
}

export interface AwsRedshiftMetricPoint {
  timestamp: string;
  value?: number | null;
  rpu_hours_equivalent?: number | null;
  unit?: string | null;
  statistic: string;
}

export interface AwsRedshiftMetricSeries {
  resource_id: string;
  region: string;
  namespace: string;
  metric_name: string;
  dimensions: Record<string, string>;
  dimension_scope: "workgroup" | "namespace" | "database";
  statistic: string;
  raw_unit?: string | null;
  semantic_note?: string | null;
  collection_status: "LIVE" | "NO_DATAPOINTS" | "APPROVAL_REQUIRED" | "UNAVAILABLE";
  datapoints: AwsRedshiftMetricPoint[];
}

export interface AwsRedshiftServerlessWorkgroupItem {
  workgroup_id: string;
  workgroup_name: string;
  workgroup_arn?: string | null;
  namespace_name?: string | null;
  region: string;
  status: string;
  base_capacity_rpu?: number | null;
  max_capacity_rpu?: number | null;
  publicly_accessible?: boolean | null;
  enhanced_vpc_routing?: boolean | null;
  require_ssl?: boolean | null;
  enable_user_activity_logging?: boolean | null;
  tags: Array<Record<string, string>>;
  status_note: string;
}

export interface AwsRedshiftServerlessNamespaceItem {
  namespace_id: string;
  namespace_name: string;
  namespace_arn?: string | null;
  region: string;
  status: string;
  db_name?: string | null;
  kms_key_id?: string | null;
  log_exports: string[];
  tags: Array<Record<string, string>>;
}

export interface AwsDatabaseCostSummary {
  account_id: string;
  currency: string;
  actual_billed_spend_usd?: number | null;
  catalog_estimate_usd?: number | null;
  compute_usage_usd?: number | null;
  storage_usd?: number | null;
  snapshot_backup_usd?: number | null;
  unallocated_usd?: number | null;
  billed_attribution_available: boolean;
  cost_source: string;
  attribution_notes: string[];
}

export interface AwsDatabaseGovernanceFinding {
  finding_id: string;
  service: string;
  resource_id: string;
  region: string;
  category: string;
  severity: "high" | "medium" | "low" | "info";
  title: string;
  evidence: string;
  advisory_guidance: string;
  advisory_only: boolean;
}

export interface AwsDatabaseIntelligenceResponse {
  account_id: string;
  connection_id: string;
  scanned_regions: string[];
  data_source: "live_aws_sdk" | "persisted_cache" | "partial_cache";
  service_region_matrix: AwsDatabaseServiceRegionStatus[];
  other_database_resources: AwsDatabaseResourceItem[];
  redshift_workgroups: AwsRedshiftServerlessWorkgroupItem[];
  redshift_namespaces: AwsRedshiftServerlessNamespaceItem[];
  redshift_usage_limits: AwsRedshiftUsageLimitItem[];
  recovery_points: AwsDatabaseRecoveryPointItem[];
  snapshots: AwsDatabaseRecoveryPointItem[];
  metric_descriptors: AwsRedshiftMetricDescriptor[];
  metric_series: AwsRedshiftMetricSeries[];
  charged_seconds_descriptor_present: boolean;
  cost_summary: AwsDatabaseCostSummary;
  governance_findings: AwsDatabaseGovernanceFinding[];
  access_restrictions: string[];
  last_synced_at?: string | null;
}

