"""U6.7 — Databricks Job, Code, Warehouse & Model Serving Optimization tests."""

from __future__ import annotations

from datetime import UTC, datetime

from cloud_recommender.schemas.databricks_compute_cost import (
    ComputePerformanceResponse,
    ComputeResourceSnapshot,
    CostAnalysisResponse,
    TelemetryCoverageStatus,
)
from cloud_recommender.schemas.databricks_jobs import JobIntelligenceResponse
from cloud_recommender.schemas.databricks_source import (
    SourceIntelligenceResponse,
    SourceIntelligenceSummary,
)
from cloud_recommender.services.databricks.optimization_service import (
    generate_deterministic_recommendations,
)
from cloud_recommender.services.databricks.source_analyzer import analyze_source_code


def test_databricks_warehouse_and_serving_optimization_rules_and_null_savings() -> None:
    now = datetime.now(UTC)
    jobs_resp = JobIntelligenceResponse(
        workspace_id="642006393507276",
        workspace_url="https://adb-642006393507276.16.azuredatabricks.net",
        cloud="azure",
        retrieved_at=now,
        total_jobs=0,
        jobs=[],
    )
    source_resp = SourceIntelligenceResponse(
        connection_id="databricks-azure-dev",
        workspace_id="642006393507276",
        workspace_url="https://adb-642006393507276.16.azuredatabricks.net",
        cloud="azure",
        retrieved_at=now,
        summary=SourceIntelligenceSummary(),
        records=[],
        findings=[],
    )
    compute_resp = ComputePerformanceResponse(
        connection_id="databricks-azure-dev",
        workspace_id="642006393507276",
        workspace_url="https://adb-642006393507276.16.azuredatabricks.net",
        cloud="azure",
        retrieved_at=now,
        telemetry_coverage=TelemetryCoverageStatus.UNAVAILABLE_NO_PERMISSION,
        snapshots=[
            ComputeResourceSnapshot(
                workspace_id="642006393507276",
                cluster_id="05ed10a52697a344",
                compute_name="Serverless Starter Warehouse",
                compute_type="SQL_WAREHOUSE",  # type: ignore[arg-type]
                auto_termination_minutes=20,
                observed_at=now,
            )
        ],
    )
    cost_resp = CostAnalysisResponse(
        connection_id="databricks-azure-dev",
        workspace_id="642006393507276",
        workspace_url="https://adb-642006393507276.16.azuredatabricks.net",
        cloud="azure",
        retrieved_at=now,
        billing_coverage=TelemetryCoverageStatus.UNAVAILABLE_NO_PERMISSION,
        warehouse_state="RUNNING",
    )

    recs, _ = generate_deterministic_recommendations(
        tenant_id="default",
        connection_id="databricks-azure-dev",
        workspace_id="642006393507276",
        jobs_resp=jobs_resp,
        source_resp=source_resp,
        compute_resp=compute_resp,
        cost_resp=cost_resp,
        assessments_by_job={},
        evidence_version="u6.7-test",
        source_hash="u6.7-hash",
        now=now,
    )
    rule_ids = {r.rule_id for r in recs}
    assert "DBX-OPT-009" in rule_ids
    assert "DBX-OPT-010" in rule_ids
    assert "DBX-OPT-011" in rule_ids
    assert all(r.estimated_monthly_savings_usd is None for r in recs)


def test_databricks_static_spark_and_sql_analysis() -> None:
    code = """
df = spark.table("bronze.events")
rows = df.collect()
df2 = spark.table("bronze.events").repartition(200)
"""
    _, _, findings = analyze_source_code(
        raw_source=code,
        language_hint="python",
        workspace_id="2250283018608626",
        job_id="58151609162413",
        task_key="Bronze_Data_Ingestion",
        source_path="notebooks/ingest.py",
    )
    rules = {f.rule_id for f in findings}
    assert "PY_COLLECT" in rules
    assert "PY_REPARTITION_SHUFFLE" in rules
    assert "PY_REPEATED_TABLE_READ" in rules
