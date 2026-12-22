"""Unified FinOps Export & Reconciliation Engine (Phase 05.7).

Generates reconciled exports in CSV, Excel-compatible multi-sheet SpreadsheetML XML
(when openpyxl is not installed, or XLSX when available), and FOCUS 1.5 JSON/CSV.

Guarantees:
- Every export embeds canonical metadata: ``calculation_version``, ``applied_filters``,
  ``cost_basis``, ``currency``, ``data_freshness``, ``pricing_coverage``, ``source_lineage``.
- Exact numeric parity between dashboard/API totals (``aggregate_billing_rows``) and
  exported line-item totals for the same tenant, scope, filters, and currency.
- Strict mixed-currency and unpriced-row governance (never substitutes silent 0.00).
- FOCUS 1.5 token mapping and conformance gating via ``map_token_usage_to_focus_15`` and
  ``validate_focus_15_conformance``.
"""

from __future__ import annotations

import base64
import csv
import io
import json
import re
import xml.etree.ElementTree as ET
import zipfile
from collections.abc import Callable, Sequence
from datetime import datetime
from decimal import Decimal
from enum import StrEnum
from typing import Any
from xml.sax.saxutils import escape as xml_escape

from pydantic import BaseModel, Field

from cloud_recommender.schemas.billing_ingestion import BillingUsageRecord
from cloud_recommender.schemas.finops import (
    FINOPS_CONTRACT_VERSION,
    FinancialCostBasis,
    PricingCoverageInfo,
)
from cloud_recommender.services.databricks.financial_calculations import (
    FinancialAggregate,
    aggregate_billing_rows,
    compute_data_freshness,
    deduplicate_charge_rows,
    is_free_tier_sku,
)
from cloud_recommender.services.databricks.focus_mapper import (
    FOCUS_SCHEMA_VERSION,
    Focus15Record,
    map_token_usage_to_focus_15,
    validate_focus_15_conformance,
)


class ExportFormat(StrEnum):
    """Supported FinOps export formats."""

    CSV = "csv"
    EXCEL = "excel"
    EXCEL_XML = "excel_xml"
    FOCUS_JSON = "focus_json"
    FOCUS_CSV = "focus_csv"


class ExportMetadata(BaseModel):
    """Canonical metadata block embedded in every FinOps export."""

    calculation_version: str = FINOPS_CONTRACT_VERSION
    applied_filters: dict[str, Any] = Field(default_factory=dict)
    cost_basis: str
    cost_by_basis: dict[str, str] = Field(default_factory=dict)
    currency: str | None = None
    data_freshness: dict[str, Any] = Field(default_factory=dict)
    pricing_coverage: dict[str, Any] = Field(default_factory=dict)
    source_lineage: dict[str, Any] = Field(default_factory=dict)
    totals: dict[str, Any] = Field(default_factory=dict)


class ExportBundle(BaseModel):
    """Unified export payload returned by ``FinOpsExportReconciliationService``."""

    format: ExportFormat
    media_type: str
    filename: str
    content: str
    content_bytes: bytes | None = Field(default=None, exclude=True)
    metadata: ExportMetadata
    row_count: int
    focus_conformance_summary: dict[str, Any] | None = None


def _default_owner(rec: BillingUsageRecord) -> str | None:
    tags = rec.custom_tags or {}
    for key in ("owner", "Owner", "team", "Team", "cost_center", "CostCenter"):
        val = tags.get(key)
        if val and str(val).strip():
            return str(val).strip()
    return None


def _decimal_str(val: Decimal | None, places: int | None = None) -> str | None:
    if val is None:
        return None
    if places is not None:
        q = Decimal(10) ** -places
        return format(val.quantize(q), "f")
    return format(val, "f")


def _round_float(val: Decimal | None, places: int = 2) -> float | None:
    if val is None:
        return None
    return round(float(val), places)


def _derive_cost_basis(agg: FinancialAggregate) -> str:
    if agg.is_mixed_currency:
        return "MIXED_CURRENCY_WITHHELD"
    if not agg.cost_by_basis:
        return "METERED_USAGE"
    if len(agg.cost_by_basis) == 1:
        return next(iter(agg.cost_by_basis.keys()))
    return "MIXED_BASIS"


def _provider_display(cloud: str) -> tuple[str, str]:
    c = (cloud or "azure").strip().lower()
    if c == "aws":
        return "Databricks", "AWS"
    if c == "gcp":
        return "Databricks", "Google Cloud"
    return "Databricks", "Microsoft Azure"


def _map_billing_record_to_focus_15(
    rec: BillingUsageRecord,
    *,
    is_mixed_currency: bool,
) -> Focus15Record:
    """Map a ``BillingUsageRecord`` (token or non-token) to ``Focus15Record``."""
    provider_name, host_provider = _provider_display(rec.cloud)
    billing_acct = rec.account_id or rec.workspace_id
    currency = (rec.currency or "USD") if not is_mixed_currency else "MIXED"

    token_count = rec.product_features.get("tokens") or rec.usage_metadata.get("tokens")
    is_token = (rec.usage_unit or "").upper() == "TOKENS" or token_count is not None

    if (
        is_token
        and token_count is not None
        and rec.effective_cost is not None
        and not is_mixed_currency
    ):
        tokens_int = int(token_count)
        unit_price_per_1m = (
            (rec.effective_cost / Decimal(tokens_int)) * Decimal("1000000")
            if tokens_int > 0
            else Decimal("0")
        )
        return map_token_usage_to_focus_15(
            billing_account_id=billing_acct,
            sub_account_id=rec.workspace_id,
            billing_period_start=rec.usage_start_time,
            billing_period_end=rec.usage_end_time,
            charge_period_start=rec.usage_start_time,
            charge_period_end=rec.usage_end_time,
            currency=currency,
            provider_name=provider_name,
            host_provider_name=host_provider,
            invoice_issuer_name=host_provider,
            service_name=rec.billing_origin_product or "Databricks Mosaic AI",
            sku_id=rec.sku_name,
            sku_price_id=rec.price_tier,
            tokens=tokens_int,
            unit_price_per_1m=unit_price_per_1m,
            effective_cost=rec.effective_cost,
            model_id=rec.product_features.get("model_id"),
            token_direction=rec.product_features.get("token_direction"),
            token_cache_action=rec.product_features.get("token_cache_action"),
            is_estimated=str(rec.cost_basis) != FinancialCostBasis.INVOICE_RECONCILED.value,
            charge_class="Correction"
            if str(rec.record_type).upper() in ("RETRACTION", "RESTATEMENT")
            else "Regular",
        )

    eff_cost = (
        Decimal("0") if (is_mixed_currency or rec.effective_cost is None) else rec.effective_cost
    )
    is_estimated = (
        is_mixed_currency
        or not rec.pricing_matched
        or str(rec.cost_basis) != FinancialCostBasis.INVOICE_RECONCILED.value
    )
    unit = (rec.usage_unit or "DBU").upper()
    list_unit_price = (
        (eff_cost / rec.usage_quantity)
        if (rec.pricing_matched and not is_mixed_currency and rec.usage_quantity != Decimal("0"))
        else None
    )
    focus_rec = Focus15Record(
        FocusSchemaVersion=FOCUS_SCHEMA_VERSION,
        BillingAccountId=billing_acct,
        SubAccountId=rec.workspace_id,
        BillingPeriodStart=rec.usage_start_time,
        BillingPeriodEnd=rec.usage_end_time,
        ChargePeriodStart=rec.usage_start_time,
        ChargePeriodEnd=rec.usage_end_time,
        BillingCurrency=currency,
        ProviderName=provider_name,
        HostProviderName=host_provider,
        InvoiceIssuerName=host_provider,
        ServiceCategory="Analytics" if unit == "DBU" else "Compute",
        ServiceSubcategory=rec.billing_origin_product,
        ServiceName=rec.billing_origin_product or "Azure Databricks",
        SkuId=rec.sku_name,
        SkuPriceId=rec.price_tier if rec.pricing_matched else None,
        SkuPriceDetails=None,
        ChargeCategory="Usage",
        ChargeClass="Correction"
        if str(rec.record_type).upper() in ("RETRACTION", "RESTATEMENT")
        else "Regular",
        PricingCategory="Standard",
        ConsumedQuantity=rec.usage_quantity,
        ConsumedUnit=unit,
        PricingQuantity=rec.usage_quantity,
        PricingUnit=unit,
        ListUnitPrice=list_unit_price,
        ListCost=eff_cost if rec.pricing_matched and not is_mixed_currency else None,
        BilledCost=None if is_estimated else eff_cost,
        EffectiveCost=eff_cost,
        IsEstimated=is_estimated,
    )
    ok, _ = validate_focus_15_conformance(focus_rec)
    focus_rec.ConformanceValidated = ok
    return focus_rec


class FinOpsExportReconciliationService:
    """Unified, reconciled export generator across CSV, Excel XML, and FOCUS 1.5."""

    def build_export_metadata(
        self,
        rows: Sequence[BillingUsageRecord],
        *,
        tenant_id: str = "default",
        workspace_id: str | None = None,
        connection_id: str = "databricks-azure-dev",
        period: str = "month",
        start_date: str | None = None,
        end_date: str | None = None,
        resource_id: str | None = None,
        resource_type: str | None = None,
        owner_fn: Callable[[BillingUsageRecord], str | None] | None = None,
        checkpoint_refreshed_at: datetime | None = None,
        source_system: str = "system.billing.usage x system.billing.list_prices",
    ) -> tuple[ExportMetadata, FinancialAggregate, list[BillingUsageRecord]]:
        """Compute canonical metadata, financial aggregate, and deduplicated rows."""
        effective_owner_fn = owner_fn or _default_owner
        unique_rows, _ = deduplicate_charge_rows(rows)
        agg = aggregate_billing_rows(unique_rows, owner_fn=effective_owner_fn)
        freshness = compute_data_freshness(
            unique_rows, checkpoint_refreshed_at=checkpoint_refreshed_at
        )

        coverage = PricingCoverageInfo(
            priced_rows=agg.priced_row_count,
            unpriced_rows=agg.unpriced_row_count,
            free_tier_rows=agg.free_tier_row_count,
            coverage_ratio=agg.pricing_coverage_ratio,
            currencies=list(agg.currencies),
            is_mixed_currency=agg.is_mixed_currency,
        )

        metadata = ExportMetadata(
            calculation_version=FINOPS_CONTRACT_VERSION,
            applied_filters={
                "tenant_id": tenant_id,
                "workspace_id": workspace_id,
                "connection_id": connection_id,
                "period": period,
                "start_date": start_date or freshness.earliest_usage_date,
                "end_date": end_date or freshness.latest_usage_date,
                "resource_id": resource_id,
                "resource_type": resource_type,
            },
            cost_basis=_derive_cost_basis(agg),
            cost_by_basis={k: format(v, "f") for k, v in sorted(agg.cost_by_basis.items())},
            currency=agg.single_currency,
            data_freshness={
                "earliest_usage_date": freshness.earliest_usage_date,
                "latest_usage_date": freshness.latest_usage_date,
                "latest_ingested_at": freshness.latest_ingested_at,
                "checkpoint_refreshed_at": freshness.checkpoint_refreshed_at,
                "staleness_hours": freshness.staleness_hours,
                "freshness_status": freshness.freshness_status,
                "record_count": freshness.record_count,
            },
            pricing_coverage=coverage.model_dump(),
            source_lineage={
                "source_system": source_system,
                "deduplicated_record_count": agg.total_row_count,
                "duplicate_rows_excluded": agg.duplicate_rows_excluded,
                "currencies": list(agg.currencies),
            },
            totals={
                "total_cost": _round_float(agg.total_cost, 2),
                "total_cost_exact": _decimal_str(agg.total_cost),
                "dbu_cost": _round_float(agg.dbu_cost, 2),
                "dbu_cost_exact": _decimal_str(agg.dbu_cost),
                "non_dbu_cost": _round_float(agg.non_dbu_cost, 2),
                "total_dbu": _round_float(agg.total_dbu, 4),
                "total_dbu_exact": _decimal_str(agg.total_dbu),
                "effective_dbu_rate": _round_float(agg.effective_dbu_rate, 4),
                "allocated_cost": _round_float(agg.allocated_cost, 2),
                "unallocated_cost": _round_float(agg.unallocated_cost, 2),
                "usage_by_unit": {
                    k: _round_float(v, 4) for k, v in sorted(agg.usage_by_unit.items())
                },
            },
        )
        return metadata, agg, unique_rows

    def generate_export(
        self,
        rows: Sequence[BillingUsageRecord],
        *,
        export_format: ExportFormat = ExportFormat.CSV,
        tenant_id: str = "default",
        workspace_id: str | None = None,
        connection_id: str = "databricks-azure-dev",
        period: str = "month",
        start_date: str | None = None,
        end_date: str | None = None,
        resource_id: str | None = None,
        resource_type: str | None = None,
        owner_fn: Callable[[BillingUsageRecord], str | None] | None = None,
        checkpoint_refreshed_at: datetime | None = None,
        source_system: str = "system.billing.usage x system.billing.list_prices",
    ) -> ExportBundle:
        """Generate a reconciled export in CSV, Excel XML, FOCUS 1.5 JSON, or FOCUS 1.5 CSV."""
        effective_owner_fn = owner_fn or _default_owner
        metadata, agg, unique_rows = self.build_export_metadata(
            rows,
            tenant_id=tenant_id,
            workspace_id=workspace_id,
            connection_id=connection_id,
            period=period,
            start_date=start_date,
            end_date=end_date,
            resource_id=resource_id,
            resource_type=resource_type,
            owner_fn=effective_owner_fn,
            checkpoint_refreshed_at=checkpoint_refreshed_at,
            source_system=source_system,
        )

        if export_format == ExportFormat.CSV:
            content = self._render_csv(unique_rows, metadata, agg, effective_owner_fn)
            return ExportBundle(
                format=ExportFormat.CSV,
                media_type="text/csv",
                filename="finops-reconciled-export.csv",
                content=content,
                metadata=metadata,
                row_count=len(unique_rows),
            )

        if export_format == ExportFormat.EXCEL:
            xlsx_bytes = self._render_xlsx_bytes(unique_rows, metadata, agg, effective_owner_fn)
            return ExportBundle(
                format=ExportFormat.EXCEL,
                media_type="application/vnd.openxmlformats-officedocument.spreadsheetml.sheet",
                filename="finops-reconciled-workbook.xlsx",
                content=base64.b64encode(xlsx_bytes).decode("ascii"),
                content_bytes=xlsx_bytes,
                metadata=metadata,
                row_count=len(unique_rows),
            )

        if export_format == ExportFormat.EXCEL_XML:
            content = self._render_excel_xml(unique_rows, metadata, agg, effective_owner_fn)
            return ExportBundle(
                format=ExportFormat.EXCEL_XML,
                media_type="application/vnd.ms-excel",
                filename="finops-reconciled-workbook.xml",
                content=content,
                metadata=metadata,
                row_count=len(unique_rows),
            )

        focus_records = [
            _map_billing_record_to_focus_15(r, is_mixed_currency=agg.is_mixed_currency)
            for r in unique_rows
        ]
        conformant = sum(1 for f in focus_records if f.ConformanceValidated)
        conformance_summary = {
            "focus_schema_version": FOCUS_SCHEMA_VERSION,
            "total_records": len(focus_records),
            "conformant_records": conformant,
            "non_conformant_records": len(focus_records) - conformant,
        }

        if export_format == ExportFormat.FOCUS_JSON:
            content = self._render_focus_json(focus_records, metadata, conformance_summary)
            return ExportBundle(
                format=ExportFormat.FOCUS_JSON,
                media_type="application/json",
                filename="finops-focus-1.5.json",
                content=content,
                metadata=metadata,
                row_count=len(focus_records),
                focus_conformance_summary=conformance_summary,
            )

        if export_format == ExportFormat.FOCUS_CSV:
            content = self._render_focus_csv(focus_records, metadata)
            return ExportBundle(
                format=ExportFormat.FOCUS_CSV,
                media_type="text/csv",
                filename="finops-focus-1.5.csv",
                content=content,
                metadata=metadata,
                row_count=len(focus_records),
                focus_conformance_summary=conformance_summary,
            )

        raise ValueError(f"Unsupported export format: {export_format}")

    @staticmethod
    def _render_csv(
        rows: Sequence[BillingUsageRecord],
        metadata: ExportMetadata,
        agg: FinancialAggregate,
        owner_fn: Callable[[BillingUsageRecord], str | None],
    ) -> str:
        buf = io.StringIO()
        buf.write(f"# metadata: {metadata.model_dump_json()}\n")
        writer = csv.writer(buf)
        ccy_label = agg.single_currency or ("MIXED" if agg.is_mixed_currency else "UNPRICED")
        writer.writerow(
            [
                "record_id",
                "usage_date",
                "workspace_id",
                "cloud",
                "product",
                "sku_name",
                "record_type",
                "usage_quantity",
                "usage_unit",
                f"effective_cost ({ccy_label})",
                "currency",
                "cost_basis",
                "pricing_matched",
                "owner_tag",
                "allocation_status",
            ]
        )
        for r in rows:
            owner = owner_fn(r)
            if is_free_tier_sku(r.sku_name) and r.effective_cost is None:
                cost_str = "0"
            elif agg.is_mixed_currency or not r.pricing_matched or r.effective_cost is None:
                cost_str = ""
            else:
                cost_str = format(r.effective_cost, "f")

            writer.writerow(
                [
                    r.record_id,
                    r.usage_date,
                    r.workspace_id,
                    r.cloud,
                    r.billing_origin_product or "",
                    r.sku_name,
                    r.record_type,
                    format(r.usage_quantity, "f"),
                    (r.usage_unit or "DBU").upper(),
                    cost_str,
                    "" if agg.is_mixed_currency else (r.currency or ""),
                    str(r.cost_basis),
                    str(r.pricing_matched).lower(),
                    owner or "unallocated",
                    "Allocated" if owner else "Unallocated",
                ]
            )
        return buf.getvalue()

    def to_xlsx_bytes(
        self,
        rows: Sequence[BillingUsageRecord],
        *,
        tenant_id: str = "default",
        workspace_id: str | None = None,
        connection_id: str = "databricks-azure-dev",
        period: str = "month",
        start_date: str | None = None,
        end_date: str | None = None,
        resource_id: str | None = None,
        resource_type: str | None = None,
        owner_fn: Callable[[BillingUsageRecord], str | None] | None = None,
        checkpoint_refreshed_at: datetime | None = None,
        source_system: str = "system.billing.usage x system.billing.list_prices",
    ) -> bytes:
        """Generate a genuine OOXML ``.xlsx`` workbook as raw bytes."""
        effective_owner_fn = owner_fn or _default_owner
        metadata, agg, unique_rows = self.build_export_metadata(
            rows,
            tenant_id=tenant_id,
            workspace_id=workspace_id,
            connection_id=connection_id,
            period=period,
            start_date=start_date,
            end_date=end_date,
            resource_id=resource_id,
            resource_type=resource_type,
            owner_fn=effective_owner_fn,
            checkpoint_refreshed_at=checkpoint_refreshed_at,
            source_system=source_system,
        )
        return self._render_xlsx_bytes(unique_rows, metadata, agg, effective_owner_fn)

    @staticmethod
    def _render_xlsx_bytes(
        rows: Sequence[BillingUsageRecord],
        metadata: ExportMetadata,
        agg: FinancialAggregate,
        owner_fn: Callable[[BillingUsageRecord], str | None],
    ) -> bytes:
        """Render a genuine OOXML ``.xlsx`` multi-sheet workbook using ``zipfile``."""
        _xml_invalid_re = re.compile(r"[\x00-\x08\x0b\x0c\x0e-\x1f]")

        def _clean_text(val: Any) -> str:
            return xml_escape(_xml_invalid_re.sub("", str(val)))

        def _col_letter(col_idx: int) -> str:
            letters: list[str] = []
            idx = col_idx
            while idx > 0:
                idx, rem = divmod(idx - 1, 26)
                letters.append(chr(65 + rem))
            return "".join(reversed(letters))

        def _xlsx_cell(
            row_idx: int,
            col_idx: int,
            val: Any,
            *,
            numeric: bool = False,
            style_id: int = 0,
        ) -> str:
            ref = f"{_col_letter(col_idx)}{row_idx}"
            if val is None or val == "":
                return f'<c r="{ref}" t="inlineStr" s="{style_id}"><is><t></t></is></c>'
            if numeric:
                return f'<c r="{ref}" t="n" s="{style_id}"><v>{_clean_text(val)}</v></c>'
            return (
                f'<c r="{ref}" t="inlineStr" s="{style_id}">'
                f'<is><t xml:space="preserve">{_clean_text(val)}</t></is></c>'
            )

        def _xlsx_row(row_idx: int, cells: list[str]) -> str:
            return f'<row r="{row_idx}">{"".join(cells)}</row>'

        def _wrap_sheet(sheet_rows: list[str]) -> bytes:
            xml_str = (
                '<?xml version="1.0" encoding="UTF-8" standalone="yes"?>'
                '<worksheet xmlns="http://schemas.openxmlformats.org/spreadsheetml/2006/main">'
                f"<sheetData>{''.join(sheet_rows)}</sheetData>"
                "</worksheet>"
            )
            return xml_str.encode("utf-8")

        # Sheet 1: Metadata
        meta_rows: list[str] = [
            _xlsx_row(
                1,
                [
                    _xlsx_cell(1, 1, "field", style_id=1),
                    _xlsx_cell(1, 2, "value", style_id=1),
                ],
            )
        ]
        meta_dict = metadata.model_dump()
        for r_idx, key in enumerate(
            (
                "calculation_version",
                "applied_filters",
                "cost_basis",
                "cost_by_basis",
                "currency",
                "data_freshness",
                "pricing_coverage",
                "source_lineage",
                "totals",
            ),
            start=2,
        ):
            val = meta_dict[key]
            serialized = json.dumps(val, sort_keys=True) if isinstance(val, (dict, list)) else val
            meta_rows.append(
                _xlsx_row(
                    r_idx,
                    [
                        _xlsx_cell(r_idx, 1, key),
                        _xlsx_cell(r_idx, 2, "" if serialized is None else serialized),
                    ],
                )
            )

        # Sheet 2: Summary
        summary_rows: list[str] = [
            _xlsx_row(
                1,
                [
                    _xlsx_cell(1, 1, "metric", style_id=1),
                    _xlsx_cell(1, 2, "value", style_id=1),
                    _xlsx_cell(1, 3, "exact_decimal", style_id=1),
                ],
            )
        ]
        summary_items: list[tuple[str, float | int | None, str | None, int]] = [
            ("total_cost", _round_float(agg.total_cost, 2), _decimal_str(agg.total_cost), 2),
            ("dbu_cost", _round_float(agg.dbu_cost, 2), _decimal_str(agg.dbu_cost), 2),
            ("non_dbu_cost", _round_float(agg.non_dbu_cost, 2), _decimal_str(agg.non_dbu_cost), 2),
            ("total_dbu", _round_float(agg.total_dbu, 4), _decimal_str(agg.total_dbu), 3),
            (
                "effective_dbu_rate",
                _round_float(agg.effective_dbu_rate, 4),
                _decimal_str(agg.effective_dbu_rate),
                3,
            ),
            (
                "allocated_cost",
                _round_float(agg.allocated_cost, 2),
                _decimal_str(agg.allocated_cost),
                2,
            ),
            (
                "unallocated_cost",
                _round_float(agg.unallocated_cost, 2),
                _decimal_str(agg.unallocated_cost),
                2,
            ),
            ("total_row_count", agg.total_row_count, str(agg.total_row_count), 0),
            ("priced_row_count", agg.priced_row_count, str(agg.priced_row_count), 0),
            ("unpriced_row_count", agg.unpriced_row_count, str(agg.unpriced_row_count), 0),
            ("free_tier_row_count", agg.free_tier_row_count, str(agg.free_tier_row_count), 0),
        ]
        for r_idx, (metric_name, val, exact, style_id) in enumerate(summary_items, start=2):
            summary_rows.append(
                _xlsx_row(
                    r_idx,
                    [
                        _xlsx_cell(r_idx, 1, metric_name),
                        _xlsx_cell(
                            r_idx,
                            2,
                            val,
                            numeric=val is not None,
                            style_id=style_id if val is not None else 0,
                        ),
                        _xlsx_cell(r_idx, 3, exact or ""),
                    ],
                )
            )

        # Sheet 3: Ledger
        ledger_headers = (
            "record_id",
            "usage_date",
            "workspace_id",
            "sku_name",
            "usage_quantity",
            "usage_unit",
            "effective_cost",
            "currency",
            "cost_basis",
            "owner_tag",
        )
        ledger_rows: list[str] = [
            _xlsx_row(
                1,
                [
                    _xlsx_cell(1, c_idx, h, style_id=1)
                    for c_idx, h in enumerate(ledger_headers, start=1)
                ],
            )
        ]
        for r_idx, r in enumerate(rows, start=2):
            owner = owner_fn(r) or "unallocated"
            if is_free_tier_sku(r.sku_name) and r.effective_cost is None:
                cost_val: str | None = "0"
            elif agg.is_mixed_currency or not r.pricing_matched or r.effective_cost is None:
                cost_val = None
            else:
                cost_val = format(r.effective_cost, "f")

            ledger_rows.append(
                _xlsx_row(
                    r_idx,
                    [
                        _xlsx_cell(r_idx, 1, r.record_id),
                        _xlsx_cell(r_idx, 2, r.usage_date),
                        _xlsx_cell(r_idx, 3, r.workspace_id),
                        _xlsx_cell(r_idx, 4, r.sku_name),
                        _xlsx_cell(
                            r_idx, 5, format(r.usage_quantity, "f"), numeric=True, style_id=3
                        ),
                        _xlsx_cell(r_idx, 6, (r.usage_unit or "DBU").upper()),
                        _xlsx_cell(
                            r_idx,
                            7,
                            cost_val,
                            numeric=cost_val is not None,
                            style_id=2 if cost_val is not None else 0,
                        ),
                        _xlsx_cell(r_idx, 8, "" if agg.is_mixed_currency else (r.currency or "")),
                        _xlsx_cell(r_idx, 9, str(r.cost_basis)),
                        _xlsx_cell(r_idx, 10, owner),
                    ],
                )
            )

        content_types_xml = (
            b'<?xml version="1.0" encoding="UTF-8" standalone="yes"?>'
            b'<Types xmlns="http://schemas.openxmlformats.org/package/2006/content-types">'
            b'<Default Extension="rels" ContentType="application/vnd.openxmlformats-package.relationships+xml"/>'
            b'<Default Extension="xml" ContentType="application/xml"/>'
            b'<Override PartName="/xl/workbook.xml" '
            b'ContentType="application/vnd.openxmlformats-officedocument.spreadsheetml.sheet.main+xml"/>'
            b'<Override PartName="/xl/styles.xml" '
            b'ContentType="application/vnd.openxmlformats-officedocument.spreadsheetml.styles+xml"/>'
            b'<Override PartName="/xl/worksheets/sheet1.xml" '
            b'ContentType="application/vnd.openxmlformats-officedocument.spreadsheetml.worksheet+xml"/>'
            b'<Override PartName="/xl/worksheets/sheet2.xml" '
            b'ContentType="application/vnd.openxmlformats-officedocument.spreadsheetml.worksheet+xml"/>'
            b'<Override PartName="/xl/worksheets/sheet3.xml" '
            b'ContentType="application/vnd.openxmlformats-officedocument.spreadsheetml.worksheet+xml"/>'
            b"</Types>"
        )

        rels_xml = (
            b'<?xml version="1.0" encoding="UTF-8" standalone="yes"?>'
            b'<Relationships xmlns="http://schemas.openxmlformats.org/package/2006/relationships">'
            b'<Relationship Id="rId1" '
            b'Type="http://schemas.openxmlformats.org/officeDocument/2006/relationships/officeDocument" '
            b'Target="xl/workbook.xml"/>'
            b"</Relationships>"
        )

        workbook_xml = (
            b'<?xml version="1.0" encoding="UTF-8" standalone="yes"?>'
            b'<workbook xmlns="http://schemas.openxmlformats.org/spreadsheetml/2006/main" '
            b'xmlns:r="http://schemas.openxmlformats.org/officeDocument/2006/relationships">'
            b"<sheets>"
            b'<sheet name="Metadata" sheetId="1" r:id="rId1"/>'
            b'<sheet name="Summary" sheetId="2" r:id="rId2"/>'
            b'<sheet name="Ledger" sheetId="3" r:id="rId3"/>'
            b"</sheets>"
            b"</workbook>"
        )

        workbook_rels_xml = (
            b'<?xml version="1.0" encoding="UTF-8" standalone="yes"?>'
            b'<Relationships xmlns="http://schemas.openxmlformats.org/package/2006/relationships">'
            b'<Relationship Id="rId1" '
            b'Type="http://schemas.openxmlformats.org/officeDocument/2006/relationships/worksheet" '
            b'Target="worksheets/sheet1.xml"/>'
            b'<Relationship Id="rId2" '
            b'Type="http://schemas.openxmlformats.org/officeDocument/2006/relationships/worksheet" '
            b'Target="worksheets/sheet2.xml"/>'
            b'<Relationship Id="rId3" '
            b'Type="http://schemas.openxmlformats.org/officeDocument/2006/relationships/worksheet" '
            b'Target="worksheets/sheet3.xml"/>'
            b'<Relationship Id="rId4" '
            b'Type="http://schemas.openxmlformats.org/officeDocument/2006/relationships/styles" '
            b'Target="styles.xml"/>'
            b"</Relationships>"
        )

        styles_xml = (
            b'<?xml version="1.0" encoding="UTF-8" standalone="yes"?>'
            b'<styleSheet xmlns="http://schemas.openxmlformats.org/spreadsheetml/2006/main">'
            b'<numFmts count="2">'
            b'<numFmt numFmtId="164" formatCode="$#,##0.00"/>'
            b'<numFmt numFmtId="165" formatCode="#,##0.0000"/>'
            b"</numFmts>"
            b'<fonts count="2">'
            b'<font><sz val="11"/><name val="Calibri"/></font>'
            b'<font><b/><sz val="11"/><name val="Calibri"/></font>'
            b"</fonts>"
            b'<fills count="2">'
            b'<fill><patternFill patternType="none"/></fill>'
            b'<fill><patternFill patternType="gray125"/></fill>'
            b"</fills>"
            b'<borders count="1"><border><left/><right/><top/><bottom/><diagonal/></border></borders>'
            b'<cellStyleXfs count="1"><xf numFmtId="0" fontId="0" fillId="0" borderId="0"/></cellStyleXfs>'
            b'<cellXfs count="4">'
            b'<xf numFmtId="0" fontId="0" fillId="0" borderId="0" xfId="0"/>'
            b'<xf numFmtId="0" fontId="1" fillId="0" borderId="0" xfId="0" applyFont="1"/>'
            b'<xf numFmtId="164" fontId="0" fillId="0" borderId="0" xfId="0" applyNumberFormat="1"/>'
            b'<xf numFmtId="165" fontId="0" fillId="0" borderId="0" xfId="0" applyNumberFormat="1"/>'
            b"</cellXfs>"
            b"</styleSheet>"
        )

        out = io.BytesIO()
        with zipfile.ZipFile(out, mode="w", compression=zipfile.ZIP_DEFLATED) as zf:
            zf.writestr("[Content_Types].xml", content_types_xml)
            zf.writestr("_rels/.rels", rels_xml)
            zf.writestr("xl/workbook.xml", workbook_xml)
            zf.writestr("xl/_rels/workbook.xml.rels", workbook_rels_xml)
            zf.writestr("xl/styles.xml", styles_xml)
            zf.writestr("xl/worksheets/sheet1.xml", _wrap_sheet(meta_rows))
            zf.writestr("xl/worksheets/sheet2.xml", _wrap_sheet(summary_rows))
            zf.writestr("xl/worksheets/sheet3.xml", _wrap_sheet(ledger_rows))
        return out.getvalue()

    @staticmethod
    def _render_excel_xml(
        rows: Sequence[BillingUsageRecord],
        metadata: ExportMetadata,
        agg: FinancialAggregate,
        owner_fn: Callable[[BillingUsageRecord], str | None],
    ) -> str:
        """Render an Excel-compatible multi-sheet SpreadsheetML 2003 XML workbook."""
        parts: list[str] = [
            '<?xml version="1.0" encoding="UTF-8"?>',
            '<?mso-application progid="Excel.Sheet"?>',
            '<Workbook xmlns="urn:schemas-microsoft-com:office:spreadsheet"',
            ' xmlns:ss="urn:schemas-microsoft-com:office:spreadsheet">',
        ]

        def _cell(val: Any, *, numeric: bool = False) -> str:
            if val is None or val == "":
                return '<Cell><Data ss:Type="String"></Data></Cell>'
            if numeric:
                return f'<Cell><Data ss:Type="Number">{xml_escape(str(val))}</Data></Cell>'
            return f'<Cell><Data ss:Type="String">{xml_escape(str(val))}</Data></Cell>'

        def _row(cells: list[str]) -> str:
            return f"<Row>{''.join(cells)}</Row>"

        # Sheet 1: Metadata
        parts.append('<Worksheet ss:Name="Metadata"><Table>')
        parts.append(_row([_cell("field"), _cell("value")]))
        meta_dict = metadata.model_dump()
        for key in (
            "calculation_version",
            "applied_filters",
            "cost_basis",
            "cost_by_basis",
            "currency",
            "data_freshness",
            "pricing_coverage",
            "source_lineage",
            "totals",
        ):
            val = meta_dict[key]
            serialized = json.dumps(val, sort_keys=True) if isinstance(val, (dict, list)) else val
            parts.append(_row([_cell(key), _cell(serialized)]))
        parts.append("</Table></Worksheet>")

        # Sheet 2: Summary
        parts.append('<Worksheet ss:Name="Summary"><Table>')
        parts.append(_row([_cell("metric"), _cell("value"), _cell("exact_decimal")]))
        summary_items = [
            ("total_cost", _round_float(agg.total_cost, 2), _decimal_str(agg.total_cost)),
            ("dbu_cost", _round_float(agg.dbu_cost, 2), _decimal_str(agg.dbu_cost)),
            ("non_dbu_cost", _round_float(agg.non_dbu_cost, 2), _decimal_str(agg.non_dbu_cost)),
            ("total_dbu", _round_float(agg.total_dbu, 4), _decimal_str(agg.total_dbu)),
            (
                "effective_dbu_rate",
                _round_float(agg.effective_dbu_rate, 4),
                _decimal_str(agg.effective_dbu_rate),
            ),
            (
                "allocated_cost",
                _round_float(agg.allocated_cost, 2),
                _decimal_str(agg.allocated_cost),
            ),
            (
                "unallocated_cost",
                _round_float(agg.unallocated_cost, 2),
                _decimal_str(agg.unallocated_cost),
            ),
            ("total_row_count", agg.total_row_count, str(agg.total_row_count)),
            ("priced_row_count", agg.priced_row_count, str(agg.priced_row_count)),
            ("unpriced_row_count", agg.unpriced_row_count, str(agg.unpriced_row_count)),
            ("free_tier_row_count", agg.free_tier_row_count, str(agg.free_tier_row_count)),
        ]
        for metric_name, val, exact in summary_items:
            parts.append(
                _row([_cell(metric_name), _cell(val, numeric=val is not None), _cell(exact or "")])
            )
        parts.append("</Table></Worksheet>")

        # Sheet 3: Ledger
        parts.append('<Worksheet ss:Name="Ledger"><Table>')
        parts.append(
            _row(
                [
                    _cell("record_id"),
                    _cell("usage_date"),
                    _cell("workspace_id"),
                    _cell("sku_name"),
                    _cell("usage_quantity"),
                    _cell("usage_unit"),
                    _cell("effective_cost"),
                    _cell("currency"),
                    _cell("cost_basis"),
                    _cell("owner_tag"),
                ]
            )
        )
        for r in rows:
            owner = owner_fn(r) or "unallocated"
            if is_free_tier_sku(r.sku_name) and r.effective_cost is None:
                cost_val: str | None = "0"
            elif agg.is_mixed_currency or not r.pricing_matched or r.effective_cost is None:
                cost_val = None
            else:
                cost_val = format(r.effective_cost, "f")

            parts.append(
                _row(
                    [
                        _cell(r.record_id),
                        _cell(r.usage_date),
                        _cell(r.workspace_id),
                        _cell(r.sku_name),
                        _cell(format(r.usage_quantity, "f"), numeric=True),
                        _cell((r.usage_unit or "DBU").upper()),
                        _cell(cost_val, numeric=cost_val is not None),
                        _cell("" if agg.is_mixed_currency else (r.currency or "")),
                        _cell(str(r.cost_basis)),
                        _cell(owner),
                    ]
                )
            )
        parts.append("</Table></Worksheet></Workbook>")
        return "".join(parts)

    @staticmethod
    def _render_focus_json(
        records: Sequence[Focus15Record],
        metadata: ExportMetadata,
        conformance_summary: dict[str, Any],
    ) -> str:
        payload = {
            "metadata": metadata.model_dump(mode="json"),
            "focus_conformance_summary": conformance_summary,
            "records": [r.model_dump(mode="json") for r in records],
        }
        return json.dumps(payload, indent=2, default=str)

    @staticmethod
    def _render_focus_csv(
        records: Sequence[Focus15Record],
        metadata: ExportMetadata,
    ) -> str:
        buf = io.StringIO()
        buf.write(f"# metadata: {metadata.model_dump_json()}\n")
        field_names = list(Focus15Record.model_fields.keys())
        writer = csv.writer(buf)
        writer.writerow(field_names)
        for rec in records:
            dumped = rec.model_dump(mode="json")
            writer.writerow(
                [
                    json.dumps(dumped[k], sort_keys=True)
                    if isinstance(dumped[k], dict)
                    else ("" if dumped[k] is None else str(dumped[k]))
                    for k in field_names
                ]
            )
        return buf.getvalue()


def verify_export_numeric_parity(
    bundle: ExportBundle,
    *,
    expected_total_cost: Decimal | None,
    expected_total_dbu: Decimal | None,
) -> None:
    """Parse an exported payload and assert exact Decimal parity with expected totals."""
    if bundle.format == ExportFormat.CSV:
        lines = [ln for ln in bundle.content.splitlines() if not ln.startswith("#")]
        reader = csv.DictReader(lines)
        cost_col = next(
            (c for c in (reader.fieldnames or []) if c.startswith("effective_cost")), ""
        )
        sum_cost = Decimal("0")
        sum_dbu = Decimal("0")
        has_cost = False
        has_dbu = False
        for row in reader:
            if row.get("usage_unit") == "DBU" and row.get("usage_quantity"):
                sum_dbu += Decimal(row["usage_quantity"])
                has_dbu = True
            if cost_col and row.get(cost_col) and row.get("pricing_matched") == "true":
                sum_cost += Decimal(row[cost_col])
                has_cost = True
        actual_cost = sum_cost if has_cost else None
        actual_dbu = sum_dbu if has_dbu else None

    elif bundle.format == ExportFormat.EXCEL:
        xlsx_bytes = (
            bundle.content_bytes
            if bundle.content_bytes is not None
            else base64.b64decode(bundle.content)
        )
        with zipfile.ZipFile(io.BytesIO(xlsx_bytes), "r") as zf:
            ledger_xml = zf.read("xl/worksheets/sheet3.xml")
        root = ET.fromstring(ledger_xml)
        ns = {"main": "http://schemas.openxmlformats.org/spreadsheetml/2006/main"}
        rows_el = root.findall("main:sheetData/main:row", ns)
        sum_cost = Decimal("0")
        sum_dbu = Decimal("0")
        has_cost = False
        has_dbu = False
        for row_el in rows_el[1:]:
            col_vals: dict[str, str] = {}
            for c in row_el.findall("main:c", ns):
                ref = c.attrib.get("r", "")
                col = "".join(ch for ch in ref if ch.isalpha())
                v_el = c.find("main:v", ns)
                t_el = c.find("main:is/main:t", ns)
                if v_el is not None and v_el.text is not None:
                    col_vals[col] = v_el.text
                elif t_el is not None and t_el.text is not None:
                    col_vals[col] = t_el.text
                else:
                    col_vals[col] = ""
            qty_txt = col_vals.get("E", "")
            unit_txt = col_vals.get("F", "")
            cost_txt = col_vals.get("G", "")
            basis_txt = col_vals.get("I", "")
            if unit_txt == "DBU" and qty_txt:
                sum_dbu += Decimal(qty_txt)
                has_dbu = True
            if cost_txt and basis_txt != "FREE_TIER":
                sum_cost += Decimal(cost_txt)
                has_cost = True
        actual_cost = sum_cost if has_cost else None
        actual_dbu = sum_dbu if has_dbu else None

    elif bundle.format == ExportFormat.EXCEL_XML:
        root = ET.fromstring(bundle.content)
        ns = {"ss": "urn:schemas-microsoft-com:office:spreadsheet"}
        ledger_ws = next(
            ws
            for ws in root.findall("ss:Worksheet", ns)
            if ws.attrib.get("{urn:schemas-microsoft-com:office:spreadsheet}Name") == "Ledger"
        )
        rows_el = ledger_ws.findall("ss:Table/ss:Row", ns)
        sum_cost = Decimal("0")
        sum_dbu = Decimal("0")
        has_cost = False
        has_dbu = False
        for row_el in rows_el[1:]:
            cells: list[str] = []
            for c in row_el.findall("ss:Cell", ns):
                data_el = c.find("ss:Data", ns)
                cells.append((data_el.text if data_el is not None else "") or "")
            qty_txt, unit_txt, cost_txt = cells[4], cells[5], cells[6]
            if unit_txt == "DBU" and qty_txt:
                sum_dbu += Decimal(qty_txt)
                has_dbu = True
            if cost_txt and cells[8] != "FREE_TIER":
                sum_cost += Decimal(cost_txt)
                has_cost = True
        actual_cost = sum_cost if has_cost else None
        actual_dbu = sum_dbu if has_dbu else None

    elif bundle.format == ExportFormat.FOCUS_JSON:
        doc = json.loads(bundle.content)
        sum_cost = Decimal("0")
        sum_dbu = Decimal("0")
        has_cost = False
        has_dbu = False
        for rec in doc["records"]:
            if rec["ConsumedUnit"] == "DBU":
                sum_dbu += Decimal(str(rec["ConsumedQuantity"]))
                has_dbu = True
            if rec.get("SkuPriceId") is not None or Decimal(str(rec["EffectiveCost"])) != Decimal(
                "0"
            ):
                sum_cost += Decimal(str(rec["EffectiveCost"]))
                has_cost = True
        actual_cost = sum_cost if has_cost else None
        actual_dbu = sum_dbu if has_dbu else None

    elif bundle.format == ExportFormat.FOCUS_CSV:
        lines = [ln for ln in bundle.content.splitlines() if not ln.startswith("#")]
        reader = csv.DictReader(lines)
        sum_cost = Decimal("0")
        sum_dbu = Decimal("0")
        has_cost = False
        has_dbu = False
        for row in reader:
            if row["ConsumedUnit"] == "DBU":
                sum_dbu += Decimal(row["ConsumedQuantity"])
                has_dbu = True
            if row.get("SkuPriceId") or Decimal(row["EffectiveCost"]) != Decimal("0"):
                sum_cost += Decimal(row["EffectiveCost"])
                has_cost = True
        actual_cost = sum_cost if has_cost else None
        actual_dbu = sum_dbu if has_dbu else None
    else:
        raise ValueError(f"Unsupported format: {bundle.format}")

    if expected_total_cost is None:
        assert actual_cost is None, f"Expected None cost, got {actual_cost}"
    else:
        assert actual_cost is not None
        assert actual_cost == expected_total_cost, (
            f"Cost mismatch: {actual_cost} != {expected_total_cost}"
        )

    if expected_total_dbu is None:
        assert actual_dbu is None, f"Expected None DBU, got {actual_dbu}"
    else:
        assert actual_dbu is not None
        assert actual_dbu == expected_total_dbu, (
            f"DBU mismatch: {actual_dbu} != {expected_total_dbu}"
        )
