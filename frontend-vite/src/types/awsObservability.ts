export interface AwsMetricPointOut {
  timestamp: string;
  value?: number | null;
  unit: string;
  statistic: string;
}

export interface AwsNetworkMetricSeries {
  resource_id: string;
  resource_type: string;
  region: string;
  namespace: string;
  metric_name: string;
  dimensions: Record<string, string>;
  dimension_scope: "endpoint" | "subnet" | "gateway" | "resource";
  statistic: string;
  period_seconds: number;
  raw_unit: string;
  semantic_note?: string | null;
  collection_status: string;
  datapoints: AwsMetricPointOut[];
}

export interface AwsNatGatewayItem {
  nat_gateway_id: string;
  vpc_id: string;
  subnet_id?: string | null;
  region: string;
  state: string;
  connectivity_type: string;
  public_ip?: string | null;
  utilization_classification: string;
  metrics: AwsNetworkMetricSeries[];
}

export interface AwsVpcEndpointItem {
  vpc_endpoint_id: string;
  vpc_id: string;
  region: string;
  service_name: string;
  vpc_endpoint_type: string;
  state: string;
  is_privatelink_interface: boolean;
  metrics: AwsNetworkMetricSeries[];
}

export interface AwsFlowLogStatusItem {
  flow_log_id: string;
  vpc_id: string;
  region: string;
  traffic_type: string;
  aggregation_interval_seconds: number;
  flow_log_status: string;
  deliver_logs_status?: string | null;
  deliver_logs_error_message?: string | null;
  log_group_name?: string | null;
  retention_days?: number | null;
  last_observed_event_at?: string | null;
  rejected_events_count?: number | null;
  nodata_count: number;
  skipdata_count: number;
  verification_state: string;
  sample_records: Array<Record<string, unknown>>;
}

export interface AwsNetworkRecommendationItem {
  recommendation_id: string;
  resource_id: string;
  resource_type: string;
  region: string;
  title: string;
  category: string;
  severity: "high" | "medium" | "low" | "info";
  evidence: string;
  action_guidance: string;
  cost_classification: "actual_cost" | "catalog_estimate" | "unquantified_opportunity";
  requires_dependency_verification: boolean;
}

export interface AwsNetworkIntelligenceResponse {
  account_id: string;
  connection_id: string;
  scanned_regions: string[];
  nat_gateways: AwsNatGatewayItem[];
  vpc_endpoints: AwsVpcEndpointItem[];
  flow_logs: AwsFlowLogStatusItem[];
  network_interfaces_count: number;
  unassociated_eni_count: number;
  recommendations: AwsNetworkRecommendationItem[];
  data_source: string;
  last_synced_at?: string | null;
  limitations: string[];
}

export interface AwsLogGroupItem {
  log_group_name: string;
  region: string;
  retention_in_days?: number | null;
  stored_bytes?: number | null;
  creation_time?: string | null;
}

export interface AwsLogStreamItem {
  log_stream_name: string;
  log_group_name: string;
  region: string;
  last_event_timestamp?: string | null;
  last_ingestion_time?: string | null;
}

export interface AwsLogEventItem {
  event_id?: string | null;
  timestamp: string;
  ingestion_time?: string | null;
  log_group_name: string;
  log_stream_name: string;
  region: string;
  severity: string;
  message_redacted: string;
  is_historical: boolean;
  source_attribution: string;
}

export interface AwsLogsResponse {
  account_id: string;
  connection_id: string;
  scanned_regions: string[];
  log_groups: AwsLogGroupItem[];
  log_streams: AwsLogStreamItem[];
  events: AwsLogEventItem[];
  next_token?: string | null;
  access_restrictions: string[];
  last_synced_at?: string | null;
}

export interface AwsCloudTrailEventItem {
  event_id: string;
  event_name: string;
  event_source: string;
  event_time: string;
  region: string;
  read_only?: boolean | null;
  classification: "read_only" | "mutation" | "unknown";
  actor?: string | null;
  error_code?: string | null;
  resources: Array<Record<string, string>>;
}

export interface AwsCloudTrailResponse {
  account_id: string;
  connection_id: string;
  scanned_regions: string[];
  events: AwsCloudTrailEventItem[];
  coverage_note: string;
  last_synced_at?: string | null;
}

export interface AwsBedrockModelUsageItem {
  model_id: string;
  region: string;
  input_tokens?: number | null;
  output_tokens?: number | null;
  requests_count: number;
  error_count: number;
  avg_latency_ms?: number | null;
  last_observed_at?: string | null;
}

export interface AwsBedrockObservabilityResponse {
  account_id: string;
  connection_id: string;
  region: string;
  logging_configured: boolean;
  log_group_name: string;
  log_stream_name: string;
  logging_role_arn?: string | null;
  native_cloudwatch_metrics_available: boolean;
  usage_observed: boolean;
  total_input_tokens?: number | null;
  total_output_tokens?: number | null;
  total_requests: number;
  total_errors: number;
  models: AwsBedrockModelUsageItem[];
  telemetry_source: string;
  status_message: string;
  limitations: string[];
  last_synced_at?: string | null;
}

