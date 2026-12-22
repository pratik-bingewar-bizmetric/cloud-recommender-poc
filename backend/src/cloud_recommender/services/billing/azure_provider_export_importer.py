"""Idempotent importer for Azure Cost Management Summary+Data exports (XLSX or CSV)."""

from __future__ import annotations

import csv
import hashlib
import io
import xml.etree.ElementTree as ET
import zipfile
from datetime import UTC, datetime
from decimal import Decimal, InvalidOperation
from typing import Any

from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from cloud_recommender.db.models import (
    AzureProviderBillingServiceModel,
    AzureTokenTelemetryModel,
)

_NS = "http://schemas.openxmlformats.org/spreadsheetml/2006/main"
_PROVIDER_TABLE_ENSURED = False


async def ensure_provider_billing_tables(db: AsyncSession) -> None:
    global _PROVIDER_TABLE_ENSURED
    if _PROVIDER_TABLE_ENSURED:
        return
    conn = await db.connection()
    await conn.run_sync(
        lambda sc: AzureProviderBillingServiceModel.__table__.create(sc, checkfirst=True)  # type: ignore[attr-defined]
    )
    await conn.run_sync(lambda sc: AzureTokenTelemetryModel.__table__.create(sc, checkfirst=True))  # type: ignore[attr-defined]
    _PROVIDER_TABLE_ENSURED = True


def _col_index(cell_ref: str) -> int:
    letters = "".join(ch for ch in cell_ref if ch.isalpha())
    idx = 0
    for ch in letters:
        idx = idx * 26 + (ord(ch.upper()) - ord("A") + 1)
    return max(0, idx - 1)


def _read_xlsx_sheets(raw_bytes: bytes) -> dict[str, list[list[str]]]:
    """Read XLSX sheets (Summary, Data) using stdlib zipfile + ElementTree."""
    out: dict[str, list[list[str]]] = {}
    with zipfile.ZipFile(io.BytesIO(raw_bytes), "r") as zf:
        shared_strings: list[str] = []
        if "xl/sharedStrings.xml" in zf.namelist():
            ss_root = ET.fromstring(zf.read("xl/sharedStrings.xml"))
            for si in ss_root.findall(f"{{{_NS}}}si"):
                parts = [t.text or "" for t in si.iter(f"{{{_NS}}}t")]
                shared_strings.append("".join(parts))

        wb_root = ET.fromstring(zf.read("xl/workbook.xml"))
        rels_root = ET.fromstring(zf.read("xl/_rels/workbook.xml.rels"))
        rel_map: dict[str, str] = {}
        for rel in rels_root:
            rid = rel.attrib.get("Id", "")
            target = rel.attrib.get("Target", "").lstrip("/")
            if not target.startswith("xl/"):
                target = f"xl/{target}"
            rel_map[rid] = target

        for sheet in wb_root.iter(f"{{{_NS}}}sheet"):
            name = sheet.attrib.get("name", "")
            rid = ""
            for k, v in sheet.attrib.items():
                if k.endswith("}id") or k == "r:id":
                    rid = v
                    break
            target = rel_map.get(rid)  # type: ignore[assignment]
            if not target or target not in zf.namelist():
                continue
            s_root = ET.fromstring(zf.read(target))
            rows: list[list[str]] = []
            for row_el in s_root.findall(f".//{{{_NS}}}sheetData/{{{_NS}}}row"):
                row_vals: list[str] = []
                for c in row_el.findall(f"{{{_NS}}}c"):
                    idx = _col_index(c.attrib.get("r", "A1"))
                    while len(row_vals) <= idx:
                        row_vals.append("")
                    ctype = c.attrib.get("t", "")
                    if ctype == "inlineStr":
                        t_el = c.find(f"{{{_NS}}}is/{{{_NS}}}t")
                        row_vals[idx] = (t_el.text or "") if t_el is not None else ""
                    else:
                        v_el = c.find(f"{{{_NS}}}v")
                        raw_v = (v_el.text or "") if v_el is not None else ""
                        if ctype == "s" and raw_v.isdigit():
                            si_i = int(raw_v)
                            row_vals[idx] = (
                                shared_strings[si_i] if si_i < len(shared_strings) else raw_v
                            )
                        else:
                            row_vals[idx] = raw_v
                rows.append(row_vals)
            out[name] = rows
    return out


def parse_cost_management_export(
    *,
    raw_bytes: bytes,
    expected_subscription_id: str,
) -> tuple[dict[str, str], list[dict[str, str]], str]:
    """Parse Summary metadata and Data rows from XLSX or combined Summary+Data CSV."""
    checksum = hashlib.sha256(raw_bytes).hexdigest()
    summary_meta: dict[str, str] = {}
    data_rows: list[dict[str, str]] = []

    if raw_bytes[:2] == b"PK":
        sheets = _read_xlsx_sheets(raw_bytes)
        for r in sheets.get("Summary", []):
            non_empty = [c.strip() for c in r if c.strip()]
            if len(non_empty) >= 2:
                summary_meta[non_empty[0].rstrip(":")] = non_empty[1]
        data_matrix = sheets.get("Data") or []
        if data_matrix:
            headers = [h.strip() for h in data_matrix[0]]
            for r in data_matrix[1:]:
                if not any(c.strip() for c in r):
                    continue
                row_dict = {
                    headers[i]: (r[i].strip() if i < len(r) else "")
                    for i in range(len(headers))
                    if headers[i]
                }
                data_rows.append(row_dict)
    else:
        text = raw_bytes.decode("utf-8-sig", errors="replace")
        lines = text.splitlines()
        header_idx = None
        for idx, line in enumerate(lines):
            if line.strip().startswith("UsageDate,"):
                header_idx = idx
                break
            parts = [p.strip() for p in next(csv.reader([line]))] if line.strip() else []
            non_empty = [p for p in parts if p]
            if len(non_empty) >= 2:
                summary_meta[non_empty[0].rstrip(":")] = non_empty[1]
        if header_idx is None:
            raise ValueError("Missing UsageDate header row in Azure Cost Management export.")
        reader = csv.DictReader(io.StringIO("\n".join(lines[header_idx:])))
        for row in reader:
            data_rows.append({(k or "").strip(): (v or "").strip() for k, v in row.items() if k})

    # Validate Summary scope if present
    scope_id_val = summary_meta.get("ID", "")
    if scope_id_val and expected_subscription_id.lower() not in scope_id_val.lower():
        raise ValueError(
            f"Summary scope ID '{scope_id_val}' does not match subscription '{expected_subscription_id}'."
        )
    scope_type = summary_meta.get("Type", "Subscription") or "Subscription"
    if scope_type.lower() != "subscription":
        raise ValueError(f"Expected Subscription scope in Summary, got '{scope_type}'.")

    return summary_meta, data_rows, checksum


async def import_azure_cost_management_export(
    db: AsyncSession,
    *,
    raw_bytes: bytes,
    owner_key: str,
    connection_id: str,
    subscription_id: str,
    source_filename: str = "CostManagement_Microsoft Azure India_2026-12-07-1430.xlsx",
) -> dict[str, Any]:
    """Idempotently persist all Summary+Data rows into PostgreSQL and AI rows into Token Economics."""
    await ensure_provider_billing_tables(db)
    summary_meta, rows, checksum = parse_cost_management_export(
        raw_bytes=raw_bytes,
        expected_subscription_id=subscription_id,
    )
    now = datetime.now(UTC)

    imported_total = 0
    skipped_total = 0
    ai_records_count = 0
    total_sub_cost = Decimal("0")
    total_ai_cost = Decimal("0")
    foundry_models_cost = Decimal("0")
    foundry_tools_cost = Decimal("0")
    subcat_totals: dict[str, Decimal] = {}

    for row in rows:
        u_date = (row.get("UsageDate") or "").strip()[:10]
        if not u_date:
            continue
        # Convert Excel serial date if numeric
        if u_date.isdigit():
            dt = datetime(1899, 12, 30, tzinfo=UTC) + __import__("datetime").timedelta(
                days=int(u_date)
            )
            u_date = dt.strftime("%Y-%m-%d")

        b_month = u_date[:7]
        pub = (row.get("PublisherType") or "Microsoft").strip()
        chg = (row.get("ChargeType") or "Usage").strip()
        fam = (row.get("ServiceFamily") or "Other").strip()
        svc = (row.get("ServiceName") or "Other").strip()
        mcat = (row.get("MeterCategory") or svc).strip()
        msub = (row.get("MeterSubCategory") or mcat).strip()
        curr = (row.get("Currency") or "USD").strip().upper() or "USD"

        # CostUSD and Cost are equivalent; never add them together.
        raw_cost = (row.get("CostUSD") or row.get("Cost") or "0").strip()
        try:
            cost_dec = Decimal(raw_cost)
        except (InvalidOperation, ValueError):
            continue

        total_sub_cost += cost_dec
        is_ai = fam.lower() == "ai + machine learning"
        if is_ai:
            ai_records_count += 1
            total_ai_cost += cost_dec
            if svc.lower() == "foundry models":
                foundry_models_cost += cost_dec
            elif svc.lower() == "foundry tools":
                foundry_tools_cost += cost_dec
            subcat_totals[msub] = subcat_totals.get(msub, Decimal("0")) + cost_dec

        stmt = select(AzureProviderBillingServiceModel).where(
            AzureProviderBillingServiceModel.owner_key == owner_key,
            AzureProviderBillingServiceModel.connection_id == connection_id,
            AzureProviderBillingServiceModel.subscription_id == subscription_id,
            AzureProviderBillingServiceModel.usage_date == u_date,
            AzureProviderBillingServiceModel.service_family == fam,
            AzureProviderBillingServiceModel.service_name == svc,
            AzureProviderBillingServiceModel.meter_category == mcat,
            AzureProviderBillingServiceModel.meter_subcategory == msub,
            AzureProviderBillingServiceModel.charge_type == chg,
        )
        existing = (await db.execute(stmt)).scalar_one_or_none()
        if existing is not None:
            if existing.source_checksum == checksum:
                skipped_total += 1
            else:
                existing.actual_cost = cost_dec
                existing.currency = curr
                existing.source_filename = source_filename
                existing.source_checksum = checksum
                existing.import_timestamp = now
                existing.data_source = "Historical Provider Billing"
                imported_total += 1
        else:
            db.add(
                AzureProviderBillingServiceModel(
                    owner_key=owner_key,
                    connection_id=connection_id,
                    subscription_id=subscription_id,
                    scope_type="Subscription",
                    usage_date=u_date,
                    billing_month=b_month,
                    publisher_type=pub,
                    charge_type=chg,
                    service_family=fam,
                    service_name=svc,
                    meter_category=mcat,
                    meter_subcategory=msub,
                    actual_cost=cost_dec,
                    currency=curr,
                    data_source="Historical Provider Billing",
                    source_filename=source_filename,
                    source_checksum=checksum,
                    import_timestamp=now,
                )
            )
            imported_total += 1

        # Also persist AI + Machine Learning records into azure_token_telemetry (tokens=None, never fabricated)
        if is_ai:
            t_stmt = select(AzureTokenTelemetryModel).where(
                AzureTokenTelemetryModel.owner_key == owner_key,
                AzureTokenTelemetryModel.connection_id == connection_id,
                AzureTokenTelemetryModel.subscription_id == subscription_id,
                AzureTokenTelemetryModel.resource_id == f"/subscriptions/{subscription_id}",
                AzureTokenTelemetryModel.meter_id == f"{svc}:{msub}",
                AzureTokenTelemetryModel.deployment_name == svc,
                AzureTokenTelemetryModel.period_start == u_date,
                AzureTokenTelemetryModel.period_end == u_date,
                AzureTokenTelemetryModel.granularity == "Monthly",
                AzureTokenTelemetryModel.data_source == "Historical Provider Billing",
            )
            t_existing = (await db.execute(t_stmt)).scalar_one_or_none()
            if t_existing is not None:
                if t_existing.source_checksum != checksum:
                    t_existing.expenditure = cost_dec
                    t_existing.source_checksum = checksum
                    t_existing.import_timestamp = now
            else:
                db.add(
                    AzureTokenTelemetryModel(
                        owner_key=owner_key,
                        connection_id=connection_id,
                        subscription_id=subscription_id,
                        resource_id=f"/subscriptions/{subscription_id}",
                        resource_name=summary_meta.get("Name", "Microsoft Azure India"),
                        model_name=msub,
                        deployment_name=svc,
                        meter_id=f"{svc}:{msub}",
                        meter_name=msub,
                        unit_of_measure="Not Available — Detailed Usage Required",
                        period_start=u_date,
                        period_end=u_date,
                        usage_date=u_date,
                        granularity="Monthly",
                        classification="actual_ai_expenditure",
                        input_tokens=None,
                        output_tokens=None,
                        cached_tokens=None,
                        total_tokens=None,
                        billed_quantity=None,
                        expenditure=cost_dec,
                        currency=curr,
                        data_source="Historical Provider Billing",
                        source_checksum=checksum,
                        import_timestamp=now,
                    )
                )

    await db.commit()
    return {
        "imported_count": imported_total,
        "duplicate_skipped_count": skipped_total,
        "total_records": len(rows),
        "ai_records_count": ai_records_count,
        "subscription_name": summary_meta.get("Name", "Microsoft Azure India"),
        "subscription_id": subscription_id,
        "scope_type": "Subscription",
        "total_subscription_expenditure": float(total_sub_cost),
        "total_subscription_expenditure_exact": str(total_sub_cost),
        "total_ai_expenditure": float(total_ai_cost),
        "total_ai_expenditure_exact": str(total_ai_cost),
        "foundry_models_expenditure": float(foundry_models_cost),
        "foundry_models_expenditure_exact": str(foundry_models_cost),
        "foundry_tools_expenditure": float(foundry_tools_cost),
        "foundry_tools_expenditure_exact": str(foundry_tools_cost),
        "ai_subcategory_breakdown": {k: str(v) for k, v in subcat_totals.items()},
        "source_filename": source_filename,
        "source_checksum": checksum,
        "import_timestamp": now.isoformat(),
    }
