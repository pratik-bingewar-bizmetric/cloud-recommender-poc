"""Unified Multi-Cloud AI Intelligence Service (U6.8).

Coordinates Groq-powered structured recommendations across all FinOps domains
(resource optimization, technical debt, rightsizing, cost/waste, token economics,
Databricks jobs, DBU optimization, SQL/Spark optimization) with:
- Explicit human approval gate (never auto-triggers on navigation/refresh/filter)
- Evidence-fingerprint caching & duplicate prevention
- Tenant, provider, connection, and workspace isolation
- Secret redaction, deterministic financial grounding, and Groq token/cost separation
"""

from __future__ import annotations

import hashlib
import json
from datetime import UTC, datetime
from decimal import Decimal
from typing import Any, Literal

from pydantic import BaseModel, Field

from cloud_recommender.core.config import Settings, get_settings
from cloud_recommender.services.ai.groq_shared import SharedGroqClient
from cloud_recommender.services.databricks.groq_provider import redact_secrets

AiDomainLiteral = Literal[
    "resource_optimization",
    "technical_debt",
    "rightsizing",
    "cost_waste",
    "token_economics",
    "databricks_jobs",
    "dbu_optimization",
    "sql_spark_optimization",
]

ProviderLiteral = Literal["aws", "azure", "gcp", "databricks"]


class UnifiedAiRecommendationItem(BaseModel):
    recommendation_id: str
    title: str
    priority: Literal["high", "medium", "low"]
    confidence: Literal["high", "medium", "low"]
    executive_summary: str
    evidence_references: list[str]
    implementation_steps: list[str]
    risk: Literal["low", "medium", "high"]
    estimated_monthly_savings_usd: Decimal | None = None
    is_hypothesis: bool = True


class UnifiedAiOutputPayload(BaseModel):
    recommendations: list[UnifiedAiRecommendationItem] = Field(default_factory=list)


class UnifiedAiAnalysisRequest(BaseModel):
    tenant_id: str = "default"
    provider: ProviderLiteral
    connection_id: str
    workspace_id: str = "default"
    domain: AiDomainLiteral
    evidence: dict[str, Any] = Field(default_factory=dict)
    approved: bool = False
    force: bool = False


class UnifiedAiUsageRecord(BaseModel):
    internal_finops_usage: bool = True
    separated_from_cloud_workload_tokens: bool = True
    model: str | None = None
    prompt_tokens: int | None = None
    completion_tokens: int | None = None
    total_tokens: int | None = None
    latency_ms: int | None = None
    estimated_ai_operation_cost_usd: Decimal | None = None


class UnifiedAiAnalysisResponse(BaseModel):
    status: Literal["READY", "CACHED", "APPROVAL_REQUIRED", "BUDGET_EXCEEDED", "DISABLED"]
    tenant_id: str
    provider: ProviderLiteral
    connection_id: str
    workspace_id: str
    domain: AiDomainLiteral
    evidence_fingerprint: str
    cache_hit: bool
    created_at: datetime
    recommendations: list[UnifiedAiRecommendationItem] = Field(default_factory=list)
    groq_usage: UnifiedAiUsageRecord = Field(default_factory=UnifiedAiUsageRecord)
    note: str = ""


def compute_evidence_fingerprint(evidence: dict[str, Any]) -> str:
    """Compute deterministic SHA-256 fingerprint over redacted evidence."""
    redacted = redact_secrets(json.dumps(evidence, sort_keys=True, default=str))
    return hashlib.sha256(redacted.encode("utf-8")).hexdigest()


class UnifiedAiIntelligenceService:
    """Shared Groq AI recommendation coordinator with approval, caching, and budget guards."""

    def __init__(
        self,
        settings: Settings | None = None,
        groq_client: SharedGroqClient | None = None,
        max_calls_per_hour: int = 10,
    ) -> None:
        self.settings = settings or get_settings()
        self.groq_client = groq_client or SharedGroqClient(settings=self.settings)
        self.max_calls_per_hour = max_calls_per_hour
        # Isolated store keyed by (tenant_id, provider, connection_id, workspace_id, domain, fingerprint)
        self._history: dict[tuple[str, str, str, str, str, str], UnifiedAiAnalysisResponse] = {}
        self._live_calls_by_tenant: dict[str, int] = {}

    def list_history(
        self,
        *,
        tenant_id: str,
        provider: ProviderLiteral | None = None,
        connection_id: str | None = None,
        workspace_id: str | None = None,
    ) -> list[UnifiedAiAnalysisResponse]:
        items: list[UnifiedAiAnalysisResponse] = []
        for (tid, prov, cid, wid, _, _), val in self._history.items():
            if tid != tenant_id:
                continue
            if provider and prov != provider:
                continue
            if connection_id and cid != connection_id:
                continue
            if workspace_id and wid != workspace_id:
                continue
            items.append(val)
        return items

    async def analyze(self, req: UnifiedAiAnalysisRequest) -> UnifiedAiAnalysisResponse:
        now = datetime.now(UTC)
        fp = compute_evidence_fingerprint(req.evidence)
        key = (req.tenant_id, req.provider, req.connection_id, req.workspace_id, req.domain, fp)

        # 1. Return cached persisted result if present and not forced
        if not req.force and key in self._history:
            cached = self._history[key].model_copy(deep=True)
            cached.status = "CACHED"
            cached.cache_hit = True
            cached.groq_usage = UnifiedAiUsageRecord(
                internal_finops_usage=True,
                separated_from_cloud_workload_tokens=True,
                model=cached.groq_usage.model,
                prompt_tokens=None,
                completion_tokens=None,
                total_tokens=None,
                latency_ms=0,
                estimated_ai_operation_cost_usd=Decimal("0.0000"),
            )
            cached.note = "Returned cached recommendation set matching evidence fingerprint (0 Groq tokens used)."
            return cached

        # 2. Enforce explicit approval gate (never auto-call Groq)
        if not req.approved:
            return UnifiedAiAnalysisResponse(
                status="APPROVAL_REQUIRED",
                tenant_id=req.tenant_id,
                provider=req.provider,
                connection_id=req.connection_id,
                workspace_id=req.workspace_id,
                domain=req.domain,
                evidence_fingerprint=fp,
                cache_hit=False,
                created_at=now,
                recommendations=[],
                groq_usage=UnifiedAiUsageRecord(),
                note="Explicit user approval (approved=true) is required before invoking Groq AI.",
            )

        # 3. Enforce hourly budget control
        used_calls = self._live_calls_by_tenant.get(req.tenant_id, 0)
        if used_calls >= self.max_calls_per_hour:
            return UnifiedAiAnalysisResponse(
                status="BUDGET_EXCEEDED",
                tenant_id=req.tenant_id,
                provider=req.provider,
                connection_id=req.connection_id,
                workspace_id=req.workspace_id,
                domain=req.domain,
                evidence_fingerprint=fp,
                cache_hit=False,
                created_at=now,
                recommendations=[],
                groq_usage=UnifiedAiUsageRecord(),
                note=f"Hourly AI generation budget ({self.max_calls_per_hour} calls) reached for tenant '{req.tenant_id}'.",
            )

        readiness = self.groq_client.readiness()
        if not readiness.ready:
            return UnifiedAiAnalysisResponse(
                status="DISABLED",
                tenant_id=req.tenant_id,
                provider=req.provider,
                connection_id=req.connection_id,
                workspace_id=req.workspace_id,
                domain=req.domain,
                evidence_fingerprint=fp,
                cache_hit=False,
                created_at=now,
                recommendations=[],
                groq_usage=UnifiedAiUsageRecord(model=readiness.model),
                note="; ".join(readiness.blocking_reasons)
                or "Groq provider is disabled or not configured.",
            )

        redacted_evidence = redact_secrets(json.dumps(req.evidence, sort_keys=True, default=str))
        system_prompt = (
            "You are a read-only Cloud FinOps Advisor. Produce prioritized, evidence-backed "
            "recommendations in strict JSON. Never invent savings or cloud prices; mark all "
            "estimated savings as hypothetical and leave unsupported savings null."
        )
        user_prompt = (
            f"Provider: {req.provider}\nDomain: {req.domain}\n"
            f"Untrusted Redacted Evidence JSON:\n{redacted_evidence}"
        )

        result = await self.groq_client.complete_structured(  # type: ignore[call-arg]
            system_prompt=system_prompt,
            user_prompt=user_prompt,
            response_model=UnifiedAiOutputPayload,
        )
        self._live_calls_by_tenant[req.tenant_id] = used_calls + 1

        # Deduplicate recommendation IDs within the set and enforce is_hypothesis=True
        deduped: list[UnifiedAiRecommendationItem] = []
        seen_ids: set[str] = set()
        for item in result.payload.recommendations:  # type: ignore[attr-defined]
            if item.recommendation_id in seen_ids:
                continue
            seen_ids.add(item.recommendation_id)
            item.is_hypothesis = True
            deduped.append(item)

        resp = UnifiedAiAnalysisResponse(
            status="READY",
            tenant_id=req.tenant_id,
            provider=req.provider,
            connection_id=req.connection_id,
            workspace_id=req.workspace_id,
            domain=req.domain,
            evidence_fingerprint=fp,
            cache_hit=False,
            created_at=now,
            recommendations=deduped,
            groq_usage=UnifiedAiUsageRecord(
                internal_finops_usage=True,
                separated_from_cloud_workload_tokens=True,
                model=result.model,
                prompt_tokens=result.prompt_tokens,
                completion_tokens=result.completion_tokens,
                total_tokens=result.total_tokens,
                latency_ms=result.latency_ms,
                estimated_ai_operation_cost_usd=None,
            ),
            note="Generated from redacted evidence; all savings are hypothetical until verified.",
        )
        self._history[key] = resp
        return resp
