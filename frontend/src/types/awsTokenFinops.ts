export type TokenDataAvailabilityState =
  | "LIVE_DATA_AVAILABLE"
  | "PERSISTED_DATA_AVAILABLE"
  | "LOGGING_CONFIGURED_NO_USAGE_OBSERVED"
  | "METRIC_DESCRIPTORS_ONLY"
  | "NO_DATA_IN_VERIFIED_PERIOD"
  | "ACCESS_DENIED"
  | "AUTHENTICATION_EXPIRED"
  | "REGION_NOT_SCANNED"
  | "PRICING_UNAVAILABLE"
  | "ATTRIBUTION_UNAVAILABLE"
  | "COST_APPROVAL_REQUIRED"
  | "UNSUPPORTED"
  | "NOT_YET_VERIFIED";

export interface AwsAiCatalogSummary {
  region: string;
  foundation_models_count: number;
  inference_profiles_count: number;
  sample_inference_profiles: string[];
  provisioned_throughputs_count: number;
  sagemaker_endpoints_count: number;
  agents_count: number;
  knowledge_bases_count: number;
  logging_configured: boolean;
  log_group_name?: string | null;
}

export interface AwsBedrockModelPricingRate {
  model_id: string;
  model_name: string;
  provider_vendor: string;
  region: string;
  pricing_unit: string;
  input_rate_per_1m_usd?: string | null;
  output_rate_per_1m_usd?: string | null;
  cache_read_rate_per_1m_usd?: string | null;
  cache_write_rate_per_1m_usd?: string | null;
  batch_discount_pct?: number | null;
  service_tier: string;
  pricing_source: string;
}

export interface AwsTokenOptimizationRecommendation {
  recommendation_id: string;
  category: string;
  affected_workload_or_model: string;
  current_evidence: string;
  identified_issue: string;
  proposed_change: string;
  applicable_model_capability: string;
  technical_impact: string;
  financial_calculation: string;
  estimated_savings_usd?: string | null;
  risk: string;
  quality_validation_requirements: string;
  implementation_steps: string[];
  confidence: "high" | "medium" | "low";
  limitations: string;
  analysis_source: "deterministic_rules_v1" | "ai_enriched";
}

export interface AwsControlledInferenceAcceptancePlan {
  region: string;
  model_id: string;
  api_operation: string;
  required_workload_permission: string;
  finops_identity_remains_read_only: boolean;
  synthetic_prompt: string;
  max_output_tokens: number;
  estimated_max_cost_usd: string;
  request_limit: number;
  retry_policy: string;
  expected_log_group: string;
  acceptance_criteria: string[];
}

export interface AwsAiBillingItem {
  service_name: string;
  usage_type: string;
  model_alias?: string | null;
  region: string;
  billing_period_start: string;
  billing_period_end: string;
  unit: string;
  usage_quantity: string;
  normalized_tokens?: number | null;
  unblended_cost_usd: string;
  blended_cost_usd?: string | null;
  currency: string;
  is_estimated: boolean;
  cost_category: string;
  token_category?: string;
  unit_verification_status?: "VERIFIED" | "UNVERIFIED_UNIT";
  is_streaming?: boolean | null;
  row_grain?: string;
}

export interface AwsAiHistoricalBillingSummary {
  has_billing_data: boolean;
  billing_period_label: string;
  observed_billed_spend_usd?: string | null;
  reconciled_total_unblended_usd?: string | null;
  reconciliation_difference_usd?: string | null;
  total_billed_tokens?: number | null;
  discovered_ai_services?: string[];
  by_model: Record<string, string>;
  by_region: Record<string, string>;
  by_cost_category: Record<string, string>;
  by_token_category?: Record<string, string>;
  by_streaming_mode?: Record<string, string>;
  pricing_coverage_status?: string;
  attribution_confidence?: "high" | "medium" | "low" | "unavailable";
  items: AwsAiBillingItem[];
  reconciliation_note: string;
}

export interface AwsBoundedCostApprovalPlan {
  plan_id: string;
  title: string;
  api_operations: string[];
  max_requests: number;
  max_pages: number;
  retry_limit: number;
  estimated_cost_usd: string;
  requires_explicit_approval: boolean;
  scope_note: string;
}

export interface AwsAiTokenEconomicsResponse {
  account_id: string;
  connection_id: string;
  scanned_regions: string[];
  date_range_preset?: string;
  data_source: "live_aws_sdk" | "persisted_cache";
  availability_state: TokenDataAvailabilityState;
  source_states?: Record<string, string>;
  billing_telemetry_banner?: string;
  status_message: string;
  billing_summary?: AwsAiHistoricalBillingSummary;
  approval_plans?: AwsBoundedCostApprovalPlan[];
  catalog_by_region: AwsAiCatalogSummary[];
  runtime_metrics_count: number;
  mantle_metrics_count: number;
  pricing_rates: AwsBedrockModelPricingRate[];
  total_input_tokens: number;
  total_output_tokens: number;
  total_cache_read_tokens: number;
  total_cache_write_tokens: number;
  total_requests: number;
  observed_billed_spend_usd?: string | null;
  catalog_estimated_cost_usd?: string | null;
  optimization_recommendations: AwsTokenOptimizationRecommendation[];
  controlled_inference_plan?: AwsControlledInferenceAcceptancePlan | null;
  access_restrictions: string[];
  last_synced_at?: string | null;
}

