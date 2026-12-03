export type GlueRoleStatus =
  | "ROLE_AVAILABLE"
  | "ROLE_NOT_FOUND"
  | "ROLE_ACCESS_RESTRICTED"
  | "ROLE_NOT_YET_VERIFIED";

export interface AwsGlueJobRunItem {
  run_id: string;
  job_name: string;
  region: string;
  job_run_state: string;
  started_on?: string | null;
  completed_on?: string | null;
  execution_time_seconds?: number | null;
  worker_type?: string | null;
  number_of_workers?: number | null;
  dpu_seconds?: number | null;
  attempt?: number | null;
  error_message_redacted?: string | null;
}

export interface AwsGlueJobItem {
  job_name: string;
  region: string;
  command_name: string;
  job_category: "spark_etl" | "python_shell" | "streaming" | "other";
  glue_version?: string | null;
  worker_type?: string | null;
  number_of_workers?: number | null;
  max_capacity?: number | null;
  role_arn?: string | null;
  role_name?: string | null;
  role_status: GlueRoleStatus;
  safe_arguments: Record<string, string>;
  sensitive_argument_keys: string[];
  tags: Record<string, string>;
  recent_runs: AwsGlueJobRunItem[];
  run_history_status: "AVAILABLE" | "EMPTY_RETAINED_HISTORY" | "ACCESS_RESTRICTED";
  run_history_note: string;
  monitoring_capabilities: string[];
  spark_ui_applicable: boolean;
  is_continuously_active: boolean;
}

export interface AwsGlueWorkflowNode {
  node_type: string;
  name: string;
  region: string;
  reference_status: "RESOLVED" | "MISSING_JOB_REFERENCE" | "INACCESSIBLE" | "NOT_APPLICABLE";
}

export interface AwsGlueWorkflowEdge {
  source_id: string;
  destination_id: string;
}

export interface AwsGlueWorkflowItem {
  workflow_name: string;
  region: string;
  nodes: AwsGlueWorkflowNode[];
  edges: AwsGlueWorkflowEdge[];
  broken_dependencies: Array<Record<string, string>>;
  last_run_status?: string | null;
}

export interface AwsGlueTriggerItem {
  trigger_name: string;
  region: string;
  trigger_type: string;
  state: string;
  workflow_name?: string | null;
  referenced_jobs: string[];
}

export interface AwsGlueGovernanceFinding {
  finding_id: string;
  resource_id: string;
  resource_type: "glue_job" | "glue_workflow" | "glue_trigger" | "iam_role";
  region: string;
  category: string;
  severity: "high" | "medium" | "low" | "info";
  title: string;
  evidence: string;
  impact: string;
  advisory_guidance: string;
  advisory_only: boolean;
}

export interface AwsGlueOptimizationRecommendation {
  recommendation_id: string;
  job_name: string;
  region: string;
  job_category: string;
  title: string;
  category: string;
  evidence: string;
  advisory_guidance: string;
  estimated_savings_usd?: number | null;
  savings_note: string;
}

export interface AwsGlueCostSummary {
  account_id: string;
  currency: string;
  actual_billed_spend_usd?: number | null;
  dpu_usage_estimate_usd?: number | null;
  billed_attribution_available: boolean;
  attribution_notes: string[];
}

export interface AwsGlueNormalizedWorkload {
  workload_id: string;
  workload_name: string;
  provider: string;
  region: string;
  workload_type: string;
  runtime_version?: string | null;
  worker_summary: string;
  role_status: GlueRoleStatus;
  governance_risk_count: number;
  optimization_count: number;
  is_continuously_active: boolean;
  owner_resolved: boolean;
  owner_note: string;
}

export interface AwsGlueIntelligenceResponse {
  account_id: string;
  connection_id: string;
  scanned_regions: string[];
  data_source: "live_aws_sdk" | "persisted_cache";
  jobs: AwsGlueJobItem[];
  workflows: AwsGlueWorkflowItem[];
  triggers: AwsGlueTriggerItem[];
  crawlers_count: number;
  sessions_count: number;
  catalog_databases_count: number;
  governance_findings: AwsGlueGovernanceFinding[];
  optimization_recommendations: AwsGlueOptimizationRecommendation[];
  normalized_workloads: AwsGlueNormalizedWorkload[];
  cost_summary: AwsGlueCostSummary;
  access_restrictions: string[];
  last_synced_at?: string | null;
}

