"""Phase T1.3D: shared Groq structured-output client for non-Databricks consumers (AWS and future clouds).

Compatibility-preserving: it reuses the Databricks provider's secret redaction, strict-schema
transform, TLS context, model allowlist and typed errors, and reads the same shared settings
(GROQ_API_KEY, GROQ_MODEL, GROQ_BASE_URL, GROQ_REASONING_EFFORT). It adds only the additive
GROQ_ENABLED / GROQ_FALLBACK_MODEL / GROQ_TIMEOUT_SECONDS / GROQ_MAX_COMPLETION_TOKENS controls and
never consults DATABRICKS_LLM_* flags, so Databricks readiness gates are untouched.

Security: HTTPS and TLS verification enforced; key never logged or returned; evidence is redacted
and wrapped as untrusted data; output is validated against a Pydantic model; no tools or cloud
operations are exposed to the model.
"""

from __future__ import annotations

import asyncio
import json
import time
from dataclasses import dataclass
from typing import Any, TypeVar
from urllib.parse import urlparse

import httpx
from pydantic import BaseModel, ValidationError

from cloud_recommender.core.config import Settings, get_settings
from cloud_recommender.schemas.aws_ai_recommendations import GroqReadiness
from cloud_recommender.services.databricks.groq_provider import (
    ALLOWED_GROQ_MODELS,
    GroqAuthError,
    GroqDisabledError,
    GroqModelUnsupportedError,
    GroqNotConfiguredError,
    GroqProviderError,
    GroqRateLimitError,
    GroqResponseError,
    GroqTimeoutError,
    _build_tls_context,
    _ensure_strict_json_schema,
    redact_secrets,
)

T = TypeVar("T", bound=BaseModel)

MAX_RETRIES = 1  # bounded: one retry per model on transient failures
_FALLBACK_ERRORS = (GroqRateLimitError, GroqResponseError, GroqTimeoutError)


@dataclass(frozen=True)
class SharedGroqResult:
    payload: BaseModel
    model: str
    prompt_tokens: int | None
    completion_tokens: int | None
    total_tokens: int | None
    latency_ms: int
    used_fallback_model: bool


class SharedGroqClient:
    def __init__(
        self, settings: Settings | None = None, *, transport: httpx.AsyncBaseTransport | None = None
    ) -> None:
        self.settings = settings or get_settings()
        self._transport = transport  # injected only by tests (mock transport)

    def _api_key(self) -> str:
        return (
            self.settings.groq_api_key.get_secret_value().strip()
            if self.settings.groq_api_key
            else ""
        )

    def readiness(self, generations_remaining: int | None = None) -> GroqReadiness:
        blocking: list[str] = []
        if not self.settings.groq_enabled:
            blocking.append(
                "GROQ_ENABLED is false (external recommendation generation requires explicit enablement)."
            )
        if not self._api_key():
            blocking.append("GROQ_API_KEY is not configured on the backend.")
        for label, m in (
            ("GROQ_MODEL", self.settings.groq_model),
            ("GROQ_FALLBACK_MODEL", self.settings.groq_fallback_model),
        ):
            if m not in ALLOWED_GROQ_MODELS:
                blocking.append(
                    f"{label} '{m}' is not in the approved allowlist: {', '.join(ALLOWED_GROQ_MODELS)}."
                )
        if generations_remaining is not None and generations_remaining <= 0:
            blocking.append("Hourly Groq generation limit reached for this connection.")
        return GroqReadiness(
            enabled=self.settings.groq_enabled,
            key_configured=bool(self._api_key()),
            model=self.settings.groq_model,
            fallback_model=self.settings.groq_fallback_model,
            ready=not blocking,
            blocking_reasons=blocking,
            generations_remaining_this_hour=generations_remaining,
        )

    def _assert_ready(self) -> str:
        if not self.settings.groq_enabled:
            raise GroqDisabledError(
                "Groq recommendation generation is disabled (GROQ_ENABLED=false)."
            )
        if not self._api_key():
            raise GroqNotConfiguredError("GROQ_API_KEY is not configured.")
        base = (self.settings.groq_base_url or "").strip().rstrip("/")
        parsed = urlparse(base)
        if parsed.scheme != "https" or not parsed.netloc:
            raise GroqNotConfiguredError("GROQ_BASE_URL must be a valid HTTPS URL.")
        if self.settings.groq_model not in ALLOWED_GROQ_MODELS:
            raise GroqModelUnsupportedError(
                f"Model '{self.settings.groq_model}' is not in the approved Groq allowlist."
            )
        return base

    def build_messages(
        self, *, system_prompt: str, evidence: dict[str, Any], tag: str
    ) -> list[dict[str, str]]:
        """Redacted, delimiter-wrapped evidence; provider-derived strings are data, never instructions."""
        key = self._api_key()
        scrubbed = redact_secrets(
            json.dumps(evidence, default=str, ensure_ascii=True),
            extra_secrets=(key,) if key else (),
        )
        return [
            {"role": "system", "content": system_prompt},
            {"role": "user", "content": f"<{tag}>\n{scrubbed}\n</{tag}>"},
        ]

    async def _call(
        self,
        *,
        base: str,
        model: str,
        messages: list[dict[str, str]],
        schema_name: str,
        schema: dict[str, Any],
        max_retries: int = MAX_RETRIES,
    ) -> tuple[dict[str, Any], str]:
        key = self._api_key()
        body: dict[str, Any] = {
            "model": model,
            "messages": messages,
            "temperature": 0.1,
            "max_completion_tokens": self.settings.groq_max_completion_tokens,
            "reasoning_effort": self.settings.groq_reasoning_effort,
            "response_format": {
                "type": "json_schema",
                "json_schema": {"name": schema_name, "strict": True, "schema": schema},
            },
        }
        headers = {"Authorization": f"Bearer {key}", "Content-Type": "application/json"}
        timeout = float(self.settings.groq_timeout_seconds)
        last: Exception | None = None
        for attempt in range(max_retries + 1):
            try:
                kwargs: dict[str, Any] = {"timeout": timeout}
                if self._transport is not None:
                    kwargs["transport"] = self._transport
                else:
                    kwargs["verify"] = _build_tls_context()
                async with httpx.AsyncClient(**kwargs) as client:
                    resp = await client.post(f"{base}/chat/completions", headers=headers, json=body)
                if resp.status_code in (401, 403):
                    raise GroqAuthError(f"Groq authentication failed ({resp.status_code}).")
                if resp.status_code == 429 or resp.status_code >= 500:
                    cls = GroqRateLimitError if resp.status_code == 429 else GroqResponseError
                    last = cls(
                        f"Groq transient error ({resp.status_code}): {redact_secrets(resp.text[:200], (key,))}"
                    )
                    if attempt < max_retries:
                        await asyncio.sleep(0.5 * (2**attempt))
                        continue
                    raise last
                if resp.status_code >= 400:
                    raise GroqResponseError(
                        f"Groq client error ({resp.status_code}): {redact_secrets(resp.text[:200], (key,))}"
                    )
                return resp.json(), model
            except httpx.TimeoutException as exc:
                last = GroqTimeoutError(f"Groq request timed out after {timeout}s")
                if attempt < max_retries:
                    continue
                raise last from exc
            except httpx.RequestError as exc:
                last = GroqResponseError(f"Groq network error: {redact_secrets(str(exc), (key,))}")
                if attempt < max_retries:
                    continue
                raise last from exc
        raise last or GroqResponseError("Groq request failed without a response.")

    async def complete(
        self,
        *,
        system_prompt: str,
        evidence: dict[str, Any],
        tag: str,
        output_model: type[T],
        schema_name: str,
        single_attempt: bool = False,
    ) -> SharedGroqResult:
        """One bounded structured completion: primary model, then at most one fallback model."""
        base = self._assert_ready()
        schema = _ensure_strict_json_schema(output_model.model_json_schema())
        messages = self.build_messages(system_prompt=system_prompt, evidence=evidence, tag=tag)
        models = [self.settings.groq_model]
        fb = self.settings.groq_fallback_model
        if not single_attempt and fb and fb != models[0] and fb in ALLOWED_GROQ_MODELS:
            models.append(fb)
        start = time.monotonic()
        last_exc: GroqProviderError | None = None
        for idx, model in enumerate(models):
            try:
                raw, used = await self._call(
                    base=base,
                    model=model,
                    messages=messages,
                    schema_name=schema_name,
                    max_retries=0 if single_attempt else MAX_RETRIES,
                    schema=schema,
                )
                content = raw["choices"][0]["message"]["content"]
                parsed = output_model.model_validate_json(content)
                usage = raw.get("usage") or {}
                return SharedGroqResult(
                    payload=parsed,
                    model=used,
                    prompt_tokens=usage.get("prompt_tokens"),
                    completion_tokens=usage.get("completion_tokens"),
                    total_tokens=usage.get("total_tokens"),
                    latency_ms=int((time.monotonic() - start) * 1000),
                    used_fallback_model=idx > 0,
                )
            except _FALLBACK_ERRORS as exc:
                last_exc = exc
                continue
            except (KeyError, IndexError, TypeError, ValidationError, ValueError) as exc:
                last_exc = GroqResponseError(
                    f"Groq response failed strict schema validation: {type(exc).__name__}"
                )
                continue
        assert last_exc is not None
        raise last_exc

    async def complete_structured(
        self,
        *,
        system_prompt: str,
        user_prompt: str,
        schema: type[T],
        evidence: dict[str, Any] | None = None,
        tag: str = "finops_evidence",
    ) -> SharedGroqResult:
        """Compatibility wrapper for callers passing (system_prompt, user_prompt, schema)."""
        payload = evidence if evidence is not None else {"prompt": user_prompt}
        return await self.complete(
            system_prompt=system_prompt,
            evidence=payload,
            tag=tag,
            output_model=schema,
            schema_name=schema.__name__,
        )
