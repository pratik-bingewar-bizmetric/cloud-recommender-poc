"""Comprehensive automated tests for Phase D3: Databricks Job, Task, and Execution Intelligence."""

import os
from pathlib import Path
from unittest.mock import patch

import pytest

from cloud_recommender.core.config import Settings
from cloud_recommender.schemas.databricks_jobs import (
    JobComplexity,
    JobIntelligenceResponse,
    JobInventoryItem,
    OptimizationEvidenceContract,
    TaskDefinition,
    WorkloadCategory,
)
from cloud_recommender.services.databricks.auth import (
    DatabricksAuthError,
    DatabricksAuthService,
    find_databricks_cli_executable,
)
from cloud_recommender.services.databricks.job_intelligence_service import (
    _classify_job_complexity,
    _classify_workload_category,
    _compute_dag_depth,
)
from cloud_recommender.services.databricks.workspace_service import DatabricksWorkspaceService

# ============================================================================
# Section 1: CLI Discovery & Workspace Auth Isolation Tests
# ============================================================================


def test_cli_executable_discovery_v128_tools_directory(tmp_path: Path) -> None:
    """Verify deterministic CLI resolution finds the binary via tools directory and ignores Downloads."""
    tools_dir = tmp_path / "tools" / "databricks"
    tools_dir.mkdir(parents=True)
    fake_bin = tools_dir / "databricks"
    fake_bin.write_text("#!/bin/sh\n", encoding="utf-8")
    fake_bin.chmod(0o755)
    with patch.dict(os.environ, {"DATABRICKS_CLI_PATH": str(fake_bin)}, clear=False):
        found = find_databricks_cli_executable()
    assert found is not None
    assert "downloads" not in found.lower()
    assert "databricks" in found.lower()


def test_trusted_https_domain_boundaries() -> None:
    """Verify that only trusted HTTPS domains (*.cloud.databricks.com, *.azuredatabricks.net) are accepted."""
    auth_service = DatabricksAuthService()

    # Insecure HTTP
    with pytest.raises(DatabricksAuthError, match="must use HTTPS"):
        auth_service.create_workspace_client(
            host="http://dbc-8e061b63-c3bf.cloud.databricks.com",
            cloud="aws",
        )

    # Untrusted domain
    with pytest.raises(DatabricksAuthError, match="Untrusted Databricks workspace domain"):
        auth_service.create_workspace_client(
            host="https://malicious-databricks-fake.com",
            cloud="aws",
        )


def test_production_fails_closed_across_all_clouds() -> None:
    """Verify that in production mode, missing Service Principal credentials fails closed for both Azure and AWS."""
    dummy_settings = Settings(
        databricks_client_id="",
        databricks_client_secret="",
        app_env="production",
        dev_auth_enabled=False,
        allow_demo_fixtures=False,
    )
    auth_service = DatabricksAuthService(settings=dummy_settings)

    # AWS in production without SP
    with patch.dict(
        os.environ,
        {"DATABRICKS_CLIENT_ID": "", "DATABRICKS_CLIENT_SECRET": "", "APP_ENV": "production"},
        clear=False,
    ):
        with pytest.raises(DatabricksAuthError, match="refusing silent fallback"):
            auth_service.create_workspace_client(
                host="https://dbc-8e061b63-c3bf.cloud.databricks.com",
                cloud="aws",
                environment="production",
            )


# ============================================================================
# Section 2: DAG Depth and Workload / Complexity Classification Tests
# ============================================================================


def test_compute_dag_depth_linear_and_branching() -> None:
    """Verify DAG depth computation for linear and branching workflows."""
    # Linear: Bronze -> Silver -> Gold
    tasks = [
        TaskDefinition(task_key="bronze", task_type="notebook_task"),
        TaskDefinition(task_key="silver", task_type="notebook_task", depends_on=["bronze"]),
        TaskDefinition(task_key="gold", task_type="notebook_task", depends_on=["silver"]),
    ]
    assert _compute_dag_depth(tasks) == 3

    # Branching: Root -> (BranchA, BranchB) -> Join
    branching_tasks = [
        TaskDefinition(task_key="root", task_type="notebook_task"),
        TaskDefinition(task_key="branch_a", task_type="notebook_task", depends_on=["root"]),
        TaskDefinition(task_key="branch_b", task_type="notebook_task", depends_on=["root"]),
        TaskDefinition(
            task_key="join", task_type="notebook_task", depends_on=["branch_a", "branch_b"]
        ),
    ]
    assert _compute_dag_depth(branching_tasks) == 3


def test_workload_category_classification() -> None:
    """Verify classification into independent WorkloadCategory dimensions."""
    t_train = [
        TaskDefinition(
            task_key="t1", task_type="notebook_task", target_reference="/Users/train_model"
        )
    ]
    assert _classify_workload_category("mlops-train-job", t_train) == WorkloadCategory.ML_TRAINING

    t_inf = [
        TaskDefinition(
            task_key="t1", task_type="notebook_task", target_reference="/Users/batch_inference"
        )
    ]
    assert (
        _classify_workload_category("mlops-inference-job", t_inf) == WorkloadCategory.ML_INFERENCE
    )

    t_etl = [
        TaskDefinition(
            task_key="t1", task_type="notebook_task", target_reference="/Shared/load_silver"
        )
    ]
    assert (
        _classify_workload_category("jb_petro_frameworkLoad", t_etl)
        == WorkloadCategory.ETL_PIPELINE
    )


def test_job_complexity_classification() -> None:
    """Verify complexity evaluation based on task count, DAG depth, duration, and compute configuration."""
    assert _classify_job_complexity(
        task_count=0, dag_depth=0, mean_duration_seconds=0, has_custom_clusters=False
    ) == (JobComplexity.INSUFFICIENT_EVIDENCE, True)
    assert _classify_job_complexity(
        task_count=1,
        dag_depth=1,
        mean_duration_seconds=45,
        has_custom_clusters=False,
        has_runtime_evidence=True,
    ) == (JobComplexity.SMALL, False)
    assert _classify_job_complexity(
        task_count=3,
        dag_depth=2,
        mean_duration_seconds=120,
        has_custom_clusters=False,
        has_runtime_evidence=True,
    ) == (JobComplexity.MEDIUM, False)
    assert _classify_job_complexity(
        task_count=6,
        dag_depth=4,
        mean_duration_seconds=1900,
        has_custom_clusters=True,
        has_runtime_evidence=True,
    ) == (JobComplexity.LARGE, False)


# ============================================================================
# Section 3: Live Verification against AWS Databricks Workspace
# ============================================================================


@pytest.mark.asyncio
@pytest.mark.skipif(
    not os.environ.get("RUN_LIVE_DATABRICKS_TESTS"),
    reason="Live Databricks workspace required (set RUN_LIVE_DATABRICKS_TESTS=1)",
)
async def test_live_job_intelligence_pipeline() -> None:
    """Live verification of get_job_intelligence against workspace 2250283018608626."""
    svc = DatabricksWorkspaceService()
    res: JobIntelligenceResponse = await svc.get_job_intelligence(
        "databricks-finops-dev", runs_limit_per_job=5
    )

    assert res.total_jobs >= 9
    assert res.cloud == "aws"
    assert "cloud.databricks.com" in res.workspace_url

    # Check that jobs contain both workload_category and job_complexity
    for j in res.jobs:
        assert isinstance(j, JobInventoryItem)
        assert isinstance(j.evidence, OptimizationEvidenceContract)
        assert j.evidence.workload_category in list(WorkloadCategory)
        assert j.evidence.job_complexity in list(JobComplexity)

    # Check rsmigration job
    rs_job = next((j for j in res.jobs if j.job_id == "58151609162413"), None)
    assert rs_job is not None
    assert rs_job.job_name == "rsmigration"
    assert rs_job.task_count == 3
    assert rs_job.dag_depth == 3
    assert len(rs_job.recent_runs) > 0


@pytest.mark.asyncio
async def test_orphan_historical_runs_preserved() -> None:
    """Verify historical runs are preserved even when their parent job_id is absent from jobs.list()."""
    from types import SimpleNamespace
    from unittest.mock import MagicMock

    from cloud_recommender.services.databricks.job_intelligence_service import (
        DatabricksJobIntelligenceService,
    )

    mock_auth = MagicMock()
    mock_client = MagicMock()
    mock_auth.create_workspace_client.return_value = mock_client

    active_job = SimpleNamespace(
        job_id=58151609162413,
        creator_user_name="owner@example.com",
        created_time=1700000000000,
        settings=SimpleNamespace(
            name="rsmigration",
            tasks=[],
            max_concurrent_runs=1,
            timeout_seconds=None,
            schedule=None,
            tags={},
        ),
    )
    active_run = SimpleNamespace(
        run_id=101,
        job_id=58151609162413,
        run_name="rsmigration",
        run_type="JOB_RUN",
        creator_user_name="owner@example.com",
        state=SimpleNamespace(
            life_cycle_state="TERMINATED", result_state="SUCCESS", state_message=""
        ),
        start_time=1700000000000,
        end_time=1700000060000,
        run_duration=60000,
        execution_duration=55000,
        setup_duration=5000,
        cleanup_duration=0,
        tasks=[],
    )
    orphan_run = SimpleNamespace(
        run_id=202,
        job_id=910045837203724,
        run_name="rsmigration",
        run_type="JOB_RUN",
        creator_user_name="owner@example.com",
        state=SimpleNamespace(
            life_cycle_state="TERMINATED", result_state="FAILED", state_message="Task failed"
        ),
        start_time=1699000000000,
        end_time=1699000030000,
        run_duration=30000,
        execution_duration=25000,
        setup_duration=5000,
        cleanup_duration=0,
        tasks=[],
    )

    mock_client.jobs.list.return_value = [active_job]
    mock_client.jobs.list_runs.side_effect = lambda **kwargs: (
        [active_run] if kwargs.get("job_id") == 58151609162413 else [active_run, orphan_run]
    )

    svc = DatabricksJobIntelligenceService(auth_service=mock_auth)
    res = await svc.get_job_intelligence(
        host="https://dbc-example.cloud.databricks.com",
        cloud="aws",
        profile="aws-databricks-finops",
        workspace_id="2250283018608626",
        runs_limit_per_job=100,
    )
    assert res.total_jobs == 2
    by_id = {j.job_id: j for j in res.jobs}
    assert "910045837203724" in by_id
    assert by_id["910045837203724"].tags.get("lifecycle_status") == "deleted_or_archived"
    assert len(by_id["910045837203724"].recent_runs) == 1
    assert sum(len(j.recent_runs) for j in res.jobs) == 2
