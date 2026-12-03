export type PermissionAvailabilityStatus =
  | "ACCESS_GRANTED"
  | "ACCESS_DENIED"
  | "AUTHENTICATION_REQUIRED"
  | "SOURCE_NOT_FOUND"
  | "SOURCE_TYPE_UNSUPPORTED"
  | "API_DISABLED"
  | "DATA_UNAVAILABLE"
  | "OWNER_UNKNOWN"
  | "PROVIDER_ERROR"
  | "NOT_YET_VERIFIED";

export type AccessRequestStatus =
  | "DRAFT"
  | "REQUEST_RAISED"
  | "AWAITING_APPROVAL"
  | "APPROVED_PENDING_GRANT"
  | "REJECTED"
  | "ACCESS_VERIFICATION_PENDING"
  | "ACCESS_GRANTED_VERIFIED"
  | "ACCESS_PARTIALLY_GRANTED"
  | "ACCESS_EXPIRED"
  | "CANCELLED";

export type EmailDeliveryStatus =
  | "NOT_SENT"
  | "MOCK_SIMULATED"
  | "QUEUED"
  | "SENDING"
  | "ACCEPTED_BY_MAIL_SERVICE"
  | "DELIVERY_CONFIRMED"
  | "FAILED"
  | "BOUNCED";

export interface PermissionFindingItem {
  capability: string;
  label: string;
  availability_status: PermissionAvailabilityStatus;
  required_permission: string;
  provider_permission_id?: string | null;
  resource_scope: string;
  identity_requiring_access: string;
  reason: string;
  user_message: string;
  supporting_evidence?: string | null;
  last_checked_at: string;
  recommended_corrective_action: string;
  grant_instructions: string[];
  request_eligible: boolean;
  is_mandatory: boolean;
  active_request_id?: string | null;
  active_request_status?: string | null;
}

export interface OwnerResolutionResult {
  workload_id: string;
  provider: string;
  resolved: boolean;
  job_creator?: string | null;
  job_owner?: string | null;
  runtime_identity?: string | null;
  resource_owner?: string | null;
  source_code_owner?: string | null;
  access_approver_name?: string | null;
  access_approver_email?: string | null;
  cloud_admin_name?: string | null;
  cloud_admin_email?: string | null;
  resolution_source: string;
  confidence: string;
  evidence: string;
  requires_admin_routing: boolean;
  user_message: string;
}

export interface WorkloadPermissionsResponse {
  workload_key: string;
  workload_id: string;
  workload_name: string;
  provider: string;
  last_checked_at: string;
  available_capabilities: PermissionFindingItem[];
  restricted_capabilities: PermissionFindingItem[];
  unavailable_capabilities: PermissionFindingItem[];
  unsupported_capabilities: PermissionFindingItem[];
  owner_resolution: OwnerResolutionResult;
  overall_status: string;
  user_summary_message: string;
}

export interface NormalizedWorkloadSummary {
  workload_key: string;
  provider: string;
  tenant_id: string;
  connection_id: string;
  account_or_subscription_id: string;
  region?: string | null;
  workspace_id?: string | null;
  workspace_name?: string | null;
  workload_id: string;
  workload_name: string;
  workload_type: string;
  owner_summary?: OwnerResolutionResult | null;
  execution_status: string;
  avg_duration_seconds?: number | null;
  complexity: string;
  optimization_opportunity_count: number;
  access_status_summary: string;
  restricted_capabilities_count: number;
  available_capabilities_count: number;
  active_request_count: number;
  source_availability: string;
  permission_availability: string;
  last_synced_at?: string | null;
  data_availability_status: string;
  supported_tabs: string[];
}

export interface AccessRequestItemInput {
  capability: string;
  requested_permission: string;
  provider_permission_id?: string | null;
  resource_scope: string;
  is_mandatory: boolean;
  grant_instructions: string[];
}

export interface AccessRequestCreateRequest {
  connection_id: string;
  provider: string;
  account_or_subscription_id?: string;
  workspace_id?: string | null;
  workspace_name?: string | null;
  workload_id: string;
  workload_name: string;
  workload_type?: string;
  identity_requiring_access: string;
  approver_name?: string | null;
  approver_email?: string | null;
  route_to_admin?: boolean;
  business_justification: string;
  requested_duration_days?: number | null;
  items: AccessRequestItemInput[];
  confirm_send_email: boolean;
  idempotency_key?: string;
}

export interface AccessRequestItemView {
  id: string;
  capability: string;
  requested_permission: string;
  provider_permission_id?: string | null;
  resource_scope: string;
  is_mandatory: boolean;
  verification_status: string;
  grant_instructions: string[];
}

export interface AccessRequestTimelineEvent {
  id: string;
  event_type: string;
  actor_name: string;
  actor_email?: string | null;
  outcome: string;
  details: string;
  created_at: string;
}

export interface AccessRequestApprovalRecordView {
  id: string;
  decision: string;
  reviewer_name: string;
  reviewer_email: string;
  comments?: string | null;
  decided_at: string;
}

export interface AccessRequestEmailOutboxView {
  id: string;
  sender_email?: string | null;
  recipient_email: string;
  subject: string;
  delivery_status: EmailDeliveryStatus;
  provider: string;
  retry_count: number;
  last_error?: string | null;
  provider_message_id?: string | null;
  queued_at: string;
  sent_at?: string | null;
}

export interface AccessRequestSummary {
  id: string;
  request_code: string;
  tenant_id: string;
  connection_id: string;
  provider: string;
  workspace_id?: string | null;
  workspace_name?: string | null;
  workload_id: string;
  workload_name: string;
  workload_type: string;
  requester_name: string;
  requester_email: string;
  sender_email?: string | null;
  sender_name?: string | null;
  identity_requiring_access: string;
  approver_name?: string | null;
  approver_email?: string | null;
  requested_permissions_summary: string;
  status: AccessRequestStatus;
  email_delivery_status: EmailDeliveryStatus;
  verification_status: string;
  reminder_count: number;
  last_reminder_at?: string | null;
  created_at: string;
  updated_at: string;
  approved_at?: string | null;
  verified_at?: string | null;
  expires_at?: string | null;
}

export interface AccessRequestDetail extends AccessRequestSummary {
  account_or_subscription_id: string;
  resource_scope: string;
  business_justification: string;
  requested_duration_days?: number | null;
  read_only_classification: string;
  approval_comments?: string | null;
  items: AccessRequestItemView[];
  timeline: AccessRequestTimelineEvent[];
  approval_records: AccessRequestApprovalRecordView[];
  email_outbox: AccessRequestEmailOutboxView[];
}

export interface AccessRequestListResponse {
  requests: AccessRequestSummary[];
  total: number;
  counts_by_status: Record<string, number>;
}

export interface AccessRequestRevalidateResponse {
  request: AccessRequestDetail;
  verified_count: number;
  pending_count: number;
  message: string;
  optimization_refreshed: boolean;
}

export interface MicrosoftAccountStatusResponse {
  sso_configured: boolean;
  connected: boolean;
  connection_status: "disconnected" | "connected" | "reconnect_required";
  display_name?: string | null;
  email?: string | null;
  organization?: string | null;
  mail_send_authorized: boolean;
  last_connected_at?: string | null;
  status_message?: string | null;
}

export interface MicrosoftLoginInitResponse {
  configured: boolean;
  authorization_url?: string | null;
  state?: string | null;
  message?: string | null;
}

export interface OneClickAccessRequestInput {
  connection_id: string;
  provider: string;
  workload_id: string;
  capability: string;
  business_justification?: string | null;
  use_microsoft_delegated?: boolean;
  idempotency_key?: string | null;
}

export interface OneClickBatchAccessRequestInput {
  connection_id: string;
  provider: string;
  workload_id: string;
  capabilities: string[];
  business_justification?: string | null;
  use_microsoft_delegated?: boolean;
}

export interface OneClickBatchResponse {
  requests: AccessRequestDetail[];
  grouped_count: number;
  message: string;
}

