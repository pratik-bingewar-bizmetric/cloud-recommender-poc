"""Databricks Source Code Intelligence retrieval & orchestration service (Phase D4).

Security & Integrity Guarantees:
- Retrieves only source references genuinely associated with authorized Databricks jobs and tasks.
- Never infers source association from similar notebook names.
- Never executes, imports, or evaluates retrieved source code.
- Bounded concurrency, explicit size limits (2 MB), and no unrestricted workspace crawling.
- Explicit accessibility statuses distinguishing SOURCE_NOT_FOUND from SOURCE_RESTRICTED.
"""

import asyncio
import base64
import posixpath
from datetime import UTC, datetime
from typing import Any

import structlog
from databricks.sdk import WorkspaceClient
from databricks.sdk.service.workspace import ExportFormat

from cloud_recommender.core.config import Settings, reload_settings
from cloud_recommender.schemas.databricks_source import (
    SourceAccessStatus,
    SourceDependencies,
    SourceIntelligenceResponse,
    SourceRecord,
)
from cloud_recommender.services.databricks.auth import (
    DatabricksAuthService,
    classify_http_and_sdk_error,
)
from cloud_recommender.services.databricks.persistence_service import build_source_summary
from cloud_recommender.services.databricks.source_analyzer import (
    ANALYZER_VERSION,
    analyze_source_code,
    compute_sha256,
    redact_secrets,
)

logger = structlog.get_logger(__name__)

MAX_SOURCE_BYTES = 2 * 1024 * 1024  # 2 MB cap per source file
STANDALONE_VALIDATION_SAMPLE_PATH = "/Shared/Petro_Framework_dbx/nb_load_silver"


def normalize_workspace_path(raw_path: str | None) -> str | None:
    """Normalize a Databricks workspace path without losing original_path."""
    if not raw_path:
        return None
    cleaned = raw_path.strip().replace("\\", "/")
    norm = posixpath.normpath(cleaned)
    if not norm.startswith("/"):
        norm = "/" + norm
    return norm


def _to_dt(ts_millis: int | None) -> datetime | None:
    if not ts_millis or ts_millis <= 0:
        return None
    return datetime.fromtimestamp(ts_millis / 1000.0, tz=UTC)


class DatabricksSourceIntelligenceService:
    """Retrieves, classifies, hashes, and statically analyzes job-associated Databricks sources."""

    def __init__(
        self,
        auth_service: DatabricksAuthService | None = None,
        settings: Settings | None = None,
    ) -> None:
        self.auth_service = auth_service or DatabricksAuthService(settings=settings)
        self.settings = settings or reload_settings()

    def _extract_task_source_spec(
        self,
        job_id: str,
        job_name: str,
        job_settings: Any,
        task_obj: Any,
    ) -> dict[str, Any]:
        """Extract exact task-level source reference and Git metadata without guessing."""
        t_key = getattr(task_obj, "task_key", "unknown_task")
        inner_task = task_obj
        is_for_each = False
        fe = getattr(task_obj, "for_each_task", None)
        if fe and getattr(fe, "task", None):
            inner_task = fe.task
            is_for_each = True

        git_src = getattr(job_settings, "git_source", None) if job_settings else None
        git_url = redact_secrets(getattr(git_src, "git_url", "") or "") or None if git_src else None
        git_branch = getattr(git_src, "git_branch", None) if git_src else None
        git_commit = getattr(git_src, "git_commit", None) if git_src else None

        nb = getattr(inner_task, "notebook_task", None)
        py = getattr(inner_task, "spark_python_task", None)
        sql_t = getattr(inner_task, "sql_task", None)
        whl = getattr(inner_task, "python_wheel_task", None)
        jar = getattr(inner_task, "spark_jar_task", None)
        pl = getattr(inner_task, "pipeline_task", None)
        run_job = getattr(inner_task, "run_job_task", None)
        dbt_t = getattr(inner_task, "dbt_task", None)

        libs = [
            str(lib.as_dict() if hasattr(lib, "as_dict") else lib)
            for lib in (getattr(inner_task, "libraries", []) or [])
        ]

        prefix = "for_each_task:" if is_for_each else ""
        if nb:
            src_enum = getattr(nb, "source", None)
            src_origin = (
                src_enum.value if hasattr(src_enum, "value") else str(src_enum or "WORKSPACE")  # type: ignore[union-attr]
            )
            is_git = src_origin.upper() == "GIT"
            return {
                "job_id": job_id,
                "job_name": job_name,
                "task_key": t_key,
                "source_type": f"{prefix}{'git_notebook' if is_git else 'workspace_notebook'}",
                "original_path": getattr(nb, "notebook_path", None),
                "git_url": git_url,
                "git_branch": git_branch,
                "git_commit": git_commit,
                "retrievable": not is_git,
                "unsupported_reason": "Git-backed notebook requires Git provider integration."
                if is_git
                else None,
                "libraries": libs,
                "association_evidence": f"Task '{t_key}' in job '{job_id}' explicitly configures {prefix}notebook_task ({src_origin}).",
            }
        if py:
            src_enum = getattr(py, "source", None)
            src_origin = (
                src_enum.value if hasattr(src_enum, "value") else str(src_enum or "WORKSPACE")  # type: ignore[union-attr]
            )
            is_git = src_origin.upper() == "GIT"
            return {
                "job_id": job_id,
                "job_name": job_name,
                "task_key": t_key,
                "source_type": f"{prefix}{'git_python' if is_git else 'workspace_python'}",
                "original_path": getattr(py, "python_file", None),
                "git_url": git_url,
                "git_branch": git_branch,
                "git_commit": git_commit,
                "retrievable": not is_git,
                "unsupported_reason": "Git-backed Python file requires Git provider integration."
                if is_git
                else None,
                "libraries": libs,
                "association_evidence": f"Task '{t_key}' in job '{job_id}' explicitly configures {prefix}spark_python_task ({src_origin}).",
            }
        if sql_t:
            f_obj = getattr(sql_t, "file", None)
            q_obj = getattr(sql_t, "query", None)
            file_path = getattr(f_obj, "path", None) if f_obj else None
            query_id = getattr(q_obj, "query_id", None) if q_obj else None
            return {
                "job_id": job_id,
                "job_name": job_name,
                "task_key": t_key,
                "source_type": f"{prefix}sql_task",
                "original_path": file_path or (f"sql_query:{query_id}" if query_id else None),
                "git_url": git_url,
                "git_branch": git_branch,
                "git_commit": git_commit,
                "retrievable": bool(file_path and file_path.startswith("/")),
                "unsupported_reason": None
                if file_path
                else "Databricks SQL query ID reference; requires SQL Queries API retrieval.",
                "libraries": libs,
                "association_evidence": f"Task '{t_key}' in job '{job_id}' explicitly configures sql_task.",
            }
        if whl:
            pkg = getattr(whl, "package_name", None)
            return {
                "job_id": job_id,
                "job_name": job_name,
                "task_key": t_key,
                "source_type": "python_wheel_task",
                "original_path": pkg,
                "git_url": git_url,
                "git_branch": git_branch,
                "git_commit": git_commit,
                "retrievable": False,
                "unsupported_reason": f"Compiled Python wheel package ('{pkg}'); binary wheel inspection is unsupported in D4.",
                "libraries": libs,
                "association_evidence": f"Task '{t_key}' in job '{job_id}' explicitly configures python_wheel_task ('{pkg}').",
            }
        if jar:
            cls = getattr(jar, "main_class_name", None)
            return {
                "job_id": job_id,
                "job_name": job_name,
                "task_key": t_key,
                "source_type": "spark_jar_task",
                "original_path": cls,
                "git_url": git_url,
                "git_branch": git_branch,
                "git_commit": git_commit,
                "retrievable": False,
                "unsupported_reason": f"Compiled JAR task ('{cls}'); JVM bytecode decompilation is unsupported in D4.",
                "libraries": libs,
                "association_evidence": f"Task '{t_key}' in job '{job_id}' explicitly configures spark_jar_task ('{cls}').",
            }
        if pl:
            pid = getattr(pl, "pipeline_id", None)
            return {
                "job_id": job_id,
                "job_name": job_name,
                "task_key": t_key,
                "source_type": "pipeline_task",
                "original_path": pid,
                "git_url": git_url,
                "git_branch": git_branch,
                "git_commit": git_commit,
                "retrievable": False,
                "unsupported_reason": f"Delta Live Tables pipeline reference ('{pid}'); requires DLT pipeline spec expansion.",
                "libraries": libs,
                "association_evidence": f"Task '{t_key}' in job '{job_id}' explicitly configures pipeline_task ('{pid}').",
            }
        if run_job:
            sub_jid = getattr(run_job, "job_id", None)
            return {
                "job_id": job_id,
                "job_name": job_name,
                "task_key": t_key,
                "source_type": "run_job_task",
                "original_path": f"job:{sub_jid}",
                "git_url": git_url,
                "git_branch": git_branch,
                "git_commit": git_commit,
                "retrievable": False,
                "unsupported_reason": f"Triggers child job '{sub_jid}'; inspect child job directly.",
                "libraries": libs,
                "association_evidence": f"Task '{t_key}' in job '{job_id}' triggers child job '{sub_jid}'.",
            }
        if dbt_t:
            return {
                "job_id": job_id,
                "job_name": job_name,
                "task_key": t_key,
                "source_type": "dbt_task",
                "original_path": None,
                "git_url": git_url,
                "git_branch": git_branch,
                "git_commit": git_commit,
                "retrievable": False,
                "unsupported_reason": "dbt project task; requires Git repository inspection.",
                "libraries": libs,
                "association_evidence": f"Task '{t_key}' in job '{job_id}' configures dbt_task.",
            }

        return {
            "job_id": job_id,
            "job_name": job_name,
            "task_key": t_key,
            "source_type": "unknown_task",
            "original_path": None,
            "git_url": git_url,
            "git_branch": git_branch,
            "git_commit": git_commit,
            "retrievable": False,
            "unsupported_reason": "Unsupported or unrecognized Databricks task type.",
            "libraries": libs,
            "association_evidence": f"Task '{t_key}' in job '{job_id}' has unsupported task configuration.",
        }

    def _retrieve_and_analyze_single(
        self,
        client: WorkspaceClient,
        connection_id: str,
        workspace_id: str,
        spec: dict[str, Any],
        is_standalone_sample: bool = False,
    ) -> SourceRecord:
        """Retrieve metadata/content via Workspace APIs and run deterministic static analysis."""
        now = datetime.now(UTC)
        orig_path = spec.get("original_path")
        norm_path = (
            normalize_workspace_path(orig_path)
            if orig_path and orig_path.startswith("/")
            else orig_path
        )

        if not spec.get("retrievable"):
            deps = SourceDependencies(configured_libraries=spec.get("libraries", []))
            return SourceRecord(
                connection_id=connection_id,
                workspace_id=workspace_id,
                job_id=spec["job_id"],
                job_name=spec.get("job_name"),
                task_key=spec["task_key"],
                source_type=spec["source_type"],
                original_path=orig_path,
                normalized_path=norm_path,
                git_repository_url=spec.get("git_url"),
                git_branch=spec.get("git_branch"),
                git_commit_sha=spec.get("git_commit"),
                retrieval_timestamp=now,
                accessibility_status=SourceAccessStatus.SOURCE_TYPE_UNSUPPORTED,
                source_association_evidence=spec["association_evidence"],
                historical_revision_availability=False,
                is_standalone_validation_sample=is_standalone_sample,
                analyzer_version=ANALYZER_VERSION,
                error_detail=spec.get("unsupported_reason"),
                dependencies=deps,
            )

        assert norm_path is not None
        # Step 1: Workspace Get Status
        try:
            st = client.workspace.get_status(norm_path)
        except Exception as exc:
            kind, http_status, error_code = classify_http_and_sdk_error(exc)
            scrubbed = DatabricksAuthService.scrub_sensitive(str(exc))
            err_lower = scrubbed.lower()
            exc_name = type(exc).__name__.lower()
            if (
                "does not exist" in err_lower
                or "doesn't exist" in err_lower
                or "resource_does_not_exist" in err_lower
                or "resourcedoesnotexist" in exc_name
                or http_status == 404
            ):
                status = SourceAccessStatus.SOURCE_NOT_FOUND
            elif kind == "permission_denied" or http_status == 403:
                status = SourceAccessStatus.SOURCE_RESTRICTED
            elif kind == "auth_failed" or http_status == 401:
                status = SourceAccessStatus.AUTHENTICATION_REQUIRED
            else:
                status = SourceAccessStatus.RETRIEVAL_FAILED

            return SourceRecord(
                connection_id=connection_id,
                workspace_id=workspace_id,
                job_id=spec["job_id"],
                job_name=spec.get("job_name"),
                task_key=spec["task_key"],
                source_type=spec["source_type"],
                original_path=orig_path,
                normalized_path=norm_path,
                git_repository_url=spec.get("git_url"),
                git_branch=spec.get("git_branch"),
                git_commit_sha=spec.get("git_commit"),
                retrieval_timestamp=now,
                accessibility_status=status,
                source_association_evidence=spec["association_evidence"],
                historical_revision_availability=False,
                is_standalone_validation_sample=is_standalone_sample,
                analyzer_version=ANALYZER_VERSION,
                error_detail=scrubbed,
                dependencies=SourceDependencies(configured_libraries=spec.get("libraries", [])),
            )

        obj_id = str(getattr(st, "object_id", "")) or None
        lang_obj = getattr(st, "language", None)
        lang_str = (
            lang_obj.value if hasattr(lang_obj, "value") else str(lang_obj or "PYTHON")  # type: ignore[union-attr]
        ).lower()
        size_bytes = getattr(st, "size", None)
        modified_at = _to_dt(getattr(st, "modified_at", None))

        if isinstance(size_bytes, int) and size_bytes > MAX_SOURCE_BYTES:
            return SourceRecord(
                connection_id=connection_id,
                workspace_id=workspace_id,
                job_id=spec["job_id"],
                job_name=spec.get("job_name"),
                task_key=spec["task_key"],
                source_type=spec["source_type"],
                original_path=orig_path,
                normalized_path=norm_path,
                workspace_object_id=obj_id,
                source_language=lang_str,
                source_size_bytes=size_bytes,
                last_modified_timestamp=modified_at,
                retrieval_timestamp=now,
                accessibility_status=SourceAccessStatus.SOURCE_TOO_LARGE,
                source_association_evidence=spec["association_evidence"],
                historical_revision_availability=False,
                is_standalone_validation_sample=is_standalone_sample,
                analyzer_version=ANALYZER_VERSION,
                error_detail=f"Source size ({size_bytes} bytes) exceeds {MAX_SOURCE_BYTES} byte static analysis limit.",
            )

        # Step 2: Workspace Export with SOURCE format
        try:
            exp = client.workspace.export(norm_path, format=ExportFormat.SOURCE)
            raw_bytes = base64.b64decode(exp.content or "")
            if len(raw_bytes) > MAX_SOURCE_BYTES:
                return SourceRecord(
                    connection_id=connection_id,
                    workspace_id=workspace_id,
                    job_id=spec["job_id"],
                    job_name=spec.get("job_name"),
                    task_key=spec["task_key"],
                    source_type=spec["source_type"],
                    original_path=orig_path,
                    normalized_path=norm_path,
                    workspace_object_id=obj_id,
                    source_language=lang_str,
                    source_size_bytes=len(raw_bytes),
                    last_modified_timestamp=modified_at,
                    retrieval_timestamp=now,
                    accessibility_status=SourceAccessStatus.SOURCE_TOO_LARGE,
                    source_association_evidence=spec["association_evidence"],
                    historical_revision_availability=False,
                    is_standalone_validation_sample=is_standalone_sample,
                    analyzer_version=ANALYZER_VERSION,
                    error_detail=f"Exported source ({len(raw_bytes)} bytes) exceeds {MAX_SOURCE_BYTES} byte limit.",
                )
            source_text = raw_bytes.decode("utf-8", errors="replace")
        except Exception as exc:
            kind, http_status, _ = classify_http_and_sdk_error(exc)
            scrubbed = DatabricksAuthService.scrub_sensitive(str(exc))
            status = (
                SourceAccessStatus.SOURCE_RESTRICTED
                if kind == "permission_denied" or http_status == 403
                else SourceAccessStatus.RETRIEVAL_FAILED
            )
            return SourceRecord(
                connection_id=connection_id,
                workspace_id=workspace_id,
                job_id=spec["job_id"],
                job_name=spec.get("job_name"),
                task_key=spec["task_key"],
                source_type=spec["source_type"],
                original_path=orig_path,
                normalized_path=norm_path,
                workspace_object_id=obj_id,
                source_language=lang_str,
                last_modified_timestamp=modified_at,
                retrieval_timestamp=now,
                accessibility_status=status,
                source_association_evidence=spec["association_evidence"],
                historical_revision_availability=False,
                is_standalone_validation_sample=is_standalone_sample,
                analyzer_version=ANALYZER_VERSION,
                error_detail=scrubbed,
            )

        sha256_digest = compute_sha256(source_text)
        metrics, deps, findings = analyze_source_code(
            raw_source=source_text,
            language_hint=lang_str,
            workspace_id=workspace_id,
            job_id=spec["job_id"],
            task_key=spec["task_key"],
            source_object_id=obj_id,
            source_path=norm_path,
            source_hash=sha256_digest,
        )
        deps.configured_libraries = spec.get("libraries", [])

        return SourceRecord(
            connection_id=connection_id,
            workspace_id=workspace_id,
            job_id=spec["job_id"],
            job_name=spec.get("job_name"),
            task_key=spec["task_key"],
            source_type=spec["source_type"],
            original_path=orig_path,
            normalized_path=norm_path,
            workspace_object_id=obj_id,
            source_language=lang_str,
            git_repository_url=spec.get("git_url"),
            git_branch=spec.get("git_branch"),
            git_commit_sha=spec.get("git_commit"),
            source_revision=sha256_digest[:12],
            sha256_content_hash=sha256_digest,
            source_size_bytes=len(raw_bytes),
            last_modified_timestamp=modified_at,
            retrieval_timestamp=now,
            accessibility_status=SourceAccessStatus.SOURCE_ACCESSIBLE,
            source_association_evidence=spec["association_evidence"],
            historical_revision_availability=False,
            is_standalone_validation_sample=is_standalone_sample,
            analyzer_version=ANALYZER_VERSION,
            complexity_metrics=metrics,
            dependencies=deps,
            findings=findings,
            finding_count=len(findings),
        )

    async def discover_and_analyze_workspace_sources(
        self,
        connection_id: str,
        host: str,
        cloud: str,
        profile: str | None,
        workspace_id: str,
        include_standalone_sample: bool = True,
    ) -> SourceIntelligenceResponse:
        """Discover all job-associated sources, retrieve authorized code, and run static analysis."""
        client = self.auth_service.create_workspace_client(
            host=host,
            cloud=cloud,
            profile=profile,
        )
        now = datetime.now(UTC)
        raw_jobs = await asyncio.to_thread(lambda: list(client.jobs.list(expand_tasks=True)))

        specs: list[dict[str, Any]] = []
        for rj in raw_jobs:
            jid = str(getattr(rj, "job_id", ""))
            if not jid:
                continue
            j_settings = getattr(rj, "settings", None)
            j_name = getattr(j_settings, "name", f"Job {jid}") if j_settings else f"Job {jid}"
            for t in (getattr(j_settings, "tasks", []) or []) if j_settings else []:
                specs.append(self._extract_task_source_spec(jid, j_name, j_settings, t))

        sem = asyncio.Semaphore(5)

        async def _bounded_task(sp: dict[str, Any]) -> SourceRecord:
            async with sem:
                return await asyncio.to_thread(
                    self._retrieve_and_analyze_single,
                    client,
                    connection_id,
                    workspace_id,
                    sp,
                    False,
                )

        records = list(await asyncio.gather(*[_bounded_task(sp) for sp in specs]))

        standalone_sample: SourceRecord | None = None
        if include_standalone_sample:
            sample_spec = {
                "job_id": "__standalone_validation_sample__",
                "job_name": "Standalone Authorized Validation Sample (Unassociated)",
                "task_key": "nb_load_silver",
                "source_type": "workspace_notebook",
                "original_path": STANDALONE_VALIDATION_SAMPLE_PATH,
                "retrievable": True,
                "libraries": [],
                "association_evidence": "Explicitly labeled standalone authorized validation sample; NOT associated with any discovered job.",
            }
            standalone_sample = await asyncio.to_thread(
                self._retrieve_and_analyze_single,
                client,
                connection_id,
                workspace_id,
                sample_spec,
                True,
            )

        summary = build_source_summary(
            records=records,
            total_jobs=len(raw_jobs),
            last_analysis=now,
        )
        limitations: list[str] = []
        if summary.not_found_source_references > 0:
            limitations.append(
                f"{summary.not_found_source_references} task source reference(s) returned path-not-found / inaccessible to the current authenticated identity."
            )
        if summary.restricted_source_references > 0:
            limitations.append(
                f"{summary.restricted_source_references} task source reference(s) returned permission denied."
            )
        if summary.unsupported_source_references > 0:
            limitations.append(
                f"{summary.unsupported_source_references} task(s) use compiled/external artifact types (e.g. Python wheel) where workspace notebook export is not applicable."
            )

        return SourceIntelligenceResponse(
            connection_id=connection_id,
            workspace_id=workspace_id,
            workspace_url=host,
            data_source="live_api",
            persistence_verified=False,
            retrieved_at=now,
            summary=summary,
            records=records,
            standalone_validation_sample=standalone_sample,
            limitations=limitations,
        )
