"""Phase T1: Shared Multi-Cloud AI Token Economics, AWS Bedrock Pricing & Optimization Contracts."""

from __future__ import annotations

from datetime import datetime
from decimal import Decimal
from typing import Literal

from pydantic import BaseModel, Field

TokenDataAvailabilityState = Literal[
    "LIVE_DATA_AVAILABLE",
    "PERSISTED_DATA_AVAILABLE",
    "LOGGING_CONFIGURED_NO_USAGE_OBSERVED",
    "METRIC_DESCRIPTORS_ONLY",
    "NO_DATA_IN_VERIFIED_PERIOD",
    "ACCESS_DENIED",
    "AUTHENTICATION_EXPIRED",
    "REGION_NOT_SCANNED",
    "PRICING_UNAVAILABLE",
    "ATTRIBUTION_UNAVAILABLE",
    "COST_APPROVAL_REQUIRED",
    "UNSUPPORTED",
    "NOT_YET_VERIFIED",
]


class MultiCloudTokenUsageItem(BaseModel):
    """Provider-independent AI token usage contract preserving provider-specific provenance."""

    tenant_id: str
    connection_id: str
    account_or_scope_id: str
    provider: Literal["aws", "azure", "gcp", "databricks"]
    service: str
    region: str
    model_id: str
    deployment_or_profile: str | None = None
    usage_category: Literal[
        "input_tokens",
        "output_tokens",
        "cache_read_input_tokens",
        "cache_write_input_tokens",
        "requests",
        "latency_ms",
        "errors",
        "throttles",
    ]
    quantity: int | float | None = None
    requests_count: int | None = None
    time_range_start: datetime | None = None
    time_range_end: datetime | None = None
    metric_statistic: str | None = None
    telemetry_source: str
    pricing_source: str | None = None
    actual_cost_usd: Decimal | None = None
    estimated_cost_usd: Decimal | None = None
    currency: str = "USD"
    coverage_note: str
    collected_at: datetime
    availability_state: TokenDataAvailabilityState


class AwsBedrockModelPricingRate(BaseModel):
    model_id: str
    model_name: str
    provider_vendor: str
    region: str
    pricing_unit: Literal["per_1m_tokens", "per_1k_tokens", "per_image", "provisioned_hourly"] = "per_1m_tokens"
    input_rate_per_1m_usd: Decimal | None = None
    output_rate_per_1m_usd: Decimal | None = None
    cache_read_rate_per_1m_usd: Decimal | None = None
    cache_write_rate_per_1m_usd: Decimal | None = None
    ttl_cache_write_rate_per_1m_usd: Decimal | None = None
    batch_discount_pct: int | None = None
    routing_scope: Literal["regional", "global"] = "regional"
    service_tier: str = "standard"
    pricing_source: str = "AWS Bedrock Official On-Demand Pricing Catalog"
    effective_date: str = "2026-12-01"
    is_historical_estimate: bool = False
    assumptions: str = "Rates in USD per 1M tokens; cached tokens billed at model-specific cache-read/write tiers without double-counting."


class AwsBedrockInvocationMetadataItem(BaseModel):
    """Allowlisted Bedrock invocation operational record (ZERO prompts or model responses)."""

    request_id: str
    timestamp: datetime
    region: str
    model_id: str
    operation: str | None = None
    input_tokens: int = 0
    output_tokens: int = 0
    cache_read_input_tokens: int = 0
    cache_write_input_tokens: int = 0
    estimated_cost_usd: Decimal | None = None
    pricing_status: Literal["PRICED", "PRICING_UNAVAILABLE"] = "PRICING_UNAVAILABLE"
    attribution_metadata: dict[str, str] = Field(default_factory=dict)


class AwsAiCatalogSummary(BaseModel):
    region: str
    foundation_models_count: int = 0
    inference_profiles_count: int = 0
    sample_inference_profiles: list[str] = Field(default_factory=list)
    provisioned_throughputs_count: int = 0
    sagemaker_endpoints_count: int = 0
    agents_count: int = 0
    knowledge_bases_count: int = 0
    logging_configured: bool = False
    log_group_name: str | None = None


class AwsTokenReconciliationSummary(BaseModel):
    canonical_request_source: str = "Bedrock Model Invocation Logs (/aws/bedrock/finops-telemetry)"
    canonical_aggregate_source: str = "CloudWatch Native Metrics (AWS/Bedrock & AWS/BedrockMantle)"
    logs_total_input_tokens: int = 0
    logs_total_output_tokens: int = 0
    logs_total_cache_read_tokens: int = 0
    logs_total_cache_write_tokens: int = 0
    metrics_total_input_tokens: int | None = None
    metrics_total_output_tokens: int | None = None
    double_counting_prevented: bool = True
    reconciliation_note: str


class AwsTokenOptimizationRecommendation(BaseModel):
    recommendation_id: str
    category: Literal[
        "input_context_reduction",
        "output_token_limit_review",
        "prompt_caching",
        "model_routing",
        "model_selection",
        "batch_inference",
        "service_tiers",
        "retry_reduction",
        "provisioned_capacity",
        "cost_allocation",
    ]
    affected_workload_or_model: str
    current_evidence: str
    identified_issue: str
    proposed_change: str
    applicable_model_capability: str
    technical_impact: str
    financial_calculation: str
    estimated_savings_usd: Decimal | None = None
    risk: str
    quality_validation_requirements: str
    implementation_steps: list[str] = Field(default_factory=list)
    confidence: Literal["high", "medium", "low"]
    limitations: str
    analysis_source: Literal["deterministic_rules_v1", "ai_enriched"] = "deterministic_rules_v1"


class AwsAiBillingItem(BaseModel):
    service_name: str
    usage_type: str
    model_alias: str | None = None
    region: str
    billing_period_start: datetime
    billing_period_end: datetime
    unit: str
    usage_quantity: Decimal
    normalized_tokens: int | None = None
    unblended_cost_usd: Decimal
    blended_cost_usd: Decimal | None = None
    currency: str = "USD"
    is_estimated: bool = False
    cost_category: Literal[
        "token_compute",
        "cache_read",
        "cache_write",
        "provisioned_capacity",
        "non_token_ai",
        "unallocated",
    ] = "unallocated"
    token_category: Literal[
        "uncached_input",
        "output",
        "cache_read",
        "cache_write",
        "ttl_cache_write",
        "other_token",
        "non_token",
        "unknown",
    ] = "unknown"
    unit_verification_status: Literal["VERIFIED", "UNVERIFIED_UNIT"] = "VERIFIED"
    is_streaming: bool | None = None
    row_grain: Literal[
        "usage_type_record",
        "service_total",
        "operation_total",
        "category_total",
    ] = "usage_type_record"


class AwsAiHistoricalBillingSummary(BaseModel):
    has_billing_data: bool = False
    billing_period_label: str = "No persisted Cost Explorer AI billing records in selected range"
    observed_billed_spend_usd: Decimal | None = None
    reconciled_total_unblended_usd: Decimal | None = None
    reconciliation_difference_usd: Decimal | None = None
    total_billed_tokens: int | None = None
    unverified_unit_rows_count: int = 0
    incompatible_units_detected: bool = False
    discovered_ai_services: list[str] = Field(default_factory=list)
    by_model: dict[str, Decimal] = Field(default_factory=dict)
    by_region: dict[str, Decimal] = Field(default_factory=dict)
    by_cost_category: dict[str, Decimal] = Field(default_factory=dict)
    by_token_category: dict[str, Decimal] = Field(default_factory=dict)
    by_streaming_mode: dict[str, Decimal] = Field(default_factory=dict)
    pricing_coverage_status: str = "Unavailable (no observed billed usage)"
    attribution_confidence: Literal["high", "medium", "low", "unavailable"] = "unavailable"
    items: list[AwsAiBillingItem] = Field(default_factory=list)
    reconciliation_note: str = (
        "Aggregated billing records from Cost Explorer are never fabricated into request-level invoiced costs."
    )


class AwsBoundedCostApprovalPlan(BaseModel):
    plan_id: str
    title: str
    api_operations: list[str]
    max_requests: int
    max_pages: int = 1
    retry_limit: int = 1
    estimated_cost_usd: str
    requires_explicit_approval: bool = True
    scope_note: str


class AwsControlledInferenceAcceptancePlan(BaseModel):
    region: str = "eu-north-1"
    model_id: str = "eu.amazon.nova-micro-v1:0"
    api_operation: str = "bedrock-runtime:Converse"
    required_workload_permission: str = (
        "bedrock:InvokeModel on eu.amazon.nova-micro-v1:0 inference profile and regional Nova Micro foundation model"
    )
    finops_identity_remains_read_only: bool = True
    synthetic_prompt: str = "Reply with OK"
    max_output_tokens: int = 8
    estimated_max_cost_usd: Decimal = Decimal("0.0001")
    request_limit: int = 1
    retry_policy: str = "max_attempts=1 (automatic retries disabled)"
    expected_usage_fields: list[str] = Field(
        default_factory=lambda: ["inputTokens", "outputTokens", "totalTokens"]
    )
    expected_cloudwatch_metrics: list[str] = Field(
        default_factory=lambda: ["InputTokenCount", "OutputTokenCount", "Invocations", "InvocationLatency"]
    )
    expected_log_group: str = "/aws/bedrock/finops-telemetry (already configured in eu-north-1, 7-day retention)"
    acceptance_criteria: list[str] = Field(
        default_factory=lambda: [
            "1 Converse invocation executed by a separate approved workload identity",
            "Operational metadata extracted without persisting prompt or response text",
            "Decimal pricing applied from AWS Bedrock catalog without zero-cost fabrication",
        ]
    )


class AwsAiBillingSyncRequest(BaseModel):
    connection_id: str
    start_date: str
    end_date: str
    granularity: Literal["MONTHLY", "DAILY"] = "MONTHLY"
    approved: bool = False
    max_pages: int = Field(default=3, ge=1, le=10)


class AwsAiBillingSyncResponse(BaseModel):
    connection_id: str
    account_id: str
    start_date: str
    end_date: str
    granularity: str
    discovered_ai_services: list[str] = Field(default_factory=list)
    rows_persisted: int = 0
    rows_skipped_placeholder_or_non_detail: int = 0
    reconciled_total_unblended_usd: Decimal = Decimal("0")
    pages_retrieved: int = 0
    is_partial: bool = False
    status_message: str


class AwsAiTokenEconomicsResponse(BaseModel):
    account_id: str
    connection_id: str
    scanned_regions: list[str]
    date_range_preset: str = "7d"
    data_source: Literal["live_aws_sdk", "persisted_cache"]
    availability_state: TokenDataAvailabilityState
    source_states: dict[str, str] = Field(default_factory=dict)
    billing_telemetry_banner: str = "Operational token telemetry unavailable"
    status_message: str
    billing_summary: AwsAiHistoricalBillingSummary = Field(default_factory=AwsAiHistoricalBillingSummary)
    approval_plans: list[AwsBoundedCostApprovalPlan] = Field(default_factory=list)
    catalog_by_region: list[AwsAiCatalogSummary] = Field(default_factory=list)
    runtime_metrics_count: int = 0
    mantle_metrics_count: int = 0
    normalized_usage: list[MultiCloudTokenUsageItem] = Field(default_factory=list)
    invocation_records: list[AwsBedrockInvocationMetadataItem] = Field(default_factory=list)
    reconciliation: AwsTokenReconciliationSummary
    pricing_rates: list[AwsBedrockModelPricingRate] = Field(default_factory=list)
    total_input_tokens: int = 0
    total_output_tokens: int = 0
    total_cache_read_tokens: int = 0
    total_cache_write_tokens: int = 0
    total_requests: int = 0
    observed_billed_spend_usd: Decimal | None = None
    catalog_estimated_cost_usd: Decimal | None = None
    optimization_recommendations: list[AwsTokenOptimizationRecommendation] = Field(default_factory=list)
    controlled_inference_plan: AwsControlledInferenceAcceptancePlan | None = None
    access_restrictions: list[str] = Field(default_factory=list)
    last_synced_at: datetime | None = None

