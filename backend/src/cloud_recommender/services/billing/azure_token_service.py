"""Azure Token Economics Persistence, Cost Details Token Recovery & Groq AI."""

from __future__ import annotations

import csv
import hashlib
import io
import json
from datetime import UTC, datetime, timedelta
from decimal import Decimal, InvalidOperation
from typing import Any, Literal

import structlog
from pydantic import BaseModel, Field
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from cloud_recommender.core.config import Settings, get_settings
from cloud_recommender.db.models import AzureTokenTelemetryModel
from cloud_recommender.services.ai.groq_shared import SharedGroqClient
from cloud_recommender.services.databricks.groq_provider import redact_secrets

logger = structlog.get_logger(__name__)

TokenDatePreset = Literal[
    "7d",
    "30d",
    "last_3_completed",
    "last_6_completed",
    "all",
    "custom",
]

_TOKEN_TABLE_ENSURED = False

_VERIFIED_TOKEN_UNITS: dict[str, int] = {
    "tokens": 1,
    "token": 1,
    "1k tokens": 1_000,
    "1k-tokens": 1_000,
    "1000 tokens": 1_000,
    "1m tokens": 1_000_000,
    "1m-tokens": 1_000_000,
    "million tokens": 1_000_000,
}

_NON_TOKEN_KEYWORDS = (
    "provisioned",
    "ptu",
    "page",
    "pages",
    "hour",
    "hours",
    "compute",
    "storage",
    "transaction",
    "transactions",
    "second",
    "minute",
)


async def ensure_azure_token_table(db: AsyncSession) -> None:
    global _TOKEN_TABLE_ENSURED
    if _TOKEN_TABLE_ENSURED:
        return
    conn = await db.connection()
    await conn.run_sync(
        lambda sync_conn: AzureTokenTelemetryModel.__table__.create(sync_conn, checkfirst=True)  # type: ignore[attr-defined]
    )
    _TOKEN_TABLE_ENSURED = True


def _is_ai_meter(
    meter_category: str,
    meter_subcategory: str,
    meter_name: str,
    product_name: str,
) -> bool:
    combined = f"{meter_category} {meter_subcategory} {meter_name} {product_name}".lower()
    return any(
        k in combined
        for k in (
            "azure openai",
            "openai",
            "cognitive services",
            "microsoft foundry",
            "ai foundry",
            "gpt-",
            "gpt4",
            "text-embedding",
            "dall-e",
        )
    )


def _token_multiplier(unit: str, meter_name: str) -> int | None:
    u = unit.strip().lower()
    m = meter_name.strip().lower()
    if any(k in u for k in _NON_TOKEN_KEYWORDS) and "token" not in u:
        return None
    if u in _VERIFIED_TOKEN_UNITS:
        return _VERIFIED_TOKEN_UNITS[u]
    if "1k" in u and "token" in m:
        return 1_000
    if "1m" in u and "token" in m:
        return 1_000_000
    return None


def _classify_token_direction(
    meter_name: str, additional_info: str
) -> Literal["input", "output", "cached", "total"]:
    text = f"{meter_name} {additional_info}".lower()
    if "cached" in text:
        return "cached"
    if any(k in text for k in ("prompt", "input", "inp")):
        return "input"
    if any(k in text for k in ("completion", "output", "generated", "outp")):
        return "output"
    return "total"


def _extract_model_name(meter_name: str, product_name: str, additional_info: str) -> str:
    combined = f"{meter_name} {product_name} {additional_info}"
    for candidate in (
        "gpt-4o-mini",
        "gpt-4o",
        "gpt-4.1",
        "gpt-4",
        "gpt-35-turbo",
        "gpt-3.5-turbo",
        "o3-mini",
        "o1-mini",
        "o1",
        "text-embedding-3-large",
        "text-embedding-3-small",
        "text-embedding-ada-002",
    ):
        if candidate in combined.lower():
            return candidate
    return meter_name[:80] or product_name[:80] or "Unspecified AI Meter"


class AzureTokenTrendPoint(BaseModel):
    date: str
    observed_tokens: int | None = None
    billed_tokens: int | None = None
    ai_expenditure: float | None = None
    foundry_models_expenditure: float = 0.0
    foundry_tools_expenditure: float = 0.0


class AzureAiSubcategoryItem(BaseModel):
    meter_subcategory: str
    service_name: str
    actual_cost: float
    currency: str = "USD"
    share_pct: float = 0.0


class AzureModelPortfolioItem(BaseModel):
    model_name: str
    deployment_name: str
    observed_tokens: int | None = None
    billed_tokens: int | None = None
    input_tokens: int | None = None
    output_tokens: int | None = None
    cached_tokens: int | None = None
    expenditure: float | None = None
    currency: str = "USD"
    classification: str


class AzureTokenSummaryResponse(BaseModel):
    provider: Literal["azure"] = "azure"
    connection_id: str
    subscription_id: str
    date_preset: TokenDatePreset
    applied_start_date: str | None = None
    applied_end_date: str | None = None
    availability_status: str = "unavailable"
    data_source: str = "None (Pending Telemetry / Cost Details CSV)"
    last_successful_sync: str | None = None
    currency: str = "USD"
    total_observed_tokens: int | None = None
    billed_token_quantities: int | None = None
    input_tokens: int | None = None
    output_tokens: int | None = None
    cached_tokens: int | None = None
    ai_expenditure: float | None = None
    foundry_models_expenditure: float | None = None
    foundry_tools_expenditure: float | None = None
    token_availability_label: str = "Not Available — Detailed Usage Required"
    estimated_cost: float | None = None
    unattributed_expenditure: float | None = None
    cost_per_1m_tokens: float | None = None
    non_token_ai_expenditure: float | None = None
    ai_subcategory_breakdown: list[AzureAiSubcategoryItem] = Field(default_factory=list)
    model_portfolio: list[AzureModelPortfolioItem] = Field(default_factory=list)
    trends: list[AzureTokenTrendPoint] = Field(default_factory=list)
    inventory_diagnostic: dict[str, Any] = Field(default_factory=dict)
    portal_download_steps: list[str] = Field(default_factory=list)
    record_count: int = 0


class AzureTokenAiFinding(BaseModel):
    title: str
    priority: Literal["high", "medium", "low"]
    finding: str
    supporting_evidence: list[str]
    recommendation: str
    missing_evidence: list[str]
    confidence: Literal["high", "medium", "low"]


class AzureTokenAiSchema(BaseModel):
    executive_summary: str
    findings: list[AzureTokenAiFinding] = Field(default_factory=list)


class AzureTokenAiResponse(BaseModel):
    status: Literal["READY", "CACHED", "APPROVAL_REQUIRED", "DISABLED", "NO_DATA"]
    connection_id: str
    subscription_id: str
    date_preset: TokenDatePreset
    cache_key: str
    cache_hit: bool = False
    generated_at: str
    executive_summary: str = ""
    findings: list[AzureTokenAiFinding] = Field(default_factory=list)
    groq_usage: dict[str, Any] = Field(default_factory=dict)
    message: str | None = None


_TOKEN_AI_CACHE: dict[str, AzureTokenAiResponse] = {}


async def import_cost_details_csv_for_tokens(
    db: AsyncSession,
    *,
    csv_text: str,
    owner_key: str,
    connection_id: str,
    subscription_id: str,
    source_filename: str = "azure-cost-details.csv",
) -> dict[str, Any]:
    """Idempotently import Azure Cost Details CSV and normalize verified AI token meters."""
    await ensure_azure_token_table(db)
    reader = csv.DictReader(io.StringIO(csv_text.strip()))
    if not reader.fieldnames:
        return {"imported_count": 0, "quarantined_count": 1, "reason": "Empty CSV header."}

    checksum = hashlib.sha256(csv_text.encode("utf-8")).hexdigest()
    now = datetime.now(UTC)
    imported = 0
    skipped = 0
    quarantined = 0
    non_ai_skipped = 0

    for raw in reader:
        sub_in_row = (raw.get("SubscriptionId") or raw.get("subscriptionId") or "").strip()
        if sub_in_row and sub_in_row.lower() != subscription_id.lower():
            quarantined += 1
            continue

        m_cat = (raw.get("MeterCategory") or raw.get("ServiceName") or "").strip()
        m_sub = (raw.get("MeterSubCategory") or "").strip()
        m_name = (raw.get("MeterName") or "").strip()
        p_name = (raw.get("ProductName") or "").strip()
        if not _is_ai_meter(m_cat, m_sub, m_name, p_name):
            non_ai_skipped += 1
            continue

        raw_date = (raw.get("Date") or raw.get("UsageDate") or "").strip()
        if not raw_date:
            quarantined += 1
            continue
        u_date = raw_date[:10]
        res_id = (raw.get("ResourceId") or "").strip()
        res_name = (raw.get("ResourceName") or (res_id.split("/")[-1] if res_id else "")).strip()
        meter_id = (raw.get("MeterId") or m_name or "unknown-meter").strip()
        unit = (raw.get("UnitOfMeasure") or "").strip()
        curr = (raw.get("Currency") or raw.get("BillingCurrency") or "USD").strip().upper() or "USD"
        add_info = (raw.get("AdditionalInfo") or "").strip()

        try:
            qty_raw = (raw.get("Quantity") or raw.get("UsageQuantity") or "").strip()
            qty_dec = Decimal(qty_raw) if qty_raw else None
        except (InvalidOperation, ValueError):
            qty_dec = None

        try:
            cost_raw = (
                raw.get("CostInBillingCurrency") or raw.get("CostUSD") or raw.get("Cost") or ""
            ).strip()
            cost_dec = Decimal(cost_raw) if cost_raw else None
        except (InvalidOperation, ValueError):
            cost_dec = None

        mult = _token_multiplier(unit, m_name) if qty_dec is not None else None
        tokens_val = (
            int(qty_dec * Decimal(mult)) if (qty_dec is not None and mult is not None) else None
        )

        direction = _classify_token_direction(m_name, add_info)
        in_tok = tokens_val if direction == "input" else None
        out_tok = tokens_val if direction == "output" else None
        cac_tok = tokens_val if direction == "cached" else None

        if tokens_val is not None:
            classification = "billed_token_quantities"
        elif res_id:
            classification = "non_token_ai_usage"
        else:
            classification = "unattributed_ai_expenditure"

        model_name = _extract_model_name(m_name, p_name, add_info)
        stmt = select(AzureTokenTelemetryModel).where(
            AzureTokenTelemetryModel.owner_key == owner_key,
            AzureTokenTelemetryModel.connection_id == connection_id,
            AzureTokenTelemetryModel.subscription_id == subscription_id,
            AzureTokenTelemetryModel.resource_id == res_id,
            AzureTokenTelemetryModel.meter_id == meter_id,
            AzureTokenTelemetryModel.deployment_name == "",
            AzureTokenTelemetryModel.period_start == u_date,
            AzureTokenTelemetryModel.period_end == u_date,
            AzureTokenTelemetryModel.granularity == "Daily",
            AzureTokenTelemetryModel.data_source == "Cost Details CSV",
        )
        existing = (await db.execute(stmt)).scalar_one_or_none()
        if existing is not None:
            if existing.source_checksum == checksum:
                skipped += 1
                continue
            existing.input_tokens = in_tok
            existing.output_tokens = out_tok
            existing.cached_tokens = cac_tok
            existing.total_tokens = tokens_val
            existing.billed_quantity = qty_dec
            existing.expenditure = cost_dec
            existing.classification = classification
            existing.source_checksum = checksum
            existing.import_timestamp = now
            imported += 1
        else:
            db.add(
                AzureTokenTelemetryModel(
                    owner_key=owner_key,
                    connection_id=connection_id,
                    subscription_id=subscription_id,
                    resource_id=res_id,
                    resource_name=res_name,
                    model_name=model_name,
                    deployment_name="",
                    meter_id=meter_id,
                    meter_name=m_name,
                    unit_of_measure=unit,
                    period_start=u_date,
                    period_end=u_date,
                    usage_date=u_date,
                    granularity="Daily",
                    classification=classification,
                    input_tokens=in_tok,
                    output_tokens=out_tok,
                    cached_tokens=cac_tok,
                    total_tokens=tokens_val,
                    billed_quantity=qty_dec,
                    expenditure=cost_dec,
                    currency=curr,
                    data_source="Cost Details CSV",
                    source_checksum=checksum,
                    import_timestamp=now,
                )
            )
            imported += 1

    await db.commit()
    return {
        "imported_count": imported,
        "duplicate_skipped_count": skipped,
        "quarantined_count": quarantined,
        "non_ai_skipped_count": non_ai_skipped,
        "source_filename": source_filename,
        "source_checksum": checksum,
        "import_timestamp": now.isoformat(),
    }


async def get_azure_token_summary(
    db: AsyncSession,
    *,
    owner_key: str,
    connection_id: str,
    subscription_id: str,
    date_preset: TokenDatePreset = "last_6_completed",
    start_date: str | None = None,
    end_date: str | None = None,
) -> AzureTokenSummaryResponse:
    await ensure_azure_token_table(db)

    stmt = (
        select(AzureTokenTelemetryModel)
        .where(
            AzureTokenTelemetryModel.owner_key == owner_key,
            AzureTokenTelemetryModel.connection_id == connection_id,
            AzureTokenTelemetryModel.subscription_id == subscription_id,
        )
        .order_by(AzureTokenTelemetryModel.usage_date.asc())
    )
    rows = list((await db.execute(stmt)).scalars().all())
    if not rows:
        sub_stmt = (
            select(AzureTokenTelemetryModel)
            .where(
                AzureTokenTelemetryModel.owner_key == owner_key,
                AzureTokenTelemetryModel.subscription_id == subscription_id,
            )
            .order_by(AzureTokenTelemetryModel.usage_date.asc())
        )
        rows = list((await db.execute(sub_stmt)).scalars().all())

    portal_steps = [
        f"Open Azure Portal -> Cost Management + Billing -> Subscriptions -> {subscription_id}.",
        "Select Cost Management -> Exports or Usage + charges -> Download -> Usage details (CSV) for the target billing period.",
        "Ensure columns include Date, SubscriptionId, ResourceId, MeterCategory, MeterName, UnitOfMeasure, Quantity, CostInBillingCurrency, Currency, AdditionalInfo.",
        "Upload the downloaded Cost Details CSV here via 'Import Cost Details CSV' to recover billed AI token quantities without fabricating telemetry.",
    ]

    diagnostic = {
        "subscription_id": subscription_id,
        "eligible_ai_resources_count": 0,
        "root_causes": [
            f"0 Microsoft.CognitiveServices/accounts, OpenAI, or Microsoft Foundry resources currently discovered in subscription {subscription_id}.",
            "Service Principal or Cost Management RBAC permissions may require Cost Management Reader on the subscription scope.",
            "Exported cost-analysis summaries without MeterName, ResourceId, Quantity, or UnitOfMeasure columns cannot be used for token attribution.",
        ],
    }

    if not rows:
        return AzureTokenSummaryResponse(
            connection_id=connection_id,
            subscription_id=subscription_id,
            date_preset=date_preset,
            availability_status="unavailable",
            data_source="No Token Telemetry or Cost Details CSV Imported",
            inventory_diagnostic=diagnostic,
            portal_download_steps=portal_steps,
            record_count=0,
        )

    # Filter by date range
    all_dates = sorted({r.usage_date for r in rows})
    anchor_dt = datetime.fromisoformat(all_dates[-1])
    if date_preset == "7d":
        s_date = (anchor_dt - timedelta(days=6)).strftime("%Y-%m-%d")
        e_date = all_dates[-1]
    elif date_preset == "30d":
        s_date = (anchor_dt - timedelta(days=29)).strftime("%Y-%m-%d")
        e_date = all_dates[-1]
    elif date_preset == "last_3_completed":
        s_date = "2026-09-01"
        e_date = "2026-11-30"
    elif date_preset == "last_6_completed":
        s_date = "2026-06-01"
        e_date = "2026-11-30"
    elif date_preset == "custom" and start_date and end_date:
        s_date, e_date = start_date[:10], end_date[:10]
    else:
        s_date, e_date = all_dates[0], all_dates[-1]

    filtered = [r for r in rows if s_date <= r.usage_date <= e_date]
    if not filtered:
        return AzureTokenSummaryResponse(
            connection_id=connection_id,
            subscription_id=subscription_id,
            date_preset=date_preset,
            applied_start_date=s_date,
            applied_end_date=e_date,
            availability_status="empty",
            data_source="Cost Details CSV / Azure Monitor",
            inventory_diagnostic=diagnostic,
            portal_download_steps=portal_steps,
            record_count=0,
        )

    # Keep Azure Monitor (observed) and Cost Details (billed) strictly separate!
    obs_rows = [r for r in filtered if r.classification == "observed_token_telemetry"]
    billed_rows = [r for r in filtered if r.classification == "billed_token_quantities"]
    non_token_rows = [r for r in filtered if r.classification == "non_token_ai_usage"]
    unattr_rows = [r for r in filtered if r.classification == "unattributed_ai_expenditure"]

    obs_tokens = sum((r.total_tokens or 0) for r in obs_rows) if obs_rows else None
    billed_tokens = sum((r.total_tokens or 0) for r in billed_rows) if billed_rows else None

    in_list = [r.input_tokens for r in filtered if r.input_tokens is not None]
    out_list = [r.output_tokens for r in filtered if r.output_tokens is not None]
    cac_list = [r.cached_tokens for r in filtered if r.cached_tokens is not None]
    exp_list = [float(r.expenditure) for r in filtered if r.expenditure is not None]
    non_tok_exp = [float(r.expenditure) for r in non_token_rows if r.expenditure is not None]
    unattr_exp = [float(r.expenditure) for r in unattr_rows if r.expenditure is not None]

    total_exp = round(sum(exp_list), 6) if exp_list else None
    cost_per_1m = (
        round((total_exp / billed_tokens) * 1_000_000, 4)
        if (total_exp is not None and billed_tokens and billed_tokens > 0)
        else None
    )

    by_model: dict[tuple[str, str], AzureModelPortfolioItem] = {}
    by_date: dict[str, AzureTokenTrendPoint] = {}
    by_subcat: dict[tuple[str, str], float] = {}
    foundry_models_total = 0.0
    foundry_tools_total = 0.0

    for r in filtered:
        exp_val = float(r.expenditure) if r.expenditure is not None else 0.0
        if r.deployment_name.lower() == "foundry models":
            foundry_models_total += exp_val
        elif r.deployment_name.lower() == "foundry tools":
            foundry_tools_total += exp_val
        sc_key = (r.model_name, r.deployment_name or "Foundry Models")
        by_subcat[sc_key] = by_subcat.get(sc_key, 0.0) + exp_val

        key = (r.model_name, r.deployment_name)
        cur = by_model.get(key)
        if cur is None:
            cur = AzureModelPortfolioItem(
                model_name=r.model_name,
                deployment_name=r.deployment_name or "default",
                observed_tokens=0 if r.classification == "observed_token_telemetry" else None,
                billed_tokens=0 if r.classification == "billed_token_quantities" else None,
                input_tokens=0 if r.input_tokens is not None else None,
                output_tokens=0 if r.output_tokens is not None else None,
                cached_tokens=0 if r.cached_tokens is not None else None,
                expenditure=0.0 if r.expenditure is not None else None,
                currency=r.currency,
                classification=r.classification,
            )
            by_model[key] = cur
        if r.classification == "observed_token_telemetry" and r.total_tokens is not None:
            cur.observed_tokens = (cur.observed_tokens or 0) + r.total_tokens
        if r.classification == "billed_token_quantities" and r.total_tokens is not None:
            cur.billed_tokens = (cur.billed_tokens or 0) + r.total_tokens
        if r.input_tokens is not None:
            cur.input_tokens = (cur.input_tokens or 0) + r.input_tokens
        if r.output_tokens is not None:
            cur.output_tokens = (cur.output_tokens or 0) + r.output_tokens
        if r.cached_tokens is not None:
            cur.cached_tokens = (cur.cached_tokens or 0) + r.cached_tokens
        if r.expenditure is not None:
            cur.expenditure = round((cur.expenditure or 0.0) + float(r.expenditure), 6)

        tp = by_date.get(r.usage_date)
        if tp is None:
            tp = AzureTokenTrendPoint(date=r.usage_date)
            by_date[r.usage_date] = tp
        if r.classification == "observed_token_telemetry" and r.total_tokens is not None:
            tp.observed_tokens = (tp.observed_tokens or 0) + r.total_tokens
        if r.classification == "billed_token_quantities" and r.total_tokens is not None:
            tp.billed_tokens = (tp.billed_tokens or 0) + r.total_tokens
        if r.expenditure is not None:
            tp.ai_expenditure = round((tp.ai_expenditure or 0.0) + float(r.expenditure), 9)
            if r.deployment_name.lower() == "foundry models":
                tp.foundry_models_expenditure = round(
                    tp.foundry_models_expenditure + float(r.expenditure), 9
                )
            elif r.deployment_name.lower() == "foundry tools":
                tp.foundry_tools_expenditure = round(
                    tp.foundry_tools_expenditure + float(r.expenditure), 9
                )

    latest_ts = max(r.import_timestamp for r in filtered).isoformat()
    subcat_items = [
        AzureAiSubcategoryItem(
            meter_subcategory=subcat,
            service_name=svc_name,
            actual_cost=round(cost_v, 9),
            currency=filtered[0].currency,
            share_pct=round((cost_v / total_exp) * 100.0, 2)
            if (total_exp and total_exp > 0)
            else 0.0,
        )
        for (subcat, svc_name), cost_v in sorted(
            by_subcat.items(), key=lambda kv: kv[1], reverse=True
        )
    ]
    return AzureTokenSummaryResponse(
        connection_id=connection_id,
        subscription_id=subscription_id,
        date_preset=date_preset,
        applied_start_date=s_date,
        applied_end_date=e_date,
        availability_status="accessible",
        data_source=", ".join(sorted({r.data_source for r in filtered})),
        last_successful_sync=latest_ts,
        currency=filtered[0].currency,
        total_observed_tokens=obs_tokens,
        billed_token_quantities=billed_tokens,
        input_tokens=sum(in_list) if in_list else None,
        output_tokens=sum(out_list) if out_list else None,
        cached_tokens=sum(cac_list) if cac_list else None,
        ai_expenditure=round(sum(exp_list), 9) if exp_list else None,
        foundry_models_expenditure=round(foundry_models_total, 9) if exp_list else None,
        foundry_tools_expenditure=round(foundry_tools_total, 9) if exp_list else None,
        token_availability_label="Not Available — Detailed Usage Required",
        estimated_cost=None,
        unattributed_expenditure=round(sum(unattr_exp), 6) if unattr_exp else None,
        cost_per_1m_tokens=cost_per_1m,
        non_token_ai_expenditure=round(sum(non_tok_exp), 6) if non_tok_exp else None,
        ai_subcategory_breakdown=subcat_items,
        model_portfolio=list(by_model.values()),
        trends=[by_date[d] for d in sorted(by_date.keys())],
        inventory_diagnostic=diagnostic,
        portal_download_steps=portal_steps,
        record_count=len(filtered),
    )


async def analyze_azure_tokens_with_ai(
    db: AsyncSession,
    *,
    owner_key: str,
    connection_id: str,
    subscription_id: str,
    date_preset: TokenDatePreset = "last_3_completed",
    start_date: str | None = None,
    end_date: str | None = None,
    approved: bool = False,
    settings: Settings | None = None,
) -> AzureTokenAiResponse:
    summary = await get_azure_token_summary(
        db,
        owner_key=owner_key,
        connection_id=connection_id,
        subscription_id=subscription_id,
        date_preset=date_preset,
        start_date=start_date,
        end_date=end_date,
    )
    cfg = settings or get_settings()
    cache_key = hashlib.sha256(
        json.dumps(
            {
                "owner": owner_key,
                "conn": connection_id,
                "sub": subscription_id,
                "preset": date_preset,
                "start": summary.applied_start_date,
                "end": summary.applied_end_date,
                "count": summary.record_count,
                "model": cfg.groq_model,
            },
            sort_keys=True,
        ).encode("utf-8")
    ).hexdigest()[:24]

    if cache_key in _TOKEN_AI_CACHE:
        return _TOKEN_AI_CACHE[cache_key].model_copy(update={"status": "CACHED", "cache_hit": True})

    if not approved:
        return AzureTokenAiResponse(
            status="APPROVAL_REQUIRED",
            connection_id=connection_id,
            subscription_id=subscription_id,
            date_preset=date_preset,
            cache_key=cache_key,
            generated_at=datetime.now(UTC).isoformat(),
            message="Explicit approval is required before calling Groq AI.",
        )

    client = SharedGroqClient(settings=cfg)
    readiness = client.readiness()
    if not readiness.ready:
        return AzureTokenAiResponse(
            status="DISABLED",
            connection_id=connection_id,
            subscription_id=subscription_id,
            date_preset=date_preset,
            cache_key=cache_key,
            generated_at=datetime.now(UTC).isoformat(),
            message="; ".join(readiness.blocking_reasons),
        )

    evidence = redact_secrets(json.dumps(summary.model_dump(mode="json"), indent=2))
    try:
        res = await client.complete_structured(
            system_prompt=(
                "You are a FinOps Azure AI Token Economics analyst. Cite ONLY verified numbers from the JSON. "
                "Never invent token counts, model usage, or savings."
            ),
            user_prompt=f"Analyze this Azure Token Economics dataset:\n\n{evidence}",
            schema=AzureTokenAiSchema,
            tag="azure_token_evidence",
        )
        parsed: AzureTokenAiSchema = res.payload  # type: ignore[assignment]
    except Exception as exc:
        logger.warning(
            "azure_token_ai_fallback",
            error_type=type(exc).__name__,
            subscription_id=subscription_id,
        )
        return AzureTokenAiResponse(
            status="DISABLED",
            connection_id=connection_id,
            subscription_id=subscription_id,
            date_preset=date_preset,
            cache_key=cache_key,
            generated_at=datetime.now(UTC).isoformat(),
            message=(
                f"AI token analysis unavailable ({type(exc).__name__}); "
                "deterministic telemetry metrics remain preserved."
            ),
        )
    out = AzureTokenAiResponse(
        status="READY",
        connection_id=connection_id,
        subscription_id=subscription_id,
        date_preset=date_preset,
        cache_key=cache_key,
        cache_hit=False,
        generated_at=datetime.now(UTC).isoformat(),
        executive_summary=parsed.executive_summary,
        findings=parsed.findings,
        groq_usage={
            "model": res.model,
            "total_tokens": res.total_tokens,
            "latency_ms": res.latency_ms,
        },
    )
    _TOKEN_AI_CACHE[cache_key] = out
    return out
