"""Authoritative Workload Owner & Access Approver Resolution Service (Phase D9).

Distinguishes job_creator, job_owner, runtime_identity, resource_owner,
source_code_owner, access_approver, and cloud_admin.
Never guesses email addresses from usernames; uses verified directory/tags
or explicit organizational fallback configuration.
"""

from __future__ import annotations

import re
from typing import Any

from cloud_recommender.core.config import Settings, get_settings
from cloud_recommender.schemas.workload_optimization import OwnerResolutionResult

EMAIL_RE = re.compile(r"^[A-Za-z0-9._%+\-]+@[A-Za-z0-9.\-]+\.[A-Za-z]{2,}$")


def _is_valid_email(value: str | None) -> bool:
    return bool(value and EMAIL_RE.match(value.strip()))


def _is_service_principal_like(identity: str | None) -> bool:
    if not identity:
        return True
    low = identity.strip().lower()
    if (
        low.startswith("sp:")
        or low.startswith("arn:")
        or "serviceprincipal" in low
        or "gserviceaccount.com" in low
    ):
        return True
    # UUID-like application IDs
    if re.match(r"^[0-9a-f]{8}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{12}$", low):
        return True
    return False


class OwnerResolutionService:
    """Resolves verified human/group access approvers from provider metadata and org config."""

    def __init__(self, settings: Settings | None = None) -> None:
        self.settings = settings or get_settings()

    def resolve_owner(
        self,
        *,
        workload_id: str,
        provider: str,
        creator_user_name: str | None = None,
        run_as_user_name: str | None = None,
        owner_tag: str | None = None,
        owner_email_tag: str | None = None,
        source_code_owner: str | None = None,
        persisted_mapping: dict[str, Any] | None = None,
    ) -> OwnerResolutionResult:
        """Resolve workload owner and access approver without guessing emails."""
        # 1. Explicit persisted organizational mapping takes highest precedence
        if persisted_mapping and _is_valid_email(persisted_mapping.get("access_approver_email")):
            email = str(persisted_mapping["access_approver_email"]).strip()
            name = str(persisted_mapping.get("access_approver_name") or email).strip()
            return OwnerResolutionResult(
                workload_id=workload_id,
                provider=provider,
                resolved=True,
                job_creator=creator_user_name or persisted_mapping.get("job_creator"),
                job_owner=persisted_mapping.get("job_owner") or name,
                runtime_identity=run_as_user_name or persisted_mapping.get("runtime_identity"),
                resource_owner=persisted_mapping.get("resource_owner") or name,
                source_code_owner=source_code_owner or persisted_mapping.get("source_code_owner"),
                access_approver_name=name,
                access_approver_email=email,
                cloud_admin_name=self.settings.access_request_fallback_approver_name,
                cloud_admin_email=self.settings.access_request_fallback_approver_email,
                resolution_source="workload_owner_mapping",
                confidence="high",
                evidence="Verified organizational owner mapping persisted in PostgreSQL.",
                requires_admin_routing=False,
                user_message=f"Verified approver: {name} ({email}).",
            )

        # 2. Authoritative provider owner email tag / Databricks human user email (never SP/runtime identity)
        candidate_emails = [
            ("provider_owner_tag", owner_email_tag),
            ("databricks_job_creator", creator_user_name),
        ]
        for source_label, candidate in candidate_emails:
            if (
                candidate
                and _is_valid_email(candidate)
                and not _is_service_principal_like(candidate)
            ):
                clean_email = candidate.strip()
                display = owner_tag or clean_email.split("@")[0].replace(".", " ").title()
                return OwnerResolutionResult(
                    workload_id=workload_id,
                    provider=provider,
                    resolved=True,
                    job_creator=creator_user_name,
                    job_owner=owner_tag or clean_email,
                    runtime_identity=run_as_user_name,
                    resource_owner=owner_tag or clean_email,
                    source_code_owner=source_code_owner,
                    access_approver_name=display,
                    access_approver_email=clean_email,
                    cloud_admin_name=self.settings.access_request_fallback_approver_name,
                    cloud_admin_email=self.settings.access_request_fallback_approver_email,
                    resolution_source=source_label,
                    confidence="high" if source_label == "provider_owner_tag" else "medium",
                    evidence=f"Verified human email from {source_label}; runtime identity kept distinct.",
                    requires_admin_routing=False,
                    user_message=f"Resolved approver: {display} ({clean_email}).",
                )

        # 3. Unresolved human owner -> allow authorized routing to configured platform administrator
        admin_email = self.settings.access_request_fallback_approver_email
        admin_name = (
            self.settings.access_request_fallback_approver_name or "Platform Access Administrator"
        )
        has_admin = _is_valid_email(admin_email)

        return OwnerResolutionResult(
            workload_id=workload_id,
            provider=provider,
            resolved=False,
            job_creator=creator_user_name,
            job_owner=owner_tag,
            runtime_identity=run_as_user_name,
            resource_owner=owner_tag,
            source_code_owner=source_code_owner,
            access_approver_name=admin_name if has_admin else None,
            access_approver_email=admin_email if has_admin else None,
            cloud_admin_name=admin_name if has_admin else None,
            cloud_admin_email=admin_email if has_admin else None,
            resolution_source="admin_fallback" if has_admin else "unresolved",
            confidence="low" if has_admin else "unresolved",
            evidence=(
                "No verified human owner email in provider metadata; email addresses are never guessed. "
                + (
                    f"Authorized admin routing available ({admin_email})."
                    if has_admin
                    else "No fallback administrator configured."
                )
            ),
            requires_admin_routing=True,
            user_message=(
                "Job owner could not be resolved; request can be routed to configured administrator."
                if has_admin
                else "Owner Resolution Required: no verified owner email or fallback administrator configured."
            ),
        )
