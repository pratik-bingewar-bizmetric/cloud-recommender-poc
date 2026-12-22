"""Tests for genuine OOXML .xlsx export, numeric cell types, currency format, and parity."""

from __future__ import annotations

import base64
import io
import json
import xml.etree.ElementTree as ET
import zipfile
from decimal import Decimal

from cloud_recommender.schemas.billing_ingestion import (
    BillingUsageRecord,
    CostBasis,
    MatchStatus,
)
from cloud_recommender.services.databricks.export_reconciliation import (
    ExportFormat,
    FinOpsExportReconciliationService,
    verify_export_numeric_parity,
)
from cloud_recommender.services.databricks.financial_calculations import aggregate_billing_rows

MAIN_NS = {"main": "http://schemas.openxmlformats.org/spreadsheetml/2006/main"}


def _sample_rows() -> list[BillingUsageRecord]:
    return [
        BillingUsageRecord(
            record_id="rec-1",
            workspace_id="642006393507276",
            account_id="acct-1",
            sku_name="STANDARD_ALL_PURPOSE_COMPUTE",
            cloud="azure",
            usage_start_time="2026-08-01T00:00:00Z",
            usage_end_time="2026-08-01T01:00:00Z",
            usage_date="2026-08-01",
            usage_unit="DBU",
            usage_quantity=Decimal("10.2500"),
            effective_cost=Decimal("4.1000"),
            pricing_matched=True,
            currency="USD",
            price_tier="sku-1",
            cost_basis=CostBasis.LIST_PRICE_ESTIMATE,
            match_status=MatchStatus.MATCHED,
            billing_origin_product="ALL_PURPOSE",
            custom_tags={"owner": "data-eng"},
        ),
        BillingUsageRecord(
            record_id="rec-2",
            workspace_id="642006393507276",
            account_id="acct-1",
            sku_name="PREMIUM_JOBS_COMPUTE",
            cloud="azure",
            usage_start_time="2026-08-02T00:00:00Z",
            usage_end_time="2026-08-02T01:00:00Z",
            usage_date="2026-08-02",
            usage_unit="DBU",
            usage_quantity=Decimal("25.5000"),
            effective_cost=Decimal("7.6550"),
            pricing_matched=True,
            currency="USD",
            price_tier="sku-2",
            cost_basis=CostBasis.AZURE_INVOICED,
            match_status=MatchStatus.MATCHED,
            billing_origin_product="JOBS",
        ),
    ]


def _extract_sheet_rows(xml_bytes: bytes) -> list[dict[str, tuple[str, str, str]]]:
    """Return list of row dicts mapping column letter -> (cell_type, style_id, text)."""
    root = ET.fromstring(xml_bytes)
    result: list[dict[str, tuple[str, str, str]]] = []
    for row_el in root.findall("main:sheetData/main:row", MAIN_NS):
        row_map: dict[str, tuple[str, str, str]] = {}
        for c in row_el.findall("main:c", MAIN_NS):
            ref = c.attrib.get("r", "")
            col = "".join(ch for ch in ref if ch.isalpha())
            ctype = c.attrib.get("t", "")
            style = c.attrib.get("s", "")
            v_el = c.find("main:v", MAIN_NS)
            t_el = c.find("main:is/main:t", MAIN_NS)
            txt = (
                v_el.text
                if v_el is not None and v_el.text is not None
                else (t_el.text if t_el is not None and t_el.text is not None else "")
            )
            row_map[col] = (ctype, style, txt)
        result.append(row_map)
    return result


def test_xlsx_magic_bytes_and_ooxml_structure() -> None:
    exporter = FinOpsExportReconciliationService()
    rows = _sample_rows()

    bundle = exporter.generate_export(
        rows,
        export_format=ExportFormat.EXCEL,
        workspace_id="642006393507276",
        period="2026-08-01:2026-08-02",
    )
    direct_bytes = exporter.to_xlsx_bytes(
        rows,
        workspace_id="642006393507276",
        period="2026-08-01:2026-08-02",
    )

    assert bundle.format == ExportFormat.EXCEL
    assert (
        bundle.media_type
        == "application/vnd.openxmlformats-officedocument.spreadsheetml.sheet"
    )
    assert bundle.filename == "finops-reconciled-workbook.xlsx"
    assert bundle.content_bytes is not None
    assert bundle.content_bytes[:4] == b"PK\x03\x04"
    assert direct_bytes[:4] == b"PK\x03\x04"
    assert base64.b64decode(bundle.content)[:4] == b"PK\x03\x04"

    with zipfile.ZipFile(io.BytesIO(bundle.content_bytes), "r") as zf:
        assert zf.testzip() is None
        names = set(zf.namelist())
        expected_parts = {
            "[Content_Types].xml",
            "_rels/.rels",
            "xl/workbook.xml",
            "xl/_rels/workbook.xml.rels",
            "xl/styles.xml",
            "xl/worksheets/sheet1.xml",
            "xl/worksheets/sheet2.xml",
            "xl/worksheets/sheet3.xml",
        }
        assert expected_parts.issubset(names)

        for part in expected_parts:
            ET.fromstring(zf.read(part))

        wb_root = ET.fromstring(zf.read("xl/workbook.xml"))
        sheet_names = [
            el.attrib.get("name")
            for el in wb_root.findall("main:sheets/main:sheet", MAIN_NS)
        ]
        assert sheet_names == ["Metadata", "Summary", "Ledger"]


def test_xlsx_numeric_cell_types_and_currency_format() -> None:
    exporter = FinOpsExportReconciliationService()
    xlsx_bytes = exporter.to_xlsx_bytes(
        _sample_rows(),
        workspace_id="642006393507276",
        period="all",
    )

    with zipfile.ZipFile(io.BytesIO(xlsx_bytes), "r") as zf:
        styles_root = ET.fromstring(zf.read("xl/styles.xml"))
        num_fmts = {
            nf.attrib.get("numFmtId"): nf.attrib.get("formatCode")
            for nf in styles_root.findall("main:numFmts/main:numFmt", MAIN_NS)
        }
        assert num_fmts.get("164") == "$#,##0.00"

        xfs = styles_root.findall("main:cellXfs/main:xf", MAIN_NS)
        assert xfs[2].attrib.get("numFmtId") == "164"
        assert xfs[2].attrib.get("applyNumberFormat") == "1"

        summary_rows = _extract_sheet_rows(zf.read("xl/worksheets/sheet2.xml"))
        # Header: metric | value | exact_decimal
        assert summary_rows[0]["A"][2] == "metric"
        summary_by_metric = {r["A"][2]: r["B"] for r in summary_rows[1:]}
        assert summary_by_metric["total_cost"][0] == "n"
        assert summary_by_metric["total_cost"][1] == "2"  # currency style
        assert summary_by_metric["total_dbu"][0] == "n"
        assert summary_by_metric["total_dbu"][1] == "3"  # quantity style

        ledger_rows = _extract_sheet_rows(zf.read("xl/worksheets/sheet3.xml"))
        # Row 1 (first data row): E=usage_quantity, G=effective_cost
        assert ledger_rows[1]["E"][0] == "n"
        assert ledger_rows[1]["G"][0] == "n"
        assert ledger_rows[1]["G"][1] == "2"  # currency style


def test_xlsx_filter_context_and_data_availability() -> None:
    exporter = FinOpsExportReconciliationService()
    rows = _sample_rows()
    bundle = exporter.generate_export(
        rows,
        export_format=ExportFormat.EXCEL,
        tenant_id="tenant-abc",
        workspace_id="642006393507276",
        connection_id="databricks-azure-dev",
        period="2026-08-01:2026-08-02",
        start_date="2026-08-01",
        end_date="2026-08-02",
        resource_id="wh-1",
        resource_type="sql_warehouse",
    )
    assert bundle.content_bytes is not None

    with zipfile.ZipFile(io.BytesIO(bundle.content_bytes), "r") as zf:
        meta_rows = _extract_sheet_rows(zf.read("xl/worksheets/sheet1.xml"))
        meta_map = {r["A"][2]: r["B"][2] for r in meta_rows[1:]}

    applied_filters = json.loads(meta_map["applied_filters"])
    assert applied_filters["tenant_id"] == "tenant-abc"
    assert applied_filters["workspace_id"] == "642006393507276"
    assert applied_filters["period"] == "2026-08-01:2026-08-02"
    assert applied_filters["start_date"] == "2026-08-01"
    assert applied_filters["end_date"] == "2026-08-02"
    assert applied_filters["resource_id"] == "wh-1"
    assert applied_filters["resource_type"] == "sql_warehouse"

    freshness = json.loads(meta_map["data_freshness"])
    assert freshness["earliest_usage_date"] == "2026-08-01"
    assert freshness["latest_usage_date"] == "2026-08-02"
    assert freshness["record_count"] == 2

    # Empty dataset: valid XLSX with no silent 0.00 cost
    empty_bundle = exporter.generate_export(
        [],
        export_format=ExportFormat.EXCEL,
        workspace_id="642006393507276",
        period="month",
    )
    assert empty_bundle.content_bytes is not None
    assert empty_bundle.content_bytes[:4] == b"PK\x03\x04"
    assert empty_bundle.row_count == 0
    assert empty_bundle.metadata.totals["total_cost"] is None

    # Unpriced row must NOT emit silent 0.00
    unpriced = rows[0].model_copy(
        update={
            "record_id": "rec-unpriced",
            "effective_cost": None,
            "pricing_matched": False,
            "match_status": MatchStatus.NO_PRICE,
        }
    )
    unpriced_bytes = exporter.to_xlsx_bytes([unpriced], workspace_id="642006393507276")
    with zipfile.ZipFile(io.BytesIO(unpriced_bytes), "r") as zf:
        ledger_rows = _extract_sheet_rows(zf.read("xl/worksheets/sheet3.xml"))
    assert ledger_rows[1]["G"][0] == "inlineStr"
    assert ledger_rows[1]["G"][2] == ""

    # Mixed currency must withhold totals and ledger costs
    eur_row = rows[0].model_copy(update={"record_id": "rec-eur", "currency": "EUR"})
    mixed_bundle = exporter.generate_export(
        [rows[0], eur_row],
        export_format=ExportFormat.EXCEL,
        workspace_id="642006393507276",
    )
    assert mixed_bundle.metadata.cost_basis == "MIXED_CURRENCY_WITHHELD"
    verify_export_numeric_parity(
        mixed_bundle,
        expected_total_cost=None,
        expected_total_dbu=Decimal("20.5000"),
    )


def test_xlsx_exact_numeric_parity_and_backward_compat_excel_xml() -> None:
    exporter = FinOpsExportReconciliationService()
    rows = _sample_rows()
    agg = aggregate_billing_rows(rows)

    xlsx_bundle = exporter.generate_export(
        rows,
        export_format=ExportFormat.EXCEL,
        workspace_id="642006393507276",
        period="all",
    )
    verify_export_numeric_parity(
        xlsx_bundle,
        expected_total_cost=agg.total_cost,
        expected_total_dbu=agg.total_dbu,
    )

    xml_bundle = exporter.generate_export(
        rows,
        export_format=ExportFormat.EXCEL_XML,
        workspace_id="642006393507276",
        period="all",
    )
    assert xml_bundle.format == ExportFormat.EXCEL_XML
    assert xml_bundle.media_type == "application/vnd.ms-excel"
    assert xml_bundle.filename == "finops-reconciled-workbook.xml"
    verify_export_numeric_parity(
        xml_bundle,
        expected_total_cost=agg.total_cost,
        expected_total_dbu=agg.total_dbu,
    )
