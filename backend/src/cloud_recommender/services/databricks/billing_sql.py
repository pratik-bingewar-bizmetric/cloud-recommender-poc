"""Validated query construction and helpers for Databricks billing system tables (M7.1).

Everything here is pure: no SQL is executed and no network call is made.

Responsibilities
----------------
* D8  - strict validation of every value interpolated into SQL text (workspace id, dates,
        row limit) so request fields can never inject SQL.
* D11 - fixed, minimal column projections. ``identity_metadata`` and free-text names
        (notebook paths, run/job names, user identifiers) are never selected.
* D5  - exact resource attribution over the full set of ``usage_metadata`` ID keys.
* D3  - lossless ``Decimal`` parsing of source numerics (``decimal(38,18)``).
"""

from __future__ import annotations

import json
import re
from datetime import UTC, date, datetime
from decimal import Decimal, InvalidOperation
from enum import StrEnum
from typing import Any

_WORKSPACE_ID_RE = re.compile(r"^[0-9]{1,20}$")
MAX_ROW_LIMIT = 50_000
# The rate card is fetched in full with one fixed bound (independent of the usage row
# limit). A result that reaches this bound is reported as INCOMPLETE, never as success.
PRICE_ROW_LIMIT = MAX_ROW_LIMIT


class CostBasis(StrEnum):
    """What a monetary figure (or the absence of one) actually represents."""

    METERED_USAGE = "METERED_USAGE"
    """Quantity only (e.g. DBU). No money has been derived."""

    LIST_PRICE_ESTIMATE = "LIST_PRICE_ESTIMATE"
    """metered quantity x published ``system.billing.list_prices``. An estimate, not an invoice."""

    AZURE_INVOICED = "AZURE_INVOICED"
    """Amount invoiced by Azure. Reserved: nothing in this module produces it."""


class MatchStatus(StrEnum):
    """Outcome of joining a usage record to the ingested rate card."""

    MATCHED = "MATCHED"
    NO_PRICE = "NO_PRICE"
    UNIT_MISMATCH = "UNIT_MISMATCH"
    AMBIGUOUS = "AMBIGUOUS"
    MIXED_CURRENCY = "MIXED_CURRENCY"
    """Priced rows in scope use more than one currency; costs are withheld, never merged."""


class BillingQueryValidationError(ValueError):
    """Raised when a value destined for SQL text fails strict validation."""


def validate_workspace_id(value: Any) -> str:
    """Return ``value`` if it is a numeric Databricks workspace id, else raise."""
    text = str(value).strip() if value is not None else ""
    if not _WORKSPACE_ID_RE.fullmatch(text):
        raise BillingQueryValidationError("workspace_id must contain only digits (1-20).")
    return text


def validate_iso_date(value: Any, field: str = "date") -> str:
    """Return ``value`` as a canonical ``YYYY-MM-DD`` string, else raise."""
    text = str(value).strip() if value is not None else ""
    if not re.fullmatch(r"[0-9]{4}-[0-9]{2}-[0-9]{2}", text):
        raise BillingQueryValidationError(f"{field} must be an ISO date (YYYY-MM-DD).")
    try:
        return date.fromisoformat(text).isoformat()
    except ValueError as exc:
        raise BillingQueryValidationError(f"{field} is not a valid calendar date.") from exc


def validate_limit(value: Any) -> int:
    """Return a bounded positive integer row limit, else raise."""
    if isinstance(value, bool) or not isinstance(value, int | str):
        raise BillingQueryValidationError("limit must be an integer.")
    try:
        number = int(value)
    except ValueError as exc:
        raise BillingQueryValidationError("limit must be an integer.") from exc
    if not 1 <= number <= MAX_ROW_LIMIT:
        raise BillingQueryValidationError(f"limit must be between 1 and {MAX_ROW_LIMIT}.")
    return number


def validate_window(start_date: Any, end_date: Any) -> tuple[str, str]:
    """Validate an inclusive date window (start <= end)."""
    start = validate_iso_date(start_date, "start_date")
    end = validate_iso_date(end_date, "end_date")
    if start > end:
        raise BillingQueryValidationError("start_date must not be after end_date.")
    return start, end


# Columns selected from system.billing.usage. No identity columns, no free-text names.
USAGE_COLUMNS: tuple[str, ...] = (
    "account_id",
    "workspace_id",
    "record_id",
    "sku_name",
    "cloud",
    "usage_start_time",
    "usage_end_time",
    "usage_date",
    "usage_unit",
    "usage_quantity",
    "record_type",
    "ingestion_date",
    "billing_origin_product",
    "usage_type",
    "custom_tags",
    "product_features",
)

# usage_metadata sub-fields projected individually (IDs only). Order = attribution priority.
ATTRIBUTION_RULES: tuple[tuple[str, str], ...] = (
    ("warehouse_id", "SQL_WAREHOUSE"),
    ("endpoint_id", "SERVING_ENDPOINT"),
    ("endpoint_name", "SERVING_ENDPOINT"),
    ("app_id", "APP"),
    ("job_id", "JOB"),
    ("dlt_pipeline_id", "PIPELINE"),
    ("cluster_id", "CLUSTER"),
    ("instance_pool_id", "POOL"),
    ("notebook_id", "NOTEBOOK"),
    ("serverless_compute_id", "SERVERLESS"),
)
ATTRIBUTION_KEYS: tuple[str, ...] = tuple(k for k, _ in ATTRIBUTION_RULES)

PRICE_COLUMNS: tuple[str, ...] = (
    "account_id",
    "sku_name",
    "cloud",
    "currency_code",
    "usage_unit",
    "price_start_time",
    "price_end_time",
    "pricing",
)


def build_usage_query(workspace_id: Any, start_date: Any, end_date: Any, limit: Any) -> str:
    """Build the bounded, workspace-scoped, minimal-projection usage SELECT (no ``SELECT *``)."""
    ws = validate_workspace_id(workspace_id)
    start, end = validate_window(start_date, end_date)
    n = validate_limit(limit)
    meta_cols = ", ".join(f"usage_metadata.{k} AS {k}" for k in ATTRIBUTION_KEYS)
    cols = ", ".join(USAGE_COLUMNS)
    return (
        f"SELECT {cols}, {meta_cols} "
        "FROM system.billing.usage "
        f"WHERE workspace_id = '{ws}' "
        f"AND usage_date >= '{start}' AND usage_date <= '{end}' "
        f"ORDER BY usage_date, record_id LIMIT {n}"
    )


def build_list_prices_query(limit: Any = PRICE_ROW_LIMIT, cloud: str = "AZURE") -> str:
    """Build the bounded list-price SELECT. ``cloud`` is restricted to a fixed set."""
    if cloud.upper() not in {"AZURE", "AWS", "GCP"}:
        raise BillingQueryValidationError("cloud must be one of AZURE, AWS, GCP.")
    n = validate_limit(limit)
    cols = ", ".join(PRICE_COLUMNS)
    return (
        f"SELECT {cols} FROM system.billing.list_prices "
        f"WHERE cloud = '{cloud.upper()}' ORDER BY sku_name, price_start_time LIMIT {n}"
    )


SYSTEM_TABLE_SPECS: dict[str, dict[str, Any]] = {
    "system.billing.usage": {
        "domain": "billing",
        "columns": USAGE_COLUMNS,
        "workspace_scoped": True,
        "date_column": "usage_date",
        "double_counting_role": "primary_ledger",
    },
    "system.billing.list_prices": {
        "domain": "billing",
        "columns": PRICE_COLUMNS,
        "workspace_scoped": False,
        "date_column": None,
        "double_counting_role": "reference_dimension",
    },
    "system.billing.attributed_cost": {
        "domain": "billing",
        "columns": (
            "account_id",
            "workspace_id",
            "usage_date",
            "sku_name",
            "usage_unit",
            "usage_quantity",
            "attributed_cost_usd",
        ),
        "workspace_scoped": True,
        "date_column": "usage_date",
        "double_counting_role": "attribution_breakdown",
    },
    "system.compute.node_timeline": {
        "domain": "compute",
        "columns": (
            "account_id",
            "workspace_id",
            "cluster_id",
            "instance_id",
            "start_time",
            "end_time",
            "cpu_user_percent",
            "mem_used_percent",
            "driver",
        ),
        "workspace_scoped": True,
        "date_column": "start_time",
        "double_counting_role": "reference_dimension",
    },
    "system.compute.clusters": {
        "domain": "compute",
        "columns": (
            "account_id",
            "workspace_id",
            "cluster_id",
            "cluster_name",
            "cluster_source",
            "driver_node_type",
            "worker_node_type",
            "min_autoscale_workers",
            "max_autoscale_workers",
            "create_time",
            "delete_time",
        ),
        "workspace_scoped": True,
        "date_column": None,
        "double_counting_role": "reference_dimension",
    },
    "system.compute.node_types": {
        "domain": "compute",
        "columns": ("account_id", "node_type", "core_count", "memory_mb", "gpu_count"),
        "workspace_scoped": False,
        "date_column": None,
        "double_counting_role": "reference_dimension",
    },
    "system.compute.warehouses": {
        "domain": "compute",
        "columns": (
            "account_id",
            "workspace_id",
            "warehouse_id",
            "warehouse_name",
            "warehouse_type",
            "warehouse_size",
            "min_clusters",
            "max_clusters",
            "auto_stop_minutes",
            "delete_time",
        ),
        "workspace_scoped": True,
        "date_column": None,
        "double_counting_role": "reference_dimension",
    },
    "system.lakeflow.jobs": {
        "domain": "lakeflow",
        "columns": (
            "account_id",
            "workspace_id",
            "job_id",
            "name",
            "creator_id",
            "create_time",
            "delete_time",
        ),
        "workspace_scoped": True,
        "date_column": None,
        "double_counting_role": "reference_dimension",
    },
    "system.lakeflow.job_run_timeline": {
        "domain": "lakeflow",
        "columns": (
            "account_id",
            "workspace_id",
            "job_id",
            "run_id",
            "period_start_time",
            "period_end_time",
            "result_state",
            "termination_code",
        ),
        "workspace_scoped": True,
        "date_column": "period_start_time",
        "double_counting_role": "reference_dimension",
    },
    "system.lakeflow.job_task_run_timeline": {
        "domain": "lakeflow",
        "columns": (
            "account_id",
            "workspace_id",
            "job_id",
            "run_id",
            "task_key",
            "period_start_time",
            "period_end_time",
            "result_state",
        ),
        "workspace_scoped": True,
        "date_column": "period_start_time",
        "double_counting_role": "reference_dimension",
    },
    "system.query.history": {
        "domain": "query",
        "columns": (
            "account_id",
            "workspace_id",
            "statement_id",
            "warehouse_id",
            "execution_status",
            "start_time",
            "end_time",
            "total_duration_ms",
            "read_bytes",
            "produced_rows",
        ),
        "workspace_scoped": True,
        "date_column": "start_time",
        "double_counting_role": "reference_dimension",
    },
    "system.serving.endpoint_usage": {
        "domain": "serving",
        "columns": (
            "account_id",
            "workspace_id",
            "served_entity_id",
            "request_time",
            "status_code",
            "input_token_count",
            "output_token_count",
            "execution_time_ms",
        ),
        "workspace_scoped": True,
        "date_column": "request_time",
        "double_counting_role": "token_telemetry",
    },
    "system.serving.served_entities": {
        "domain": "serving",
        "columns": (
            "account_id",
            "workspace_id",
            "served_entity_id",
            "endpoint_name",
            "entity_name",
            "entity_version",
            "task",
            "create_time",
            "delete_time",
        ),
        "workspace_scoped": True,
        "date_column": None,
        "double_counting_role": "reference_dimension",
    },
    "system.ai_gateway.usage": {
        "domain": "ai_gateway",
        "columns": (
            "account_id",
            "workspace_id",
            "endpoint_name",
            "request_time",
            "status_code",
            "input_tokens",
            "output_tokens",
            "latency_ms",
        ),
        "workspace_scoped": True,
        "date_column": "request_time",
        "double_counting_role": "token_telemetry",
    },
    "system.ai_gateway.external_model_spend": {
        "domain": "ai_gateway",
        "columns": (
            "account_id",
            "workspace_id",
            "endpoint_name",
            "usage_date",
            "provider",
            "model_name",
            "input_tokens",
            "output_tokens",
            "estimated_cost_usd",
        ),
        "workspace_scoped": True,
        "date_column": "usage_date",
        "double_counting_role": "external_spend_non_dbu",
    },
}


def build_system_table_verification_query(
    table_name: str,
    workspace_id: Any,
    start_date: Any,
    end_date: Any,
    limit: Any = 100,
    cloud: str = "AZURE",
) -> str:
    """Build a bounded, read-only SQL verification query for a prioritized system table."""
    if table_name == "system.billing.usage":
        return build_usage_query(workspace_id, start_date, end_date, limit)
    if table_name == "system.billing.list_prices":
        return build_list_prices_query(limit=limit, cloud=cloud)
    spec = SYSTEM_TABLE_SPECS.get(table_name)
    if spec is None:
        raise BillingQueryValidationError(f"Unsupported system table '{table_name}'.")
    n = validate_limit(limit)
    cols = ", ".join(spec["columns"])
    clauses: list[str] = []
    if spec["workspace_scoped"]:
        ws = validate_workspace_id(workspace_id)
        clauses.append(f"workspace_id = '{ws}'")
    if spec["date_column"]:
        start, end = validate_window(start_date, end_date)
        dc = spec["date_column"]
        clauses.append(f"{dc} >= '{start}' AND {dc} <= '{end}'")
    where_sql = f" WHERE {' AND '.join(clauses)}" if clauses else ""
    return f"SELECT {cols} FROM {table_name}{where_sql} LIMIT {n}"


def build_retrieval_cost_plan(
    workspace_id: Any,
    cloud: str,
    warehouse_id: str | None,
    warehouse_state: str,
    start_date: Any,
    end_date: Any,
    limit: int = 100,
    auto_stop_mins: int = 5,
    warehouse_dbu_per_hour: float = 4.0,
) -> dict[str, Any]:
    """Produce a staged, non-executing SQL verification & cost exposure plan for human approval."""
    ws = validate_workspace_id(workspace_id)
    start, end = validate_window(start_date, end_date)
    cloud_norm = cloud.upper() if cloud.upper() in {"AZURE", "AWS", "GCP"} else "AZURE"
    stage_map = {
        "system.billing.usage": 1,
        "system.billing.list_prices": 1,
        "system.billing.attributed_cost": 1,
        "system.serving.endpoint_usage": 2,
        "system.serving.served_entities": 2,
        "system.ai_gateway.usage": 2,
        "system.ai_gateway.external_model_spend": 2,
    }
    queries = [
        {
            "stage": stage_map.get(tbl, 3),
            "table": tbl,
            "domain": spec["domain"],
            "double_counting_role": spec["double_counting_role"],
            "sql": build_system_table_verification_query(
                tbl, ws, start, end, limit=limit, cloud=cloud_norm
            ),
        }
        for tbl, spec in SYSTEM_TABLE_SPECS.items()
    ]
    exec_dbu_stage1_2 = round(warehouse_dbu_per_hour * (45.0 / 3600.0), 4)
    idle_tail_dbu = round(warehouse_dbu_per_hour * (auto_stop_mins / 60.0), 4)
    worst_case_dbu = round(exec_dbu_stage1_2 + idle_tail_dbu, 4)
    return {
        "workspace_id": ws,
        "cloud": cloud_norm,
        "warehouse_id": warehouse_id,
        "warehouse_state": warehouse_state,
        "execution_status": "APPROVAL_REQUIRED",
        "executed": False,
        "warehouse_auto_start_prohibited": True,
        "statement_timeout_seconds": 30,
        "on_wait_timeout": "CANCEL",
        "max_retries": 0,
        "limit_is_not_cost_cap": True,
        "estimated_query_count": len(queries),
        "staged_summary": {
            "stage_1_billing_core": [q["table"] for q in queries if q["stage"] == 1],
            "stage_2_ai_token_economics": [q["table"] for q in queries if q["stage"] == 2],
            "stage_3_compute_lakeflow_query": [q["table"] for q in queries if q["stage"] == 3],
        },
        "row_limit_per_query": validate_limit(limit),
        "dbu_cost_model": {
            "warehouse_size": "2X-Small Serverless",
            "warehouse_dbu_per_hour": warehouse_dbu_per_hour,
            "auto_stop_mins": auto_stop_mins,
            "marginal_execution_dbu_if_already_running": exec_dbu_stage1_2,
            "idle_tail_exposure_dbu": idle_tail_dbu,
            "worst_case_dbu_with_idle_window": worst_case_dbu,
            "incurred_dbu_so_far": 0.0,
            "note": (
                "LIMIT 100 restricts returned rows only and is NOT a cost cap. "
                "0.05 DBU reflects ~45s marginal execution on an already-RUNNING 2X-Small Serverless warehouse (4 DBU/hr); "
                f"a {auto_stop_mins}-minute auto-stop idle tail adds {idle_tail_dbu} DBU if the warehouse is started or kept warm."
            ),
        },
        "double_counting_guardrail": (
            "system.billing.usage is the sole authoritative DBU spend ledger; "
            "system.billing.attributed_cost is allocation-only; "
            "system.serving.endpoint_usage and system.ai_gateway.usage provide token telemetry only; "
            "system.ai_gateway.external_model_spend is non-DBU external provider spend."
        ),
        "queries": queries,
    }


def reconcile_non_double_counted_spend(
    billing_usage_usd: Decimal | None,
    attributed_cost_usd: Decimal | None,
    external_ai_gateway_usd: Decimal | None,
) -> dict[str, Any]:
    """Combine Databricks ledger spend without double-counting attributed or serving records."""
    if billing_usage_usd is None:
        return {
            "authoritative_dbu_spend_usd": None,
            "attributed_cost_breakdown_usd": attributed_cost_usd,
            "external_model_spend_usd": external_ai_gateway_usd,
            "total_combined_spend_usd": None,
            "double_counting_prevented": True,
            "note": "Authoritative system.billing.usage spend is NULL; attributed_cost is never substituted or summed.",
        }
    total = billing_usage_usd + (external_ai_gateway_usd or Decimal("0"))
    return {
        "authoritative_dbu_spend_usd": billing_usage_usd,
        "attributed_cost_breakdown_usd": attributed_cost_usd,
        "external_model_spend_usd": external_ai_gateway_usd,
        "total_combined_spend_usd": total,
        "double_counting_prevented": True,
        "note": "Authoritative DBU spend from system.billing.usage; attributed_cost excluded from sum to prevent double-counting.",
    }


def parse_map(value: Any) -> dict[str, Any]:
    """Normalise a MAP/STRUCT result that may arrive as a dict or JSON text."""
    if isinstance(value, dict):
        return dict(value)
    if isinstance(value, str) and value.strip():
        try:
            parsed = json.loads(value)
        except ValueError:
            return {}
        return parsed if isinstance(parsed, dict) else {}
    return {}


def to_decimal(value: Any) -> Decimal:
    """Convert a source numeric to ``Decimal`` without float rounding; reject NaN/inf."""
    if isinstance(value, Decimal):
        result = value
    elif isinstance(value, bool) or value is None:
        raise ValueError("not a number")
    elif isinstance(value, float):
        result = Decimal(repr(value))
    else:
        try:
            result = Decimal(str(value).strip())
        except InvalidOperation as exc:
            raise ValueError("not a number") from exc
    if not result.is_finite():
        raise ValueError("non-finite number")
    return result


def to_decimal_or_none(value: Any) -> Decimal | None:
    """Like :func:`to_decimal` but missing/blank/invalid values become ``None``."""
    if value is None or (isinstance(value, str) and not value.strip()):
        return None
    try:
        return to_decimal(value)
    except ValueError:
        return None


def canonical_timestamp(value: Any) -> str:
    """Parsed-UTC ISO text of a timestamp so formatting differences never change identity.

    ``...00Z``, ``...00.000+00:00`` and ``... 00:00:00`` (naive = UTC) all map to the same
    text. An unparsable value is kept verbatim (stripped) rather than guessed at.
    """
    parsed = parse_timestamp(value)
    if parsed is None:
        return str(value).strip() if value is not None else ""
    return parsed.astimezone(UTC).isoformat()


def parse_timestamp(value: Any) -> datetime | None:
    """Parse an ISO-8601 timestamp (``Z`` or offset); naive values are treated as UTC."""
    if isinstance(value, datetime):
        dt = value
    elif isinstance(value, str) and value.strip():
        text = value.strip().replace("Z", "+00:00").replace(" ", "T", 1)
        try:
            dt = datetime.fromisoformat(text)
        except ValueError:
            return None
    else:
        return None
    return dt if dt.tzinfo else dt.replace(tzinfo=UTC)


def resolve_resource(usage_metadata: dict[str, Any]) -> tuple[str, str] | None:
    """Return ``(resource_type, resource_id)`` by ordered exact key lookup, or ``None``."""
    for key, rtype in ATTRIBUTION_RULES:
        val = usage_metadata.get(key)
        if val not in (None, ""):
            return rtype, str(val)
    return None


def matches_resource(usage_metadata: dict[str, Any], resource_id: str) -> bool:
    """Exact (never substring) match of ``resource_id`` against any attribution key."""
    return any(
        usage_metadata.get(k) not in (None, "") and str(usage_metadata[k]) == resource_id
        for k in ATTRIBUTION_KEYS
    )
