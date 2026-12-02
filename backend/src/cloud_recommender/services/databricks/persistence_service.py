"""Durable PostgreSQL persistence service for Databricks Job (D3) and Source (D4) Intelligence."""

from datetime import UTC, datetime

import structlog
from sqlalchemy import delete, func, select
from sqlalchemy.ext.asyncio import AsyncSession

from cloud_recommender.db.models import (
    DatabricksIngestionCheckpointModel,
    DatabricksJobRunModel,
    DatabricksJobSnapshotModel,
    DatabricksJobTaskModel,
    DatabricksSourceFindingModel,
    DatabricksSourceRecordModel,
)
from cloud_recommender.db.session import get_session_factory
from cloud_recommender.schemas.databricks_jobs import (
    ComputeType,
    HistoryCoverageStatus,
    JobIntelligenceResponse,
    JobInventoryItem,
    JobPerformanceMetrics,
    JobRunSummary,
    OptimizationEvidenceContract,
    RunLifeCycleState,
    RunResultState,
    SpotPolicy,
    TaskDefinition,
    TaskRunDetail,
)
from cloud_recommender.schemas.databricks_jobs import (
    SourceAccessStatus as JobTaskSourceAccessStatus,
)
from cloud_recommender.schemas.databricks_source import (
    SourceAccessStatus,
    SourceComplexityMetrics,
    SourceDependencies,
    SourceFinding,
    SourceFindingConfidence,
    SourceFindingSeverity,
    SourceIntelligenceResponse,
    SourceIntelligenceSummary,
    SourceRecord,
)

logger = structlog.get_logger(__name__)


class DatabricksPersistenceService:
    """Idempotent PostgreSQL repository for Databricks Job and Source Intelligence."""

    async def persist_job_intelligence(
        self,
        connection_id: str,
        response: JobIntelligenceResponse,
        tenant_id: str = "default",
    ) -> dict[str, int]:
        """Idempotently upsert job snapshots, tasks, runs, and ingestion checkpoint."""
        factory = get_session_factory()
        counts = {"jobs_upserted": 0, "tasks_upserted": 0, "runs_upserted": 0}
        async with factory() as session:
            async with session.begin():
                for job in response.jobs:
                    await self._upsert_job_snapshot(session, tenant_id, connection_id, job)
                    counts["jobs_upserted"] += 1

                    for task in job.tasks:
                        await self._upsert_job_task(
                            session, tenant_id, connection_id, job.workspace_id, job.job_id, task
                        )
                        counts["tasks_upserted"] += 1

                    for run in job.recent_runs:
                        await self._upsert_job_run(
                            session, tenant_id, connection_id, job.workspace_id, job.job_id, run
                        )
                        counts["runs_upserted"] += 1

                await self._upsert_checkpoint(
                    session=session,
                    tenant_id=tenant_id,
                    connection_id=connection_id,
                    workspace_id=response.workspace_id,
                    domain="jobs",
                    status="completed",
                    records_count=response.total_jobs,
                    observation_window=f"{response.observation_window_runs_per_job} runs/job",
                    notes=response.sampling_notes,
                )
        return counts

    async def _upsert_job_snapshot(
        self,
        session: AsyncSession,
        tenant_id: str,
        connection_id: str,
        job: JobInventoryItem,
    ) -> None:
        stmt = select(DatabricksJobSnapshotModel).where(
            DatabricksJobSnapshotModel.tenant_id == tenant_id,
            DatabricksJobSnapshotModel.connection_id == connection_id,
            DatabricksJobSnapshotModel.workspace_id == job.workspace_id,
            DatabricksJobSnapshotModel.job_id == job.job_id,
        )
        existing = (await session.execute(stmt)).scalar_one_or_none()
        now = datetime.now(UTC)
        if existing is None:
            existing = DatabricksJobSnapshotModel(
                tenant_id=tenant_id,
                connection_id=connection_id,
                workspace_id=job.workspace_id,
                job_id=job.job_id,
                job_name=job.job_name,
            )
            session.add(existing)

        existing.job_name = job.job_name
        existing.cloud = job.cloud
        existing.creator_user_name = job.creator_user_name
        existing.created_time = job.created_time
        existing.schedule_quartz_expression = job.schedule_quartz_expression
        existing.schedule_timezone = job.schedule_timezone
        existing.schedule_paused = job.schedule_paused
        existing.max_concurrent_runs = job.max_concurrent_runs
        existing.timeout_seconds = job.timeout_seconds
        existing.task_count = job.task_count
        existing.dag_depth = job.dag_depth
        existing.workload_category = job.evidence.workload_category.value
        existing.job_complexity = job.evidence.job_complexity.value
        existing.preliminary_classification = job.evidence.preliminary_classification
        existing.history_status = job.history_status.value
        existing.has_more_runs = job.has_more_runs
        existing.coverage_note = job.coverage_note
        existing.tags = job.tags
        existing.performance_metrics = job.performance_metrics.model_dump(mode="json")
        existing.optimization_evidence = job.evidence.model_dump(mode="json")
        existing.last_ingested_at = now

    async def _upsert_job_task(
        self,
        session: AsyncSession,
        tenant_id: str,
        connection_id: str,
        workspace_id: str,
        job_id: str,
        task: TaskDefinition,
    ) -> None:
        stmt = select(DatabricksJobTaskModel).where(
            DatabricksJobTaskModel.tenant_id == tenant_id,
            DatabricksJobTaskModel.connection_id == connection_id,
            DatabricksJobTaskModel.workspace_id == workspace_id,
            DatabricksJobTaskModel.job_id == job_id,
            DatabricksJobTaskModel.task_key == task.task_key,
        )
        existing = (await session.execute(stmt)).scalar_one_or_none()
        if existing is None:
            existing = DatabricksJobTaskModel(
                tenant_id=tenant_id,
                connection_id=connection_id,
                workspace_id=workspace_id,
                job_id=job_id,
                task_key=task.task_key,
                task_type=task.task_type,
            )
            session.add(existing)

        existing.task_type = task.task_type
        existing.description = task.description
        existing.depends_on = task.depends_on
        existing.target_reference = task.target_reference
        existing.source_type = task.source_type
        existing.source_status = task.source_status.value
        existing.compute_type = task.compute_type.value
        existing.spot_policy = task.spot_policy.value
        existing.cluster_mode = task.cluster_mode
        existing.cluster_id = task.cluster_id
        existing.new_cluster_node_type = task.new_cluster_node_type
        existing.new_cluster_num_workers = task.new_cluster_num_workers
        existing.timeout_seconds = task.timeout_seconds
        existing.max_retries = task.max_retries

    async def _upsert_job_run(
        self,
        session: AsyncSession,
        tenant_id: str,
        connection_id: str,
        workspace_id: str,
        job_id: str,
        run: JobRunSummary,
    ) -> None:
        stmt = select(DatabricksJobRunModel).where(
            DatabricksJobRunModel.tenant_id == tenant_id,
            DatabricksJobRunModel.connection_id == connection_id,
            DatabricksJobRunModel.workspace_id == workspace_id,
            DatabricksJobRunModel.job_id == job_id,
            DatabricksJobRunModel.run_id == run.run_id,
        )
        existing = (await session.execute(stmt)).scalar_one_or_none()
        if existing is None:
            existing = DatabricksJobRunModel(
                tenant_id=tenant_id,
                connection_id=connection_id,
                workspace_id=workspace_id,
                job_id=job_id,
                run_id=run.run_id,
                state=run.state.value,
            )
            session.add(existing)

        existing.run_name = run.run_name
        existing.run_type = run.run_type
        existing.creator_user_name = run.creator_user_name
        existing.state = run.state.value
        existing.result_state = run.result_state.value if run.result_state else None
        existing.start_time = run.start_time
        existing.end_time = run.end_time
        existing.run_duration_seconds = run.run_duration_seconds
        existing.execution_duration_seconds = run.execution_duration_seconds
        existing.setup_duration_seconds = run.setup_duration_seconds
        existing.cleanup_duration_seconds = run.cleanup_duration_seconds
        existing.task_count = run.task_count
        existing.tasks_succeeded = run.tasks_succeeded
        existing.tasks_failed = run.tasks_failed
        existing.sanitized_error = run.sanitized_error
        existing.task_runs_json = [tr.model_dump(mode="json") for tr in run.tasks]

    async def _upsert_checkpoint(
        self,
        session: AsyncSession,
        tenant_id: str,
        connection_id: str,
        workspace_id: str,
        domain: str,
        status: str,
        records_count: int,
        observation_window: str | None = None,
        notes: str | None = None,
    ) -> None:
        stmt = select(DatabricksIngestionCheckpointModel).where(
            DatabricksIngestionCheckpointModel.tenant_id == tenant_id,
            DatabricksIngestionCheckpointModel.connection_id == connection_id,
            DatabricksIngestionCheckpointModel.workspace_id == workspace_id,
            DatabricksIngestionCheckpointModel.domain == domain,
        )
        existing = (await session.execute(stmt)).scalar_one_or_none()
        if existing is None:
            existing = DatabricksIngestionCheckpointModel(
                tenant_id=tenant_id,
                connection_id=connection_id,
                workspace_id=workspace_id,
                domain=domain,
                status=status,
            )
            session.add(existing)
        existing.status = status
        existing.records_count = records_count
        existing.observation_window = observation_window
        existing.notes = notes
        existing.last_refreshed_at = datetime.now(UTC)

    async def load_persisted_job_intelligence(
        self,
        connection_id: str,
        workspace_id: str,
        workspace_url: str,
        cloud: str,
        tenant_id: str = "default",
    ) -> JobIntelligenceResponse | None:
        """Load persisted Job Intelligence snapshot from PostgreSQL (no live API calls)."""
        factory = get_session_factory()
        async with factory() as session:
            cp_stmt = select(DatabricksIngestionCheckpointModel).where(
                DatabricksIngestionCheckpointModel.tenant_id == tenant_id,
                DatabricksIngestionCheckpointModel.connection_id == connection_id,
                DatabricksIngestionCheckpointModel.workspace_id == workspace_id,
                DatabricksIngestionCheckpointModel.domain == "jobs",
            )
            cp = (await session.execute(cp_stmt)).scalar_one_or_none()
            if cp is None:
                return None

            jobs_stmt = select(DatabricksJobSnapshotModel).where(
                DatabricksJobSnapshotModel.tenant_id == tenant_id,
                DatabricksJobSnapshotModel.connection_id == connection_id,
                DatabricksJobSnapshotModel.workspace_id == workspace_id,
            )
            job_rows = (await session.execute(jobs_stmt)).scalars().all()

            tasks_stmt = select(DatabricksJobTaskModel).where(
                DatabricksJobTaskModel.tenant_id == tenant_id,
                DatabricksJobTaskModel.connection_id == connection_id,
                DatabricksJobTaskModel.workspace_id == workspace_id,
            )
            task_rows = (await session.execute(tasks_stmt)).scalars().all()
            tasks_by_job: dict[str, list[TaskDefinition]] = {}
            for tr in task_rows:
                tasks_by_job.setdefault(tr.job_id, []).append(
                    TaskDefinition(
                        task_key=tr.task_key,
                        task_type=tr.task_type,
                        description=tr.description,
                        depends_on=list(tr.depends_on or []),
                        target_reference=tr.target_reference,
                        source_type=tr.source_type,
                        source_status=JobTaskSourceAccessStatus(tr.source_status)
                        if tr.source_status in JobTaskSourceAccessStatus._value2member_map_
                        else JobTaskSourceAccessStatus.SOURCE_UNAVAILABLE,
                        compute_type=ComputeType(tr.compute_type)
                        if tr.compute_type in ComputeType._value2member_map_
                        else ComputeType.UNKNOWN,
                        spot_policy=SpotPolicy(tr.spot_policy)
                        if tr.spot_policy in SpotPolicy._value2member_map_
                        else SpotPolicy.UNKNOWN,
                        cluster_mode=tr.cluster_mode,
                        cluster_id=tr.cluster_id,
                        new_cluster_node_type=tr.new_cluster_node_type,
                        new_cluster_num_workers=tr.new_cluster_num_workers,
                        timeout_seconds=tr.timeout_seconds,
                        max_retries=tr.max_retries,
                    )
                )

            runs_stmt = (
                select(DatabricksJobRunModel)
                .where(
                    DatabricksJobRunModel.tenant_id == tenant_id,
                    DatabricksJobRunModel.connection_id == connection_id,
                    DatabricksJobRunModel.workspace_id == workspace_id,
                )
                .order_by(DatabricksJobRunModel.start_time.desc())
            )
            run_rows = (await session.execute(runs_stmt)).scalars().all()
            runs_by_job: dict[str, list[JobRunSummary]] = {}
            for rr in run_rows:
                parsed_tasks = [TaskRunDetail(**t) for t in (rr.task_runs_json or [])]
                runs_by_job.setdefault(rr.job_id, []).append(
                    JobRunSummary(
                        run_id=rr.run_id,
                        job_id=rr.job_id,
                        run_name=rr.run_name,
                        run_type=rr.run_type,
                        creator_user_name=rr.creator_user_name,
                        state=RunLifeCycleState(rr.state)
                        if rr.state in RunLifeCycleState._value2member_map_
                        else RunLifeCycleState.TERMINATED,
                        result_state=RunResultState(rr.result_state)
                        if rr.result_state and rr.result_state in RunResultState._value2member_map_
                        else None,
                        start_time=rr.start_time,
                        end_time=rr.end_time,
                        run_duration_seconds=rr.run_duration_seconds,
                        execution_duration_seconds=rr.execution_duration_seconds,
                        setup_duration_seconds=rr.setup_duration_seconds,
                        cleanup_duration_seconds=rr.cleanup_duration_seconds,
                        task_count=rr.task_count,
                        tasks_succeeded=rr.tasks_succeeded,
                        tasks_failed=rr.tasks_failed,
                        tasks=parsed_tasks,
                        sanitized_error=rr.sanitized_error,
                    )
                )

            items: list[JobInventoryItem] = []
            for jr in job_rows:
                items.append(
                    JobInventoryItem(
                        job_id=jr.job_id,
                        job_name=jr.job_name,
                        workspace_id=jr.workspace_id,
                        cloud=jr.cloud,
                        creator_user_name=jr.creator_user_name,
                        created_time=jr.created_time,
                        schedule_quartz_expression=jr.schedule_quartz_expression,
                        schedule_timezone=jr.schedule_timezone,
                        schedule_paused=jr.schedule_paused,
                        max_concurrent_runs=jr.max_concurrent_runs,
                        timeout_seconds=jr.timeout_seconds,
                        tags=jr.tags or {},
                        tasks=tasks_by_job.get(jr.job_id, []),
                        task_count=jr.task_count,
                        dag_depth=jr.dag_depth,
                        history_status=HistoryCoverageStatus(jr.history_status)
                        if jr.history_status in HistoryCoverageStatus._value2member_map_
                        else HistoryCoverageStatus.HISTORY_UNAVAILABLE,
                        has_more_runs=jr.has_more_runs,
                        coverage_note=jr.coverage_note,
                        performance_metrics=JobPerformanceMetrics(**(jr.performance_metrics or {})),
                        recent_runs=runs_by_job.get(jr.job_id, []),
                        evidence=OptimizationEvidenceContract(**(jr.optimization_evidence or {})),
                    )
                )

            return JobIntelligenceResponse(
                workspace_id=workspace_id,
                workspace_url=workspace_url,
                cloud=cloud,
                retrieved_at=cp.last_refreshed_at,
                total_jobs=len(items),
                jobs=items,
                observation_window_runs_per_job=10,
                data_source="persisted_postgresql",
                persistence_verified=True,
                sampling_notes=cp.notes or "Loaded from durable PostgreSQL snapshot.",
            )

    async def persist_source_intelligence(
        self,
        connection_id: str,
        response: SourceIntelligenceResponse,
        tenant_id: str = "default",
    ) -> dict[str, int]:
        """Idempotently upsert source records, static analysis findings, and checkpoint."""
        factory = get_session_factory()
        counts = {"source_records_upserted": 0, "findings_upserted": 0}
        all_records = list(response.records)
        if response.standalone_validation_sample:
            all_records.append(response.standalone_validation_sample)

        async with factory() as session:
            async with session.begin():
                for rec in all_records:
                    await self._upsert_source_record(session, tenant_id, connection_id, rec)
                    counts["source_records_upserted"] += 1

                    # Replace findings for this (job_id, task_key) idempotently
                    await session.execute(
                        delete(DatabricksSourceFindingModel).where(
                            DatabricksSourceFindingModel.tenant_id == tenant_id,
                            DatabricksSourceFindingModel.connection_id == connection_id,
                            DatabricksSourceFindingModel.workspace_id == rec.workspace_id,
                            DatabricksSourceFindingModel.job_id == rec.job_id,
                            DatabricksSourceFindingModel.task_key == rec.task_key,
                        )
                    )
                    for f in rec.findings:
                        session.add(
                            DatabricksSourceFindingModel(
                                finding_id=f.finding_id,
                                tenant_id=tenant_id,
                                connection_id=connection_id,
                                workspace_id=rec.workspace_id,
                                job_id=f.job_id,
                                task_key=f.task_key,
                                source_object_id=f.source_object_id,
                                source_path=f.source_path,
                                source_hash=f.source_hash_or_revision,
                                language=f.language,
                                rule_id=f.rule_id,
                                finding_category=f.finding_category,
                                severity=f.severity.value,
                                source_location=f.source_location,
                                sanitized_evidence=f.sanitized_evidence,
                                observed_pattern=f.observed_pattern,
                                potential_impact=f.potential_impact,
                                proposed_improvement=f.proposed_improvement,
                                applicability_conditions=f.applicability_conditions,
                                confidence=f.confidence.value,
                                confidence_rationale=f.confidence_rationale,
                                missing_evidence=f.missing_evidence,
                                estimated_effort=f.estimated_implementation_effort,
                                validation_approach=f.validation_approach,
                                retrieved_at=f.retrieval_timestamp,
                            )
                        )
                        counts["findings_upserted"] += 1

                await self._upsert_checkpoint(
                    session=session,
                    tenant_id=tenant_id,
                    connection_id=connection_id,
                    workspace_id=response.workspace_id,
                    domain="source",
                    status=response.summary.job_level_source_status,
                    records_count=len(response.records),
                    observation_window="latest_task_refs",
                    notes=f"Analyzed {response.summary.analyzed_source_references} accessible sources; {response.summary.total_findings} findings.",
                )
        return counts

    async def _upsert_source_record(
        self,
        session: AsyncSession,
        tenant_id: str,
        connection_id: str,
        rec: SourceRecord,
    ) -> None:
        stmt = select(DatabricksSourceRecordModel).where(
            DatabricksSourceRecordModel.tenant_id == tenant_id,
            DatabricksSourceRecordModel.connection_id == connection_id,
            DatabricksSourceRecordModel.workspace_id == rec.workspace_id,
            DatabricksSourceRecordModel.job_id == rec.job_id,
            DatabricksSourceRecordModel.task_key == rec.task_key,
        )
        existing = (await session.execute(stmt)).scalar_one_or_none()
        if existing is None:
            existing = DatabricksSourceRecordModel(
                tenant_id=tenant_id,
                connection_id=connection_id,
                workspace_id=rec.workspace_id,
                job_id=rec.job_id,
                task_key=rec.task_key,
                source_type=rec.source_type,
                accessibility_status=rec.accessibility_status.value,
                association_evidence=rec.source_association_evidence,
            )
            session.add(existing)

        existing.source_type = rec.source_type
        existing.original_path = rec.original_path
        existing.normalized_path = rec.normalized_path
        existing.workspace_object_id = rec.workspace_object_id
        existing.source_language = rec.source_language
        existing.git_url = rec.git_repository_url
        existing.git_branch = rec.git_branch
        existing.git_commit_sha = rec.git_commit_sha
        existing.source_revision = rec.source_revision
        existing.sha256_hash = rec.sha256_content_hash
        existing.source_size_bytes = rec.source_size_bytes
        existing.last_modified_at = rec.last_modified_timestamp
        existing.retrieved_at = rec.retrieval_timestamp
        existing.accessibility_status = rec.accessibility_status.value
        existing.association_evidence = rec.source_association_evidence
        existing.historical_revision_available = rec.historical_revision_availability
        existing.is_standalone_sample = rec.is_standalone_validation_sample
        existing.analyzer_version = rec.analyzer_version
        existing.error_detail = rec.error_detail
        existing.complexity_metrics = rec.complexity_metrics.model_dump(mode="json")
        existing.dependencies = rec.dependencies.model_dump(mode="json")
        existing.finding_count = rec.finding_count

    async def load_persisted_source_intelligence(
        self,
        connection_id: str,
        workspace_id: str,
        workspace_url: str,
        tenant_id: str = "default",
    ) -> SourceIntelligenceResponse | None:
        """Load persisted Source Code Intelligence from PostgreSQL without triggering live API calls."""
        factory = get_session_factory()
        async with factory() as session:
            cp_stmt = select(DatabricksIngestionCheckpointModel).where(
                DatabricksIngestionCheckpointModel.tenant_id == tenant_id,
                DatabricksIngestionCheckpointModel.connection_id == connection_id,
                DatabricksIngestionCheckpointModel.workspace_id == workspace_id,
                DatabricksIngestionCheckpointModel.domain == "source",
            )
            cp = (await session.execute(cp_stmt)).scalar_one_or_none()
            if cp is None:
                return None

            rec_rows = (
                (
                    await session.execute(
                        select(DatabricksSourceRecordModel).where(
                            DatabricksSourceRecordModel.tenant_id == tenant_id,
                            DatabricksSourceRecordModel.connection_id == connection_id,
                            DatabricksSourceRecordModel.workspace_id == workspace_id,
                        )
                    )
                )
                .scalars()
                .all()
            )

            find_rows = (
                (
                    await session.execute(
                        select(DatabricksSourceFindingModel).where(
                            DatabricksSourceFindingModel.tenant_id == tenant_id,
                            DatabricksSourceFindingModel.connection_id == connection_id,
                            DatabricksSourceFindingModel.workspace_id == workspace_id,
                        )
                    )
                )
                .scalars()
                .all()
            )

            findings_by_task: dict[tuple[str, str], list[SourceFinding]] = {}
            for fr in find_rows:
                findings_by_task.setdefault((fr.job_id, fr.task_key), []).append(
                    SourceFinding(
                        finding_id=fr.finding_id,
                        workspace_id=fr.workspace_id,
                        job_id=fr.job_id,
                        task_key=fr.task_key,
                        source_object_id=fr.source_object_id,
                        source_path=fr.source_path,
                        source_hash_or_revision=fr.source_hash,
                        language=fr.language,
                        rule_id=fr.rule_id,
                        finding_category=fr.finding_category,
                        severity=SourceFindingSeverity(fr.severity),
                        source_location=fr.source_location,
                        sanitized_evidence=fr.sanitized_evidence,
                        observed_pattern=fr.observed_pattern,
                        potential_impact=fr.potential_impact,
                        proposed_improvement=fr.proposed_improvement,
                        applicability_conditions=fr.applicability_conditions,
                        confidence=SourceFindingConfidence(fr.confidence),
                        confidence_rationale=fr.confidence_rationale,
                        missing_evidence=fr.missing_evidence,
                        estimated_implementation_effort=fr.estimated_effort,
                        validation_approach=fr.validation_approach,
                        retrieval_timestamp=fr.retrieved_at,
                    )
                )

            job_name_rows = (
                await session.execute(
                    select(
                        DatabricksJobSnapshotModel.job_id, DatabricksJobSnapshotModel.job_name
                    ).where(
                        DatabricksJobSnapshotModel.tenant_id == tenant_id,
                        DatabricksJobSnapshotModel.connection_id == connection_id,
                        DatabricksJobSnapshotModel.workspace_id == workspace_id,
                    )
                )
            ).all()
            job_names = {r[0]: r[1] for r in job_name_rows}

            job_records: list[SourceRecord] = []
            standalone_sample: SourceRecord | None = None

            for rr in rec_rows:
                sr = SourceRecord(
                    tenant_id=rr.tenant_id,
                    connection_id=rr.connection_id,
                    workspace_id=rr.workspace_id,
                    job_id=rr.job_id,
                    job_name=job_names.get(rr.job_id),
                    task_key=rr.task_key,
                    source_type=rr.source_type,
                    original_path=rr.original_path,
                    normalized_path=rr.normalized_path,
                    workspace_object_id=rr.workspace_object_id,
                    source_language=rr.source_language,
                    git_repository_url=rr.git_url,
                    git_branch=rr.git_branch,
                    git_commit_sha=rr.git_commit_sha,
                    source_revision=rr.source_revision,
                    sha256_content_hash=rr.sha256_hash,
                    source_size_bytes=rr.source_size_bytes,
                    last_modified_timestamp=rr.last_modified_at,
                    retrieval_timestamp=rr.retrieved_at,
                    accessibility_status=SourceAccessStatus(rr.accessibility_status),
                    source_association_evidence=rr.association_evidence,
                    historical_revision_availability=rr.historical_revision_available,
                    is_standalone_validation_sample=rr.is_standalone_sample,
                    analyzer_version=rr.analyzer_version,
                    error_detail=rr.error_detail,
                    complexity_metrics=SourceComplexityMetrics(**(rr.complexity_metrics or {})),
                    dependencies=SourceDependencies(**(rr.dependencies or {})),
                    findings=findings_by_task.get((rr.job_id, rr.task_key), []),
                    finding_count=rr.finding_count,
                )
                if rr.is_standalone_sample:
                    standalone_sample = sr
                else:
                    job_records.append(sr)

            summary = build_source_summary(
                records=job_records,
                total_jobs=len(job_names) if job_names else len({r.job_id for r in job_records}),
                last_analysis=cp.last_refreshed_at,
            )
            return SourceIntelligenceResponse(
                connection_id=connection_id,
                workspace_id=workspace_id,
                workspace_url=workspace_url,
                data_source="persisted_postgresql",
                persistence_verified=True,
                retrieved_at=cp.last_refreshed_at,
                summary=summary,
                records=job_records,
                standalone_validation_sample=standalone_sample,
            )

    async def get_database_counts(
        self,
        connection_id: str,
        workspace_id: str,
        tenant_id: str = "default",
    ) -> dict[str, int]:
        """Return actual PostgreSQL row counts for D3 and D4 tables."""
        factory = get_session_factory()
        async with factory() as session:
            jobs = (
                await session.execute(
                    select(func.count(DatabricksJobSnapshotModel.id)).where(
                        DatabricksJobSnapshotModel.tenant_id == tenant_id,
                        DatabricksJobSnapshotModel.connection_id == connection_id,
                        DatabricksJobSnapshotModel.workspace_id == workspace_id,
                    )
                )
            ).scalar_one()
            tasks = (
                await session.execute(
                    select(func.count(DatabricksJobTaskModel.id)).where(
                        DatabricksJobTaskModel.tenant_id == tenant_id,
                        DatabricksJobTaskModel.connection_id == connection_id,
                        DatabricksJobTaskModel.workspace_id == workspace_id,
                    )
                )
            ).scalar_one()
            runs = (
                await session.execute(
                    select(func.count(DatabricksJobRunModel.id)).where(
                        DatabricksJobRunModel.tenant_id == tenant_id,
                        DatabricksJobRunModel.connection_id == connection_id,
                        DatabricksJobRunModel.workspace_id == workspace_id,
                    )
                )
            ).scalar_one()
            sources = (
                await session.execute(
                    select(func.count(DatabricksSourceRecordModel.id)).where(
                        DatabricksSourceRecordModel.tenant_id == tenant_id,
                        DatabricksSourceRecordModel.connection_id == connection_id,
                        DatabricksSourceRecordModel.workspace_id == workspace_id,
                    )
                )
            ).scalar_one()
            findings = (
                await session.execute(
                    select(func.count(DatabricksSourceFindingModel.id)).where(
                        DatabricksSourceFindingModel.tenant_id == tenant_id,
                        DatabricksSourceFindingModel.connection_id == connection_id,
                        DatabricksSourceFindingModel.workspace_id == workspace_id,
                    )
                )
            ).scalar_one()
            return {
                "job_snapshots": int(jobs),
                "job_tasks": int(tasks),
                "job_runs": int(runs),
                "source_records": int(sources),
                "source_findings": int(findings),
            }


def build_source_summary(
    records: list[SourceRecord],
    total_jobs: int,
    last_analysis: datetime | None,
) -> SourceIntelligenceSummary:
    """Compute denominator-transparent Source Intelligence coverage summary."""
    total_tasks = len(records)
    discovered = sum(1 for r in records if r.original_path or r.git_repository_url)
    accessible = sum(
        1 for r in records if r.accessibility_status == SourceAccessStatus.SOURCE_ACCESSIBLE
    )
    restricted = sum(
        1 for r in records if r.accessibility_status == SourceAccessStatus.SOURCE_RESTRICTED
    )
    not_found = sum(
        1 for r in records if r.accessibility_status == SourceAccessStatus.SOURCE_NOT_FOUND
    )
    unsupported = sum(
        1 for r in records if r.accessibility_status == SourceAccessStatus.SOURCE_TYPE_UNSUPPORTED
    )
    unavailable = sum(
        1
        for r in records
        if r.accessibility_status
        in (
            SourceAccessStatus.SOURCE_UNAVAILABLE,
            SourceAccessStatus.RETRIEVAL_FAILED,
            SourceAccessStatus.AUTHENTICATION_REQUIRED,
            SourceAccessStatus.SOURCE_TOO_LARGE,
        )
    )
    analyzed = sum(
        1
        for r in records
        if r.accessibility_status == SourceAccessStatus.SOURCE_ACCESSIBLE
        and r.complexity_metrics.static_analysis_coverage != "not_analyzed"
    )
    total_findings = sum(r.finding_count for r in records)
    denom = total_tasks if total_tasks > 0 else 0
    cov_pct = round((analyzed / denom) * 100.0, 1) if denom > 0 else 0.0

    by_lang: dict[str, int] = {}
    for r in records:
        if r.accessibility_status == SourceAccessStatus.SOURCE_ACCESSIBLE and r.source_language:
            by_lang[r.source_language] = by_lang.get(r.source_language, 0) + 1

    if analyzed == 0:
        job_status = "BLOCKED"
    elif analyzed < denom:
        job_status = "PARTIAL"
    else:
        job_status = "COMPLETE"

    return SourceIntelligenceSummary(
        total_jobs=total_jobs,
        total_tasks=total_tasks,
        discovered_source_references=discovered,
        accessible_source_references=accessible,
        restricted_source_references=restricted,
        not_found_source_references=not_found,
        unsupported_source_references=unsupported,
        unavailable_source_references=unavailable,
        analyzed_source_references=analyzed,
        total_findings=total_findings,
        source_coverage_percent=cov_pct,
        coverage_denominator=denom,
        coverage_by_language=by_lang,
        job_level_source_status=job_status,
        last_analysis_timestamp=last_analysis,
    )
