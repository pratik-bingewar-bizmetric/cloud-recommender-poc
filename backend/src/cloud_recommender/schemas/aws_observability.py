"""Phase D9.6.2A: AWS Observability, Network Intelligence, Logs, CloudTrail & Bedrock schemas."""

from __future__ import annotations

from datetime import datetime
from typing import Any, Literal

from pydantic import BaseModel, Field


class AwsMetricPointOut(BaseModel):
    timestamp: datetime
    value: float | None = None
    unit: str = "None"
    statistic: str = "Sum"


class AwsNetworkMetricSeries(BaseModel):
    resource_id: str
    resource_type: str
    region: str
    namespace: str
    metric_name: str
    dimensions: dict[str, str] = Field(default_factory=dict)
    dimension_scope: Literal["endpoint", "subnet", "gateway", "resource"] = "resource"
    statistic: str
    period_seconds: int = 86400
    raw_unit: str = "Count"
    semantic_note: str | None = None
    collection_status: str = "LIVE"
    datapoints: list[AwsMetricPointOut] = Field(default_factory=list)


class AwsNatGatewayItem(BaseModel):
    nat_gateway_id: str
    vpc_id: str
    subnet_id: str | None = None
    region: str
    state: str
    connectivity_type: str = "public"
    public_ip: str | None = None
    utilization_classification: str = "NOT_YET_VERIFIED"
    metrics: list[AwsNetworkMetricSeries] = Field(default_factory=list)


class AwsVpcEndpointItem(BaseModel):
    vpc_endpoint_id: str
    vpc_id: str
    region: str
    service_name: str
    vpc_endpoint_type: str
    state: str
    is_privatelink_interface: bool = False
    metrics: list[AwsNetworkMetricSeries] = Field(default_factory=list)


class AwsFlowLogStatusItem(BaseModel):
    flow_log_id: str
    vpc_id: str
    region: str
    traffic_type: str
    aggregation_interval_seconds: int
    flow_log_status: str
    deliver_logs_status: str | None = None
    deliver_logs_error_message: str | None = None
    log_group_name: str | None = None
    retention_days: int | None = None
    last_observed_event_at: datetime | None = None
    rejected_events_count: int | None = None
    nodata_count: int = 0
    skipdata_count: int = 0
    verification_state: str = "CONFIGURATION_VERIFIED"
    sample_records: list[dict[str, Any]] = Field(default_factory=list)


class AwsNetworkRecommendationItem(BaseModel):
    recommendation_id: str
    resource_id: str
    resource_type: str
    region: str
    title: str
    category: str
    severity: Literal["high", "medium", "low", "info"] = "medium"
    evidence: str
    action_guidance: str
    cost_classification: Literal["actual_cost", "catalog_estimate", "unquantified_opportunity"] = "unquantified_opportunity"
    requires_dependency_verification: bool = True


class AwsNetworkIntelligenceResponse(BaseModel):
    account_id: str
    connection_id: str
    scanned_regions: list[str]
    nat_gateways: list[AwsNatGatewayItem] = Field(default_factory=list)
    vpc_endpoints: list[AwsVpcEndpointItem] = Field(default_factory=list)
    flow_logs: list[AwsFlowLogStatusItem] = Field(default_factory=list)
    network_interfaces_count: int = 0
    unassociated_eni_count: int = 0
    recommendations: list[AwsNetworkRecommendationItem] = Field(default_factory=list)
    data_source: str = "persisted_cache"
    last_synced_at: datetime | None = None
    limitations: list[str] = Field(default_factory=list)


class AwsLogGroupItem(BaseModel):
    log_group_name: str
    region: str
    retention_in_days: int | None = None
    stored_bytes: int | None = None
    creation_time: datetime | None = None


class AwsLogStreamItem(BaseModel):
    log_stream_name: str
    log_group_name: str
    region: str
    last_event_timestamp: datetime | None = None
    last_ingestion_time: datetime | None = None


class AwsLogEventItem(BaseModel):
    event_id: str | None = None
    timestamp: datetime
    ingestion_time: datetime | None = None
    log_group_name: str
    log_stream_name: str
    region: str
    severity: str = "INFO"
    message_redacted: str
    is_historical: bool = False
    source_attribution: str = "Amazon CloudWatch Logs"


class AwsLogsResponse(BaseModel):
    account_id: str
    connection_id: str
    scanned_regions: list[str]
    log_groups: list[AwsLogGroupItem] = Field(default_factory=list)
    log_streams: list[AwsLogStreamItem] = Field(default_factory=list)
    events: list[AwsLogEventItem] = Field(default_factory=list)
    next_token: str | None = None
    access_restrictions: list[str] = Field(default_factory=list)
    last_synced_at: datetime | None = None


class AwsCloudTrailEventItem(BaseModel):
    event_id: str
    event_name: str
    event_source: str
    event_time: datetime
    region: str
    read_only: bool | None = None
    classification: Literal["read_only", "mutation", "unknown"] = "unknown"
    actor: str | None = None
    error_code: str | None = None
    resources: list[dict[str, str]] = Field(default_factory=list)


class AwsCloudTrailResponse(BaseModel):
    account_id: str
    connection_id: str
    scanned_regions: list[str]
    events: list[AwsCloudTrailEventItem] = Field(default_factory=list)
    coverage_note: str = (
        "Management event history only via CloudTrail LookupEvents; does not provide complete data-event or network-event coverage."
    )
    last_synced_at: datetime | None = None


class AwsBedrockModelUsageItem(BaseModel):
    model_id: str
    region: str
    input_tokens: int | None = None
    output_tokens: int | None = None
    requests_count: int = 0
    error_count: int = 0
    avg_latency_ms: float | None = None
    last_observed_at: datetime | None = None


class AwsBedrockObservabilityResponse(BaseModel):
    account_id: str
    connection_id: str
    region: str = "eu-north-1"
    logging_configured: bool = False
    log_group_name: str = "/aws/bedrock/finops-telemetry"
    log_stream_name: str = "aws/bedrock/modelinvocations"
    logging_role_arn: str | None = None
    native_cloudwatch_metrics_available: bool = False
    usage_observed: bool = False
    total_input_tokens: int | None = None
    total_output_tokens: int | None = None
    total_requests: int = 0
    total_errors: int = 0
    models: list[AwsBedrockModelUsageItem] = Field(default_factory=list)
    telemetry_source: str = "Amazon CloudWatch & Bedrock Invocation Logs"
    status_message: str
    limitations: list[str] = Field(default_factory=list)
    last_synced_at: datetime | None = None


class AwsObservabilityCostPlanResponse(BaseModel):
    account_id: str
    regions: list[str]
    operations: list[dict[str, Any]]
    estimated_total_cost_usd: str
    requires_explicit_refresh: bool = True
    notes: list[str]

