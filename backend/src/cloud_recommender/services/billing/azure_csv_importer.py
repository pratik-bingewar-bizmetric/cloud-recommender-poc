"""U6.3F: Idempotent Azure Historical Billing CSV Importer (Read-Only / Zero-Fabrication).

Validates subscription identity, connection ownership, billing period, currency, resource identity,
meter identity, original usage quantity, unit of measure, actual expenditure, charge type, credits/refunds,
and source provenance ('file_import'). Quarantines invalid rows and never derives token counts by dividing
expenditure by an assumed GPT-4o price.
"""

from __future__ import annotations

import csv
import hashlib
import io
from dataclasses import dataclass, field
from datetime import datetime
from decimal import Decimal, InvalidOperation
from typing import Literal

from pydantic import BaseModel, Field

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


class AzureBillingImportedRecord(BaseModel):
    row_hash: str
    owner_key: str
    connection_id: str
    subscription_id: str
    billing_period_start: str
    billing_period_end: str
    currency: str
    resource_id: str
    service_name: str
    meter_id: str
    meter_name: str
    usage_quantity: Decimal
    unit_of_measure: str
    actual_cost_usd: Decimal
    charge_type: str
    is_credit_or_refund: bool = False
    is_ai_service: bool = False
    verified_tokens: int | None = None
    record_type: Literal["actual", "forecast"] = "actual"
    is_partial_period: bool = False
    forecast_cost_usd: Decimal | None = None
    source_provenance: Literal["file_import"] = "file_import"


class AzureBillingQuarantinedRow(BaseModel):
    row_number: int
    reason: str


class AzureBillingImportResult(BaseModel):
    connection_id: str
    subscription_id: str
    source_provenance: Literal["file_import"] = "file_import"
    imported_count: int = 0
    duplicate_skipped_count: int = 0
    quarantined_count: int = 0
    total_actual_cost: Decimal = Decimal("0")
    total_ai_cost: Decimal = Decimal("0")
    total_verified_tokens: int | None = None
    forecast_cost_usd: Decimal | None = None
    forecast_date: str | None = None
    source_checksum: str = ""
    currency: str = "USD"
    records: list[AzureBillingImportedRecord] = Field(default_factory=list)
    quarantined_rows: list[AzureBillingQuarantinedRow] = Field(default_factory=list)


def _is_ai_meter(service_name: str, meter_name: str) -> bool:
    combined = f"{service_name} {meter_name}".lower()
    return any(
        k in combined
        for k in (
            "azure openai",
            "cognitive services",
            "openai",
            "gpt",
            "ai foundry",
            "machine learning",
        )
    )


def _convert_verified_tokens(qty: Decimal, unit: str) -> int | None:
    mult = _VERIFIED_TOKEN_UNITS.get(unit.strip().lower())
    if mult is None:
        return None
    return int(qty * Decimal(mult))


@dataclass
class AzureBillingCsvImporter:
    """In-session / tenant-scoped idempotent Azure Cost Management CSV importer."""

    _seen_hashes_by_owner: dict[str, set[str]] = field(default_factory=dict)

    def import_csv(
        self,
        csv_text: str,
        *,
        owner_key: str,
        connection_id: str,
        expected_subscription_id: str,
    ) -> AzureBillingImportResult:
        reader = csv.DictReader(io.StringIO(csv_text.strip()))
        if not reader.fieldnames:
            return AzureBillingImportResult(
                connection_id=connection_id,
                subscription_id=expected_subscription_id,
                quarantined_count=1,
                quarantined_rows=[
                    AzureBillingQuarantinedRow(row_number=1, reason="Empty or missing CSV header.")
                ],
            )

        normalized_fields = {f.strip() for f in reader.fieldnames if f}
        if "UsageDate" in normalized_fields and (
            "CostUSD" in normalized_fields
            or "Cost" in normalized_fields
            or "ForecastCost" in normalized_fields
        ):
            return self._import_subscription_summary_csv(
                csv_text=csv_text,
                owner_key=owner_key,
                connection_id=connection_id,
                expected_subscription_id=expected_subscription_id,
            )

        seen = self._seen_hashes_by_owner.setdefault(f"{owner_key}:{connection_id}", set())
        records: list[AzureBillingImportedRecord] = []
        quarantined: list[AzureBillingQuarantinedRow] = []
        dup_skipped = 0
        total_cost = Decimal("0")
        total_ai_cost = Decimal("0")
        tok_sum = 0
        has_verified_tokens = False
        currency = "USD"

        for idx, raw in enumerate(reader, start=2):
            sub_id = (raw.get("SubscriptionId") or raw.get("subscription_id") or "").strip()
            if not sub_id or sub_id.lower() != expected_subscription_id.lower():
                quarantined.append(
                    AzureBillingQuarantinedRow(
                        row_number=idx,
                        reason=f"Subscription mismatch or missing (got '{sub_id}', expected '{expected_subscription_id}').",
                    )
                )
                continue

            p_start = (raw.get("BillingPeriodStartDate") or raw.get("Date") or "").strip()
            p_end = (raw.get("BillingPeriodEndDate") or p_start).strip()
            res_id = (raw.get("ResourceId") or raw.get("resource_id") or "").strip()
            svc_name = (raw.get("ServiceName") or raw.get("ConsumedService") or "").strip()
            meter_id = (raw.get("MeterId") or raw.get("meter_id") or "").strip()
            meter_name = (raw.get("MeterName") or raw.get("meter_name") or "").strip()
            unit = (raw.get("UnitOfMeasure") or raw.get("unit") or "").strip()
            charge_type = (raw.get("ChargeType") or "Usage").strip()
            curr = (raw.get("BillingCurrency") or raw.get("Currency") or "USD").strip().upper()

            if not (p_start and res_id and meter_id and unit):
                quarantined.append(
                    AzureBillingQuarantinedRow(
                        row_number=idx,
                        reason="Missing required fields (date, ResourceId, MeterId, or UnitOfMeasure).",
                    )
                )
                continue

            try:
                datetime.fromisoformat(p_start[:10])
                datetime.fromisoformat(p_end[:10])
            except ValueError:
                quarantined.append(
                    AzureBillingQuarantinedRow(
                        row_number=idx, reason=f"Invalid date format '{p_start}'."
                    )
                )
                continue

            try:
                qty = Decimal((raw.get("Quantity") or raw.get("UsageQuantity") or "").strip())
                cost = Decimal(
                    (raw.get("CostInBillingCurrency") or raw.get("PreTaxCost") or "").strip()
                )
            except (InvalidOperation, ValueError):
                quarantined.append(
                    AzureBillingQuarantinedRow(
                        row_number=idx, reason="Non-numeric Quantity or Cost."
                    )
                )
                continue

            row_key = "|".join(
                [
                    owner_key,
                    connection_id,
                    sub_id.lower(),
                    p_start,
                    p_end,
                    res_id,
                    meter_id,
                    unit,
                    str(qty),
                    str(cost),
                    charge_type,
                ]
            )
            row_hash = hashlib.sha256(row_key.encode("utf-8")).hexdigest()
            if row_hash in seen:
                dup_skipped += 1
                continue
            seen.add(row_hash)

            is_credit = charge_type.lower() in ("credit", "refund") or cost < 0
            is_ai = _is_ai_meter(svc_name, meter_name)
            v_tokens = _convert_verified_tokens(qty, unit) if is_ai else None
            if v_tokens is not None:
                tok_sum += v_tokens
                has_verified_tokens = True

            currency = curr
            total_cost += cost
            if is_ai:
                total_ai_cost += cost

            records.append(
                AzureBillingImportedRecord(
                    row_hash=row_hash,
                    owner_key=owner_key,
                    connection_id=connection_id,
                    subscription_id=sub_id,
                    billing_period_start=p_start,
                    billing_period_end=p_end,
                    currency=curr,
                    resource_id=res_id,
                    service_name=svc_name,
                    meter_id=meter_id,
                    meter_name=meter_name,
                    usage_quantity=qty,
                    unit_of_measure=unit,
                    actual_cost_usd=cost,
                    charge_type=charge_type,
                    is_credit_or_refund=is_credit,
                    is_ai_service=is_ai,
                    verified_tokens=v_tokens,
                )
            )

        return AzureBillingImportResult(
            connection_id=connection_id,
            subscription_id=expected_subscription_id,
            imported_count=len(records),
            duplicate_skipped_count=dup_skipped,
            quarantined_count=len(quarantined),
            total_actual_cost=total_cost,
            total_ai_cost=total_ai_cost,
            total_verified_tokens=tok_sum if has_verified_tokens else None,
            currency=currency,
            records=records,
            quarantined_rows=quarantined,
        )

    def _import_subscription_summary_csv(
        self,
        *,
        csv_text: str,
        owner_key: str,
        connection_id: str,
        expected_subscription_id: str,
    ) -> AzureBillingImportResult:
        """Import subscription-level monthly summary CSV (UsageDate, CostUSD, Cost, ForecastCost, Currency)."""
        sub_id = (expected_subscription_id or "").strip()
        if not sub_id:
            return AzureBillingImportResult(
                connection_id=connection_id,
                subscription_id="",
                quarantined_count=1,
                quarantined_rows=[
                    AzureBillingQuarantinedRow(
                        row_number=1,
                        reason="Explicit Azure subscription_id association is required because cost-analysis.csv has no SubscriptionId column.",
                    )
                ],
            )

        checksum = hashlib.sha256(csv_text.encode("utf-8")).hexdigest()
        reader = csv.DictReader(io.StringIO(csv_text.strip()))
        raw_rows = list(reader)

        # Identify months that carry a forecast record (e.g., 2026-12-31 indicates 2026-12 is partial)
        forecast_months: set[str] = set()
        for raw in raw_rows:
            u_date = (raw.get("UsageDate") or "").strip()
            f_raw = (raw.get("ForecastCost") or "").strip()
            if u_date and f_raw:
                forecast_months.add(u_date[:7])

        seen = self._seen_hashes_by_owner.setdefault(f"{owner_key}:{connection_id}", set())
        records: list[AzureBillingImportedRecord] = []
        quarantined: list[AzureBillingQuarantinedRow] = []
        dup_skipped = 0
        total_actual = Decimal("0")
        forecast_val: Decimal | None = None
        forecast_date: str | None = None
        currency = "USD"

        for idx, raw in enumerate(raw_rows, start=2):
            u_date = (raw.get("UsageDate") or "").strip()
            cost_usd_raw = (raw.get("CostUSD") or "").strip()
            cost_raw = (raw.get("Cost") or "").strip()
            forecast_raw = (raw.get("ForecastCost") or "").strip()
            curr = (raw.get("Currency") or "USD").strip().upper() or "USD"

            if not u_date:
                quarantined.append(
                    AzureBillingQuarantinedRow(row_number=idx, reason="Missing UsageDate.")
                )
                continue
            try:
                dt = datetime.fromisoformat(u_date[:10])
            except ValueError:
                quarantined.append(
                    AzureBillingQuarantinedRow(
                        row_number=idx, reason=f"Invalid UsageDate '{u_date}'."
                    )
                )
                continue

            currency = curr
            # Forecast row (separate from actual expenditure)
            if forecast_raw and not cost_usd_raw and not cost_raw:
                try:
                    f_dec = Decimal(forecast_raw)
                except (InvalidOperation, ValueError):
                    quarantined.append(
                        AzureBillingQuarantinedRow(
                            row_number=idx, reason="Non-numeric ForecastCost."
                        )
                    )
                    continue
                p_start = dt.strftime("%Y-%m-%d")
                p_end = p_start
                row_key = "|".join(
                    [
                        owner_key,
                        connection_id,
                        sub_id.lower(),
                        p_start,
                        p_end,
                        "forecast",
                        str(f_dec),
                    ]
                )
                row_hash = hashlib.sha256(row_key.encode("utf-8")).hexdigest()
                if row_hash in seen:
                    dup_skipped += 1
                    continue
                seen.add(row_hash)
                forecast_val = f_dec
                forecast_date = p_start
                records.append(
                    AzureBillingImportedRecord(
                        row_hash=row_hash,
                        owner_key=owner_key,
                        connection_id=connection_id,
                        subscription_id=sub_id,
                        billing_period_start=p_start,
                        billing_period_end=p_end,
                        currency=curr,
                        resource_id=f"/subscriptions/{sub_id}",
                        service_name="Subscription Forecast",
                        meter_id="subscription-forecast",
                        meter_name="ForecastCost",
                        usage_quantity=Decimal("1"),
                        unit_of_measure="Month",
                        actual_cost_usd=Decimal("0"),
                        charge_type="Forecast",
                        record_type="forecast",
                        is_partial_period=True,
                        forecast_cost_usd=f_dec,
                    )
                )
                continue

            # Actual monthly row: CostUSD and Cost are equivalent; never sum them together.
            chosen_cost_raw = cost_usd_raw or cost_raw
            if not chosen_cost_raw:
                quarantined.append(
                    AzureBillingQuarantinedRow(
                        row_number=idx, reason="Missing CostUSD/Cost and ForecastCost."
                    )
                )
                continue
            try:
                cost_dec = Decimal(chosen_cost_raw)
            except (InvalidOperation, ValueError):
                quarantined.append(
                    AzureBillingQuarantinedRow(row_number=idx, reason="Non-numeric CostUSD/Cost.")
                )
                continue

            # Half-open monthly interval [YYYY-MM-01, next_month_YYYY-MM-01)
            month_start = dt.replace(day=1)
            if month_start.month == 12:
                next_month = month_start.replace(year=month_start.year + 1, month=1, day=1)
            else:
                next_month = month_start.replace(month=month_start.month + 1, day=1)
            p_start = month_start.strftime("%Y-%m-%d")
            p_end = next_month.strftime("%Y-%m-%d")
            is_partial = month_start.strftime("%Y-%m") in forecast_months

            row_key = "|".join(
                [owner_key, connection_id, sub_id.lower(), p_start, p_end, "actual", str(cost_dec)]
            )
            row_hash = hashlib.sha256(row_key.encode("utf-8")).hexdigest()
            if row_hash in seen:
                dup_skipped += 1
                continue
            seen.add(row_hash)

            total_actual += cost_dec
            records.append(
                AzureBillingImportedRecord(
                    row_hash=row_hash,
                    owner_key=owner_key,
                    connection_id=connection_id,
                    subscription_id=sub_id,
                    billing_period_start=p_start,
                    billing_period_end=p_end,
                    currency=curr,
                    resource_id=f"/subscriptions/{sub_id}",
                    service_name="Subscription Monthly Aggregate",
                    meter_id="subscription-monthly-actual",
                    meter_name="PreTaxCost",
                    usage_quantity=Decimal("1"),
                    unit_of_measure="Month",
                    actual_cost_usd=cost_dec,
                    charge_type="Usage",
                    record_type="actual",
                    is_partial_period=is_partial,
                    is_ai_service=False,
                    verified_tokens=None,
                )
            )

        return AzureBillingImportResult(
            connection_id=connection_id,
            subscription_id=sub_id,
            imported_count=len(records),
            duplicate_skipped_count=dup_skipped,
            quarantined_count=len(quarantined),
            total_actual_cost=total_actual,
            total_ai_cost=Decimal("0"),
            total_verified_tokens=None,
            forecast_cost_usd=forecast_val,
            forecast_date=forecast_date,
            source_checksum=checksum,
            currency=currency,
            records=records,
            quarantined_rows=quarantined,
        )
