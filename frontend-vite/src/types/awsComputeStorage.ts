export type RuntimeLifecycleStatus = "SUPPORTED" | "DEPRECATED" | "EOL_APPROACHING" | "UNKNOWN";

export interface AwsHistoricalResourceSignal {
  service: string;
  region: string;
  resource_id: string;
  lifecycle_classification:
    | "CURRENT_RESOURCE"
    | "PREVIOUSLY_OBSERVED"
    | "HISTORICAL_METRIC_ONLY"
    | "TERMINATED_VERIFIED"
    | "HISTORICAL_LOG_GROUP_NO_CURRENT_FN";
  descriptor_count: number;
  note: string;
}

export interface AwsEc2EbsSummary {
  scanned_regions: string[];
  current_instances_count: number;
  current_volumes_count: number;
  current_snapshots_count: number;
  ec2_metric_descriptors_by_region: Record<string, number>;
  ebs_metric_descriptors_by_region: Record<string, number>;
  cwagent_descriptors_by_region: Record<string, number>;
  historical_metric_only_resources: AwsHistoricalResourceSignal[];
  telemetry_note: string;
}

export interface AwsLambdaFunctionItem {
  function_name: string;
  function_arn?: string | null;
  region: string;
  runtime?: string | null;
  memory_mb?: number | null;
  timeout_seconds?: number | null;
  architectures: string[];
  last_modified?: string | null;
  role_arn?: string | null;
  role_name?: string | null;
  role_status: string;
  logging_config: Record<string, unknown>;
  cfn_stack_name?: string | null;
  runtime_lifecycle_status: RuntimeLifecycleStatus;
  runtime_lifecycle_note?: string | null;
  metric_availability: "LIVE" | "NO_DESCRIPTORS" | "UNAVAILABLE";
}

export interface AwsHistoricalLambdaLogGroup {
  log_group_name: string;
  region: string;
  retention_days?: number | null;
  has_current_function: boolean;
  classification: "MATCHED_CURRENT_FUNCTION" | "HISTORICAL_OR_POSSIBLE_ORPHAN";
}

export interface AwsS3BucketItem {
  bucket_name: string;
  region?: string | null;
  creation_date?: string | null;
  versioning_status?: string | null;
  encryption_algorithm?: string | null;
  public_access_block: Record<string, unknown>;
  ownership_controls?: string | null;
  has_public_acl?: boolean | null;
  policy_status_public?: boolean | null;
  exposure_classification?: string;
  lifecycle_rules_count?: number | null;
  storage_bytes?: number | null;
  object_count?: number | null;
  cost_attribution_note: string;
}

export interface AwsCloudFormationStackItem {
  stack_name: string;
  region: string;
  stack_status: string;
  drift_status: string;
  failed_resource_logical_id?: string | null;
  failed_resource_physical_id?: string | null;
  failure_reason?: string | null;
}

export interface AwsUnifiedGovernanceFinding {
  finding_id: string;
  category_type: "technical_risk" | "security_risk" | "cost_opportunity" | "operational_info";
  severity: "high" | "medium" | "low" | "info";
  service: string;
  resource_id: string;
  scope: string;
  evidence: string;
  recommendation: string;
  remediation_prerequisites: string;
  timestamp: string;
  advisory_only: boolean;
}

export interface AwsComputeStorageLambdaResponse {
  account_id: string;
  connection_id: string;
  scanned_regions: string[];
  data_source: "live_aws_sdk" | "persisted_cache";
  ec2_ebs: AwsEc2EbsSummary;
  lambda_functions: AwsLambdaFunctionItem[];
  lambda_metric_descriptors_by_region: Record<string, number>;
  historical_lambda_log_groups: AwsHistoricalLambdaLogGroup[];
  s3_buckets: AwsS3BucketItem[];
  cloudformation_stacks?: AwsCloudFormationStackItem[];
  unified_governance_findings: AwsUnifiedGovernanceFinding[];
  access_restrictions: string[];
  last_synced_at?: string | null;
}

