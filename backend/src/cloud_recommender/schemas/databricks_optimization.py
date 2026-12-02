"""Pydantic schemas for Phase D6 Databricks Optimization, Complexity Scoring & Groq AI Enrichment."""

from __future__ import annotations

from datetime import datetime
from typing import Literal

from pydantic import BaseModel, ConfigDict, Field

ComplexityLevel = Literal["Small", "Medium", "Large", "Insufficient evidence"]
RecommendationCategory = Literal[
    "cost_optimization",
    "compute_rightsizing",
    "serverless_evaluation",
    "reliability",
    "code_quality",
    "observability",
    "governance",
]
RecommendationPriority = Literal["Critical", "High", "Medium", "Low"]
RecommendationEffort = Literal["Low", "Medium", "High"]
RecommendationSourceType = Literal["deterministic", "ai_enriched"]
AnalysisMode = Literal["deterministic_only", "metadata_only", "source_assisted"]


class ComplexityDimensionScore(BaseModel):
    """Single dimension contributing to a job's complexity assessment."""

    model_config = ConfigDict(extra="forbid")

    dimension: str
    score: int | None = None
    max_score: int
    available: bool
    basis: str


class JobComplexityAssessment(BaseModel):
    """Versioned, evidence-grounded complexity assessment for a Databricks job."""

    model_config = ConfigDict(extra="forbid")

    job_id: str
    job_name: str
    complexity_level: ComplexityLevel
    total_score: int | None = None
    max_possible_score: int
    scoring_version: str
    is_preliminary: bool
    preliminary_reason: str | None = None
    evidence_completeness: float = Field(ge=0.0, le=1.0)
    dimensions: list[ComplexityDimensionScore] = Field(default_factory=list)
    missing_signals: list[str] = Field(default_factory=list)
    assessed_at: datetime


class EvidenceReference(BaseModel):
    """Traceable reference back to persisted D3/D4/D5 evidence."""

    model_config = ConfigDict(extra="forbid")

    source_layer: Literal["D3", "D4", "D5"]
    entity_type: str
    entity_id: str
    summary: str
    observed_at: datetime | None = None


class CodeComparison(BaseModel):
    """Optional before/after code snippet when authorized source code is available."""

    model_config = ConfigDict(extra="forbid")

    file_path: str
    before_snippet: str
    after_snippet: str
    language: str = "python"
    is_redacted: bool = True
    source_hash: str | None = None


class OptimizationRecommendation(BaseModel):
    """Complete 6-section Databricks optimization recommendation."""

    model_config = ConfigDict(extra="forbid")

    # 1. Executive Section
    recommendation_id: str
    rule_id: str
    title: str
    category: RecommendationCategory
    priority: RecommendationPriority
    confidence_score: float = Field(ge=0.0, le=1.0)
    source_type: RecommendationSourceType
    job_id: str | None = None
    job_name: str | None = None
    complexity_level: ComplexityLevel | None = None

    # 2. Technical Evidence Section
    evidence_summary: str
    evidence_references: list[EvidenceReference] = Field(default_factory=list)
    affected_tasks: list[str] = Field(default_factory=list)
    affected_clusters: list[str] = Field(default_factory=list)
    affected_paths: list[str] = Field(default_factory=list)

    # 3. Proposed Optimization Section
    problem_statement: str
    proposed_change: str
    implementation_steps: list[str] = Field(default_factory=list)
    code_comparison: CodeComparison | None = None

    # 4. Impact Section (null when cost/runtime data is unavailable)
    estimated_monthly_savings_usd: float | None = None
    savings_basis: str
    estimated_runtime_change: str | None = None
    assumptions: list[str] = Field(default_factory=list)
    risks_and_tradeoffs: list[str] = Field(default_factory=list)

    # 5. Delivery Section
    implementation_effort: RecommendationEffort
    requires_human_approval: bool = True
    validation_steps: list[str] = Field(default_factory=list)
    rollback_plan: str

    # 6. AI Provenance Section
    analysis_mode: AnalysisMode
    provider: str | None = None
    model: str | None = None
    prompt_version: str | None = None
    rule_version: str
    evidence_version: str
    cache_key: str
    cache_hit: bool = False
    generated_at: datetime


class GroqStructuredEnrichmentItem(BaseModel):
    """Strict schema for a single Groq-enriched recommendation item."""

    model_config = ConfigDict(extra="forbid")

    recommendation_id: str
    job_id: str | None = None
    executive_summary: str
    proposed_change_refinement: str
    implementation_steps: list[str]
    risks_and_tradeoffs: list[str]
    validation_steps: list[str]
    rollback_plan: str
    confidence_score: float = Field(ge=0.0, le=1.0)
    estimated_monthly_savings_usd: float | None = None
    estimated_runtime_change: str | None = None
    after_snippet: str | None = None


class GroqStructuredEnrichmentPayload(BaseModel):
    """Strict root JSON Schema payload returned by Groq structured output."""

    model_config = ConfigDict(extra="forbid")

    analysis_summary: str
    enrichments: list[GroqStructuredEnrichmentItem]


class GroqReadinessStatus(BaseModel):
    """Backend readiness and governance state for Groq LLM enrichment."""

    model_config = ConfigDict(extra="forbid")

    provider: str
    configured: bool
    llm_enabled: bool
    source_ai_enabled: bool
    model: str
    base_url: str
    reasoning_effort: str
    allowed_models: list[str]
    live_inference_ready: bool
    blocking_reasons: list[str] = Field(default_factory=list)


class AiInvocationRecord(BaseModel):
    """Audit record for a Databricks AI enrichment invocation."""

    model_config = ConfigDict(extra="forbid")

    invocation_id: str
    provider: str
    model: str
    analysis_mode: AnalysisMode
    prompt_version: str
    cache_key: str
    cache_hit: bool
    status: Literal["succeeded", "cached", "blocked", "failed", "rejected_validation"]
    prompt_tokens: int | None = None
    completion_tokens: int | None = None
    total_tokens: int | None = None
    latency_ms: int | None = None
    error_message: str | None = None
    created_at: datetime


class GenerateOptimizationRequest(BaseModel):
    """Request body to generate deterministic recommendations from persisted D3-D5 evidence."""

    model_config = ConfigDict(extra="forbid")

    force_regenerate: bool = False


class EnrichOptimizationRequest(BaseModel):
    """Approval-gated request body to invoke Groq AI enrichment."""

    model_config = ConfigDict(extra="forbid")

    analysis_mode: Literal["metadata_only", "source_assisted"] = "metadata_only"
    model: str | None = None
    human_approved: bool = False
    approval_note: str | None = None
    job_ids: list[str] | None = None
    source_hashes: dict[str, str] | None = None


class OptimizationSummaryMetrics(BaseModel):
    """Executive KPI summary for the AI Optimization workspace view."""

    model_config = ConfigDict(extra="forbid")

    total_recommendations: int
    deterministic_count: int
    ai_enriched_count: int
    critical_or_high_count: int
    jobs_assessed: int
    complexity_distribution: dict[str, int]
    standalone_samples_excluded: int
    estimated_monthly_savings_usd: float | None = None
    savings_availability_note: str


class OptimizationAnalysisResponse(BaseModel):
    """Persisted D6 optimization response for a Databricks workspace connection."""

    model_config = ConfigDict(extra="forbid")

    connection_id: str
    workspace_id: str
    workspace_name: str
    cloud: str
    analysis_status: Literal["ready", "not_generated", "partial_evidence"]
    rule_version: str
    scoring_version: str
    evidence_version: str
    groq_readiness: GroqReadinessStatus
    summary: OptimizationSummaryMetrics
    complexity_assessments: list[JobComplexityAssessment] = Field(default_factory=list)
    recommendations: list[OptimizationRecommendation] = Field(default_factory=list)
    recent_invocations: list[AiInvocationRecord] = Field(default_factory=list)
    generated_at: datetime | None = None
    data_source: Literal["persisted", "generated_now", "ai_enriched_now"] = "persisted"
    limitations: list[str] = Field(default_factory=list)


RoadmapPhaseId = Literal[
    "phase_1_quick_wins",
    "phase_2_compute_reliability",
    "phase_3_code_modernization",
    "immediate_improvements",
    "medium_effort_improvements",
    "strategic_improvements",
    "access_dependent_investigations",
]


class OptimizeJobRequest(BaseModel):
    """Single-job optimization orchestration request."""

    model_config = ConfigDict(extra="forbid")

    use_ai: bool = True
    human_approved: bool = False
    approval_note: str | None = None
    force_refresh: bool = False


class RoadmapItem(BaseModel):
    """Single prioritized recommendation item in the Phase D7 implementation roadmap."""

    model_config = ConfigDict(extra="forbid")

    recommendation_id: str
    rule_id: str
    title: str
    job_id: str | None = None
    job_name: str | None = None
    category: RecommendationCategory
    priority: RecommendationPriority
    implementation_effort: RecommendationEffort
    complexity_level: ComplexityLevel | None = None
    roi_rank_score: float = Field(ge=0.0)
    estimated_monthly_savings_usd: float | None = None
    savings_methodology: str
    assumptions: list[str] = Field(default_factory=list)
    requires_human_approval: bool = True
    validation_steps: list[str] = Field(default_factory=list)


class RoadmapPhase(BaseModel):
    """Phased implementation wave grouping optimization items by effort and ROI."""

    model_config = ConfigDict(extra="forbid")

    phase_id: RoadmapPhaseId
    phase_name: str
    target_window: str
    description: str
    item_count: int
    estimated_monthly_savings_usd: float | None = None
    items: list[RoadmapItem] = Field(default_factory=list)


class FinancialBenefitsSummary(BaseModel):
    """Phase D7 financial benefits summary with strict non-fabrication guarantees."""

    model_config = ConfigDict(extra="forbid")

    billing_telemetry_available: bool
    pricing_telemetry_available: bool
    total_estimated_monthly_savings_usd: float | None = None
    total_estimated_annual_savings_usd: float | None = None
    non_fabrication_notice: str
    methodology: str
    assumptions: list[str] = Field(default_factory=list)


class OptimizationRoadmapResponse(BaseModel):
    """Phase D7 Financial Benefits & Phased Optimization Roadmap response."""

    model_config = ConfigDict(extra="forbid")

    connection_id: str
    workspace_id: str
    workspace_name: str
    cloud: str
    roadmap_version: str = "d7-roadmap-v1"
    analysis_status: Literal["ready", "not_generated"]
    financial_benefits: FinancialBenefitsSummary
    phases: list[RoadmapPhase] = Field(default_factory=list)
    total_items: int
    generated_at: datetime | None = None
    data_source: Literal["persisted", "computed_from_persisted"] = "computed_from_persisted"

