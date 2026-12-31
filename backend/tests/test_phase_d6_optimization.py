"""Phase D6 unit & integration tests: Groq provider, complexity scoring, deterministic engine & persistence."""

from __future__ import annotations

import json
from datetime import UTC, datetime
from unittest.mock import AsyncMock, MagicMock, patch

import pytest
from pydantic import SecretStr
from sqlalchemy import delete
from sqlalchemy.ext.asyncio import async_sessionmaker, create_async_engine
from sqlalchemy.pool import NullPool

from cloud_recommender.core.config import Settings, get_settings
from cloud_recommender.db.models import (
    DatabricksAiInvocationRecordModel,
    DatabricksComplexityAssessmentModel,
    DatabricksOptimizationRecommendationModel,
    DatabricksOptimizationRunModel,
)
from cloud_recommender.db.session import RlsSession, set_tenant_context
from cloud_recommender.schemas.databricks_compute_cost import (
    ComputePerformanceResponse,
    CostAnalysisResponse,
    TelemetryCoverageStatus,
)
from cloud_recommender.schemas.databricks_jobs import (
    ComputeType,
    HistoryCoverageStatus,
    JobIntelligenceResponse,
    JobInventoryItem,
    JobPerformanceMetrics,
    OptimizationEvidenceContract,
    SpotPolicy,
    TaskDefinition,
)
from cloud_recommender.schemas.databricks_optimization import EnrichOptimizationRequest
from cloud_recommender.schemas.databricks_source import (
    SourceAccessStatus,
    SourceComplexityMetrics,
    SourceFinding,
    SourceFindingConfidence,
    SourceFindingSeverity,
    SourceIntelligenceResponse,
    SourceIntelligenceSummary,
    SourceRecord,
)
from cloud_recommender.services.databricks.groq_provider import (
    GroqDisabledError,
    GroqModelUnsupportedError,
    GroqNotConfiguredError,
    GroqOptimizationProvider,
    build_strict_enrichment_schema,
    redact_secrets,
)
from cloud_recommender.services.databricks.optimization_service import (
    DatabricksOptimizationService,
    assess_job_complexity,
    generate_deterministic_recommendations,
)


def _sample_evidence() -> tuple[
    JobIntelligenceResponse,
    SourceIntelligenceResponse,
    ComputePerformanceResponse,
    CostAnalysisResponse,
]:
    now = datetime.now(UTC)
    jobs = JobIntelligenceResponse(
        workspace_id="2250283018608626",
        workspace_url="https://dbc-8e061b63-c3bf.cloud.databricks.com",
        cloud="aws",
        retrieved_at=now,
        total_jobs=3,
        jobs=[
            JobInventoryItem(
                job_id="job-1",
                job_name="jb_petro_frameworkLoad",
                workspace_id="2250283018608626",
                task_count=4,
                dag_depth=3,
                schedule_quartz_expression="0 0 * * * ?",
                history_status=HistoryCoverageStatus.HISTORY_UNAVAILABLE,
                tasks=[
                    TaskDefinition(task_key="bronze", task_type="notebook_task"),
                    TaskDefinition(task_key="silver", task_type="notebook_task"),
                ],
                evidence=OptimizationEvidenceContract(
                    compute_types_observed=[ComputeType.AUTOMATED_JOB_COMPUTE],
                    spot_policies_observed=[SpotPolicy.ON_DEMAND],
                    has_fixed_size_cluster=True,
                    is_spot_eligible=True,
                    retry_policy_risk=True,
                ),
            ),
            JobInventoryItem(
                job_id="job-2",
                job_name="rsmigration_serverless",
                workspace_id="2250283018608626",
                task_count=1,
                dag_depth=1,
                history_status=HistoryCoverageStatus.AVAILABLE,
                performance_metrics=JobPerformanceMetrics(
                    sample_runs_count=6,
                    success_rate_percent=100.0,
                    mean_duration_seconds=45.0,
                    p90_duration_seconds=60.0,
                ),
                tasks=[TaskDefinition(task_key="run", task_type="notebook_task")],
                evidence=OptimizationEvidenceContract(
                    compute_types_observed=[ComputeType.SERVERLESS],
                    spot_policies_observed=[SpotPolicy.NOT_APPLICABLE],
                    has_fixed_size_cluster=True,  # must still NOT trigger classic fixed-size rule
                    is_spot_eligible=False,
                ),
            ),
            JobInventoryItem(
                job_id="job-3",
                job_name="spot_already_enabled_job",
                workspace_id="2250283018608626",
                task_count=2,
                dag_depth=2,
                history_status=HistoryCoverageStatus.HISTORY_UNAVAILABLE,
                tasks=[TaskDefinition(task_key="etl", task_type="notebook_task")],
                evidence=OptimizationEvidenceContract(
                    compute_types_observed=[ComputeType.AUTOMATED_JOB_COMPUTE],
                    spot_policies_observed=[SpotPolicy.SPOT_WITH_FALLBACK],
                    is_spot_eligible=True,
                ),
            ),
        ],
    )

    sources = SourceIntelligenceResponse(
        connection_id="databricks-finops-dev",
        workspace_id="2250283018608626",
        workspace_url="https://dbc-8e061b63-c3bf.cloud.databricks.com",
        retrieved_at=now,
        summary=SourceIntelligenceSummary(total_jobs=3, total_tasks=7),
        records=[
            SourceRecord(
                connection_id="databricks-finops-dev",
                workspace_id="2250283018608626",
                job_id="job-1",
                job_name="jb_petro_frameworkLoad",
                task_key="bronze",
                source_type="notebook_task",
                original_path="/Shared/Petro_Framework_dbx/nb_load_bronze",
                normalized_path="/Shared/Petro_Framework_dbx/nb_load_bronze",
                source_language="PYTHON",
                sha256_content_hash="abc123def456",
                retrieval_timestamp=now,
                accessibility_status=SourceAccessStatus.SOURCE_ACCESSIBLE,
                source_association_evidence="direct_task_reference",
                is_standalone_validation_sample=False,
                complexity_metrics=SourceComplexityMetrics(source_lines=120),
                finding_count=1,
                findings=[
                    SourceFinding(
                        finding_id="f-1",
                        workspace_id="2250283018608626",
                        job_id="job-1",
                        task_key="bronze",
                        language="PYTHON",
                        rule_id="SPARK-COLLECT-001",
                        finding_category="spark_anti_pattern",
                        severity=SourceFindingSeverity.HIGH,
                        source_location="line 12",
                        sanitized_evidence="rows = df.collect()  # gsk_secret_token_should_redact_123456",
                        observed_pattern="Unbounded DataFrame.collect() on driver",
                        potential_impact="Pulls full partition data to driver.",
                        proposed_improvement="Replace collect() with bounded limit(100) or distributed write.",
                        applicability_conditions="Spark DataFrame",
                        confidence=SourceFindingConfidence.HIGH,
                        confidence_rationale="AST match",
                        validation_approach="Check driver memory",
                        retrieval_timestamp=now,
                    )
                ],
            ),
            SourceRecord(
                connection_id="databricks-finops-dev",
                workspace_id="2250283018608626",
                job_id="standalone",
                job_name=None,
                task_key="nb_load_silver",
                source_type="notebook_task",
                original_path="/Shared/Petro_Framework_dbx/nb_load_silver",
                normalized_path="/Shared/Petro_Framework_dbx/nb_load_silver",
                retrieval_timestamp=now,
                accessibility_status=SourceAccessStatus.SOURCE_ACCESSIBLE,
                source_association_evidence="standalone_validation_sample",
                is_standalone_validation_sample=True,
                finding_count=4,
            ),
        ],
    )

    compute = ComputePerformanceResponse(
        connection_id="databricks-finops-dev",
        workspace_id="2250283018608626",
        workspace_url="https://dbc-8e061b63-c3bf.cloud.databricks.com",
        retrieved_at=now,
        total_compute_snapshots=2,
        telemetry_coverage=TelemetryCoverageStatus.UNAVAILABLE_NO_PERMISSION,
    )

    cost = CostAnalysisResponse(
        connection_id="databricks-finops-dev",
        workspace_id="2250283018608626",
        workspace_url="https://dbc-8e061b63-c3bf.cloud.databricks.com",
        retrieved_at=now,
        billing_coverage=TelemetryCoverageStatus.UNAVAILABLE_NO_PERMISSION,
        pricing_coverage=TelemetryCoverageStatus.UNAVAILABLE_NO_PERMISSION,
    )
    return jobs, sources, compute, cost


def test_groq_provider_readiness_and_fail_closed_guards() -> None:
    disabled_settings = Settings(
        databricks_llm_provider="groq",
        databricks_llm_enabled=False,
        groq_api_key=None,
    )
    provider = GroqOptimizationProvider(disabled_settings)
    readiness = provider.get_readiness()
    assert readiness.configured is False
    assert readiness.live_inference_ready is False
    assert len(readiness.blocking_reasons) >= 2

    with pytest.raises(GroqDisabledError):
        provider.assert_ready(analysis_mode="metadata_only")

    enabled_no_key = Settings(
        databricks_llm_provider="groq",
        databricks_llm_enabled=True,
        groq_api_key=None,
    )
    with pytest.raises(GroqNotConfiguredError):
        GroqOptimizationProvider(enabled_no_key).assert_ready(analysis_mode="metadata_only")

    bad_model = Settings(
        databricks_llm_provider="groq",
        databricks_llm_enabled=True,
        groq_api_key=SecretStr("gsk_test_1234567890abcdef"),
        groq_model="disallowed/model",
    )
    with pytest.raises(GroqModelUnsupportedError):
        GroqOptimizationProvider(bad_model).assert_ready(analysis_mode="metadata_only")


def test_secret_redaction_and_strict_json_schema() -> None:
    raw = "api_key=supersecret12345 dapi0123456789abcdef012345 gsk_abcDEF1234567890"
    scrubbed = redact_secrets(raw)
    assert "supersecret12345" not in scrubbed
    assert "dapi0123456789abcdef012345" not in scrubbed
    assert "gsk_abcDEF1234567890" not in scrubbed

    schema = build_strict_enrichment_schema()
    assert schema["additionalProperties"] is False
    for def_schema in schema.get("$defs", {}).values():
        if def_schema.get("type") == "object":
            assert def_schema["additionalProperties"] is False


def test_complexity_scoring_and_deterministic_rules() -> None:
    jobs, sources, compute, cost = _sample_evidence()
    now = datetime.now(UTC)

    assessment_1 = assess_job_complexity(
        jobs.jobs[0],
        [r for r in sources.records if r.job_id == "job-1"],
        cost,
        now,
    )
    assert assessment_1.complexity_level in ("Small", "Medium", "Large")
    assert assessment_1.is_preliminary is True
    assert "execution_history" in assessment_1.missing_signals
    assert "billing_and_data_volume" in assessment_1.missing_signals
    # Unavailable dimension score must remain None, never 0
    hist_dim = next(d for d in assessment_1.dimensions if d.dimension == "execution_history")
    assert hist_dim.score is None
    assert hist_dim.available is False

    assessments_map = {
        j.job_id: assess_job_complexity(
            j,
            [
                r
                for r in sources.records
                if r.job_id == j.job_id and not r.is_standalone_validation_sample
            ],
            cost,
            now,
        )
        for j in jobs.jobs
    }
    recs, standalone_excluded = generate_deterministic_recommendations(
        tenant_id="default",
        connection_id="databricks-finops-dev",
        workspace_id="2250283018608626",
        jobs_resp=jobs,
        source_resp=sources,
        compute_resp=compute,
        cost_resp=cost,
        assessments_by_job=assessments_map,
        evidence_version="ev-1",
        source_hash="sh-1",
        now=now,
    )
    assert standalone_excluded == 1
    assert all(r.job_id != "standalone" for r in recs)
    # Never recommend Spot for job-3 (already SPOT_WITH_FALLBACK)
    assert not any(r.rule_id == "DBX-OPT-003" and r.job_id == "job-3" for r in recs)
    # Never recommend classic fixed-size autoscaling for serverless job-2
    assert not any(r.rule_id == "DBX-OPT-002" and r.job_id == "job-2" for r in recs)
    # Never fabricate dollar savings when billing is unavailable
    assert all(r.estimated_monthly_savings_usd is None for r in recs)
    # Secret inside code snippet is redacted
    code_rec = next(r for r in recs if r.rule_id == "DBX-OPT-006")
    assert code_rec.code_comparison is not None
    assert "gsk_secret_token_should_redact_123456" not in code_rec.code_comparison.before_snippet


@pytest.mark.asyncio
async def test_persistence_approval_gate_mocked_groq_and_cache() -> None:
    engine = create_async_engine(get_settings().database_url, poolclass=NullPool)
    session_factory = async_sessionmaker(
        engine, expire_on_commit=False, sync_session_class=RlsSession
    )
    test_conn_id = "test-d6-groq-unit"
    jobs, sources, compute, cost = _sample_evidence()
    settings = Settings(
        databricks_llm_provider="groq",
        databricks_llm_enabled=True,
        databricks_source_ai_enabled=False,
        groq_api_key=SecretStr("gsk_test_key_1234567890"),
        groq_model="openai/gpt-oss-120b",
    )
    service = DatabricksOptimizationService(settings=settings)

    try:
        async with session_factory() as session:
            await set_tenant_context(session, "default")
            generated = await service.generate_and_persist(
                session,
                tenant_id="default",
                connection_id=test_conn_id,
                workspace_id="2250283018608626",
                workspace_name="AWS FinOps",
                cloud="aws",
                jobs_resp=jobs,
                source_resp=sources,
                compute_resp=compute,
                cost_resp=cost,
            )
            await session.commit()
            assert generated.analysis_status == "ready"
            assert generated.summary.total_recommendations >= 4

            # Zero-outbound persisted reload
            reloaded = await service.get_persisted_analysis(
                session,
                tenant_id="default",
                connection_id=test_conn_id,
                workspace_id="2250283018608626",
                workspace_name="AWS FinOps",
                cloud="aws",
            )
            assert reloaded.data_source == "persisted"
            assert len(reloaded.recommendations) == len(generated.recommendations)

            # Approval gate must reject unapproved AI call
            with pytest.raises(ValueError, match="human approval"):
                await service.enrich_with_groq(
                    session,
                    tenant_id="default",
                    connection_id=test_conn_id,
                    workspace_id="2250283018608626",
                    workspace_name="AWS FinOps",
                    cloud="aws",
                    request=EnrichOptimizationRequest(human_approved=False),
                    jobs_resp=jobs,
                    source_resp=sources,
                    compute_resp=compute,
                    cost_resp=cost,
                )

            # Mode B must fail closed when DATABRICKS_SOURCE_AI_ENABLED=false
            with pytest.raises(GroqDisabledError):
                await service.enrich_with_groq(
                    session,
                    tenant_id="default",
                    connection_id=test_conn_id,
                    workspace_id="2250283018608626",
                    workspace_name="AWS FinOps",
                    cloud="aws",
                    request=EnrichOptimizationRequest(
                        analysis_mode="source_assisted",
                        human_approved=True,
                    ),
                    jobs_resp=jobs,
                    source_resp=sources,
                    compute_resp=compute,
                    cost_resp=cost,
                )

            # Mocked Groq strict JSON response + cache hit check
            target_rec = generated.recommendations[0]
            mock_payload = {
                "choices": [
                    {
                        "message": {
                            "content": json.dumps(
                                {
                                    "analysis_summary": "Validated metadata enrichment",
                                    "enrichments": [
                                        {
                                            "recommendation_id": target_rec.recommendation_id,
                                            "job_id": target_rec.job_id,
                                            "executive_summary": "Refined recommendation",
                                            "proposed_change_refinement": "Use bounded autoscale 1-4 workers.",
                                            "implementation_steps": ["Step 1", "Step 2"],
                                            "risks_and_tradeoffs": ["Minimal scale delay"],
                                            "validation_steps": ["Verify 3 runs"],
                                            "rollback_plan": "Restore fixed workers.",
                                            "confidence_score": 0.91,
                                            "estimated_monthly_savings_usd": None,
                                            "estimated_runtime_change": None,
                                            "after_snippet": None,
                                        }
                                    ],
                                }
                            )
                        }
                    }
                ],
                "usage": {"prompt_tokens": 200, "completion_tokens": 110, "total_tokens": 310},
            }
            mock_response = MagicMock()
            mock_response.status_code = 200
            mock_response.json.return_value = mock_payload

            with patch(
                "httpx.AsyncClient.post", new=AsyncMock(return_value=mock_response)
            ) as mock_post:
                enriched = await service.enrich_with_groq(
                    session,
                    tenant_id="default",
                    connection_id=test_conn_id,
                    workspace_id="2250283018608626",
                    workspace_name="AWS FinOps",
                    cloud="aws",
                    request=EnrichOptimizationRequest(
                        analysis_mode="metadata_only",
                        human_approved=True,
                        approval_note="Unit test approval",
                    ),
                    jobs_resp=jobs,
                    source_resp=sources,
                    compute_resp=compute,
                    cost_resp=cost,
                )
                await session.commit()
                assert mock_post.await_count == 1
                assert enriched.summary.ai_enriched_count == 1

                # Second call with identical evidence/model hits cache (zero new HTTP calls)
                cached = await service.enrich_with_groq(
                    session,
                    tenant_id="default",
                    connection_id=test_conn_id,
                    workspace_id="2250283018608626",
                    workspace_name="AWS FinOps",
                    cloud="aws",
                    request=EnrichOptimizationRequest(
                        analysis_mode="metadata_only",
                        human_approved=True,
                        approval_note="Second call",
                    ),
                    jobs_resp=jobs,
                    source_resp=sources,
                    compute_resp=compute,
                    cost_resp=cost,
                )
                assert mock_post.await_count == 1
                assert cached.data_source == "persisted"
    finally:
        async with session_factory() as cleanup:
            await cleanup.execute(
                delete(DatabricksOptimizationRecommendationModel).where(
                    DatabricksOptimizationRecommendationModel.connection_id == test_conn_id
                )
            )
            await cleanup.execute(
                delete(DatabricksComplexityAssessmentModel).where(
                    DatabricksComplexityAssessmentModel.connection_id == test_conn_id
                )
            )
            await cleanup.execute(
                delete(DatabricksAiInvocationRecordModel).where(
                    DatabricksAiInvocationRecordModel.connection_id == test_conn_id
                )
            )
            await cleanup.execute(
                delete(DatabricksOptimizationRunModel).where(
                    DatabricksOptimizationRunModel.connection_id == test_conn_id
                )
            )
            await cleanup.commit()
    await engine.dispose()
    await engine.dispose()


@pytest.mark.asyncio
async def test_phase_d7_roadmap_and_non_fabrication() -> None:
    engine = create_async_engine(get_settings().database_url, poolclass=NullPool)
    session_factory = async_sessionmaker(
        engine, expire_on_commit=False, sync_session_class=RlsSession
    )
    test_conn_id = "test-d7-roadmap-unit"
    jobs, sources, compute, cost = _sample_evidence()
    service = DatabricksOptimizationService(
        settings=Settings(databricks_llm_provider="groq", databricks_llm_enabled=False)
    )

    try:
        async with session_factory() as session:
            await set_tenant_context(session, "default")
            await service.generate_and_persist(
                session,
                tenant_id="default",
                connection_id=test_conn_id,
                workspace_id="2250283018608626",
                workspace_name="AWS FinOps",
                cloud="aws",
                jobs_resp=jobs,
                source_resp=sources,
                compute_resp=compute,
                cost_resp=cost,
            )
            await session.commit()

            roadmap = await service.get_optimization_roadmap(
                session,
                tenant_id="default",
                connection_id=test_conn_id,
                workspace_id="2250283018608626",
                workspace_name="AWS FinOps",
                cloud="aws",
                cost_resp=cost,
            )
            assert roadmap.analysis_status == "ready"
            assert len(roadmap.phases) == 3
            assert roadmap.total_items >= 4
            # Strict non-fabrication: billing is unavailable -> monthly/annual savings must be None
            assert roadmap.financial_benefits.billing_telemetry_available is False
            assert roadmap.financial_benefits.total_estimated_monthly_savings_usd is None
            assert roadmap.financial_benefits.total_estimated_annual_savings_usd is None
            assert all(
                item.estimated_monthly_savings_usd is None
                for phase in roadmap.phases
                for item in phase.items
            )

            # Job-scoped D6/D7 must exclude workspace-wide governance items (job_id is None)
            # and return the 4 enterprise roadmap buckets
            scoped_opt = await service.get_persisted_analysis(
                session,
                tenant_id="default",
                connection_id=test_conn_id,
                workspace_id="2250283018608626",
                workspace_name="AWS FinOps",
                cloud="aws",
                job_id="job-1",
            )
            assert all(r.job_id == "job-1" for r in scoped_opt.recommendations)
            assert len(scoped_opt.complexity_assessments) == 1
            assert scoped_opt.complexity_assessments[0].job_id == "job-1"

            scoped_roadmap = await service.get_optimization_roadmap(
                session,
                tenant_id="default",
                connection_id=test_conn_id,
                workspace_id="2250283018608626",
                workspace_name="AWS FinOps",
                cloud="aws",
                cost_resp=cost,
                job_id="job-1",
            )
            assert [p.phase_id for p in scoped_roadmap.phases] == [
                "immediate_improvements",
                "medium_effort_improvements",
                "strategic_improvements",
                "access_dependent_investigations",
            ]
            assert all(
                item.job_id == "job-1" for phase in scoped_roadmap.phases for item in phase.items
            )
    finally:
        async with session_factory() as cleanup:
            await cleanup.execute(
                delete(DatabricksOptimizationRecommendationModel).where(
                    DatabricksOptimizationRecommendationModel.connection_id == test_conn_id
                )
            )
            await cleanup.execute(
                delete(DatabricksComplexityAssessmentModel).where(
                    DatabricksComplexityAssessmentModel.connection_id == test_conn_id
                )
            )
            await cleanup.execute(
                delete(DatabricksOptimizationRunModel).where(
                    DatabricksOptimizationRunModel.connection_id == test_conn_id
                )
            )
            await cleanup.commit()
    await engine.dispose()
