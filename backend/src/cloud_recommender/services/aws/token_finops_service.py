"""Phase T1: AWS AI Token Economics, Bedrock Pricing, Reconciliation & Optimization Engine."""

from __future__ import annotations

import json
import os
import uuid
from datetime import UTC, date, datetime, timedelta
from decimal import ROUND_HALF_UP, Decimal, InvalidOperation
from typing import Any, Literal

import httpx
import structlog
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from cloud_recommender.core.config import Settings, get_settings
from cloud_recommender.db.models import (
    AwsAiBillingQueryPeriodModel,
    AwsAiBillingSnapshotModel,
    AwsAiMetricDatapointModel,
    AwsAiMetricQueryModel,
    AwsBedrockInvocationRecordModel,
)
from cloud_recommender.schemas.ai_token_finops import (
    AwsAiBillingItem,
    AwsAiBillingRecoveryPhase,
    AwsAiBillingRecoveryResponse,
    AwsAiBillingSyncResponse,
    AwsAiCatalogSummary,
    AwsAiHistoricalBillingSummary,
    AwsAiTokenEconomicsResponse,
    AwsAttributionCoverage,
    AwsBedrockInvocationMetadataItem,
    AwsBedrockModelPricingRate,
    AwsBillingCoverage,
    AwsBillingPeriodAvailability,
    AwsBoundedCostApprovalPlan,
    AwsControlledInferenceAcceptancePlan,
    AwsMetricRetrievalPlanOut,
    AwsMetricRetrievalResponse,
    AwsMetricSourceResult,
    AwsOperationalDailyPoint,
    AwsOperationalMetricsSummary,
    AwsOperationalSourceSummary,
    AwsSavingsScenario,
    AwsSourceStateDetail,
    AwsTokenOptimizationRecommendation,
    AwsTokenReconciliationSummary,
    MultiCloudTokenUsageItem,
    TokenDataAvailabilityState,
)
from cloud_recommender.schemas.aws import AwsCostGranularity
from cloud_recommender.services.aws.auth_service import AwsCredentials
from cloud_recommender.services.aws.bedrock_metrics import (
    MANTLE_ADAPTER,
    RUNTIME_ADAPTER,
    MetricDiscovery,
    MetricRetrievalPlan,
    build_retrieval_plan,
    discover_metrics,
    retrieve_datapoints,
)
from cloud_recommender.services.aws.billing_coverage import (
    ResolvedInterval,
    infer_granularity,
    resolve_interval,
    select_snapshots,
)
from cloud_recommender.services.aws.cost_explorer_service import AwsCostExplorerService
from cloud_recommender.services.aws.sigv4 import sign_aws_request
from cloud_recommender.services.aws.sync_approval_service import AwsBudgetGuard
from cloud_recommender.services.aws.token_pricing_savings import (
    build_default_scenarios,
    compute_effective_pricing,
    model_substitution,
    proportional_reduction,
)
from cloud_recommender.services.aws.token_trends import build_trends

logger = structlog.get_logger(__name__)

VERIFIED_AI_REGIONS: tuple[str, ...] = ("eu-north-1", "us-east-1")
ONE_MILLION = Decimal("1000000")

# Official Amazon Bedrock On-Demand Model Pricing Catalog (USD per 1M tokens)
# Sources: AWS Bedrock Pricing Documentation (2026-12-01)
AWS_BEDROCK_PRICING_CATALOG: tuple[AwsBedrockModelPricingRate, ...] = (
    AwsBedrockModelPricingRate(
        model_id="amazon.nova-micro-v1:0",
        model_name="Amazon Nova Micro",
        provider_vendor="Amazon",
        region="eu-north-1",
        input_rate_per_1m_usd=Decimal("0.0350"),
        output_rate_per_1m_usd=Decimal("0.1400"),
        cache_read_rate_per_1m_usd=Decimal("0.00875"),
        batch_discount_pct=50,
    ),
    AwsBedrockModelPricingRate(
        model_id="amazon.nova-lite-v1:0",
        model_name="Amazon Nova Lite",
        provider_vendor="Amazon",
        region="eu-north-1",
        input_rate_per_1m_usd=Decimal("0.0600"),
        output_rate_per_1m_usd=Decimal("0.2400"),
        cache_read_rate_per_1m_usd=Decimal("0.0150"),
        batch_discount_pct=50,
    ),
    AwsBedrockModelPricingRate(
        model_id="anthropic.claude-3-5-sonnet-20241022-v2:0",
        model_name="Claude 3.5 Sonnet v2",
        provider_vendor="Anthropic",
        region="us-east-1",
        input_rate_per_1m_usd=Decimal("3.0000"),
        output_rate_per_1m_usd=Decimal("15.0000"),
        cache_read_rate_per_1m_usd=Decimal("0.3000"),
        cache_write_rate_per_1m_usd=Decimal("3.7500"),
        ttl_cache_write_rate_per_1m_usd=Decimal("6.0000"),
        batch_discount_pct=50,
        routing_scope="regional",
        service_tier="standard",
    ),
    AwsBedrockModelPricingRate(
        model_id="anthropic.claude-3-5-haiku-20241022-v1:0",
        model_name="Claude 3.5 Haiku",
        provider_vendor="Anthropic",
        region="us-east-1",
        input_rate_per_1m_usd=Decimal("0.8000"),
        output_rate_per_1m_usd=Decimal("4.0000"),
        cache_read_rate_per_1m_usd=Decimal("0.0800"),
        cache_write_rate_per_1m_usd=Decimal("1.0000"),
        ttl_cache_write_rate_per_1m_usd=Decimal("1.6000"),
        batch_discount_pct=50,
        routing_scope="regional",
        service_tier="standard",
    ),
    AwsBedrockModelPricingRate(
        model_id="anthropic.claude-3-haiku-20240307-v1:0",
        model_name="Claude 3 Haiku",
        provider_vendor="Anthropic",
        region="us-east-1",
        input_rate_per_1m_usd=Decimal("0.2500"),
        output_rate_per_1m_usd=Decimal("1.2500"),
        batch_discount_pct=50,
    ),
)


def _strip_ns(tag: str) -> str:
    return tag.split("}", 1)[-1] if "}" in tag else tag


def lookup_bedrock_pricing(model_id: str, region: str) -> AwsBedrockModelPricingRate | None:
    """Resolve pricing for a model ID (stripping cross-region inference profile prefix like 'eu.' or 'us.')."""
    normalized = model_id.strip()
    for prefix in ("eu.", "us.", "apac.", "global."):
        if normalized.startswith(prefix):
            normalized = normalized[len(prefix) :]
            break
    exact = next(
        (p for p in AWS_BEDROCK_PRICING_CATALOG if p.model_id == normalized and p.region == region),
        None,
    )
    if exact:
        return exact
    return next((p for p in AWS_BEDROCK_PRICING_CATALOG if p.model_id == normalized), None)


def calculate_bedrock_cost(
    *,
    model_id: str,
    region: str,
    input_tokens: int,
    output_tokens: int,
    cache_read_tokens: int = 0,
    cache_write_tokens: int = 0,
) -> tuple[Decimal | None, Literal["PRICED", "PRICING_UNAVAILABLE"]]:
    """Deterministic Decimal pricing calculation without double-counting cached tokens."""
    rate = lookup_bedrock_pricing(model_id, region)
    if rate is None or rate.input_rate_per_1m_usd is None or rate.output_rate_per_1m_usd is None:
        return None, "PRICING_UNAVAILABLE"

    cost = (
        (Decimal(input_tokens) * rate.input_rate_per_1m_usd)
        + (Decimal(output_tokens) * rate.output_rate_per_1m_usd)
    ) / ONE_MILLION
    if cache_read_tokens > 0 and rate.cache_read_rate_per_1m_usd is not None:
        cost += (Decimal(cache_read_tokens) * rate.cache_read_rate_per_1m_usd) / ONE_MILLION
    if cache_write_tokens > 0 and rate.cache_write_rate_per_1m_usd is not None:
        cost += (Decimal(cache_write_tokens) * rate.cache_write_rate_per_1m_usd) / ONE_MILLION

    return cost.quantize(Decimal("0.000001"), rounding=ROUND_HALF_UP), "PRICED"


def extract_bedrock_invocation_metadata(
    raw_msg: str,
    ts_ms: int | None,
    region: str,
) -> AwsBedrockInvocationMetadataItem | None:
    """Extract strictly allowlisted operational fields; ignore validation events and never store prompts/responses."""
    try:
        payload = json.loads(raw_msg)
    except Exception:
        return None
    if not isinstance(payload, dict):
        return None
    if (
        payload.get("schemaType") == "ModelInvocationLogTest"
        or payload.get("eventType") == "LoggingValidation"
    ):
        return None
    model_id = payload.get("modelId")
    if not model_id or not isinstance(model_id, str):
        return None

    req_id = str(payload.get("requestId") or payload.get("invocationId") or "")
    if not req_id:
        return None

    raw_in = payload.get("input")
    raw_out = payload.get("output")
    inp_obj: dict[str, Any] = raw_in if isinstance(raw_in, dict) else {}
    out_obj: dict[str, Any] = raw_out if isinstance(raw_out, dict) else {}

    in_tok = int(inp_obj.get("inputTokenCount") or payload.get("inputTokenCount") or 0)
    out_tok = int(out_obj.get("outputTokenCount") or payload.get("outputTokenCount") or 0)
    cr_tok = int(
        inp_obj.get("cacheReadInputTokenCount") or payload.get("cacheReadInputTokenCount") or 0
    )
    cw_tok = int(
        inp_obj.get("cacheWriteInputTokenCount") or payload.get("cacheWriteInputTokenCount") or 0
    )

    cost, pricing_st = calculate_bedrock_cost(
        model_id=model_id,
        region=region,
        input_tokens=in_tok,
        output_tokens=out_tok,
        cache_read_tokens=cr_tok,
        cache_write_tokens=cw_tok,
    )
    ts_dt = datetime.fromtimestamp(ts_ms / 1000.0, tz=UTC) if ts_ms else datetime.now(UTC)
    safe_attr: dict[str, str] = {}
    if payload.get("operation"):
        safe_attr["operation"] = str(payload["operation"])
    if payload.get("accountId"):
        safe_attr["account_id"] = str(payload["accountId"])

    return AwsBedrockInvocationMetadataItem(
        request_id=req_id,
        timestamp=ts_dt,
        region=region,
        model_id=model_id,
        operation=str(payload["operation"]) if payload.get("operation") else None,
        input_tokens=in_tok,
        output_tokens=out_tok,
        cache_read_input_tokens=cr_tok,
        cache_write_input_tokens=cw_tok,
        estimated_cost_usd=cost,
        pricing_status=pricing_st,
        attribution_metadata=safe_attr,
    )


RUNTIME_METRIC_SPECS: tuple[str, ...] = (
    "InputTokenCount",
    "OutputTokenCount",
    "Invocations",
    "InvocationLatency",
    "CacheReadInputTokenCount",
    "CacheWriteInputTokenCount",
)

MANTLE_METRIC_SPECS: tuple[str, ...] = (
    "TotalInputTokens",
    "TotalOutputTokens",
    "Inferences",
    "InvocationLatency",
)


_BEDROCK_MODEL_FAMILY_KEYWORDS: tuple[str, ...] = (
    "claude",
    "anthropic",
    "openai",
    "gpt",
    "llama",
    "mistral",
    "cohere",
    "nova",
    "titan",
    "deepseek",
    "qwen",
    "jamba",
    "ai21",
    "stability",
)

_PLACEHOLDER_MARKERS: frozenset[str] = frozenset(
    {"", "tbd", "n/a", "na", "null", "none", "--", "-", "unknown", "placeholder"}
)


def classify_ai_billing_service(service_name: str) -> bool:
    """Dynamically classify AWS & Marketplace AI billing services without hardcoding a closed list.

    Includes native Bedrock services and model-specific Marketplace '(Amazon Bedrock Edition)'
    offerings while rejecting unrelated AWS Marketplace purchases (e.g. Snowflake, Databricks, security).
    """
    s = service_name.strip().lower()
    if not s:
        return False
    if s in ("amazon bedrock", "amazon bedrock mantle", "amazon bedrock data automation"):
        return True
    if "amazon bedrock edition" in s or "(bedrock edition)" in s:
        return True
    if "bedrock" in s and any(k in s for k in _BEDROCK_MODEL_FAMILY_KEYWORDS):
        return True
    return False


def extract_model_alias_from_service_name(service_name: str) -> str | None:
    """Extract clean model name from Marketplace '(Amazon Bedrock Edition)' service names."""
    s = service_name.strip()
    lower = s.lower()
    marker = "(amazon bedrock edition)"
    if marker in lower:
        idx = lower.index(marker)
        cleaned = s[:idx].strip(" -")
        return cleaned or None
    return None


def is_placeholder_value(raw: Any) -> bool:
    """Reject placeholder strings referencing external tables or missing values."""
    if raw is None:
        return True
    if isinstance(raw, (int, float, Decimal)):
        return False
    s = str(raw).strip().lower()
    if s in _PLACEHOLDER_MARKERS:
        return True
    if any(m in s for m in ("see_usage_type", "usage_type_table", "<placeholder", "pending")):
        return True
    return False


def parse_billing_decimal(raw: Any) -> Decimal | None:
    """Parse numeric Cost Explorer values in Decimal, returning None for placeholders."""
    if is_placeholder_value(raw):
        return None
    try:
        return Decimal(str(raw).strip())
    except (InvalidOperation, ValueError):
        return None


def verify_billing_unit(unit: str) -> Literal["VERIFIED", "UNVERIFIED_UNIT"]:
    """Verify whether a billing unit explicitly denotes a token denomination.

    Never assumes generic 'Units' is denominated in millions of tokens.
    """
    u = unit.strip().lower()
    if u in (
        "tokens",
        "token",
        "input-tokens",
        "output-tokens",
        "inputtokens",
        "outputtokens",
        "1k-tokens",
        "1k tokens",
        "1k_tokens",
        "1m-tokens",
        "1m tokens",
        "1m_tokens",
        "million tokens",
        "million-tokens",
        "1000000 tokens",
    ):
        return "VERIFIED"
    return "UNVERIFIED_UNIT"


def normalize_billing_usage_quantity(usage_quantity: Decimal, unit: str) -> int | None:
    """Normalize token quantities ONLY when unit is a verified token unit; never mix requests/images/Units."""
    u = unit.strip().lower()
    if u in ("tokens", "token", "input-tokens", "output-tokens", "inputtokens", "outputtokens"):
        return int(usage_quantity)
    if u in ("1k-tokens", "1k tokens", "1k_tokens"):
        return int(usage_quantity * Decimal("1000"))
    if u in (
        "1m-tokens",
        "1m tokens",
        "1m_tokens",
        "million tokens",
        "million-tokens",
        "1000000 tokens",
    ):
        return int(usage_quantity * Decimal("1000000"))
    return None


def classify_usage_type_category(
    usage_type: str,
) -> Literal[
    "uncached_input",
    "output",
    "cache_read",
    "cache_write",
    "ttl_cache_write",
    "other_token",
    "non_token",
    "unknown",
]:
    """Map Cost Explorer usage types to independent token/non-token categories."""
    ut = usage_type.lower()
    if "cache" in ut and "write" in ut and any(t in ut for t in ("ttl", "1h", "5m", "1hr")):
        return "ttl_cache_write"
    if any(k in ut for k in ("cache-read", "cacheread", "cache_read", "cached-input")):
        return "cache_read"
    if any(k in ut for k in ("cache-write", "cachewrite", "cache_write")):
        return "cache_write"
    if "output" in ut and any(k in ut for k in ("token", "inference", "unit")):
        return "output"
    if "input" in ut and any(k in ut for k in ("token", "inference", "unit")):
        return "uncached_input"
    if "token" in ut:
        return "other_token"
    if any(k in ut for k in ("request", "image", "gb-mo", "provisioned", "storage", "hour")):
        return "non_token"
    return "unknown"


def is_streaming_usage_type(usage_type: str, operation: str | None = None) -> bool | None:
    """Distinguish streaming vs non-streaming inference billing lines without inferring workload purpose."""
    combined = f"{usage_type} {operation or ''}".lower()
    if "streaming" in combined or "withresponsestream" in combined or "conversestream" in combined:
        return True
    if "invokemodelinference" in combined or "non-streaming" in combined or "converse" in combined:
        return False
    return None


def reconcile_model_alias(usage_type: str, service_name: str) -> str | None:
    """Derive a clean model alias from service_name or usage_type without inventing unverified attribution."""
    svc_alias = extract_model_alias_from_service_name(service_name)
    if svc_alias:
        return svc_alias
    ut = usage_type.lower()
    if "opus" in ut:
        return "Claude Opus"
    if "sonnet" in ut:
        return "Claude Sonnet"
    if "haiku" in ut:
        return "Claude Haiku"
    if "nova-micro" in ut or "novamicro" in ut:
        return "Amazon Nova Micro"
    if "nova-lite" in ut or "novalite" in ut:
        return "Amazon Nova Lite"
    if "nova-pro" in ut or "novapro" in ut:
        return "Amazon Nova Pro"
    if "gpt" in ut or "astra" in ut or "openai" in ut:
        return "OpenAI on Bedrock Mantle" if "mantle" in service_name.lower() else "OpenAI Model"
    return None


def calculate_cache_hit_ratio(input_tokens: int, cache_read_tokens: int) -> float | None:
    """Compute cache efficiency ONLY from token quantities (never cache-read cost / cache-write cost)."""
    denom = input_tokens + cache_read_tokens
    if denom <= 0:
        return None
    return round(cache_read_tokens / denom, 4)


def build_historical_recovery_plans(
    account_id: str, persisted_period_count: int, *, now: datetime | None = None
) -> list[AwsBoundedCostApprovalPlan]:
    """Exact bounded Cost Explorer recovery plans for the approved sync endpoint (nothing is executed).

    One monthly request spanning 12 months already covers Oct/Nov/current month, so no separate
    per-month calls are planned. Each sync call = 1 GetDimensionValues + up to ``max_pages``
    GetCostAndUsage pages, budgeted conservatively at USD 0.01 per request with a single attempt.
    """
    now = now or datetime.now(UTC)
    today = now.astimezone(UTC).date()
    first_month = (today.replace(day=1).replace(year=today.year - 1)).isoformat()
    ninety_start = (today - timedelta(days=90)).isoformat()
    end = today.isoformat()
    monthly_pages, daily_pages = 3, 5
    return [
        AwsBoundedCostApprovalPlan(
            plan_id="t13-hist-monthly-12m",
            title=f"Monthly AI billing, {first_month} to {end} (covers Oct, Nov and current month)",
            api_operations=[
                "ce:GetDimensionValues(SERVICE)",
                "ce:GetCostAndUsage(MONTHLY, SERVICE+USAGE_TYPE)",
            ],
            max_requests=1 + monthly_pages,
            max_pages=monthly_pages,
            retry_limit=0,
            estimated_cost_usd=f"${0.01 * (1 + monthly_pages):.2f}",
            scope_note=(
                f"POST /api/v1/aws/ai/billing/sync start_date={first_month} end_date={end} granularity=MONTHLY "
                f"max_pages={monthly_pages} approved=true. Account {account_id} only. Idempotent upsert; existing "
                f"{persisted_period_count} persisted period(s) are re-confirmed, not duplicated. Not executed."
            ),
        ),
        AwsBoundedCostApprovalPlan(
            plan_id="t13-hist-daily-90d",
            title=f"Daily AI billing, last 90 days ({ninety_start} to {end})",
            api_operations=[
                "ce:GetDimensionValues(SERVICE)",
                "ce:GetCostAndUsage(DAILY, SERVICE+USAGE_TYPE)",
            ],
            max_requests=1 + daily_pages,
            max_pages=daily_pages,
            retry_limit=0,
            estimated_cost_usd=f"${0.01 * (1 + daily_pages):.2f}",
            scope_note=(
                f"POST /api/v1/aws/ai/billing/sync start_date={ninety_start} end_date={end} granularity=DAILY "
                f"max_pages={daily_pages} approved=true. Up to ~90 days x service/usage-type groups; if pages are "
                "exhausted the result is marked partial (never presented as complete). Not executed."
            ),
        ),
    ]


def build_approval_plans(account_id: str, regions: list[str]) -> list[AwsBoundedCostApprovalPlan]:
    reg_str = ", ".join(regions)
    return [
        AwsBoundedCostApprovalPlan(
            plan_id="plan-cw-historical-455d",
            title="Historical CloudWatch Token Metric Recovery (Up to 455 Days)",
            api_operations=["cloudwatch:GetMetricStatistics (AWS/Bedrock & AWS/BedrockMantle)"],
            max_requests=12,
            max_pages=1,
            retry_limit=1,
            estimated_cost_usd="< $0.001 (bounded to billed/known model IDs only)",
            scope_note=f"Restricted to {reg_str} and known/billed models; never queries every catalog model.",
        ),
        AwsBoundedCostApprovalPlan(
            plan_id="plan-ce-ai-billing",
            title="Cost Explorer AI Billing & UsageQuantity Retrieval",
            api_operations=["ce:GetCostAndUsage (GroupBy SERVICE, USAGE_TYPE)"],
            max_requests=2,
            max_pages=1,
            retry_limit=1,
            estimated_cost_usd="$0.02 ($0.01 per Cost Explorer API call)",
            scope_note=f"Account {account_id}; retrieves UnblendedCost, BlendedCost, UsageQuantity, and Units.",
        ),
        AwsBoundedCostApprovalPlan(
            plan_id="plan-logs-metadata",
            title="Authorized Bedrock Invocation Log Metadata Retrieval",
            api_operations=["logs:FilterLogEvents (/aws/bedrock/finops-telemetry)"],
            max_requests=2,
            max_pages=1,
            retry_limit=1,
            estimated_cost_usd="$0.00 (no Logs Insights query)",
            scope_note="Allowlisted operational fields only; prompts and responses excluded at adapter boundary.",
        ),
    ]


class AwsAiTokenFinOpsService:
    """AWS Bedrock Runtime, Mantle, Invocation Logs, Pricing & Token Optimization Engine."""

    def __init__(self, settings: Settings | None = None) -> None:
        self.settings = settings or get_settings()

    def _client_kwargs(self) -> dict[str, Any]:
        ca_bundle = (
            getattr(self.settings, "ssl_ca_bundle", None)
            or os.getenv("REQUESTS_CA_BUNDLE")
            or os.getenv("SSL_CERT_FILE")
        )
        kwargs: dict[str, Any] = {"timeout": 20.0}
        if ca_bundle and os.path.exists(ca_bundle):
            kwargs["verify"] = ca_bundle
        return kwargs

    async def _get_rest(
        self,
        client: httpx.AsyncClient,
        creds: AwsCredentials,
        *,
        service: str,
        region: str,
        url: str,
    ) -> httpx.Response:
        signed = sign_aws_request(
            method="GET",
            url=url,
            headers={},
            body="",
            access_key_id=creds.access_key_id,
            secret_access_key=creds.secret_access_key,
            region=region,
            service=service,
            session_token=creds.session_token,
        )
        return await client.get(url, headers=signed)

    async def _post_json(
        self,
        client: httpx.AsyncClient,
        creds: AwsCredentials,
        *,
        service: str,
        host_prefix: str,
        region: str,
        target: str,
        payload: dict[str, Any],
    ) -> dict[str, Any]:
        endpoint = f"https://{host_prefix}.{region}.amazonaws.com/"
        body = json.dumps(payload)
        headers = {"Content-Type": "application/x-amz-json-1.1", "X-Amz-Target": target}
        signed = sign_aws_request(
            method="POST",
            url=endpoint,
            headers=headers,
            body=body,
            access_key_id=creds.access_key_id,
            secret_access_key=creds.secret_access_key,
            region=region,
            service=service,
            session_token=creds.session_token,
        )
        resp = await client.post(endpoint, headers=signed, content=body)
        if resp.status_code != 200:
            raise RuntimeError(f"{service}.{target} HTTP {resp.status_code}")
        return dict(resp.json())

    # ------------------------------------------------------------------
    # Public Entry Point
    # ------------------------------------------------------------------

    async def get_token_economics(
        self,
        db: AsyncSession,
        creds: AwsCredentials | None,
        *,
        owner_key: str,
        tenant_id: str,
        connection_id: str,
        account_id: str,
        regions: list[str] | None = None,
        date_range_preset: str = "auto",
        start_date: str | None = None,
        end_date: str | None = None,
        refresh: bool = False,
    ) -> AwsAiTokenEconomicsResponse:
        target_regions = [r for r in (regions or list(VERIFIED_AI_REGIONS)) if r]
        billing_summary, billing_coverage, interval = await self._load_billing_view(
            db,
            owner_key=owner_key,
            connection_id=connection_id,
            date_range_preset=date_range_preset,
            start_date=start_date,
            end_date=end_date,
        )
        if not refresh:
            cached = await self._load_persisted(
                db,
                owner_key=owner_key,
                tenant_id=tenant_id,
                connection_id=connection_id,
                account_id=account_id,
                regions=target_regions,
                date_range_preset=date_range_preset,
                billing_summary=billing_summary,
                billing_coverage=billing_coverage,
                interval=interval,
            )
            if cached is not None:
                return cached

        if creds is None:
            return AwsAiTokenEconomicsResponse(
                account_id=account_id,
                connection_id=connection_id,
                scanned_regions=target_regions,
                date_range_preset=date_range_preset,
                data_source="persisted_cache",
                availability_state="AUTHENTICATION_EXPIRED",
                billing_coverage=billing_coverage,
                billing_telemetry_banner=(
                    "Billing data available; operational token telemetry unavailable"
                    if billing_summary.has_billing_data
                    else "Operational token telemetry unavailable"
                ),
                source_states={
                    "historical_billing": self._billing_state(billing_summary, billing_coverage),
                    "bedrock_runtime_metrics": "not_queried",
                    "bedrock_mantle_metrics": "not_queried",
                    "invocation_logging_config": "not_queried",
                    "invocation_log_delivery": "not_queried",
                    "pricing": "partial_data",
                    "optimization_evidence": "available"
                    if billing_summary.has_billing_data
                    else "no_data_observed",
                },
                status_message="AWS credentials unavailable or expired; refresh requires active read-only credentials.",
                billing_summary=billing_summary,
                approval_plans=build_approval_plans(account_id, target_regions),
                historical_recovery_plans=build_historical_recovery_plans(
                    account_id, len(billing_coverage.available_periods)
                ),
                reconciliation=AwsTokenReconciliationSummary(
                    reconciliation_note="Credentials unavailable; no live reconciliation performed."
                ),
                pricing_rates=list(AWS_BEDROCK_PRICING_CATALOG),
                observed_billed_spend_usd=billing_summary.observed_billed_spend_usd,
                controlled_inference_plan=AwsControlledInferenceAcceptancePlan(),
                access_restrictions=["AWS credentials expired or unavailable."],
            )

        catalog: list[AwsAiCatalogSummary] = []
        invocations: list[AwsBedrockInvocationMetadataItem] = []
        runtime_cnt = 0
        mantle_cnt = 0
        cw_discovery: dict[str, list[MetricDiscovery]] = {
            RUNTIME_ADAPTER.key: [],
            MANTLE_ADAPTER.key: [],
        }
        restrictions: list[str] = []

        async with httpx.AsyncClient(**self._client_kwargs()) as client:
            for reg in target_regions:
                fm_cnt = 0
                ip_cnt = 0
                sample_ips: list[str] = []
                pt_cnt = 0
                sm_cnt = 0
                ag_cnt = 0
                kb_cnt = 0
                log_cfg = False
                log_group: str | None = None

                try:
                    r_fm = await self._get_rest(
                        client,
                        creds,
                        service="bedrock",
                        region=reg,
                        url=f"https://bedrock.{reg}.amazonaws.com/foundation-models",
                    )
                    if r_fm.status_code == 200:
                        fm_cnt = len(r_fm.json().get("modelSummaries") or [])
                except Exception as exc:
                    restrictions.append(f"bedrock.ListFoundationModels in {reg}: {exc}")

                try:
                    r_ip = await self._get_rest(
                        client,
                        creds,
                        service="bedrock",
                        region=reg,
                        url=f"https://bedrock.{reg}.amazonaws.com/inference-profiles?maxResults=50",
                    )
                    if r_ip.status_code == 200:
                        ips = r_ip.json().get("inferenceProfileSummaries") or []
                        ip_cnt = len(ips)
                        sample_ips = [
                            str(x.get("inferenceProfileId"))
                            for x in ips[:5]
                            if x.get("inferenceProfileId")
                        ]
                except Exception as exc:
                    restrictions.append(f"bedrock.ListInferenceProfiles in {reg}: {exc}")

                try:
                    r_pt = await self._get_rest(
                        client,
                        creds,
                        service="bedrock",
                        region=reg,
                        url=f"https://bedrock.{reg}.amazonaws.com/provisioned-model-throughputs?maxResults=25",
                    )
                    if r_pt.status_code == 200:
                        pt_cnt = len(r_pt.json().get("provisionedModelSummaries") or [])
                except Exception:
                    pass

                try:
                    r_lg = await self._get_rest(
                        client,
                        creds,
                        service="bedrock",
                        region=reg,
                        url=f"https://bedrock.{reg}.amazonaws.com/logging/modelinvocations",
                    )
                    if r_lg.status_code == 200:
                        cw_cfg = (r_lg.json().get("loggingConfig") or {}).get(
                            "cloudWatchConfig"
                        ) or {}
                        if cw_cfg.get("logGroupName"):
                            log_cfg = True
                            log_group = str(cw_cfg["logGroupName"])
                except Exception as exc:
                    restrictions.append(
                        f"bedrock.GetModelInvocationLoggingConfiguration in {reg}: {exc}"
                    )

                try:
                    r_sm = await self._post_json(
                        client,
                        creds,
                        service="sagemaker",
                        host_prefix="api.sagemaker",
                        region=reg,
                        target="SageMaker.ListEndpoints",
                        payload={"MaxResults": 25},
                    )
                    sm_cnt = len(r_sm.get("Endpoints") or [])
                except Exception:
                    pass

                try:
                    r_ag = await self._get_rest(
                        client,
                        creds,
                        service="bedrock-agent",
                        region=reg,
                        url=f"https://bedrock-agent.{reg}.amazonaws.com/agents?maxResults=25",
                    )
                    if r_ag.status_code == 200:
                        ag_cnt = len(r_ag.json().get("agentSummaries") or [])
                except Exception:
                    pass

                try:
                    r_kb = await self._get_rest(
                        client,
                        creds,
                        service="bedrock-agent",
                        region=reg,
                        url=f"https://bedrock-agent.{reg}.amazonaws.com/knowledgebases?maxResults=25",
                    )
                    if r_kb.status_code == 200:
                        kb_cnt = len(r_kb.json().get("knowledgeBaseSummaries") or [])
                except Exception:
                    pass

                for adapter in (RUNTIME_ADAPTER, MANTLE_ADAPTER):
                    disc = await discover_metrics(client, creds, reg, adapter)
                    cw_discovery[adapter.key].append(disc)
                    if adapter is RUNTIME_ADAPTER:
                        runtime_cnt += disc.descriptor_count or 0
                    else:
                        mantle_cnt += disc.descriptor_count or 0
                    if disc.state in ("access_denied", "network_failure", "provider_error"):
                        restrictions.append(
                            f"cloudwatch.ListMetrics({adapter.namespace}) in {reg}: {disc.state} ({disc.evidence})"
                        )

                if log_cfg and log_group:
                    try:
                        logs_res = await self._post_json(
                            client,
                            creds,
                            service="logs",
                            host_prefix="logs",
                            region=reg,
                            target="Logs_20140328.FilterLogEvents",
                            payload={"logGroupName": log_group, "limit": 50},
                        )
                        for ev in logs_res.get("events") or []:
                            item = extract_bedrock_invocation_metadata(
                                str(ev.get("message") or ""), ev.get("timestamp"), reg
                            )
                            if item is not None:
                                invocations.append(item)
                    except Exception as exc:
                        restrictions.append(f"logs.FilterLogEvents({log_group}) in {reg}: {exc}")

                catalog.append(
                    AwsAiCatalogSummary(
                        region=reg,
                        foundation_models_count=fm_cnt,
                        inference_profiles_count=ip_cnt,
                        sample_inference_profiles=sample_ips,
                        provisioned_throughputs_count=pt_cnt,
                        sagemaker_endpoints_count=sm_cnt,
                        agents_count=ag_cnt,
                        knowledge_bases_count=kb_cnt,
                        logging_configured=log_cfg,
                        log_group_name=log_group,
                    )
                )

        now = datetime.now(UTC)
        await self._persist_invocations(
            db,
            owner_key=owner_key,
            tenant_id=tenant_id,
            connection_id=connection_id,
            account_id=account_id,
            invocations=invocations,
            synced_at=now,
        )
        # Persist everything collected, but scope displayed operational totals to the selected interval.
        invocations = [i for i in invocations if interval.start <= i.timestamp < interval.end]

        operational = await self._load_operational_metrics(
            db, owner_key=owner_key, connection_id=connection_id, interval=interval
        )
        return self._assemble_response(
            operational=operational,
            billing_coverage=billing_coverage,
            tenant_id=tenant_id,
            connection_id=connection_id,
            account_id=account_id,
            regions=target_regions,
            date_range_preset=date_range_preset,
            data_source="live_aws_sdk",
            catalog=catalog,
            invocations=invocations,
            runtime_cnt=runtime_cnt,
            mantle_cnt=mantle_cnt,
            cw_discovery=cw_discovery,
            billing_summary=billing_summary,
            restrictions=restrictions,
            synced_at=now,
        )

    async def _persist_metric_result(
        self,
        db: AsyncSession,
        owner_key: str,
        connection_id: str,
        region: str,
        adapter: Any,
        plan: Any,
        r: Any,
        run_id: str,
    ) -> None:
        """Persist the queried window (even when empty) and every real datapoint, idempotently."""
        existing_q = (
            await db.execute(
                select(AwsAiMetricQueryModel).where(
                    AwsAiMetricQueryModel.owner_key == owner_key,
                    AwsAiMetricQueryModel.connection_id == connection_id,
                    AwsAiMetricQueryModel.region == region,
                    AwsAiMetricQueryModel.namespace == adapter.namespace,
                    AwsAiMetricQueryModel.window_start == plan.start,
                    AwsAiMetricQueryModel.window_end == plan.end,
                    AwsAiMetricQueryModel.period_seconds == plan.period_seconds,
                )
            )
        ).scalar_one_or_none()
        fields = {
            "state": r.state,
            "datapoint_count": r.datapoint_count,
            "pages": r.pages,
            "evidence": r.evidence[:300],
            "sync_run_id": run_id,
            "retrieved_at": datetime.now(UTC),
        }
        if existing_q is None:
            db.add(
                AwsAiMetricQueryModel(
                    id=uuid.uuid4(),
                    owner_key=owner_key,
                    connection_id=connection_id,
                    region=region,
                    namespace=adapter.namespace,
                    window_start=plan.start,
                    window_end=plan.end,
                    period_seconds=plan.period_seconds,
                    **fields,
                )
            )
        else:
            for k, v in fields.items():
                setattr(existing_q, k, v)
        stats = {s.metric: s.stat for s in adapter.specs}
        for label, pts in r.series.items():
            metric, scope = label.split("|", 1)
            if scope != "ALL":
                continue
            for ts_raw, value in pts:
                ts = datetime.fromisoformat(ts_raw.replace("Z", "+00:00"))
                dup = (
                    await db.execute(
                        select(AwsAiMetricDatapointModel.id).where(
                            AwsAiMetricDatapointModel.owner_key == owner_key,
                            AwsAiMetricDatapointModel.connection_id == connection_id,
                            AwsAiMetricDatapointModel.region == region,
                            AwsAiMetricDatapointModel.namespace == adapter.namespace,
                            AwsAiMetricDatapointModel.metric_name == metric,
                            AwsAiMetricDatapointModel.statistic == stats.get(metric, "Sum"),
                            AwsAiMetricDatapointModel.period_seconds == plan.period_seconds,
                            AwsAiMetricDatapointModel.ts == ts,
                        )
                    )
                ).first()
                if dup is None:
                    db.add(
                        AwsAiMetricDatapointModel(
                            id=uuid.uuid4(),
                            owner_key=owner_key,
                            connection_id=connection_id,
                            region=region,
                            namespace=adapter.namespace,
                            metric_name=metric,
                            statistic=stats.get(metric, "Sum"),
                            period_seconds=plan.period_seconds,
                            ts=ts,
                            value=value,
                            sync_run_id=run_id,
                        )
                    )
        await db.commit()

    async def _load_operational_metrics(
        self, db: AsyncSession, *, owner_key: str, connection_id: str, interval: ResolvedInterval
    ) -> AwsOperationalMetricsSummary | None:
        """Persisted CloudWatch evidence scoped to the selected interval. Never triggers a provider call."""
        queries = (
            (
                await db.execute(
                    select(AwsAiMetricQueryModel).where(
                        AwsAiMetricQueryModel.owner_key == owner_key,
                        AwsAiMetricQueryModel.connection_id == connection_id,
                        AwsAiMetricQueryModel.window_start < interval.end,
                        AwsAiMetricQueryModel.window_end > interval.start,
                    )
                )
            )
            .scalars()
            .all()
        )
        if not queries:
            return None
        points = (
            (
                await db.execute(
                    select(AwsAiMetricDatapointModel).where(
                        AwsAiMetricDatapointModel.owner_key == owner_key,
                        AwsAiMetricDatapointModel.connection_id == connection_id,
                        AwsAiMetricDatapointModel.ts >= interval.start,
                        AwsAiMetricDatapointModel.ts < interval.end,
                    )
                )
            )
            .scalars()
            .all()
        )
        latest: dict[tuple[str, str], AwsAiMetricQueryModel] = {}
        for q in queries:
            k = (q.region, q.namespace)
            if k not in latest or q.retrieved_at > latest[k].retrieved_at:
                latest[k] = q
        day_map = {
            "Invocations": "invocations",
            "Inferences": "invocations",
            "InputTokenCount": "input_tokens",
            "TotalInputTokens": "input_tokens",
            "OutputTokenCount": "output_tokens",
            "TotalOutputTokens": "output_tokens",
            "CacheReadInputTokenCount": "cache_read_tokens",
            "CacheWriteInputTokenCount": "cache_write_tokens",
        }
        sources: list[AwsOperationalSourceSummary] = []
        daily: dict[tuple[str, str, str], dict[str, Decimal]] = {}
        for (region, namespace), q in sorted(latest.items()):
            mine = [p for p in points if p.region == region and p.namespace == namespace]
            covers = q.window_start <= interval.start and q.window_end >= interval.end
            totals: dict[str, Decimal] = {}
            lat_vals: list[Decimal] = []
            for p in mine:
                if p.metric_name == "InvocationLatency":
                    lat_vals.append(Decimal(str(p.value)))
                elif p.statistic == "Sum":
                    totals[p.metric_name] = totals.get(p.metric_name, Decimal("0")) + Decimal(
                        str(p.value)
                    )
                    key = day_map.get(p.metric_name)
                    if key:
                        d = daily.setdefault(
                            (p.ts.astimezone(UTC).date().isoformat(), region, namespace), {}
                        )
                        d[key] = d.get(key, Decimal("0")) + Decimal(str(p.value))
            if q.state in (
                "access_denied",
                "network_failure",
                "provider_error",
                "unsupported_metric",
            ):
                state, note = q.state, q.evidence
            elif not covers:
                state, note = (
                    "partial_data",
                    "The approved query window covers only part of the selected interval.",
                )
            elif mine:
                state, note = "available", ""
            else:
                state, note = (
                    "no_datapoints",
                    "Queried successfully; CloudWatch returned no datapoints for this interval (not proof of zero use).",
                )
            sources.append(
                AwsOperationalSourceSummary(
                    region=region,
                    namespace=namespace,
                    state=state,
                    window_start=q.window_start,
                    window_end=q.window_end,
                    retrieved_at=q.retrieved_at,
                    datapoint_count=len(mine),
                    totals=totals,
                    average_latency_ms=(sum(lat_vals, Decimal("0")) / len(lat_vals))
                    if lat_vals
                    else None,
                    note=note,
                )
            )
        daily_pts = [
            AwsOperationalDailyPoint(date=k[0], region=k[1], namespace=k[2], **v)
            for k, v in sorted(daily.items())
        ]
        return AwsOperationalMetricsSummary(sources=sources, daily=daily_pts)

    @staticmethod
    def _ops_state(ops: AwsOperationalMetricsSummary | None, namespace: str) -> str | None:
        if ops is None:
            return None
        states = [s.state for s in ops.sources if s.namespace == namespace]
        if not states:
            return None
        for wanted in (
            "available",
            "partial_data",
            "access_denied",
            "network_failure",
            "provider_error",
            "unsupported_metric",
            "no_datapoints",
        ):
            if wanted in states:
                return wanted
        return "not_queried"

    @staticmethod
    def _cw_state(cw: dict[str, list[MetricDiscovery]] | None, key: str) -> str:
        """Aggregate per-region discovery into one honest state; descriptors never imply datapoints."""
        if not cw or not cw.get(key):
            return "not_queried"
        results = cw[key]
        for failure in ("access_denied", "network_failure", "provider_error"):
            if any(r.state == failure for r in results):
                return failure
        if all(r.state == "no_descriptors" for r in results):
            return "no_descriptors"
        # Descriptors exist but datapoints are only fetched through the approved GetMetricData plan.
        return "partial_data"

    @staticmethod
    def _billing_state(
        summary: AwsAiHistoricalBillingSummary, cov: AwsBillingCoverage | None
    ) -> str:
        if cov is None:
            return "available" if summary.has_billing_data else "approval_required"
        return {
            "available": "available",
            "incomplete_coverage": "partial_data",
            "estimated_only": "partial_data",
            "no_records_in_interval": "no_data_observed",
            "approval_required": "approval_required",
        }[cov.data_state]

    @staticmethod
    def _state_details(
        source_states: dict[str, str],
        data_source: str,
        billing_summary: AwsAiHistoricalBillingSummary,
        synced_at: datetime | None,
    ) -> dict[str, AwsSourceStateDetail]:
        """Distinguish live-observed, persisted-historical and never-collected source states."""
        live = data_source == "live_aws_sdk"
        details: dict[str, AwsSourceStateDetail] = {}
        for key, state in source_states.items():
            if key in ("historical_billing", "optimization_evidence", "pricing"):
                details[key] = AwsSourceStateDetail(
                    state=state,
                    origin="persisted_historical",
                    observed_at=billing_summary.last_sync_at,
                    note="Derived from persisted billing snapshots and the static pricing catalog.",
                )
            elif state == "not_queried":
                details[key] = AwsSourceStateDetail(
                    state=state,
                    origin="not_collected",
                    note="Not collected in this read. No claim is made about the provider-side state; "
                    "run an approved refresh to observe it.",
                )
            else:
                details[key] = AwsSourceStateDetail(
                    state=state,
                    origin="live" if live else "persisted_historical",
                    observed_at=synced_at,
                )
        return details

    def _assemble_response(
        self,
        *,
        tenant_id: str,
        connection_id: str,
        account_id: str,
        regions: list[str],
        date_range_preset: str,
        data_source: Literal["live_aws_sdk", "persisted_cache"],
        catalog: list[AwsAiCatalogSummary],
        invocations: list[AwsBedrockInvocationMetadataItem],
        runtime_cnt: int,
        mantle_cnt: int,
        billing_summary: AwsAiHistoricalBillingSummary,
        restrictions: list[str],
        synced_at: datetime | None,
        billing_coverage: AwsBillingCoverage | None = None,
        cw_discovery: dict[str, list[MetricDiscovery]] | None = None,
        operational: AwsOperationalMetricsSummary | None = None,
    ) -> AwsAiTokenEconomicsResponse:
        in_sum = sum(i.input_tokens for i in invocations)
        out_sum = sum(i.output_tokens for i in invocations)
        cr_sum = sum(i.cache_read_input_tokens for i in invocations)
        cw_sum = sum(i.cache_write_input_tokens for i in invocations)
        priced_costs = [
            i.estimated_cost_usd for i in invocations if i.estimated_cost_usd is not None
        ]
        est_total = sum(priced_costs, Decimal("0")) if priced_costs else None

        any_logging = any(c.logging_configured for c in catalog)
        state: TokenDataAvailabilityState
        if invocations:
            state = (
                "LIVE_DATA_AVAILABLE"
                if data_source == "live_aws_sdk"
                else "PERSISTED_DATA_AVAILABLE"
            )
            msg = f"Observed {len(invocations)} Bedrock invocation operational record(s) across {', '.join(regions)}."
        elif any_logging or data_source == "live_aws_sdk":
            state = (
                "LOGGING_CONFIGURED_NO_USAGE_OBSERVED"
                if any_logging
                else "NO_DATA_IN_VERIFIED_PERIOD"
            )
            msg = (
                "Bedrock invocation logging is configured (/aws/bedrock/finops-telemetry), "
                "but zero genuine model invocations have been observed yet."
            )
        else:
            state = "NOT_YET_VERIFIED"
            msg = "No persisted Bedrock token telemetry in cache; click Refresh to inspect."

        recs = self.build_token_optimizations(
            invocations=invocations,
            catalog=catalog,
            billing_summary=billing_summary,
        )
        plan = AwsControlledInferenceAcceptancePlan() if not invocations else None

        logged_regions = sum(1 for c in catalog if c.logging_configured)
        logging_cfg_state = (
            "available"
            if catalog and logged_regions == len(catalog)
            else (
                "partial_data"
                if logged_regions > 0
                else ("not_configured" if catalog else "not_queried")
            )
        )
        source_states = {
            "historical_billing": self._billing_state(billing_summary, billing_coverage),
            "bedrock_runtime_metrics": (
                self._ops_state(operational, RUNTIME_ADAPTER.namespace)
                if not cw_discovery
                else None
            )
            or self._cw_state(cw_discovery, RUNTIME_ADAPTER.key),
            "bedrock_mantle_metrics": (
                self._ops_state(operational, MANTLE_ADAPTER.namespace) if not cw_discovery else None
            )
            or self._cw_state(cw_discovery, MANTLE_ADAPTER.key),
            "invocation_logging_config": logging_cfg_state,
            "invocation_log_delivery": (
                "available"
                if invocations
                else (
                    "no_data_observed"
                    if logged_regions > 0
                    else ("not_configured" if catalog else "not_queried")
                )
            ),
            "pricing": "available"
            if (invocations and all(i.pricing_status == "PRICED" for i in invocations))
            else "partial_data",
            "optimization_evidence": "available"
            if (invocations or billing_summary.has_billing_data)
            else "no_data_observed",
        }

        norm: list[MultiCloudTokenUsageItem] = []
        for inv in invocations[:50]:
            norm.append(
                MultiCloudTokenUsageItem(
                    tenant_id=tenant_id,
                    connection_id=connection_id,
                    account_or_scope_id=account_id,
                    provider="aws",
                    service="Amazon Bedrock",
                    region=inv.region,
                    model_id=inv.model_id,
                    usage_category="input_tokens",
                    quantity=inv.input_tokens,
                    requests_count=1,
                    telemetry_source="Bedrock Model Invocation Logs",
                    pricing_source="AWS Bedrock Official On-Demand Pricing Catalog"
                    if inv.pricing_status == "PRICED"
                    else None,
                    estimated_cost_usd=inv.estimated_cost_usd,
                    coverage_note="Request-level operational metadata (prompts/responses excluded).",
                    collected_at=inv.timestamp,
                    availability_state=state,
                )
            )

        banner = (
            "Live/Persisted operational telemetry and billing aligned"
            if (invocations and billing_summary.has_billing_data)
            else "Billing data available; operational token telemetry unavailable"
            if billing_summary.has_billing_data
            else "Operational token telemetry unavailable"
            if not invocations
            else "Operational token telemetry available"
        )

        return AwsAiTokenEconomicsResponse(
            account_id=account_id,
            connection_id=connection_id,
            scanned_regions=regions,
            date_range_preset=date_range_preset,
            data_source=data_source,
            availability_state=state,
            source_states=source_states,
            source_state_details=self._state_details(
                source_states, data_source, billing_summary, synced_at
            ),
            billing_coverage=billing_coverage,
            operational_metrics=operational,
            effective_pricing=(
                compute_effective_pricing(
                    billing_summary.items,
                    {p.model_name.lower() for p in AWS_BEDROCK_PRICING_CATALOG},
                )
                if billing_summary.has_billing_data
                else None
            ),
            savings_scenarios=(
                build_default_scenarios(
                    billing_summary.by_token_category, billing_summary.observed_billed_spend_usd
                )
                if billing_summary.has_billing_data
                else []
            ),
            billing_telemetry_banner=banner,
            status_message=msg,
            billing_summary=billing_summary,
            approval_plans=build_approval_plans(account_id, regions),
            historical_recovery_plans=build_historical_recovery_plans(
                account_id, len(billing_coverage.available_periods) if billing_coverage else 0
            ),
            catalog_by_region=catalog,
            runtime_metrics_count=runtime_cnt,
            mantle_metrics_count=mantle_cnt,
            normalized_usage=norm,
            invocation_records=invocations,
            reconciliation=AwsTokenReconciliationSummary(
                logs_total_input_tokens=in_sum,
                logs_total_output_tokens=out_sum,
                logs_total_cache_read_tokens=cr_sum,
                logs_total_cache_write_tokens=cw_sum,
                double_counting_prevented=True,
                reconciliation_note="Logs provide request-level attribution; CloudWatch provides aggregate metrics. Both are never summed.",
            ),
            pricing_rates=list(AWS_BEDROCK_PRICING_CATALOG),
            total_input_tokens=in_sum,
            total_output_tokens=out_sum,
            total_cache_read_tokens=cr_sum,
            total_cache_write_tokens=cw_sum,
            total_requests=len(invocations),
            observed_billed_spend_usd=billing_summary.observed_billed_spend_usd,
            catalog_estimated_cost_usd=est_total,
            optimization_recommendations=recs,
            controlled_inference_plan=plan,
            access_restrictions=restrictions,
            last_synced_at=synced_at,
        )

    @staticmethod
    def build_token_optimizations(
        *,
        invocations: list[AwsBedrockInvocationMetadataItem],
        catalog: list[AwsAiCatalogSummary],
        billing_summary: AwsAiHistoricalBillingSummary | None = None,
    ) -> list[AwsTokenOptimizationRecommendation]:
        recs: list[AwsTokenOptimizationRecommendation] = []
        if not invocations:
            if (
                billing_summary
                and billing_summary.has_billing_data
                and billing_summary.observed_billed_spend_usd
            ):
                total_spend = billing_summary.observed_billed_spend_usd
                top_model, top_cost = max(
                    billing_summary.by_model.items(),
                    key=lambda kv: kv[1],
                    default=("Unknown", Decimal("0")),
                )
                top_share_pct = (
                    (top_cost / total_spend * Decimal("100")).quantize(
                        Decimal("0.1"), rounding=ROUND_HALF_UP
                    )
                    if total_spend > 0
                    else Decimal("0")
                )
                cache_read_cost = billing_summary.by_token_category.get("cache_read", Decimal("0"))
                cache_write_cost = billing_summary.by_token_category.get(
                    "cache_write", Decimal("0")
                ) + billing_summary.by_token_category.get("ttl_cache_write", Decimal("0"))
                cache_spend_share = (
                    ((cache_read_cost + cache_write_cost) / total_spend * Decimal("100")).quantize(
                        Decimal("0.1"), rounding=ROUND_HALF_UP
                    )
                    if total_spend > 0
                    else Decimal("0")
                )
                output_cost = billing_summary.by_token_category.get("output", Decimal("0"))
                recs.append(
                    AwsTokenOptimizationRecommendation(
                        recommendation_id="t11a-hist-model-concentration",
                        category="model_routing",
                        affected_workload_or_model=top_model,
                        current_evidence=(
                            f"Historical billing ({billing_summary.billing_period_label}): {top_model} accounts for "
                            f"${top_cost:.4f} ({top_share_pct}% of ${total_spend:.4f} total billed AI spend)."
                        ),
                        identified_issue="High spend concentration on a frontier model without request-level complexity telemetry.",
                        proposed_change=(
                            f"Evaluate routing simple/classification traffic from {top_model} to a lower-cost tier "
                            "after offline workload quality evaluation."
                        ),
                        applicable_model_capability="Cross-model routing / Amazon Bedrock Inference Profiles",
                        technical_impact="Potential unit-cost reduction for low-complexity prompts; requires quality gate.",
                        financial_calculation=(
                            f"Scenario estimate only (not realized savings): observed spend=${total_spend:.4f}; "
                            "savings=null until per-model catalog rates & workload quality eval exist."
                        ),
                        estimated_savings_usd=None,
                        risk="Medium — requires output quality validation before routing.",
                        quality_validation_requirements="Run side-by-side accuracy & latency evaluation on representative prompts.",
                        implementation_steps=[
                            "Segment requests by prompt complexity using application inference profiles.",
                            "Benchmark candidate lower-cost model on 100+ historical tasks.",
                        ],
                        confidence="medium",
                        limitations="Derived from aggregate billing only; no request-level latency or quality telemetry.",
                    )
                )
                if cache_read_cost > 0 or cache_write_cost > 0:
                    recs.append(
                        AwsTokenOptimizationRecommendation(
                            recommendation_id="t11a-hist-cache-economics",
                            category="prompt_caching",
                            affected_workload_or_model="Cached Bedrock Workloads",
                            current_evidence=(
                                f"Aggregate billing-derived cache spend share is {cache_spend_share}% "
                                f"(cache_read=${cache_read_cost:.4f}, cache_write=${cache_write_cost:.4f} of ${total_spend:.4f}). "
                                "Note: aggregate cache expenditure share is NOT request-level cache hit rate."
                            ),
                            identified_issue="Verify cache TTL alignment and cache-write frequency; high cache spend share can indicate active discount usage rather than inefficiency.",
                            proposed_change="Audit cache-write vs cache-read token ratios once CloudWatch/invocation telemetry is available.",
                            applicable_model_capability="Amazon Bedrock Prompt Caching & TTL Tiers",
                            technical_impact="Avoids premature cache removal that would increase uncached input costs.",
                            financial_calculation=(
                                "Scenario analysis only: no uncached counterfactual or realized savings claimed (savings=null)."
                            ),
                            estimated_savings_usd=None,
                            risk="Low — diagnostic review only.",
                            quality_validation_requirements="Compare uncached counterfactual cost before modifying cache checkpoints.",
                            implementation_steps=[
                                "Measure request-level cache_read / (input + cache_read) ratio when live telemetry runs.",
                                "Verify TTL (5m vs 1h) matches request cadence.",
                            ],
                            confidence="medium",
                            limitations="Billing-derived expenditure share is distinct from request-level cache hit rate.",
                        )
                    )
                if output_cost > 0:
                    recs.append(
                        AwsTokenOptimizationRecommendation(
                            recommendation_id="t11a-hist-output-capping",
                            category="output_token_limit_review",
                            affected_workload_or_model="Billed Output Generation",
                            current_evidence=f"Observed billed output token expenditure: ${output_cost:.4f}.",
                            identified_issue="Output tokens carry higher per-token rates than input/cache-read tokens.",
                            proposed_change="Scenario assumption: review maxTokens limits and structured concise output formatting.",
                            applicable_model_capability="Bedrock Converse / InvokeModel maxTokens & Stop Sequences",
                            technical_impact="Caps runaway verbosity without altering input context.",
                            financial_calculation=(
                                f"Hypothetical scenario assumption (15% output reduction = ${(output_cost * Decimal('0.15')):.4f}/period); "
                                "reported as scenario only (savings=null, not realized)."
                            ),
                            estimated_savings_usd=None,
                            risk="Low — validate truncation does not clip required JSON/text.",
                            quality_validation_requirements="Confirm stop_reason != max_tokens on production payloads.",
                            implementation_steps=[
                                "Inspect p95 output token length once operational logging is enabled.",
                                "Set task-specific maxTokens bounds.",
                            ],
                            confidence="low",
                            limitations="Output reduction percentage is an explicit scenario assumption, not observed telemetry.",
                        )
                    )
                return recs

            logged_regs = [
                c.log_group_name for c in catalog if c.logging_configured and c.log_group_name
            ]
            lg_note = logged_regs[0] if logged_regs else "/aws/bedrock/finops-telemetry"
            recs.append(
                AwsTokenOptimizationRecommendation(
                    recommendation_id="t1-opt-cost-allocation-baseline",
                    category="cost_allocation",
                    affected_workload_or_model="Amazon Bedrock (Account-wide)",
                    current_evidence=f"0 model invocation records observed; logging configured ({lg_note}).",
                    identified_issue="Insufficient live invocation volume to quantify token savings.",
                    proposed_change="Preserve invocation logging with 7-day retention and tag inference profiles / applications before scaling AI workloads.",
                    applicable_model_capability="Bedrock Invocation Logging & Application Inference Profiles",
                    technical_impact="Enables model-level and application-level cost attribution once workloads run.",
                    financial_calculation="Unquantifiable until genuine invocation telemetry is observed (savings=null).",
                    estimated_savings_usd=None,
                    risk="Low — observability hygiene only.",
                    quality_validation_requirements="Confirm logging validation events are excluded from usage metrics.",
                    implementation_steps=[
                        "Approve controlled synthetic acceptance test or run real workload.",
                        "Verify Cost Explorer Bedrock service tags once billed usage appears.",
                    ],
                    confidence="high",
                    limitations="Savings cannot be quantified with zero observed token usage.",
                )
            )
            return recs

        total_in = sum(i.input_tokens for i in invocations)
        total_cr = sum(i.cache_read_input_tokens for i in invocations)
        if total_in >= 2000 and total_cr == 0:
            recs.append(
                AwsTokenOptimizationRecommendation(
                    recommendation_id="t1-opt-prompt-caching",
                    category="prompt_caching",
                    affected_workload_or_model=invocations[0].model_id,
                    current_evidence=f"{total_in} input tokens observed with 0 cache-read tokens.",
                    identified_issue="Repeated system prompts or static context may be billed at full input rate.",
                    proposed_change="Evaluate Bedrock Prompt Caching for static system prefixes >= 1,024 tokens.",
                    applicable_model_capability="Amazon Bedrock Prompt Caching (supported models)",
                    technical_impact="Reduces repeated prompt processing latency and input token spend.",
                    financial_calculation="Savings unquantified without cache-hit ratio measurement (savings=null).",
                    estimated_savings_usd=None,
                    risk="Low — requires minimum prefix length and TTL alignment.",
                    quality_validation_requirements="Run eval suite to verify identical outputs with cached prefixes.",
                    implementation_steps=[
                        "Identify static system prompt blocks > 1,024 tokens.",
                        "Enable cache checkpoints in Converse/InvokeModel requests.",
                    ],
                    confidence="medium",
                    limitations="Requires repeated prefix traffic to realize cache-read discounts.",
                )
            )
        return recs

    async def _persist_invocations(
        self,
        db: AsyncSession,
        *,
        owner_key: str,
        tenant_id: str,
        connection_id: str,
        account_id: str,
        invocations: list[AwsBedrockInvocationMetadataItem],
        synced_at: datetime,
    ) -> None:
        for inv in invocations:
            existing = (
                (
                    await db.execute(
                        select(AwsBedrockInvocationRecordModel).where(
                            AwsBedrockInvocationRecordModel.owner_key == owner_key,
                            AwsBedrockInvocationRecordModel.connection_id == connection_id,
                            AwsBedrockInvocationRecordModel.region == inv.region,
                            AwsBedrockInvocationRecordModel.request_id == inv.request_id,
                        )
                    )
                )
                .scalars()
                .first()
            )
            if existing is None:
                db.add(
                    AwsBedrockInvocationRecordModel(
                        id=uuid.uuid4(),
                        tenant_id=tenant_id,
                        owner_key=owner_key,
                        connection_id=connection_id,
                        account_id=account_id,
                        region=inv.region,
                        request_id=inv.request_id,
                        event_timestamp=inv.timestamp,
                        model_id=inv.model_id,
                        operation=inv.operation,
                        input_tokens=inv.input_tokens,
                        output_tokens=inv.output_tokens,
                        cache_read_input_tokens=inv.cache_read_input_tokens,
                        cache_write_input_tokens=inv.cache_write_input_tokens,
                        estimated_cost_usd=inv.estimated_cost_usd,
                        pricing_status=inv.pricing_status,
                        attribution_json=inv.attribution_metadata,
                        last_synced_at=synced_at,
                    )
                )
        await db.commit()

    async def _persist_ce_results(
        self,
        db: AsyncSession,
        ce_res: dict[str, Any],
        *,
        owner_key: str,
        tenant_id: str,
        connection_id: str,
        account_id: str,
        granularity: str,
        start_date: str,
        end_date: str,
        sync_run_id: str,
    ) -> tuple[int, int, Decimal, Decimal]:
        """Idempotently upsert Cost Explorer groups. Returns (persisted, skipped, raw_total, persisted_total).

        ``raw_total`` sums the provider strings at full precision; ``persisted_total`` sums the same
        amounts after the NUMERIC(12,6) quantization actually stored, so rounding is explicit.
        """
        persisted = 0
        skipped = 0
        raw_total = Decimal("0")
        persisted_total = Decimal("0")
        q_start = datetime.fromisoformat(f"{start_date}T00:00:00+00:00")
        q_end = datetime.fromisoformat(f"{end_date}T00:00:00+00:00")
        source_complete = not bool(ce_res.get("is_partial", False))
        six = Decimal("0.000001")
        for rbt in ce_res.get("ResultsByTime", []):
            tp = rbt.get("TimePeriod") or {}
            p_start = datetime.fromisoformat(f"{tp.get('Start', start_date)}T00:00:00+00:00")
            p_end = datetime.fromisoformat(f"{tp.get('End', end_date)}T00:00:00+00:00")
            is_est = bool(rbt.get("Estimated", False))
            valid_groups = sum(1 for g in rbt.get("Groups", []) if len(g.get("Keys") or []) >= 2)
            ledger = (
                await db.execute(
                    select(AwsAiBillingQueryPeriodModel).where(
                        AwsAiBillingQueryPeriodModel.owner_key == owner_key,
                        AwsAiBillingQueryPeriodModel.connection_id == connection_id,
                        AwsAiBillingQueryPeriodModel.granularity == granularity,
                        AwsAiBillingQueryPeriodModel.period_start == p_start,
                        AwsAiBillingQueryPeriodModel.period_end == p_end,
                    )
                )
            ).scalar_one_or_none()
            if ledger is None:
                db.add(
                    AwsAiBillingQueryPeriodModel(
                        id=uuid.uuid4(),
                        owner_key=owner_key,
                        connection_id=connection_id,
                        granularity=granularity,
                        period_start=p_start,
                        period_end=p_end,
                        rows_returned=valid_groups,
                        is_estimated=is_est,
                        source_complete=source_complete,
                        sync_run_id=sync_run_id,
                        retrieved_at=datetime.now(UTC),
                    )
                )
            else:
                ledger.rows_returned = max(
                    ledger.rows_returned, valid_groups
                )  # paged buckets can repeat
                ledger.is_estimated = is_est
                ledger.source_complete = source_complete
                ledger.sync_run_id = sync_run_id
                ledger.retrieved_at = datetime.now(UTC)
            for grp in rbt.get("Groups", []):
                keys = grp.get("Keys") or []
                if len(keys) < 2:
                    skipped += 1
                    continue
                svc_name, usage_type = str(keys[0]), str(keys[1])
                metrics_map = grp.get("Metrics") or {}
                unblended_raw = (metrics_map.get("UnblendedCost") or {}).get("Amount")
                unblended = parse_billing_decimal(unblended_raw)
                if unblended is None:
                    skipped += 1
                    continue
                blended = parse_billing_decimal(
                    (metrics_map.get("BlendedCost") or {}).get("Amount")
                )
                qty_raw = (metrics_map.get("UsageQuantity") or {}).get("Amount")
                qty_dec = parse_billing_decimal(qty_raw) or Decimal("0")
                unit = str((metrics_map.get("UsageQuantity") or {}).get("Unit") or "Unknown")
                currency = str((metrics_map.get("UnblendedCost") or {}).get("Unit") or "USD")
                norm_tokens = normalize_billing_usage_quantity(qty_dec, unit)
                tok_cat = classify_usage_type_category(usage_type)
                cost_cat = (
                    "cache_read"
                    if tok_cat == "cache_read"
                    else (
                        "cache_write"
                        if tok_cat in ("cache_write", "ttl_cache_write")
                        else ("non_token_ai" if tok_cat == "non_token" else "token_compute")
                    )
                )
                alias = reconcile_model_alias(usage_type, svc_name)
                region = (
                    "eu-north-1"
                    if usage_type.startswith("EUN1-")
                    else (
                        "us-east-1" if usage_type.startswith("USE1-") else "global-or-unspecified"
                    )
                )
                raw_total += unblended
                persisted_total += unblended.quantize(six, rounding=ROUND_HALF_UP)
                existing = (
                    await db.execute(
                        select(AwsAiBillingSnapshotModel).where(
                            AwsAiBillingSnapshotModel.owner_key == owner_key,
                            AwsAiBillingSnapshotModel.connection_id == connection_id,
                            AwsAiBillingSnapshotModel.service_name == svc_name,
                            AwsAiBillingSnapshotModel.usage_type == usage_type,
                            AwsAiBillingSnapshotModel.region == region,
                            AwsAiBillingSnapshotModel.billing_period_start == p_start,
                            AwsAiBillingSnapshotModel.billing_period_end == p_end,
                        )
                    )
                ).scalar_one_or_none()
                fields: dict[str, Any] = {
                    "usage_quantity": qty_dec,
                    "normalized_tokens": norm_tokens,
                    "unblended_cost_usd": unblended,
                    "blended_cost_usd": blended,
                    "is_estimated": is_est,
                    "cost_category": cost_cat,
                    "source_granularity": granularity,
                    "billing_source": "aws_cost_explorer",
                    "sync_run_id": sync_run_id,
                    "query_start": q_start,
                    "query_end": q_end,
                    "source_complete": source_complete,
                    "raw_unblended_cost": str(unblended_raw),
                    "raw_usage_quantity": str(qty_raw),
                }
                if existing is None:
                    db.add(
                        AwsAiBillingSnapshotModel(
                            id=uuid.uuid4(),
                            owner_key=owner_key,
                            tenant_id=tenant_id,
                            connection_id=connection_id,
                            account_id=account_id,
                            service_name=svc_name,
                            usage_type=usage_type,
                            model_alias=alias,
                            region=region,
                            billing_period_start=p_start,
                            billing_period_end=p_end,
                            unit=unit,
                            currency=currency,
                            **fields,
                        )
                    )
                else:
                    for k, v in fields.items():
                        setattr(existing, k, v)
                persisted += 1
        await db.commit()
        return persisted, skipped, raw_total, persisted_total

    async def sync_approved_ai_billing(
        self,
        db: AsyncSession,
        creds: AwsCredentials,
        *,
        owner_key: str,
        tenant_id: str,
        connection_id: str,
        account_id: str,
        start_date: str,
        end_date: str,
        granularity: Literal["MONTHLY", "DAILY"] = "MONTHLY",
        approved: bool = False,
        max_pages: int = 3,
    ) -> AwsAiBillingSyncResponse:
        """Execute an explicitly approved, bounded Cost Explorer AI billing sync (no retries)."""
        if not approved:
            raise PermissionError(
                "Explicit human approval (approved=true) is required before querying Cost Explorer GetCostAndUsage."
            )
        ce_svc = AwsCostExplorerService()
        guard = AwsBudgetGuard(
            max_requests=max_pages + 1,
            approved_budget_usd=Decimal("0.02")
            if max_pages <= 1
            else Decimal(str(0.01 * (max_pages + 1))),
        )
        base = AwsAiBillingSyncResponse(
            connection_id=connection_id,
            account_id=account_id,
            start_date=start_date,
            end_date=end_date,
            granularity=granularity,
            status_message="",
        )
        async with httpx.AsyncClient(**self._client_kwargs()) as client:
            try:
                await guard.check_and_reserve("cost_explorer", 1, estimated_cost=Decimal("0.01"))
                all_services = await ce_svc.get_dimension_values(
                    client,
                    creds,
                    dimension="SERVICE",
                    start_date=start_date,
                    end_date=end_date,
                    raise_errors=True,
                )
            except Exception as exc:  # noqa: BLE001 - surfaced, never silently converted to "no services"
                base.provider_error = (
                    f"GetDimensionValues failed: {type(exc).__name__}: {str(exc)[:200]}"
                )
                base.provider_requests_used = guard.executed_requests
                base.estimated_charge_usd = guard.executed_cost
                base.status_message = "Service discovery failed; nothing was persisted."
                return base
            ai_services = sorted({s for s in all_services if classify_ai_billing_service(s)})
            base.discovered_ai_services = ai_services
            if not ai_services:
                base.provider_requests_used = guard.executed_requests
                base.estimated_charge_usd = guard.executed_cost
                base.status_message = "No AI or Bedrock Marketplace billing services discovered in Cost Explorer for this period."
                return base
            filter_dict: dict[str, Any] = {
                "And": [
                    {"Dimensions": {"Key": "LINKED_ACCOUNT", "Values": [account_id]}},
                    {"Dimensions": {"Key": "SERVICE", "Values": ai_services}},
                ]
            }
            try:
                ce_res = await ce_svc.get_cost_and_usage(
                    client,
                    creds,
                    start_date=start_date,
                    end_date=end_date,
                    granularity=AwsCostGranularity.DAILY
                    if granularity == "DAILY"
                    else AwsCostGranularity.MONTHLY,
                    group_by=[
                        {"Type": "DIMENSION", "Key": "SERVICE"},
                        {"Type": "DIMENSION", "Key": "USAGE_TYPE"},
                    ],
                    filter_dict=filter_dict,
                    max_pages=max_pages,
                    budget_guard=guard,
                    metrics=["UnblendedCost", "BlendedCost", "UsageQuantity"],
                )
            except Exception as exc:  # noqa: BLE001
                base.provider_error = (
                    f"GetCostAndUsage failed: {type(exc).__name__}: {str(exc)[:200]}"
                )
                base.provider_requests_used = guard.executed_requests
                base.estimated_charge_usd = guard.executed_cost
                base.status_message = "Cost retrieval failed; nothing was persisted."
                return base

        persisted, skipped, raw_total, persisted_total = await self._persist_ce_results(
            db,
            ce_res,
            owner_key=owner_key,
            tenant_id=tenant_id,
            connection_id=connection_id,
            account_id=account_id,
            granularity=granularity,
            start_date=start_date,
            end_date=end_date,
            sync_run_id=f"awsai-{uuid.uuid4().hex[:16]}",
        )
        base.rows_persisted = persisted
        base.rows_skipped_placeholder_or_non_detail = skipped
        base.reconciled_total_unblended_usd = raw_total
        base.raw_provider_total_usd = raw_total
        base.persisted_total_usd = persisted_total
        base.pages_retrieved = int(ce_res.get("pages_retrieved", 0))
        base.is_partial = bool(ce_res.get("is_partial", False))
        base.truncation_reason = ce_res.get("truncation_reason")
        base.provider_requests_used = guard.executed_requests
        base.estimated_charge_usd = guard.executed_cost
        base.status_message = f"Persisted {persisted} AI billing row(s) across {len(ai_services)} discovered service(s)."
        return base

    async def recover_historical_ai_billing(
        self,
        db: AsyncSession,
        creds: AwsCredentials,
        *,
        owner_key: str,
        tenant_id: str,
        connection_id: str,
        account_id: str,
        approved: bool,
        max_requests: int = 10,
        max_charge_usd: Decimal = Decimal("0.10"),
        today: date | None = None,
    ) -> AwsAiBillingRecoveryResponse:
        """One bounded recovery: discovery + 12-month monthly + 90-day daily under ONE shared budget.

        The request and charge ceilings are enforced server-side (settings caps override the request)
        across the whole operation, with zero retries. Completed phases are persisted even if a
        later phase stops at the limit; partial coverage is reported and further requests need new approval.
        """
        if not approved:
            raise PermissionError(
                "Explicit human approval (approved=true) is required before Cost Explorer retrieval."
            )
        cap_requests = min(max_requests, self.settings.aws_ai_recovery_max_requests)
        cap_charge = min(max_charge_usd, self.settings.aws_ai_recovery_max_charge_usd)
        today = today or datetime.now(UTC).date()
        end = today.isoformat()
        monthly_start = today.replace(day=1).replace(year=today.year - 1).isoformat()
        daily_start = (today - timedelta(days=90)).isoformat()
        guard = AwsBudgetGuard(max_requests=cap_requests, approved_budget_usd=cap_charge)
        ce_svc = AwsCostExplorerService()
        run_id = f"awsai-rec-{uuid.uuid4().hex[:12]}"
        phases: list[AwsAiBillingRecoveryPhase] = []
        stop_reason: str | None = None
        services: list[str] = []

        async with httpx.AsyncClient(**self._client_kwargs()) as client:
            try:
                await guard.check_and_reserve("cost_explorer", 1, estimated_cost=Decimal("0.01"))
                found = await ce_svc.get_dimension_values(
                    client,
                    creds,
                    dimension="SERVICE",
                    start_date=monthly_start,
                    end_date=end,
                    raise_errors=True,
                )
                services = sorted({x for x in found if classify_ai_billing_service(x)})
            except Exception as exc:  # noqa: BLE001
                stop_reason = f"Service discovery failed: {type(exc).__name__}: {str(exc)[:200]}"
            if not stop_reason and not services:
                stop_reason = "No AI/Bedrock billing services discovered in the 12-month window."
            filter_dict: dict[str, Any] = {
                "And": [
                    {"Dimensions": {"Key": "LINKED_ACCOUNT", "Values": [account_id]}},
                    {"Dimensions": {"Key": "SERVICE", "Values": services}},
                ]
            }
            plan = (
                ("monthly_12_months", "MONTHLY", monthly_start, 3),
                ("daily_90_days", "DAILY", daily_start, cap_requests),
            )
            for name, gran, start, page_cap in plan if not stop_reason else ():
                remaining = cap_requests - guard.executed_requests
                if remaining <= 0:
                    stop_reason = (
                        "Request limit reached before this phase; separate approval required."
                    )
                    break
                before = guard.executed_requests
                phase = AwsAiBillingRecoveryPhase(
                    name=name, granularity=gran, start_date=start, end_date=end
                )
                try:
                    ce_res = await ce_svc.get_cost_and_usage(
                        client,
                        creds,
                        start_date=start,
                        end_date=end,
                        granularity=AwsCostGranularity.DAILY
                        if gran == "DAILY"
                        else AwsCostGranularity.MONTHLY,
                        group_by=[
                            {"Type": "DIMENSION", "Key": "SERVICE"},
                            {"Type": "DIMENSION", "Key": "USAGE_TYPE"},
                        ],
                        filter_dict=filter_dict,
                        max_pages=min(page_cap, remaining),
                        budget_guard=guard,
                        metrics=["UnblendedCost", "BlendedCost", "UsageQuantity"],
                    )
                except Exception as exc:  # noqa: BLE001
                    phase.provider_error = f"{type(exc).__name__}: {str(exc)[:240]}"
                    phase.requests_used = guard.executed_requests - before
                    phases.append(phase)
                    stop_reason = f"{name} failed with a provider error; no retry was attempted."
                    break
                p, k, raw_t, per_t = await self._persist_ce_results(
                    db,
                    ce_res,
                    owner_key=owner_key,
                    tenant_id=tenant_id,
                    connection_id=connection_id,
                    account_id=account_id,
                    granularity=gran,
                    start_date=start,
                    end_date=end,
                    sync_run_id=run_id,
                )
                phase.requests_used = guard.executed_requests - before
                phase.pages_retrieved = int(ce_res.get("pages_retrieved", 0))
                phase.is_partial = bool(ce_res.get("is_partial", False))
                phase.response_complete = not phase.is_partial
                phase.truncation_reason = ce_res.get("truncation_reason")
                phase.rows_persisted, phase.rows_skipped = p, k
                phase.raw_provider_total_usd, phase.persisted_total_usd = raw_t, per_t
                phase.rounding_difference_usd = raw_t - per_t
                phases.append(phase)
                if phase.is_partial:
                    stop_reason = f"{name} stopped at the request limit with more data available."

        all_rows = (
            (
                await db.execute(
                    select(AwsAiBillingSnapshotModel).where(
                        AwsAiBillingSnapshotModel.owner_key == owner_key,
                        AwsAiBillingSnapshotModel.connection_id == connection_id,
                    )
                )
            )
            .scalars()
            .all()
        )
        ledger_rows = (
            (
                await db.execute(
                    select(AwsAiBillingQueryPeriodModel).where(
                        AwsAiBillingQueryPeriodModel.owner_key == owner_key,
                        AwsAiBillingQueryPeriodModel.connection_id == connection_id,
                    )
                )
            )
            .scalars()
            .all()
        )
        trends = build_trends(all_rows, datetime.now(UTC), ledger_rows)
        tokens = [p.verified_tokens for p in trends.monthly if p.verified_tokens is not None]
        partial = any(ph.is_partial or ph.provider_error for ph in phases) or bool(stop_reason)
        return AwsAiBillingRecoveryResponse(
            connection_id=connection_id,
            account_id=account_id,
            requests_used=guard.executed_requests,
            max_requests=cap_requests,
            estimated_charge_usd=guard.executed_cost,
            max_charge_usd=cap_charge,
            stop_reason=stop_reason,
            partial_coverage=partial,
            additional_approval_required=(
                "Remaining history needs a separate approved request." if partial else None
            ),
            discovered_ai_services=services,
            phases=phases,
            monthly_coverage=trends.monthly,
            total_spend_usd=sum((p.spend_usd for p in trends.monthly), Decimal("0")),
            total_verified_tokens=sum(tokens) if tokens else None,
            status_message=(
                f"{guard.executed_requests}/{cap_requests} requests, est. ${guard.executed_cost}; "
                f"{len(trends.monthly)} month(s) persisted."
            ),
        )

    async def _load_billing_view(
        self,
        db: AsyncSession,
        *,
        owner_key: str,
        connection_id: str,
        date_range_preset: str = "auto",
        start_date: str | None = None,
        end_date: str | None = None,
        now: datetime | None = None,
    ) -> tuple[AwsAiHistoricalBillingSummary, AwsBillingCoverage, ResolvedInterval]:
        """Resolve the interval, select wholly-contained snapshots and build summary + coverage.

        Raises ValueError for an unsupported preset or an empty/inverted custom interval.
        """
        now = now or datetime.now(UTC)
        all_rows = (
            (
                await db.execute(
                    select(AwsAiBillingSnapshotModel).where(
                        AwsAiBillingSnapshotModel.owner_key == owner_key,
                        AwsAiBillingSnapshotModel.connection_id == connection_id,
                    )
                )
            )
            .scalars()
            .all()
        )

        ledger_rows = (
            (
                await db.execute(
                    select(AwsAiBillingQueryPeriodModel).where(
                        AwsAiBillingQueryPeriodModel.owner_key == owner_key,
                        AwsAiBillingQueryPeriodModel.connection_id == connection_id,
                    )
                )
            )
            .scalars()
            .all()
        )
        grouped: dict[tuple[datetime, datetime], list[AwsAiBillingSnapshotModel]] = {}
        for r in all_rows:
            grouped.setdefault((r.billing_period_start, r.billing_period_end), []).append(r)
        today = now.astimezone(UTC).replace(hour=0, minute=0, second=0, microsecond=0)
        periods = [
            AwsBillingPeriodAvailability(
                start=k[0],
                end=k[1],
                granularity=infer_granularity(k[0], k[1]),
                rows=len(v),
                spend_usd=sum((Decimal(str(x.unblended_cost_usd)) for x in v), Decimal("0")),
                is_estimated=any(x.is_estimated for x in v),
                is_complete=k[1].astimezone(UTC) <= today and not any(x.is_estimated for x in v),
            )
            for k, v in sorted(grouped.items())
        ]
        complete = [p for p in periods if p.is_complete and p.granularity == "MONTHLY"]
        latest = max(complete, key=lambda p: p.end) if complete else None
        interval = resolve_interval(
            date_range_preset,
            start_date,
            end_date,
            now=now,
            latest_available=(latest.start, latest.end) if latest else None,
        )
        sel = select_snapshots(all_rows, interval)
        rows = sel.selected

        coverage = AwsBillingCoverage(
            requested_preset=date_range_preset,
            requested_start=interval.start,
            requested_end=interval.end,
            requested_label=interval.label,
            auto_selected=interval.preset == "auto" and latest is not None,
            coverage_status=sel.coverage_status,
            covered_days=sel.covered_days,
            requested_days=sel.requested_days,
            granularities=sel.granularities,
            excluded_partial_period_count=len(sel.excluded_partial),
            deduplicated_row_count=len(sel.dropped_overlap),
            available_periods=periods,
            trends=build_trends(all_rows, now, ledger_rows),
            earliest_available=periods[0].start if periods else None,
            latest_available=max((p.end for p in periods), default=None),
            latest_complete_period_start=latest.start if latest else None,
            latest_complete_period_end=latest.end if latest else None,
        )
        if not rows:
            coverage.data_state = "approval_required" if not all_rows else "no_records_in_interval"
            coverage.note = (
                "No persisted AI billing exists for this connection; an approved bounded Cost Explorer sync is required."
                if not all_rows
                else "No persisted billing period lies wholly inside the selected interval. "
                "Monthly aggregates are never prorated into smaller ranges."
            )
            return AwsAiHistoricalBillingSummary(), coverage, interval
        if all(r.is_estimated for r in rows):
            coverage.data_state = "estimated_only"
        elif sel.coverage_status != "complete":
            coverage.data_state = "incomplete_coverage"
        else:
            coverage.data_state = "available"
        return self._summarize_rows(rows, sel.granularities), coverage, interval

    @staticmethod
    def _pct(part: Decimal, total: Decimal) -> Decimal | None:
        if total <= 0:
            return None
        return (part / total * Decimal("100")).quantize(Decimal("0.1"), rounding=ROUND_HALF_UP)

    def _summarize_rows(
        self, rows: list[AwsAiBillingSnapshotModel], granularities: list[str]
    ) -> AwsAiHistoricalBillingSummary:
        items: list[AwsAiBillingItem] = []
        by_model: dict[str, Decimal] = {}
        by_region: dict[str, Decimal] = {}
        by_cat: dict[str, Decimal] = {}
        by_token_cat: dict[str, Decimal] = {}
        by_streaming: dict[str, Decimal] = {}
        discovered_svcs: set[str] = set()
        total = Decimal("0")
        billed_tokens_sum = 0
        has_verified_tokens = False
        unverified_unit_rows = 0
        attributed_model = attributed_region = attributed_tokcat = verified_unit_cost = Decimal("0")
        raw_total = Decimal("0")
        rows_with_raw = 0
        catalog_names = {p.model_name.lower() for p in AWS_BEDROCK_PRICING_CATALOG}
        official_cost = Decimal("0")
        for r in rows:
            cost = Decimal(str(r.unblended_cost_usd))
            total += cost
            discovered_svcs.add(r.service_name)
            alias = r.model_alias or extract_model_alias_from_service_name(r.service_name)
            m_key = alias or "Unattributed"
            by_model[m_key] = by_model.get(m_key, Decimal("0")) + cost
            by_region[r.region] = by_region.get(r.region, Decimal("0")) + cost
            by_cat[r.cost_category] = by_cat.get(r.cost_category, Decimal("0")) + cost
            tok_cat = classify_usage_type_category(r.usage_type)
            by_token_cat[tok_cat] = by_token_cat.get(tok_cat, Decimal("0")) + cost
            streaming_flag = is_streaming_usage_type(r.usage_type)
            s_label = (
                "Streaming"
                if streaming_flag is True
                else ("Non-Streaming" if streaming_flag is False else "Unspecified")
            )
            by_streaming[s_label] = by_streaming.get(s_label, Decimal("0")) + cost
            unit_status = verify_billing_unit(r.unit)
            if unit_status == "VERIFIED":
                verified_unit_cost += cost
                if r.normalized_tokens is not None:
                    billed_tokens_sum += r.normalized_tokens
                    has_verified_tokens = True
            else:
                unverified_unit_rows += 1
            if alias:
                attributed_model += cost
                if alias.lower() in catalog_names:
                    official_cost += cost
            if r.region != "global-or-unspecified":
                attributed_region += cost
            if tok_cat not in ("unknown", "other_token"):
                attributed_tokcat += cost
            if r.raw_unblended_cost is not None:
                parsed = parse_billing_decimal(r.raw_unblended_cost)
                if parsed is not None:
                    raw_total += parsed
                    rows_with_raw += 1
            items.append(
                AwsAiBillingItem(
                    service_name=r.service_name,
                    usage_type=r.usage_type,
                    model_alias=m_key,
                    region=r.region,
                    billing_period_start=r.billing_period_start,
                    billing_period_end=r.billing_period_end,
                    unit=r.unit,
                    usage_quantity=Decimal(str(r.usage_quantity)),
                    normalized_tokens=r.normalized_tokens,
                    unblended_cost_usd=cost,
                    blended_cost_usd=Decimal(str(r.blended_cost_usd))
                    if r.blended_cost_usd is not None
                    else None,
                    currency=r.currency,
                    is_estimated=r.is_estimated,
                    cost_category=r.cost_category,  # type: ignore[arg-type]
                    token_category=tok_cat,
                    unit_verification_status=unit_status,
                    is_streaming=streaming_flag,
                    row_grain="usage_type_record",
                )
            )
        priced_models = sum(1 for m in by_model if m.lower() in catalog_names)
        cov_status = (
            f"{priced_models}/{len(by_model)} billed model(s) matched to official catalog pricing"
            if priced_models > 0
            else f"0/{len(by_model)} billed model(s) in static catalog (newer/Marketplace models kept unpriced)"
        )

        # Reconciliation requires the raw provider amounts captured at sync time (legacy rows lack them).
        recon_diff: Decimal | None = None
        recon_status: Literal["reconciled", "mismatch", "unavailable"] = "unavailable"
        recon_note = (
            "Raw provider amounts were not captured for these rows; reconciliation against provider totals "
            "is unavailable (not zero)."
        )
        if rows_with_raw == len(rows):
            recon_diff = raw_total - total
            tolerance = Decimal("0.0000005") * len(rows)
            recon_status = "reconciled" if abs(recon_diff) <= tolerance else "mismatch"
            recon_note = (
                f"Persisted total compared with raw provider amounts; difference {recon_diff} USD "
                f"(6-decimal rounding tolerance {tolerance})."
            )
        attribution = AwsAttributionCoverage(
            model_attribution_pct=self._pct(attributed_model, total),
            region_attribution_pct=self._pct(attributed_region, total),
            token_category_attribution_pct=self._pct(attributed_tokcat, total),
            verified_unit_pct=self._pct(verified_unit_cost, total),
            official_pricing_cost_pct=self._pct(official_cost, total),
            reconciliation_completeness_pct=(
                (Decimal(rows_with_raw) / Decimal(len(rows)) * Decimal("100")).quantize(
                    Decimal("0.1")
                )
                if rows
                else None
            ),
        )
        shares = [
            attribution.model_attribution_pct,
            attribution.region_attribution_pct,
            attribution.token_category_attribution_pct,
            attribution.verified_unit_pct,
        ]
        if any(x is None for x in shares):
            confidence: Literal["high", "medium", "low", "unavailable"] = "unavailable"
        else:
            weakest = min(x for x in shares if x is not None)
            confidence = "high" if weakest >= 95 else ("medium" if weakest >= 70 else "low")
        min_d = min(r.billing_period_start for r in rows).strftime("%Y-%m-%d")
        max_d = max(r.billing_period_end for r in rows).strftime("%Y-%m-%d")
        return AwsAiHistoricalBillingSummary(
            has_billing_data=True,
            billing_period_label=f"{min_d} to {max_d}",
            observed_billed_spend_usd=total,
            reconciled_total_unblended_usd=total,
            reconciliation_difference_usd=recon_diff,
            reconciliation_status=recon_status,
            total_billed_tokens=billed_tokens_sum if has_verified_tokens else None,
            unverified_unit_rows_count=unverified_unit_rows,
            incompatible_units_detected=unverified_unit_rows > 0,
            discovered_ai_services=sorted(discovered_svcs),
            by_model=by_model,
            by_region=by_region,
            by_cost_category=by_cat,
            by_token_category=by_token_cat,
            by_streaming_mode=by_streaming,
            pricing_coverage_status=cov_status,
            attribution_confidence=confidence,
            attribution_coverage=attribution,
            is_estimated=any(r.is_estimated for r in rows),
            last_sync_at=max((r.collected_at for r in rows if r.collected_at), default=None),
            source_granularities=granularities,
            items=items,
            reconciliation_note=recon_note,
        )

    async def _load_billing_summary(
        self,
        db: AsyncSession,
        *,
        owner_key: str,
        connection_id: str,
        date_range_preset: str = "auto",
        start_date: str | None = None,
        end_date: str | None = None,
    ) -> AwsAiHistoricalBillingSummary:
        summary, _cov, _iv = await self._load_billing_view(
            db,
            owner_key=owner_key,
            connection_id=connection_id,
            date_range_preset=date_range_preset,
            start_date=start_date,
            end_date=end_date,
        )
        return summary

    async def _load_persisted(
        self,
        db: AsyncSession,
        *,
        owner_key: str,
        tenant_id: str,
        connection_id: str,
        account_id: str,
        regions: list[str],
        date_range_preset: str = "auto",
        billing_summary: AwsAiHistoricalBillingSummary | None = None,
        billing_coverage: AwsBillingCoverage | None = None,
        interval: ResolvedInterval | None = None,
    ) -> AwsAiTokenEconomicsResponse | None:
        bsum = billing_summary or AwsAiHistoricalBillingSummary()
        stmt = select(AwsBedrockInvocationRecordModel).where(
            AwsBedrockInvocationRecordModel.owner_key == owner_key,
            AwsBedrockInvocationRecordModel.connection_id == connection_id,
            AwsBedrockInvocationRecordModel.account_id == account_id,
            AwsBedrockInvocationRecordModel.region.in_(regions),
        )
        if interval is not None:
            stmt = stmt.where(
                AwsBedrockInvocationRecordModel.event_timestamp >= interval.start,
                AwsBedrockInvocationRecordModel.event_timestamp < interval.end,
            )
        rows = (await db.execute(stmt)).scalars().all()
        if not rows and not bsum.has_billing_data and billing_coverage is None:
            return None
        invs = [
            AwsBedrockInvocationMetadataItem(
                request_id=r.request_id,
                timestamp=r.event_timestamp,
                region=r.region,
                model_id=r.model_id,
                operation=r.operation,
                input_tokens=r.input_tokens,
                output_tokens=r.output_tokens,
                cache_read_input_tokens=r.cache_read_input_tokens,
                cache_write_input_tokens=r.cache_write_input_tokens,
                estimated_cost_usd=r.estimated_cost_usd,
                pricing_status="PRICED" if r.pricing_status == "PRICED" else "PRICING_UNAVAILABLE",
                attribution_metadata=r.attribution_json or {},
            )
            for r in rows
        ]
        operational = (
            await self._load_operational_metrics(
                db, owner_key=owner_key, connection_id=connection_id, interval=interval
            )
            if interval is not None
            else None
        )
        return self._assemble_response(
            tenant_id=tenant_id,
            connection_id=connection_id,
            account_id=account_id,
            regions=regions,
            date_range_preset=date_range_preset,
            operational=operational,
            data_source="persisted_cache",
            catalog=[],
            invocations=invs,
            runtime_cnt=0,
            mantle_cnt=0,
            billing_summary=bsum,
            billing_coverage=billing_coverage,
            restrictions=[],
            synced_at=max((r.last_synced_at for r in rows), default=None),
        )

    async def get_what_if(
        self,
        db: AsyncSession,
        *,
        owner_key: str,
        connection_id: str,
        date_range_preset: str = "auto",
        start_date: str | None = None,
        end_date: str | None = None,
        reduction_pct: Decimal = Decimal("15"),
        source_model: str | None = None,
        target_model: str | None = None,
    ) -> list[AwsSavingsScenario]:
        """Deterministic what-if scenarios from persisted billing only. Performs no AWS or LLM calls."""
        summary, _cov, _iv = await self._load_billing_view(
            db,
            owner_key=owner_key,
            connection_id=connection_id,
            date_range_preset=date_range_preset,
            start_date=start_date,
            end_date=end_date,
        )
        if not summary.has_billing_data:
            return []
        scenarios = [
            proportional_reduction(
                k, summary.by_token_category, summary.observed_billed_spend_usd, reduction_pct
            )
            for k in (
                "output_token_reduction",
                "input_token_reduction",
                "cache_read_reduction",
                "cache_write_reduction",
            )
        ]
        if source_model and target_model:
            eff = compute_effective_pricing(
                summary.items, {p.model_name.lower() for p in AWS_BEDROCK_PRICING_CATALOG}
            )
            scenarios.append(model_substitution(summary.items, source_model, target_model, eff))
        return scenarios

    @staticmethod
    def plan_metric_retrieval(
        regions: list[str] | None, start_date: str, end_date: str, *, now: datetime | None = None
    ) -> MetricRetrievalPlan:
        """Bounded plan for approved GetMetricData retrieval. Free to compute; makes no AWS call."""
        s = datetime.fromisoformat(f"{start_date}T00:00:00+00:00")
        e = datetime.fromisoformat(f"{end_date}T00:00:00+00:00")
        now = now or datetime.now(UTC)
        if e > now + timedelta(days=1):
            raise ValueError("end_date cannot be in the future.")
        if (e - s) > timedelta(days=455):
            raise ValueError(
                "Window exceeds CloudWatch 455-day maximum retention; split the request."
            )
        target = [r for r in (regions or list(VERIFIED_AI_REGIONS)) if r]
        unknown = [r for r in target if r not in VERIFIED_AI_REGIONS]
        if unknown:
            raise ValueError(f"Regions not in the verified Bedrock scan set: {', '.join(unknown)}")
        return build_retrieval_plan(target, s, e, now=now)

    async def retrieve_approved_metrics(
        self,
        creds: AwsCredentials,
        *,
        db: AsyncSession | None = None,
        owner_key: str = "",
        connection_id: str,
        regions: list[str] | None,
        start_date: str,
        end_date: str,
        approved: bool,
    ) -> AwsMetricRetrievalResponse:
        """Execute the bounded plan (chargeable). Never persists or fabricates; reports per-source states."""
        plan = self.plan_metric_retrieval(regions, start_date, end_date)
        out = AwsMetricRetrievalPlanOut(
            plan_id=plan.plan_id,
            regions=list(plan.regions),
            namespaces=list(plan.namespaces),
            start=plan.start,
            end=plan.end,
            period_seconds=plan.period_seconds,
            metrics_requested=plan.metrics_requested,
            max_requests=plan.max_requests,
            max_pages_per_request=plan.max_pages_per_request,
            retry_limit=plan.retry_limit,
            estimated_max_cost_usd=plan.estimated_max_cost_usd,
            retention_note=plan.retention_note,
        )
        if not approved:
            raise PermissionError(
                "Explicit human approval (approved=true) is required before GetMetricData."
            )
        results: list[AwsMetricSourceResult] = []
        run_id = f"awsai-cw-{uuid.uuid4().hex[:12]}"
        guard = AwsBudgetGuard(
            max_requests=min(
                plan.max_requests, self.settings.aws_cloudwatch_retrieval_max_requests
            ),
            approved_budget_usd=self.settings.aws_cloudwatch_retrieval_max_charge_usd,
            max_metric_queries=100000,
        )
        async with httpx.AsyncClient(**self._client_kwargs()) as client:
            for region in plan.regions:
                for adapter in (RUNTIME_ADAPTER, MANTLE_ADAPTER):
                    r = await retrieve_datapoints(
                        client, creds, region, adapter, plan, approved=True, guard=guard
                    )
                    totals = {
                        label.split("|")[0]: sum((v for _t, v in pts), Decimal("0"))
                        for label, pts in r.series.items()
                        if label.endswith("|ALL")
                        and pts
                        and not label.startswith("InvocationLatency")
                    }
                    persisted = False
                    if (
                        db is not None
                        and owner_key
                        and r.state in ("available", "no_datapoints", "partial_data")
                    ):
                        await self._persist_metric_result(
                            db, owner_key, connection_id, region, adapter, plan, r, run_id
                        )
                        persisted = True
                    results.append(
                        AwsMetricSourceResult(
                            region=region,
                            namespace=adapter.namespace,
                            state=r.state,
                            datapoint_count=r.datapoint_count,
                            pages=r.pages,
                            evidence=r.evidence,
                            persisted=persisted,
                            totals=totals,
                        )
                    )
        return AwsMetricRetrievalResponse(
            connection_id=connection_id,
            plan=out,
            results=results,
            requests_used=guard.executed_requests,
            billable_metric_queries=guard.executed_metric_queries,
            estimated_charge_usd=guard.executed_cost,
            stop_reason=next(
                (
                    x.evidence
                    for x in results
                    if x.state == "partial_data" and "budget" in x.evidence.lower()
                ),
                None,
            ),
            status_message="Retrieved datapoints are reported per source; empty results are not proof of zero consumption.",
        )
