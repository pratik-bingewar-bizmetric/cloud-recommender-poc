"""Autonomous boto3/botocore AWS authentication & renewable STS AssumeRole manager (Phase 05.8-D).

Supports:
- cross_account_role: STS AssumeRole with platform-generated unique ExternalId & auto-renewal
- access_keys: IAM Access Key / Secret Access Key (+ optional temporary SessionToken)
- workload_identity: Deployment IAM role (ECS/EKS/EC2/OIDC)
- aws_profile / profile: Explicit development/testing only (disabled in staging/production)
"""

from __future__ import annotations

import hashlib
import hmac
import re
import secrets
import threading
from dataclasses import dataclass
from datetime import UTC, datetime, timedelta
from typing import Any

import boto3  # type: ignore[import-untyped]
from botocore.exceptions import BotoCoreError, ClientError  # type: ignore[import-untyped]

from cloud_recommender.services.aws.auth_service import AwsAuthenticationError

_ROLE_ARN_RE = re.compile(r"^arn:(aws|aws-us-gov|aws-cn):iam::(\d{12}):role/[\w+=,.@/-]{1,512}$")
_RENEW_BUFFER_SECONDS = 300


def generate_unique_external_id(
    tenant_id: str,
    connection_id: str,
    *,
    hmac_secret: bytes | None = None,
    generation: int = 1,
) -> str:
    """Generate a high-entropy tenant- and scope-bound ExternalId for STS AssumeRole.

    When ``hmac_secret`` is provided, derives a stable, unguessable ExternalId that
    survives wizard navigation, page refreshes, and backend restarts without accidental
    regeneration until ``generation`` is explicitly incremented.
    """
    t_prefix = re.sub(r"[^a-zA-Z0-9_-]", "", tenant_id)[:16] or "tenant"
    c_prefix = re.sub(r"[^a-zA-Z0-9_-]", "", connection_id)[:12] or "draft"
    if hmac_secret is not None:
        digest = hmac.new(
            hmac_secret,
            f"{tenant_id}:{connection_id}:v{generation}".encode(),
            hashlib.sha256,
        ).hexdigest()[:24]
        return f"bizmetric-{t_prefix}-{c_prefix}-v{generation}-{digest}"
    return f"bizmetric-{t_prefix}-{c_prefix}-{secrets.token_urlsafe(18)}"


def resolve_platform_bootstrap_credentials(
    settings: Any,
    *,
    access_key_id: str | None = None,
    secret_access_key: str | None = None,
    session_token: str | None = None,
) -> tuple[str | None, str | None, str | None, str]:
    """Resolve explicit source credentials for STS AssumeRole without touching personal CLI profiles."""
    if access_key_id and secret_access_key:
        return access_key_id, secret_access_key, session_token, "explicit_connection_source"
    boot_ak = (
        settings.aws_bootstrap_access_key_id.get_secret_value().strip()
        if getattr(settings, "aws_bootstrap_access_key_id", None)
        else ""
    )
    boot_sk = (
        settings.aws_bootstrap_secret_access_key.get_secret_value().strip()
        if getattr(settings, "aws_bootstrap_secret_access_key", None)
        else ""
    )
    if boot_ak and boot_sk:
        return boot_ak, boot_sk, None, "iam_bootstrap_env"
    return None, None, None, "deployment_workload_identity"


def validate_role_arn(role_arn: str, expected_account_id: str | None = None) -> tuple[str, str]:
    """Validate AWS IAM Role ARN structure and optional 12-digit account ID ownership."""
    cleaned = (role_arn or "").strip()
    match = _ROLE_ARN_RE.match(cleaned)
    if not match:
        raise AwsAuthenticationError(
            "Invalid AWS IAM Role ARN format.",
            "AWS_INVALID_ROLE_ARN",
        )
    account_id = match.group(2)
    if expected_account_id and expected_account_id.strip() != account_id:
        raise AwsAuthenticationError(
            f"Role ARN account {account_id} does not match expected account {expected_account_id.strip()}.",
            "AWS_ACCOUNT_MISMATCH",
        )
    return cleaned, account_id


@dataclass
class _CachedAwsSession:
    session: boto3.Session
    auth_method: str
    account_id: str
    arn: str
    expires_at: datetime | None
    renewable: bool
    credential_version: int


class AutonomousAwsAuthProvider:
    """Tenant- and connection-scoped boto3 session cache with single-flight STS AssumeRole renewal."""

    def __init__(self, max_cache_entries: int = 256) -> None:
        self._lock = threading.Lock()
        self._scope_locks: dict[tuple[str, str], threading.Lock] = {}
        self._cache: dict[tuple[str, str, int], _CachedAwsSession] = {}
        self._max_cache_entries = max_cache_entries

    def _get_scope_lock(self, tenant_id: str, connection_id: str) -> threading.Lock:
        with self._lock:
            key = (tenant_id, connection_id)
            if key not in self._scope_locks:
                self._scope_locks[key] = threading.Lock()
            return self._scope_locks[key]

    def invalidate_connection(self, tenant_id: str, connection_id: str) -> int:
        """Invalidate all cached boto3 sessions for a connection."""
        with self._lock:
            keys = [k for k in self._cache if k[0] == tenant_id and k[1] == connection_id]
            for k in keys:
                self._cache.pop(k, None)
            return len(keys)

    def resolve_session(
        self,
        *,
        tenant_id: str,
        connection_id: str,
        auth_method: str,
        app_env: str,
        region_name: str = "eu-north-1",
        expected_account_id: str | None = None,
        role_arn: str | None = None,
        external_id: str | None = None,
        access_key_id: str | None = None,
        secret_access_key: str | None = None,
        session_token: str | None = None,
        profile_name: str | None = None,
        session_expires_at: datetime | None = None,
        credential_version: int = 1,
        duration_seconds: int = 3600,
        boto3_session_factory: Any = boto3.Session,
    ) -> dict[str, Any]:
        """Resolve or automatically renew a tenant/connection-bound boto3.Session."""
        method = (auth_method or "").strip().lower()
        env_norm = (app_env or "development").strip().lower()

        if method in ("profile", "aws_profile") and env_norm in ("staging", "production"):
            raise AwsAuthenticationError(
                "Developer AWS CLI profiles are disabled in staging and production; use Cross-Account IAM Role.",
                "AWS_PROFILE_DISABLED_IN_PRODUCTION",
            )

        scope_lock = self._get_scope_lock(tenant_id, connection_id)
        cache_key = (tenant_id, connection_id, credential_version)
        now_utc = datetime.now(UTC)

        with scope_lock:
            cached = self._cache.get(cache_key)
            if cached is not None and cached.auth_method == method:
                needs_refresh = (
                    cached.expires_at is not None
                    and cached.expires_at <= (now_utc + timedelta(seconds=_RENEW_BUFFER_SECONDS))
                )
                if not needs_refresh:
                    return {
                        "session": cached.session,
                        "account_id": cached.account_id,
                        "arn": cached.arn,
                        "expires_at": cached.expires_at,
                        "renewable": cached.renewable,
                    }
                if not cached.renewable:
                    raise AwsAuthenticationError(
                        "Temporary AWS STS credentials have expired and must be replaced.",
                        "AWS_STATIC_STS_EXPIRED",
                    )

            session: boto3.Session
            expires_at: datetime | None = session_expires_at
            renewable = False

            if method == "cross_account_role":
                clean_arn, _ = validate_role_arn(role_arn or "", expected_account_id)
                if not (external_id and external_id.strip()):
                    raise AwsAuthenticationError(
                        "Unique External ID is required for Cross-Account IAM Role assumption.",
                        "AWS_MISSING_EXTERNAL_ID",
                    )
                from cloud_recommender.core.config import get_settings

                boot_ak, boot_sk, boot_st, _ = resolve_platform_bootstrap_credentials(
                    get_settings(),
                    access_key_id=access_key_id,
                    secret_access_key=secret_access_key,
                    session_token=session_token,
                )
                base_session = (
                    boto3_session_factory(
                        aws_access_key_id=boot_ak,
                        aws_secret_access_key=boot_sk,
                        aws_session_token=boot_st,
                        region_name=region_name,
                    )
                    if (boot_ak and boot_sk)
                    else boto3_session_factory(region_name=region_name)
                )
                sts_client = base_session.client("sts", region_name=region_name)
                try:
                    assumed = sts_client.assume_role(
                        RoleArn=clean_arn,
                        RoleSessionName=f"finops-{tenant_id[:12]}-{connection_id[:12]}",
                        ExternalId=external_id.strip(),
                        DurationSeconds=max(900, min(int(duration_seconds), 43200)),
                    )
                except (ClientError, BotoCoreError) as exc:
                    raise AwsAuthenticationError(
                        f"STS AssumeRole denied or failed: {type(exc).__name__}",
                        "AWS_ASSUME_ROLE_FAILED",
                    ) from None

                creds = assumed["Credentials"]
                exp_raw = creds.get("Expiration")
                expires_at = (
                    exp_raw.astimezone(UTC)
                    if isinstance(exp_raw, datetime)
                    else (now_utc + timedelta(seconds=duration_seconds))
                )
                renewable = True
                session = boto3_session_factory(
                    aws_access_key_id=creds["AccessKeyId"],
                    aws_secret_access_key=creds["SecretAccessKey"],
                    aws_session_token=creds["SessionToken"],
                    region_name=region_name,
                )
            elif method == "access_keys":
                ak = (access_key_id or "").strip()
                sk = (secret_access_key or "").strip()
                st = (session_token or "").strip() or None
                if not ak or not sk:
                    raise AwsAuthenticationError(
                        "AWS Access Key ID and Secret Access Key are required.",
                        "AWS_INVALID_CREDENTIALS",
                    )
                if ak.startswith("ASIA") and not st:
                    raise AwsAuthenticationError(
                        "Temporary AWS credentials (ASIA...) require a Session Token.",
                        "AWS_MISSING_SESSION_TOKEN",
                    )
                if expires_at is not None and expires_at <= now_utc:
                    raise AwsAuthenticationError(
                        "Temporary AWS STS credentials have expired and require replacement.",
                        "AWS_STATIC_STS_EXPIRED",
                    )
                session = boto3_session_factory(
                    aws_access_key_id=ak,
                    aws_secret_access_key=sk,
                    aws_session_token=st,
                    region_name=region_name,
                )
            elif method == "workload_identity":
                session = boto3_session_factory(region_name=region_name)
                renewable = True
            elif method in ("profile", "aws_profile"):
                if not (profile_name and profile_name.strip()):
                    raise AwsAuthenticationError(
                        "Explicit AWS profile name is required.",
                        "MISSING_PROFILE_NAME",
                    )
                session = boto3_session_factory(
                    profile_name=profile_name.strip(), region_name=region_name
                )
            else:
                raise AwsAuthenticationError(
                    f"Unsupported AWS authentication method: {auth_method!r}",
                    "AWS_UNSUPPORTED_AUTH_METHOD",
                )

            try:
                ident = session.client("sts", region_name=region_name).get_caller_identity()
            except (ClientError, BotoCoreError) as exc:
                raise AwsAuthenticationError(
                    f"AWS STS identity verification failed ({type(exc).__name__}).",
                    "AWS_STS_VERIFICATION_FAILED",
                ) from None

            resolved_acct = str(ident.get("Account") or "")
            resolved_arn = str(ident.get("Arn") or "")
            if expected_account_id and resolved_acct != expected_account_id.strip():
                raise AwsAuthenticationError(
                    f"Resolved AWS account {resolved_acct} does not match expected account {expected_account_id.strip()}.",
                    "AWS_ACCOUNT_MISMATCH",
                )

            with self._lock:
                if len(self._cache) >= self._max_cache_entries:
                    oldest = next(iter(self._cache))
                    self._cache.pop(oldest, None)
                self._cache[cache_key] = _CachedAwsSession(
                    session=session,
                    auth_method=method,
                    account_id=resolved_acct,
                    arn=resolved_arn,
                    expires_at=expires_at,
                    renewable=renewable,
                    credential_version=credential_version,
                )

            return {
                "session": session,
                "account_id": resolved_acct,
                "arn": resolved_arn,
                "expires_at": expires_at,
                "renewable": renewable,
            }


_autonomous_aws_auth = AutonomousAwsAuthProvider()


def get_autonomous_aws_auth() -> AutonomousAwsAuthProvider:
    return _autonomous_aws_auth
