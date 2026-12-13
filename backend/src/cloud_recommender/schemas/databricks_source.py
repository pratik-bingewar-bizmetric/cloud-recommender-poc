"""Pydantic domain schemas for Databricks Source Code Intelligence (Phase D4)."""

from datetime import datetime
from enum import StrEnum

from pydantic import BaseModel, Field


class SourceAccessStatus(StrEnum):
    """Explicit accessibility classification for Databricks source artifacts."""

    SOURCE_ACCESSIBLE = "SOURCE_ACCESSIBLE"
    SOURCE_RESTRICTED = "SOURCE_RESTRICTED"
    SOURCE_NOT_FOUND = "SOURCE_NOT_FOUND"
    SOURCE_UNAVAILABLE = "SOURCE_UNAVAILABLE"
    SOURCE_TYPE_UNSUPPORTED = "SOURCE_TYPE_UNSUPPORTED"
    SOURCE_TOO_LARGE = "SOURCE_TOO_LARGE"
    AUTHENTICATION_REQUIRED = "AUTHENTICATION_REQUIRED"
    RETRIEVAL_FAILED = "RETRIEVAL_FAILED"
    HISTORICAL_REVISION_UNAVAILABLE = "HISTORICAL_REVISION_UNAVAILABLE"


class SourceFindingSeverity(StrEnum):
    """Static analysis finding severity."""

    HIGH = "high"
    MEDIUM = "medium"
    LOW = "low"
    INFO = "info"


class SourceFindingConfidence(StrEnum):
    """Confidence level of a static analysis finding."""

    HIGH = "high"
    MEDIUM = "medium"
    LOW = "low"


class SourceDependencies(BaseModel):
    """Static dependencies extracted without executing code or external calls."""

    notebook_references: list[str] = Field(default_factory=list)
    dbutils_notebook_runs: list[str] = Field(default_factory=list)
    python_imports: list[str] = Field(default_factory=list)
    sql_table_references: list[str] = Field(default_factory=list)
    read_write_paths: list[str] = Field(default_factory=list)
    external_service_references: list[str] = Field(default_factory=list)
    shared_utility_modules: list[str] = Field(default_factory=list)
    configured_libraries: list[str] = Field(default_factory=list)
    cross_task_dependencies: list[str] = Field(default_factory=list)
    unresolved_dynamic_references: list[str] = Field(default_factory=list)


class SourceComplexityMetrics(BaseModel):
    """Measurable static source characteristics for D6 complexity classification."""

    source_lines: int = 0
    executable_code_lines: int = 0
    notebook_cell_count: int = 0
    function_count: int = 0
    class_count: int = 0
    conditional_branches: int = 0
    loop_count: int = 0
    nested_loop_depth: int = 0
    import_dependencies: int = 0
    spark_transformation_count: int = 0
    spark_action_count: int = 0
    sql_statement_count: int = 0
    join_count: int = 0
    udf_usage_count: int = 0
    external_dependencies_count: int = 0
    static_analysis_coverage: str = "not_analyzed"


class SourceFinding(BaseModel):
    """Static analysis finding contract with full evidence and confidence rationale."""

    finding_id: str
    workspace_id: str
    job_id: str
    task_key: str
    source_object_id: str | None = None
    source_path: str | None = None
    source_hash_or_revision: str | None = None
    language: str
    rule_id: str
    finding_category: str
    severity: SourceFindingSeverity
    source_location: str
    sanitized_evidence: str
    observed_pattern: str
    potential_impact: str
    proposed_improvement: str
    applicability_conditions: str
    confidence: SourceFindingConfidence
    confidence_rationale: str
    missing_evidence: str | None = None
    estimated_implementation_effort: str | None = None
    validation_approach: str
    retrieval_timestamp: datetime


class SourceRecord(BaseModel):
    """Full provenance, accessibility, complexity, and dependency record for a task source."""

    tenant_id: str = "default"
    connection_id: str
    workspace_id: str
    job_id: str
    job_name: str | None = None
    task_key: str
    source_type: str
    original_path: str | None = None
    normalized_path: str | None = None
    workspace_object_id: str | None = None
    source_language: str | None = None
    git_repository_url: str | None = None
    git_branch: str | None = None
    git_commit_sha: str | None = None
    source_revision: str | None = None
    sha256_content_hash: str | None = None
    source_size_bytes: int | None = None
    last_modified_timestamp: datetime | None = None
    retrieval_timestamp: datetime
    accessibility_status: SourceAccessStatus
    source_association_evidence: str
    historical_revision_availability: bool = False
    is_standalone_validation_sample: bool = False
    analyzer_version: str = "d4-v1"
    error_detail: str | None = None
    complexity_metrics: SourceComplexityMetrics = Field(default_factory=SourceComplexityMetrics)
    dependencies: SourceDependencies = Field(default_factory=SourceDependencies)
    findings: list[SourceFinding] = Field(default_factory=list)
    finding_count: int = 0


class SourceIntelligenceSummary(BaseModel):
    """Coverage and inventory summary for Databricks Source Code Intelligence."""

    total_jobs: int = 0
    total_tasks: int = 0
    discovered_source_references: int = 0
    accessible_source_references: int = 0
    restricted_source_references: int = 0
    not_found_source_references: int = 0
    unsupported_source_references: int = 0
    unavailable_source_references: int = 0
    analyzed_source_references: int = 0
    total_findings: int = 0
    source_coverage_percent: float = 0.0
    coverage_denominator: int = 0
    coverage_by_language: dict[str, int] = Field(default_factory=dict)
    job_level_source_status: str = "PARTIAL"
    last_analysis_timestamp: datetime | None = None


class SourceIntelligenceResponse(BaseModel):
    """API response contract for workspace-level Source Code Intelligence."""

    connection_id: str
    workspace_id: str
    workspace_url: str
    data_source: str = "persisted_postgresql"
    persistence_verified: bool = False
    retrieved_at: datetime
    summary: SourceIntelligenceSummary
    records: list[SourceRecord] = Field(default_factory=list)
    standalone_validation_sample: SourceRecord | None = None
    limitations: list[str] = Field(default_factory=list)


class JobSourceDrilldownResponse(BaseModel):
    """Job- and task-specific Source Code Intelligence drill-down."""

    connection_id: str
    workspace_id: str
    job_id: str
    job_name: str | None = None
    retrieved_at: datetime
    records: list[SourceRecord] = Field(default_factory=list)
    total_findings: int = 0
