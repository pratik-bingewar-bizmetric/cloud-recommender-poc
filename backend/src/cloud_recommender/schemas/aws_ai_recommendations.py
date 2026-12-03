"""Phase T1.3D: AWS AI token-optimization recommendation contracts.

Two distinct shapes:
* ``GroqNarrative*`` is what the LLM may return: narrative only, plus references to deterministic
  scenario ids and evidence ids. It carries no financial values.
* ``AwsAiRecommendation`` is the final, validated record: every financial value is copied by the
  backend from the deterministic engine, never from model output.
"""

from __future__ import annotations

from datetime import datetime
from decimal import Decimal
from typing import Literal

from pydantic import BaseModel, ConfigDict, Field

RecommendationCategory = Literal[
    "model_concentration",
    "model_routing",
    "input_context_reduction",
    "output_token_limits",
    "repeated_system_prompts",
    "cache_read_economics",
    "cache_write_economics",
    "batch_vs_online",
    "token_budget_governance",
    "cost_anomaly_detection",
    "unattributed_spend",
    "pricing_coverage_gap",
]
Priority = Literal["high", "medium", "low"]
Confidence = Literal["high", "medium", "low"]
GenerationSource = Literal["deterministic_engine_v1", "groq_structured_v1"]
RecommendationStatus = Literal["proposed", "stale"]


class GroqNarrativeItem(BaseModel):
    """LLM-authored narrative for one recommendation. Strict schema: no financial fields exist here."""

    model_config = ConfigDict(extra="forbid")

    scenario_ref: str | None = Field(
        description="Deterministic scenario id this narrative explains, or null."
    )
    category: RecommendationCategory
    title: str = Field(max_length=140)
    executive_summary: str = Field(max_length=600)
    priority: Priority
    observed_problem: str = Field(max_length=500)
    supporting_evidence_ids: list[str]
    affected_models: list[str]
    confidence: Confidence
    implementation_steps: list[str]
    business_impact: str = Field(max_length=400)
    technical_risks: list[str]
    validation_steps: list[str]
    rollback_guidance: str = Field(max_length=400)
    required_additional_evidence: list[str]


class GroqNarrativeSet(BaseModel):
    model_config = ConfigDict(extra="forbid")

    recommendations: list[GroqNarrativeItem]


class AwsAiRecommendation(BaseModel):
    recommendation_id: str
    provider: Literal["aws"] = "aws"
    category: RecommendationCategory
    title: str
    executive_summary: str
    priority: Priority
    observed_problem: str
    supporting_evidence_ids: list[str] = Field(default_factory=list)
    affected_models: list[str] = Field(default_factory=list)
    baseline_cost_usd: Decimal | None = None
    projected_cost_usd: Decimal | None = None
    estimated_savings_usd: Decimal | None = None
    estimated_savings_percent: Decimal | None = None
    assumptions: list[str] = Field(default_factory=list)
    confidence: Confidence
    implementation_steps: list[str] = Field(default_factory=list)
    business_impact: str = ""
    technical_risks: list[str] = Field(default_factory=list)
    validation_steps: list[str] = Field(default_factory=list)
    rollback_guidance: str = ""
    required_additional_evidence: list[str] = Field(default_factory=list)
    evidence_period: str
    generation_source: GenerationSource
    recommendation_status: RecommendationStatus = "proposed"
    is_hypothesis: bool = Field(
        default=False,
        description="True when the finding rests on aggregate billing only and must be validated with request-level evidence.",
    )
    scenario_ref: str | None = None


class GroqUsage(BaseModel):
    """Groq request usage, tracked separately from the customer's AWS Bedrock spend."""

    model: str
    prompt_tokens: int | None = None
    completion_tokens: int | None = None
    total_tokens: int | None = None
    latency_ms: int | None = None
    used_fallback_model: bool = False
    estimated_cost_usd: Decimal | None = None
    pricing_note: str = ""


class GroqReadiness(BaseModel):
    """Non-sensitive readiness for external recommendation generation (never contains the key)."""

    enabled: bool
    key_configured: bool
    model: str
    fallback_model: str
    ready: bool
    blocking_reasons: list[str] = Field(default_factory=list)
    generations_remaining_this_hour: int | None = None


class AwsAiRecommendationSet(BaseModel):
    set_id: str
    connection_id: str
    evidence_period_start: datetime
    evidence_period_end: datetime
    evidence_fingerprint: str
    generation_source: GenerationSource
    provider: str
    model: str
    prompt_version: str
    schema_version: str
    status: RecommendationStatus
    created_at: datetime
    recommendations: list[AwsAiRecommendation]
    rejected_recommendation_count: int = 0
    rejection_reasons: list[str] = Field(default_factory=list)
    financial_assumptions: list[str] = Field(default_factory=list)
    calculation_provenance: str = ""
    usage: GroqUsage | None = None


class AwsAiRecommendationsResponse(BaseModel):
    connection_id: str
    evidence_period_label: str
    evidence_fingerprint: str | None = None
    deterministic: AwsAiRecommendationSet | None = None
    groq: AwsAiRecommendationSet | None = None
    groq_stale: bool = False
    groq_readiness: GroqReadiness
    status_message: str


class AwsAiRecommendationGenerateRequest(BaseModel):
    connection_id: str
    date_range: str = "auto"
    start_date: str | None = None
    end_date: str | None = None
    approved: bool = Field(
        default=False,
        description="Explicit authorization to send sanitized aggregate evidence to the external Groq API.",
    )
    force: bool = Field(
        default=False, description="Regenerate even if a cached set exists for this evidence."
    )
    single_attempt: bool = Field(
        default=False,
        description="One provider attempt only: no retry and no fallback model.",
    )
