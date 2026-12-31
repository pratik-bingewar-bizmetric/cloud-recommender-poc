"""Automated tests for Phase D4 Source Code Intelligence and D3 Corrective Acceptance."""

import base64
from unittest.mock import MagicMock

import pytest

from cloud_recommender.schemas.databricks_jobs import (
    ComputeType,
    JobPerformanceMetrics,
    SpotPolicy,
    TaskDefinition,
)
from cloud_recommender.schemas.databricks_source import (
    SourceAccessStatus,
    SourceFindingConfidence,
    SourceFindingSeverity,
)
from cloud_recommender.services.databricks.job_intelligence_service import (
    DatabricksJobIntelligenceService,
)
from cloud_recommender.services.databricks.persistence_service import DatabricksPersistenceService
from cloud_recommender.services.databricks.source_analyzer import (
    analyze_source_code,
    compute_sha256,
    redact_secrets,
)
from cloud_recommender.services.databricks.source_intelligence_service import (
    MAX_SOURCE_BYTES,
    DatabricksSourceIntelligenceService,
    normalize_workspace_path,
)
from cloud_recommender.services.databricks.workspace_service import DatabricksWorkspaceService

# ============================================================================
# Section 1: Deterministic Unit & Security Tests (Mocked / Offline)
# ============================================================================


def test_workspace_path_normalization() -> None:
    """Verify path normalization preserves original_path while normalizing slashes."""
    assert (
        normalize_workspace_path("/Workspace/Shared/Petro_Framework_dbx//nb_load")
        == "/Workspace/Shared/Petro_Framework_dbx/nb_load"
    )
    assert normalize_workspace_path("Shared\\Petro\\nb_test") == "/Shared/Petro/nb_test"
    assert normalize_workspace_path(None) is None


def test_secret_redaction_and_untrusted_source_safety() -> None:
    """Verify credentials, tokens, and embedded URL passwords are redacted and never executed."""
    fake_dapi = "dapi" + "1234567890abcdef" * 2  # synthetic, assembled so scanners do not flag it
    sample = f"""# Databricks notebook source
url = "https://admin:SuperSecretPass123@db.example.com/api"
token = os.getenv("DATABRICKS_TOKEN")
fallback_token = "{fake_dapi}"
aws_key = "AKIAIOSFODNN7EXAMPLE"
# Never execute this: raise SystemExit("must_not_run")
import os
df.collect()
"""
    redacted = redact_secrets(sample)
    assert "SuperSecretPass123" not in redacted
    assert "dapi1234567890abcdef" not in redacted
    assert "AKIAIOSFODNN7EXAMPLE" not in redacted
    assert "[REDACTED_CREDS]" in redacted
    assert "[REDACTED_DATABRICKS_TOKEN]" in redacted
    assert "[REDACTED_AWS_KEY]" in redacted

    metrics, deps, findings = analyze_source_code(
        raw_source=sample,
        language_hint="python",
        workspace_id="ws-1",
        job_id="job-1",
        task_key="task-1",
    )
    assert metrics.source_lines > 0
    assert "os" in deps.python_imports
    assert any("SuperSecretPass123" not in f.sanitized_evidence for f in findings)
    assert any(f.rule_id == "PY_COLLECT" for f in findings)


def test_mixed_language_notebook_python_and_sql_analysis() -> None:
    """Verify mixed-language notebook cell boundary parsing and AST/SQL pattern detection."""
    notebook = """# Databricks notebook source
# COMMAND ----------
from pyspark.sql.functions import udf

@udf("string")
def my_udf(x):
    return str(x)

df1 = spark.table("sales.orders")
df2 = spark.table("sales.orders")
for item in ["a", "b"]:
    df1.count()

df1.crossJoin(df2).repartition(10).coalesce(1).sort("id").cache()
df1.write.mode("overwrite").save("/Volumes/main/raw/out")

# COMMAND ----------
# MAGIC %sql
# MAGIC SELECT DISTINCT * FROM sales.orders CROSS JOIN sales.customers ORDER BY id;

# COMMAND ----------
# MAGIC %run ./helper_nb
"""
    metrics, deps, findings = analyze_source_code(
        raw_source=notebook,
        language_hint="python",
        workspace_id="ws-1",
        job_id="job-1",
        task_key="task-1",
    )
    rule_ids = {f.rule_id for f in findings}
    assert "PY_UDF_USAGE" in rule_ids
    assert "PY_REPEATED_TABLE_READ" in rule_ids
    assert "PY_ACTION_IN_LOOP" in rule_ids
    assert "PY_CARTESIAN_JOIN" in rule_ids
    assert "PY_REPARTITION_SHUFFLE" in rule_ids
    assert "PY_COALESCE_SINGLE_PARTITION" in rule_ids
    assert "PY_UNNECESSARY_SORT" in rule_ids
    assert "PY_CACHE_WITHOUT_UNPERSIST" in rule_ids
    assert "PY_FULL_RELOAD_WRITE" in rule_ids
    assert "SQL_SELECT_STAR" in rule_ids
    assert "SQL_CARTESIAN_JOIN" in rule_ids
    assert "SQL_UNNECESSARY_DISTINCT" in rule_ids
    assert "SQL_EXPENSIVE_SORT" in rule_ids

    assert "./helper_nb" in deps.notebook_references
    assert "sales.orders" in deps.sql_table_references
    assert metrics.notebook_cell_count == 3
    assert metrics.udf_usage_count >= 1


def test_false_positive_safeguard_bounded_collect() -> None:
    """Verify .limit(10).collect() downgrades severity and confidence."""
    code = "rows = df.limit(10).collect()\n"
    _, _, findings = analyze_source_code(
        raw_source=code,
        language_hint="python",
        workspace_id="ws-1",
        job_id="job-1",
        task_key="task-1",
    )
    collect_f = next(f for f in findings if f.rule_id == "PY_COLLECT")
    assert collect_f.severity == SourceFindingSeverity.LOW
    assert collect_f.confidence == SourceFindingConfidence.LOW
    assert ".limit()" in collect_f.confidence_rationale


def test_source_accessibility_error_classification() -> None:
    """Verify ResourceDoesNotExist -> SOURCE_NOT_FOUND, 403 -> SOURCE_RESTRICTED, size limit -> SOURCE_TOO_LARGE."""
    svc = DatabricksSourceIntelligenceService()
    mock_client = MagicMock()

    spec_base = {
        "job_id": "1",
        "job_name": "j1",
        "task_key": "t1",
        "source_type": "workspace_notebook",
        "original_path": "/Users/dev/nb",
        "retrievable": True,
        "libraries": [],
        "association_evidence": "explicit",
    }

    # 1. Path not found
    mock_client.workspace.get_status.side_effect = Exception(
        "RESOURCE_DOES_NOT_EXIST: Path does not exist"
    )
    rec_nf = svc._retrieve_and_analyze_single(mock_client, "conn-1", "ws-1", spec_base)
    assert rec_nf.accessibility_status == SourceAccessStatus.SOURCE_NOT_FOUND

    # 2. Permission denied
    mock_client.workspace.get_status.side_effect = Exception("PERMISSION_DENIED: 403 Forbidden")
    rec_pd = svc._retrieve_and_analyze_single(mock_client, "conn-1", "ws-1", spec_base)
    assert rec_pd.accessibility_status == SourceAccessStatus.SOURCE_RESTRICTED

    # 3. Too large
    st_ok = MagicMock(
        object_id=123, language="PYTHON", size=MAX_SOURCE_BYTES + 10, modified_at=1700000000000
    )
    mock_client.workspace.get_status.side_effect = None
    mock_client.workspace.get_status.return_value = st_ok
    rec_lg = svc._retrieve_and_analyze_single(mock_client, "conn-1", "ws-1", spec_base)
    assert rec_lg.accessibility_status == SourceAccessStatus.SOURCE_TOO_LARGE

    # 4. Accessible + SHA-256
    st_small = MagicMock(object_id=123, language="PYTHON", size=100, modified_at=1700000000000)
    mock_client.workspace.get_status.return_value = st_small
    src = "df.collect()"
    mock_client.workspace.export.return_value = MagicMock(
        content=base64.b64encode(src.encode()).decode()
    )
    rec_ok = svc._retrieve_and_analyze_single(mock_client, "conn-1", "ws-1", spec_base)
    assert rec_ok.accessibility_status == SourceAccessStatus.SOURCE_ACCESSIBLE
    assert rec_ok.sha256_content_hash == compute_sha256(src)
    assert rec_ok.finding_count == 1


def test_spot_eligibility_correction() -> None:
    """Verify Spot is never recommended for Serverless or already-Spot-with-fallback compute."""
    svc = DatabricksJobIntelligenceService()
    metrics = JobPerformanceMetrics(
        sample_runs_count=5, successful_runs_count=5, success_rate_percent=100.0
    )

    # Serverless task
    t_serverless = [
        TaskDefinition(
            task_key="t1",
            task_type="notebook_task",
            compute_type=ComputeType.SERVERLESS,
            spot_policy=SpotPolicy.NOT_APPLICABLE,
        )
    ]
    ev_sv = svc._build_evidence_contract("batch_job", t_serverless, metrics, 1)
    assert ev_sv.is_spot_eligible is False

    # Already SPOT_WITH_FALLBACK
    t_spot = [
        TaskDefinition(
            task_key="t1",
            task_type="notebook_task",
            compute_type=ComputeType.AUTOMATED_JOB_COMPUTE,
            spot_policy=SpotPolicy.SPOT_WITH_FALLBACK,
        )
    ]
    ev_sp = svc._build_evidence_contract("ml_train_job", t_spot, metrics, 1)
    assert ev_sp.is_spot_eligible is False

    # ON_DEMAND batch job
    t_od = [
        TaskDefinition(
            task_key="t1",
            task_type="notebook_task",
            compute_type=ComputeType.AUTOMATED_JOB_COMPUTE,
            spot_policy=SpotPolicy.ON_DEMAND,
        )
    ]
    ev_od = svc._build_evidence_contract("batch_etl_job", t_od, metrics, 1)
    assert ev_od.is_spot_eligible is True


# ============================================================================
# Section 2: Live Workspace + Durable PostgreSQL Persistence Verification
# ============================================================================


# Live-only: real AWS Databricks workspace (CLI OAuth profile) + real PostgreSQL; pinned to the
# workspace snapshot of Phase D4 (9 jobs / 20 tasks). See docs/evidence/05_8h1/live_test_prerequisites.md.
@pytest.mark.live("RUN_LIVE_DATABRICKS_TESTS", "RUN_LIVE_DB_TESTS")
@pytest.mark.asyncio
async def test_live_d3_d4_ingestion_and_idempotent_postgresql_persistence() -> None:
    """Live verification of D3 + D4 refresh, idempotent PostgreSQL upserts, and persisted GET."""
    from cloud_recommender.db.session import close_db_engine

    await close_db_engine()
    svc = DatabricksWorkspaceService()
    persist = DatabricksPersistenceService()

    try:
        # 1. Refresh D3 live and persist to PostgreSQL
        j_res1 = await svc.refresh_job_intelligence("databricks-finops-dev", runs_limit_per_job=10)
        assert j_res1.total_jobs == 9
        assert j_res1.persistence_verified is True
        counts_after_first = await persist.get_database_counts(
            "databricks-finops-dev", "2250283018608626"
        )
        assert counts_after_first["job_snapshots"] == 9
        assert counts_after_first["job_tasks"] == 20
        assert counts_after_first["job_runs"] >= 6

        # 2. Refresh D4 live and persist to PostgreSQL
        s_res1 = await svc.refresh_source_intelligence(
            "databricks-finops-dev", include_standalone_sample=True
        )
        assert s_res1.persistence_verified is True
        assert s_res1.summary.total_jobs == 9
        assert s_res1.summary.total_tasks == 20
        # 2 genuinely job-associated notebooks (nb_getIngestionControlDetail + nb_load_bronze)
        assert s_res1.summary.accessible_source_references >= 2
        assert s_res1.summary.analyzed_source_references >= 2
        assert s_res1.standalone_validation_sample is not None
        assert s_res1.standalone_validation_sample.is_standalone_validation_sample is True

        # 3. Repeat refresh -> verify idempotent upserts (no duplicate rows!)
        await svc.refresh_source_intelligence(
            "databricks-finops-dev", include_standalone_sample=True
        )
        counts_after_second = await persist.get_database_counts(
            "databricks-finops-dev", "2250283018608626"
        )
        assert counts_after_second["job_snapshots"] == 9
        assert counts_after_second["job_tasks"] == 20
        assert (
            counts_after_second["source_records"] == 21
        )  # 20 job tasks + 1 standalone validation sample

        # 4. Verify persisted GET retrieval without live API call
        persisted_jobs = await svc.get_job_intelligence(
            "databricks-finops-dev", force_refresh=False
        )
        assert persisted_jobs.data_source == "persisted_postgresql"
        assert persisted_jobs.total_jobs == 9

        persisted_sources = await svc.get_source_intelligence("databricks-finops-dev")
        assert persisted_sources.data_source == "persisted_postgresql"
        assert len(persisted_sources.records) == 20
    finally:
        await close_db_engine()
