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

export interface AwsBillingPeriodAvailability {
  start: string;
  end: string;
  granularity: "DAILY" | "MONTHLY" | "OTHER";
  rows: number;
  spend_usd: string;
  is_estimated: boolean;
  is_complete: boolean;
}

export type AwsBillingDataState =
  | "available"
  | "incomplete_coverage"
  | "estimated_only"
  | "no_records_in_interval"
  | "approval_required";

export interface AwsBillingCoverage {
  requested_preset: string;
  requested_start: string;
  requested_end: string;
  requested_label: string;
  auto_selected: boolean;
  coverage_status: "complete" | "partial" | "none";
  data_state: AwsBillingDataState;
  covered_days: number;
  requested_days: number;
  granularities: string[];
  excluded_partial_period_count: number;
  deduplicated_row_count: number;
  available_periods: AwsBillingPeriodAvailability[];
  trends?: AwsBillingTrends | null;
  earliest_available?: string | null;
  latest_available?: string | null;
  latest_complete_period_start?: string | null;
  latest_complete_period_end?: string | null;
  note: string;
}

export interface AwsAttributionCoverage {
  model_attribution_pct?: string | null;
  region_attribution_pct?: string | null;
  token_category_attribution_pct?: string | null;
  verified_unit_pct?: string | null;
  official_pricing_cost_pct?: string | null;
  reconciliation_completeness_pct?: string | null;
}

export interface AwsSourceStateDetail {
  state: string;
  origin: "live" | "persisted_historical" | "not_collected";
  observed_at?: string | null;
  note: string;
}

export type AwsPricingSource =
  | "official_catalog"
  | "historical_effective_rate"
  | "user_defined"
  | "unavailable";

export interface AwsEffectivePriceRow {
  model_alias: string;
  token_category: string;
  region: string;
  currency: string;
  interval_start: string;
  interval_end: string;
  observed_cost_usd: string;
  verified_billed_tokens: number;
  price_per_million_tokens_usd?: string | null;
  pricing_source: AwsPricingSource;
  note: string;
}

export interface AwsEffectivePricingSummary {
  rows: AwsEffectivePriceRow[];
  by_model_blended_per_million_usd: Record<string, string | null>;
  effective_coverage_pct_of_cost?: string | null;
  official_catalog_coverage_pct_of_cost?: string | null;
  note: string;
}

export interface AwsSavingsScenario {
  scenario_id: string;
  kind: string;
  title: string;
  hypothetical: boolean;
  status: "quantified" | "unavailable";
  baseline_cost_usd?: string | null;
  projected_cost_usd?: string | null;
  estimated_savings_usd?: string | null;
  estimated_savings_percent_of_baseline?: string | null;
  percent_of_total_spend?: string | null;
  reduction_pct_assumed?: string | null;
  assumptions: string[];
  confidence: "high" | "medium" | "low";
  evidence_gaps: string[];
  calculation: string;
  generation_source: string;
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
  attribution_coverage?: AwsAttributionCoverage;
  reconciliation_status?: "reconciled" | "mismatch" | "unavailable";
  is_estimated?: boolean;
  last_sync_at?: string | null;
  source_granularities?: string[];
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
  source_state_details?: Record<string, AwsSourceStateDetail>;
  billing_coverage?: AwsBillingCoverage | null;
  operational_metrics?: AwsOperationalMetricsSummary | null;
  effective_pricing?: AwsEffectivePricingSummary | null;
  savings_scenarios?: AwsSavingsScenario[];
  historical_recovery_plans?: AwsBoundedCostApprovalPlan[];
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


export interface AwsAiRecommendation {
  recommendation_id: string;
  provider: "aws";
  category: string;
  title: string;
  executive_summary: string;
  priority: "high" | "medium" | "low";
  observed_problem: string;
  supporting_evidence_ids: string[];
  affected_models: string[];
  baseline_cost_usd?: string | null;
  projected_cost_usd?: string | null;
  estimated_savings_usd?: string | null;
  estimated_savings_percent?: string | null;
  assumptions: string[];
  confidence: "high" | "medium" | "low";
  implementation_steps: string[];
  business_impact: string;
  technical_risks: string[];
  validation_steps: string[];
  rollback_guidance: string;
  required_additional_evidence: string[];
  evidence_period: string;
  generation_source: "deterministic_engine_v1" | "groq_structured_v1";
  recommendation_status: "proposed" | "stale";
  is_hypothesis: boolean;
  scenario_ref?: string | null;
}

export interface GroqUsage {
  model: string;
  prompt_tokens?: number | null;
  completion_tokens?: number | null;
  total_tokens?: number | null;
  latency_ms?: number | null;
  used_fallback_model: boolean;
}

export interface AwsAiRecommendationSet {
  set_id: string;
  evidence_period_start: string;
  evidence_period_end: string;
  evidence_fingerprint: string;
  generation_source: "deterministic_engine_v1" | "groq_structured_v1";
  provider: string;
  model: string;
  prompt_version: string;
  status: "proposed" | "stale";
  created_at: string;
  recommendations: AwsAiRecommendation[];
  rejected_recommendation_count: number;
  rejection_reasons: string[];
  usage?: GroqUsage | null;
}

export interface GroqReadiness {
  enabled: boolean;
  key_configured: boolean;
  model: string;
  fallback_model: string;
  ready: boolean;
  blocking_reasons: string[];
  generations_remaining_this_hour?: number | null;
}

export interface AwsAiRecommendationsResponse {
  connection_id: string;
  evidence_period_label: string;
  evidence_fingerprint?: string | null;
  deterministic?: AwsAiRecommendationSet | null;
  groq?: AwsAiRecommendationSet | null;
  groq_stale: boolean;
  groq_readiness: GroqReadiness;
  status_message: string;
}

export interface AwsMonthlyTrendPoint {
  month_start: string;
  month_end: string;
  spend_usd: string;
  verified_tokens?: number | null;
  source: "MONTHLY_AGGREGATE" | "DAILY_SUM" | "CLIPPED_AGGREGATE" | "PARTIAL_DAILY" | "QUERIED_NO_AI_BILLING";
  coverage: "complete" | "partial";
  covered_days: number;
  days_in_month: number;
  is_estimated: boolean;
  daily_sum_usd?: string | null;
  aggregate_vs_daily_diff_usd?: string | null;
  note: string;
}

export interface AwsDailyTrendPoint {
  date: string;
  spend_usd: string;
  verified_tokens?: number | null;
  tokens_by_category: Record<string, number>;
  is_estimated: boolean;
}

export interface AwsAnomalyFinding {
  period: string;
  observed_usd: string;
  baseline_mean_usd: string;
  baseline_stdev_usd: string;
  threshold_upper_usd: string;
  threshold_lower_usd: string;
  deviation_pct?: string | null;
  direction: "spike" | "drop";
  baseline_periods: number;
}

export interface AwsCostAnomalyResult {
  status: "available" | "unavailable";
  reason: string;
  method: string;
  comparable_complete_periods: number;
  evaluated_period?: string | null;
  findings: AwsAnomalyFinding[];
  not_evaluated: string[];
}

export interface AwsBillingTrends {
  monthly: AwsMonthlyTrendPoint[];
  daily: AwsDailyTrendPoint[];
  anomaly: AwsCostAnomalyResult;
}

export interface AwsOperationalSourceSummary {
  region: string;
  namespace: string;
  state: string;
  window_start?: string | null;
  window_end?: string | null;
  retrieved_at?: string | null;
  datapoint_count: number;
  totals: Record<string, string>;
  average_latency_ms?: string | null;
  note: string;
}

export interface AwsOperationalDailyPoint {
  date: string;
  region: string;
  namespace: string;
  invocations?: string | null;
  input_tokens?: string | null;
  output_tokens?: string | null;
  cache_read_tokens?: string | null;
  cache_write_tokens?: string | null;
}

export interface AwsOperationalMetricsSummary {
  sources: AwsOperationalSourceSummary[];
  daily: AwsOperationalDailyPoint[];
  note: string;
}
