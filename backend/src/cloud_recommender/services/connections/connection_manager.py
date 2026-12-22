"""Owner-bound persistent cloud connections: validate, encrypt, store, rotate, reuse.

One implementation for every environment (local, Fabric frontend, App Service backend). The
application user (identified by the Entra token, or the explicit development identity) is kept
strictly separate from the cloud account being connected: the cloud credentials are supplied by
the user, validated directly with Microsoft Entra ID, and stored only as ciphertext.
"""

from __future__ import annotations

import asyncio
import builtins
import json
import re
import uuid
from collections.abc import Callable
from datetime import UTC, datetime
from typing import Any

import httpx
import structlog
from fastapi import HTTPException

from cloud_recommender.core.config import Settings
from cloud_recommender.core.secret_vault import CredentialCipher, SecretUnavailableError, VaultError
from cloud_recommender.db.repositories.connection_repo import (
    ConnectionRepository,
    DuplicateConnectionError,
    StoredConnection,
)
from cloud_recommender.schemas.aws import (
    AwsConnectionResponse,
    AwsServiceConnectivityState,
    AwsServiceStatus,
)
from cloud_recommender.schemas.common import CloudProvider
from cloud_recommender.schemas.connections import (
    CloudConnection,
    CreateConnectionRequest,
    IntegrationState,
    IntegrationStatus,
    UpdateConnectionRequest,
)
from cloud_recommender.schemas.gcp import (
    GcpConnectionResponse,
    GcpServiceConnectivityState,
    GcpServiceStatus,
)
from cloud_recommender.services.azure_live.arm_client import AzureArmClient
from cloud_recommender.services.azure_live.credentials import (
    ARM_SCOPE,
    DATABRICKS_SCOPE,
    FABRIC_SCOPE,
    AzureCredentialError,
    AzureToken,
    acquire_cli_token,
    acquire_managed_identity_token,
    acquire_service_principal_token,
)
from cloud_recommender.services.azure_live.session_store import AzureSession, AzureSessionStore
from cloud_recommender.services.azure_live.validation import is_guid, require_guid
from cloud_recommender.services.connections.integration_checks import (
    azure_integration_statuses,
    check_databricks,
    check_fabric,
    fetch_permission_report,
)
from cloud_recommender.services.connections.secret_store import (
    VaultBackedSecretStore,
    get_session_secret_store,
)

logger = structlog.get_logger(__name__)

AUTH_SP = "service_principal"
AUTH_CLI = "azure_cli"
AUTH_MI = "managed_identity"
API_SUBSCRIPTIONS = "2022-12-01"


def _err(code: int, error_code: str, message: str, **extra: Any) -> HTTPException:
    return HTTPException(
        status_code=code, detail={"error_code": error_code, "message": message, **extra}
    )


def to_gcp_connection_response(record: StoredConnection) -> GcpConnectionResponse:
    last_val = record.last_validation or {}
    services_raw = last_val.get("services", [])
    services: list[GcpServiceStatus] = []
    for s in services_raw:
        if isinstance(s, dict):
            try:
                services.append(GcpServiceStatus(**s))
            except Exception:
                pass
        elif isinstance(s, GcpServiceStatus):
            services.append(s)
    return GcpConnectionResponse(
        id=record.id,
        name=record.name,
        provider="gcp",
        project_id=record.scope_id,
        client_email=record.credential_client_id or "",
        private_key_id=str(record.integration_config.get("private_key_id", "")),
        status=record.status,
        billing_status="DEFERRED",
        ownership="owned",
        created_at=record.created_at,
        last_verified_at=record.last_validated_at,
        services=services,
        warnings=list(last_val.get("warnings", [])),
    )


def to_aws_connection_response(record: StoredConnection) -> AwsConnectionResponse:
    last_val = record.last_validation or {}
    services_raw = last_val.get("services", [])
    services: list[AwsServiceStatus] = []
    for s in services_raw:
        if isinstance(s, dict):
            try:
                services.append(AwsServiceStatus(**s))
            except Exception:
                pass
        elif isinstance(s, AwsServiceStatus):
            services.append(s)
    return AwsConnectionResponse(
        id=record.id,
        name=record.name,
        provider="aws",
        account_id=record.scope_id,
        arn=record.credential_client_id or f"arn:aws:iam::{record.scope_id}:caller",
        default_region=record.credential_tenant_id or "eu-north-1",
        auth_method=record.auth_method,
        status=record.status,
        billing_status="DEFERRED",
        ownership="owned",
        created_at=record.created_at,
        last_verified_at=record.last_validated_at,
        services=services,
        warnings=list(last_val.get("warnings", [])),
    )


class ConnectionManager:
    """Application service behind /api/v1/connections for user-owned (persistent) connections."""

    def __init__(
        self,
        repo: ConnectionRepository,
        cipher_factory: Callable[[], CredentialCipher],
        settings: Settings,
        transport: httpx.AsyncBaseTransport | None = None,
        sessions: AzureSessionStore | None = None,
    ) -> None:
        self._repo = repo
        self._cipher_factory = cipher_factory
        self._settings = settings
        self._transport = transport
        self._sessions = sessions

    # ------------------------------------------------------------------ helpers

    def _cipher(self) -> CredentialCipher:
        try:
            return self._cipher_factory()
        except SecretUnavailableError:
            raise _err(
                503,
                "CREDENTIAL_STORE_UNAVAILABLE",
                "Secure credential storage is not configured on this server, so credentials "
                "cannot be saved. Configure the encryption key (see the deployment guide).",
            ) from None

    def _view(self, record: StoredConnection) -> CloudConnection:
        validation = record.last_validation or {}
        if record.provider == "gcp":
            services_data = validation.get("services", [])
            integrations: list[IntegrationStatus] = []
            for s in services_data:
                state_val = s.get("status") if isinstance(s, dict) else getattr(s, "status", None)
                if state_val is not None and hasattr(state_val, "value"):
                    state_val = state_val.value
                istate = (
                    IntegrationState.CONNECTED
                    if state_val == "SUCCESS"
                    else (
                        IntegrationState.DEFERRED
                        if state_val == "DEFERRED"
                        else (
                            IntegrationState.PERMISSION_DENIED
                            if state_val == "PERMISSION_DENIED"
                            else IntegrationState.UNAVAILABLE
                        )
                    )
                )
                svc_id = str(s.get("service") if isinstance(s, dict) else getattr(s, "service", ""))
                svc_msg = s.get("message") if isinstance(s, dict) else getattr(s, "message", None)
                svc_role = (
                    s.get("required_role_or_permission")
                    if isinstance(s, dict)
                    else getattr(s, "required_role_or_permission", None)
                )
                integrations.append(
                    IntegrationStatus(
                        integration=svc_id,
                        state=istate,
                        message=svc_msg,
                        required_permission=svc_role,
                        details=s.get("details", {})
                        if isinstance(s, dict)
                        else getattr(s, "details", {}),
                    )
                )
        elif record.provider == "aws":
            services_data = validation.get("services", []) if record.status == "connected" else []
            integrations = []
            for s in services_data:
                state_val = s.get("status") if isinstance(s, dict) else getattr(s, "status", None)
                if state_val is not None and hasattr(state_val, "value"):
                    state_val = state_val.value
                istate = (
                    IntegrationState.CONNECTED
                    if state_val == "SUCCESS"
                    else (
                        IntegrationState.DEFERRED
                        if state_val == "DEFERRED"
                        else (
                            IntegrationState.PERMISSION_DENIED
                            if state_val == "PERMISSION_DENIED"
                            else (
                                IntegrationState.NOT_CONFIGURED
                                if state_val == "NOT_CONFIGURED"
                                else IntegrationState.UNAVAILABLE
                            )
                        )
                    )
                )
                svc_id = str(s.get("service") if isinstance(s, dict) else getattr(s, "service", ""))
                svc_msg = s.get("message") if isinstance(s, dict) else getattr(s, "message", None)
                svc_role = (
                    s.get("required_role_or_permission")
                    if isinstance(s, dict)
                    else getattr(s, "required_role_or_permission", None)
                )
                integrations.append(
                    IntegrationStatus(
                        integration=svc_id,
                        state=istate,
                        message=svc_msg,
                        required_permission=svc_role,
                        details=s.get("details", {})
                        if isinstance(s, dict)
                        else getattr(s, "details", {}),
                    )
                )
        else:
            integrations = [IntegrationStatus(**i) for i in validation.get("integrations", [])]

        labels = {
            "resource_manager": "resource_inventory",
            "cost_management": "cost_management",
            "monitor": "metrics",
            "databricks": "databricks",
            "fabric": "fabric",
            "cloud_resource_manager": "resource_inventory",
            "cloud_asset_inventory": "asset_inventory",
            "cloud_storage": "storage",
            "cloud_sql": "sql",
            "compute_engine": "compute",
            "cloud_monitoring": "metrics",
            "cloud_recommender": "recommendations",
            "service_usage": "service_usage",
            "sts": "identity_verification",
            "iam": "iam_security",
            "ec2": "compute_instances",
            "s3": "object_storage",
            "lambda": "serverless_compute",
            "rds": "relational_databases",
            "cloudwatch": "monitoring_metrics",
            "cost_explorer": "cost_explorer",
        }
        capabilities = [
            labels[i.integration]
            for i in integrations
            if i.state == IntegrationState.CONNECTED and i.integration in labels
        ]
        # For AWS, credential_tenant_id was historically filled with region (e.g. eu-north-1)
        # or may be None. Only valid AWS Organization IDs starting with 'o-' are true org IDs.
        resolved_org_id: str | None = record.credential_tenant_id
        if record.provider == "aws" and resolved_org_id and not resolved_org_id.startswith("o-"):
            resolved_org_id = None

        return CloudConnection(
            id=record.id,
            name=record.name,
            provider=CloudProvider(record.provider),
            scope_id=record.scope_id,
            display_name=f"{record.name} ({record.scope_id})",
            tenant_or_org_id=resolved_org_id,
            auth_method=record.auth_method,
            status=record.status,  # type: ignore[arg-type]
            last_verified_at=record.last_validated_at,
            is_live=True,
            capabilities=capabilities,
            access_limitations=["Strictly read-only access; credentials are stored encrypted."],
            ownership="owned",
            integrations=integrations,
            warnings=list(validation.get("warnings", [])),
        )

    async def _token(
        self,
        method: str,
        tenant_id: str | None,
        client_id: str | None,
        secret: str | None,
        scope: str,
    ) -> AzureToken:
        if method == AUTH_SP:
            assert tenant_id and client_id and secret
            return await acquire_service_principal_token(
                scope=scope,
                authority_url=self._settings.azure_authority_url,
                tenant_id=tenant_id,
                client_id=client_id,
                client_secret=secret,
                timeout=float(self._settings.azure_live_request_timeout_seconds),
                transport=self._transport,
            )
        if method == AUTH_MI:
            resource = scope.removesuffix("/.default")
            return await acquire_managed_identity_token(
                resource=resource, transport=self._transport
            )
        if scope != ARM_SCOPE:  # CLI tokens are ARM only
            raise AzureCredentialError(
                "cli_scope", "The Azure CLI method supports Azure Resource Manager only."
            )
        return acquire_cli_token(tenant_id=tenant_id)

    # ----------------------------------------------------------------- validation

    async def _validate(
        self,
        method: str,
        tenant_id: str | None,
        client_id: str | None,
        secret: str | None,
        subscription_id: str,
        databricks_url: str | None,
        databricks_workspace_id: str | None,
        fabric_workspace_id: str | None,
    ) -> dict[str, Any]:
        """Authenticate, verify subscription/tenant, evaluate every integration. Raises 400/422."""
        try:
            arm_token = await self._token(method, tenant_id, client_id, secret, ARM_SCOPE)
        except AzureCredentialError as exc:
            code_map = {
                "tenant_not_found": "AZURE_INVALID_TENANT",
                "application_not_found": "AZURE_INVALID_CLIENT",
                "application_disabled": "AZURE_INVALID_CLIENT",
                "invalid_client_credentials": "AZURE_INVALID_CLIENT",
                "invalid_client_secret": "AZURE_INVALID_CLIENT_SECRET",
                "expired_client_secret": "AZURE_CLIENT_SECRET_EXPIRED",
                "entra_tls_error": "AZURE_TLS_ERROR",
                "entra_unreachable": "AZURE_NETWORK_TIMEOUT",
                "entra_unavailable": "AZURE_NETWORK_TIMEOUT",
            }
            err_code = code_map.get(
                exc.category,
                "AZURE_NETWORK_TIMEOUT" if exc.upstream else "AZURE_INVALID_CLIENT_SECRET",
            )
            raise _err(
                502 if exc.upstream else 400,
                err_code,
                exc.message,
                provider="azure",
                retryable=exc.upstream,
                category=exc.category,
                aadsts=exc.aadsts,
            ) from None

        arm = AzureArmClient(
            arm_token.value,
            self._settings.azure_arm_base_url,
            float(self._settings.azure_live_request_timeout_seconds),
            self._transport,
        )
        sub = await arm.get(f"/subscriptions/{subscription_id}", API_SUBSCRIPTIONS)
        if sub.status_code in (403, 404):
            raise _err(
                400,
                "AZURE_SUBSCRIPTION_ACCESS_DENIED",
                "The service principal cannot access this subscription. Check the subscription ID "
                "and assign at least the Reader role on it.",
                provider="azure",
                retryable=False,
                required_permission="Reader",
            )
        if not sub.ok:
            raise _err(
                502,
                "AZURE_NETWORK_TIMEOUT",
                "Azure Resource Manager could not be reached.",
                provider="azure",
                retryable=True,
            )
        sub_tenant = str((sub.body or {}).get("tenantId", ""))
        if tenant_id and sub_tenant and sub_tenant.lower() != tenant_id.lower():
            raise _err(
                400,
                "AZURE_SUBSCRIPTION_MISMATCH",
                "The subscription does not belong to the supplied tenant.",
                provider="azure",
                retryable=False,
            )

        report, permission_response = await fetch_permission_report(arm, subscription_id)
        integrations = azure_integration_statuses(report, permission_response)
        warnings: list[str] = []
        if report is not None and report.has_write_access:
            message = (
                "This service principal holds write-capable permissions ("
                + ", ".join(report.write_patterns[:3])
                + "). "
                "Use a read-only role (Reader, Cost Management Reader, Monitoring Reader)."
            )
            if self._settings.connection_reject_write_principals:
                raise _err(
                    400,
                    "WRITE_PERMISSIONS_DETECTED",
                    message,
                    write_permissions=report.write_patterns,
                )
            warnings.append(message)

        # Databricks / Fabric reuse the same service principal with their own audiences.
        db_token = fabric_token = None
        db_error = fabric_error = None
        if databricks_url:
            try:
                db_token = (
                    await self._token(method, tenant_id, client_id, secret, DATABRICKS_SCOPE)
                ).value
            except AzureCredentialError as exc:
                db_error = exc.message
        if fabric_workspace_id:
            try:
                fabric_token = (
                    await self._token(method, tenant_id, client_id, secret, FABRIC_SCOPE)
                ).value
            except AzureCredentialError as exc:
                fabric_error = exc.message
        integrations.append(
            await check_databricks(
                databricks_url, databricks_workspace_id, db_token, db_error, self._transport
            )
        )
        integrations.append(
            await check_fabric(
                self._settings.fabric_api_base_url,
                fabric_workspace_id,
                fabric_token,
                fabric_error,
                self._transport,
            )
        )
        return {
            "integrations": [i.model_dump(mode="json") for i in integrations],
            "warnings": warnings,
            "token": arm_token,
        }

    @staticmethod
    def _overall_status(validation: dict[str, Any]) -> str:
        arm = next(
            (i for i in validation["integrations"] if i["integration"] == "resource_manager"), None
        )
        return "connected" if arm and arm["state"] == "connected" else "permission_denied"

    # ------------------------------------------------------------------- commands

    async def create(self, owner_key: str, req: CreateConnectionRequest) -> CloudConnection:
        if req.provider == CloudProvider.GCP:
            if not req.gcp_service_account_json:
                raise _err(
                    422,
                    "MISSING_REQUIRED_FIELDS",
                    "Service Account JSON is required for GCP persistent connection.",
                    fields=["gcp_service_account_json"],
                )
            gcp_resp = await self.create_gcp(
                owner_key=owner_key,
                name=req.name,
                project_id=req.scope_id,  # type: ignore[arg-type]
                service_account_json=req.gcp_service_account_json,
            )
            stored_gcp = await self._owned(owner_key, gcp_resp.id)
            return self._view(stored_gcp)

        if req.provider == CloudProvider.AWS:
            secret_key_val = (
                req.aws_secret_access_key.get_secret_value() if req.aws_secret_access_key else ""
            )
            session_tok_val = (
                req.aws_session_token.get_secret_value() if req.aws_session_token else ""
            )
            dbx_secret_val = (
                req.databricks_client_secret.get_secret_value()
                if req.databricks_client_secret
                else ""
            )
            aws_resp = await self.create_aws(
                owner_key=owner_key,
                name=req.name,
                account_id=req.scope_id or req.aws_account_id or "",
                default_region=req.aws_region or "eu-north-1",
                auth_method=req.aws_auth_method or "access_keys",
                profile_name=req.aws_profile,
                role_arn=req.aws_role_arn,
                external_id=req.aws_external_id,
                access_key_id=req.aws_access_key_id,
                secret_access_key=secret_key_val,
                session_token=session_tok_val,
                persist_connection=req.persist_connection,
                databricks_workspace_url=req.databricks_workspace_url,
                databricks_auth_method=req.databricks_auth_method or "oauth_m2m",
                databricks_client_id=req.databricks_client_id,
                databricks_client_secret=dbx_secret_val,
                databricks_warehouse_id=req.databricks_warehouse_id,
            )
            if not req.persist_connection:
                sess = get_session_secret_store().get(owner_key, aws_resp.id)
                if sess:
                    return self._view(sess[1]["record"])
            stored_aws = await self._owned(owner_key, aws_resp.id)
            return self._view(stored_aws)

        if req.provider != CloudProvider.AZURE:
            raise _err(
                400, "UNSUPPORTED_PROVIDER", "Persistent connections support Azure, GCP, and AWS."
            )
        method = req.auth_method or AUTH_SP
        subscription_id = require_guid(req.scope_id, "scope_id (subscription ID)")  # type: ignore[arg-type]
        tenant_id = client_id = secret = None
        if method == AUTH_SP:
            missing = [
                name
                for name, value in (
                    ("azure_tenant_id", req.azure_tenant_id),
                    ("azure_client_id", req.azure_client_id),
                    ("azure_client_secret", req.azure_client_secret),
                )
                if not value
            ]
            if missing:
                raise _err(
                    422,
                    "MISSING_REQUIRED_FIELDS",
                    "Tenant ID, Client ID and Client Secret are required for service principal authentication.",
                    fields=missing,
                )
            tenant_id = require_guid(req.azure_tenant_id or "", "azure_tenant_id")
            client_id = require_guid(req.azure_client_id or "", "azure_client_id")
            secret = req.azure_client_secret.get_secret_value() if req.azure_client_secret else None
        elif method == AUTH_CLI and not self._settings.allow_cli_connections:
            raise _err(
                400,
                "AUTH_METHOD_NOT_AVAILABLE",
                "Azure CLI authentication is available only in local development when explicitly enabled.",
            )
        tenant_id = tenant_id or (
            require_guid(req.azure_tenant_id, "azure_tenant_id") if req.azure_tenant_id else None
        )

        if await self._repo.count(owner_key) >= self._settings.connections_max_per_user:
            raise _err(
                409,
                "CONNECTION_LIMIT_REACHED",
                "Maximum number of connections reached. Delete one first.",
            )

        cipher = (
            self._cipher() if method == AUTH_SP else None
        )  # fail before any cloud call if no key
        validation = await self._validate(
            method,
            tenant_id,
            client_id,
            secret,
            subscription_id,
            req.databricks_workspace_url,
            req.databricks_workspace_id,
            req.fabric_workspace_id,
        )
        validation.pop("token")

        connection_id = str(uuid.uuid4())
        ciphertext = kid = None
        if cipher is not None and secret is not None:
            ciphertext, kid = cipher.encrypt(secret, connection_id, owner_key)
        record = StoredConnection(
            id=connection_id,
            owner_key=owner_key,
            provider=req.provider.value,
            auth_method=method,
            name=req.name.strip(),
            scope_id=subscription_id,
            credential_tenant_id=tenant_id,
            credential_client_id=client_id,
            secret_ciphertext=ciphertext,
            secret_kid=kid,
            integration_config={
                "databricks_workspace_url": req.databricks_workspace_url,
                "databricks_workspace_id": req.databricks_workspace_id,
                "fabric_workspace_id": req.fabric_workspace_id,
            },
            last_validation=validation,
            status=self._overall_status(validation),
            last_validated_at=datetime.now(UTC),
        )
        try:
            stored = await self._repo.add(record)
        except DuplicateConnectionError:
            raise _err(
                409,
                "DUPLICATE_CONNECTION",
                "You already have a connection for this subscription and client.",
            ) from None
        logger.info(
            "connection_created", connection_id=stored.id, provider=stored.provider, method=method
        )
        return self._view(stored)

    async def list(self, owner_key: str) -> list[CloudConnection]:
        return [self._view(r) for r in await self._repo.list(owner_key)]

    async def _owned(self, owner_key: str, connection_id: str) -> StoredConnection:
        record = await self._repo.get(owner_key, connection_id)
        if record is None:  # other users' and unknown ids are indistinguishable
            raise _err(404, "CONNECTION_NOT_FOUND", "The connection was not found.")
        return record

    async def get(self, owner_key: str, connection_id: str) -> CloudConnection:
        return self._view(await self._owned(owner_key, connection_id))

    def _decrypt(self, record: StoredConnection) -> str | None:
        if record.secret_ciphertext is None or record.secret_kid is None:
            return None
        try:
            return self._cipher().decrypt(
                record.secret_ciphertext, record.secret_kid, record.id, record.owner_key
            )
        except VaultError:
            if record.provider == "aws":
                msg = (
                    "The stored AWS credential cannot be read (encryption key or owner binding changed). "
                    "Enter replacement AWS credentials in Edit Details."
                )
                raise _err(
                    409,
                    "AWS_CREDENTIAL_UNREADABLE",
                    msg,
                    provider="aws",
                    retryable=False,
                ) from None
            elif record.provider == "gcp":
                msg = (
                    "The stored GCP credential cannot be read (encryption key or owner binding changed). "
                    "Re-enter Service Account credentials in Edit Details."
                )
            else:
                msg = (
                    "The stored Azure credential cannot be read (encryption key or owner binding changed). "
                    "Re-enter the client secret in Edit Details."
                )
            raise _err(
                409, "CREDENTIAL_UNREADABLE", msg, provider=record.provider, retryable=False
            ) from None

    async def validate(self, owner_key: str, connection_id: str) -> CloudConnection:
        """Re-validate with the stored credential (decrypted only for this call)."""
        record = await self._owned(owner_key, connection_id)
        if record.provider == "gcp":
            secret = self._decrypt(record)
            if not secret:
                raise _err(
                    400, "MISSING_CREDENTIALS", "Stored GCP Service Account credentials not found."
                )
            from cloud_recommender.services.gcp.connectivity_service import (
                get_gcp_connectivity_service,
            )

            conn_service = get_gcp_connectivity_service()
            test_res = await conn_service.test_connection(
                service_account_json=secret,
                project_id=record.scope_id,
                connection_name=record.name,
            )
            status_str = (
                "connected"
                if test_res.overall_status in ("Connected", "Partially Connected")
                else (
                    "permission_denied"
                    if test_res.overall_status == "Permission Denied"
                    else "auth_failed"
                )
            )
            record.last_validation = {
                "services": [s.model_dump(mode="json") for s in test_res.services],
                "overall_status": test_res.overall_status,
                "warnings": [
                    s.message
                    for s in test_res.services
                    if s.status != GcpServiceConnectivityState.SUCCESS and s.message
                ],
            }
            record.status = status_str
            record.last_validated_at = datetime.now(UTC)
            return self._view(await self._repo.update(record))

        if record.provider == "aws":
            try:
                secret = self._decrypt(record)
            except HTTPException as exc:
                record.status = "auth_failed"
                record.last_validated_at = datetime.now(UTC)
                detail = (
                    exc.detail if isinstance(exc.detail, dict) else {"message": str(exc.detail)}
                )
                record.last_validation = {
                    "services": [],
                    "overall_status": "Auth Failed",
                    "warnings": [str(detail.get("message") or "Stored AWS credential unreadable.")],
                }
                await self._repo.update(record)
                raise
            from cloud_recommender.services.aws.connectivity_service import (
                get_aws_connectivity_service,
            )

            cfg = record.integration_config or {}
            sec_dict: dict[str, Any] = {}
            if secret:
                try:
                    sec_dict = json.loads(secret)
                except Exception:
                    pass
            from cloud_recommender.services.aws.auth_service import AwsAuthenticationError

            aws_conn_service = get_aws_connectivity_service()
            try:
                test_res_aws = await asyncio.wait_for(
                    aws_conn_service.test_connection(
                        account_id=record.scope_id,
                        default_region=record.credential_tenant_id
                        or cfg.get("region")
                        or "eu-north-1",
                        auth_method=record.auth_method,
                        profile_name=cfg.get("profile_name") or cfg.get("aws_profile"),
                        role_arn=sec_dict.get("role_arn") or cfg.get("role_arn"),
                        external_id=sec_dict.get("external_id") or cfg.get("external_id"),
                        access_key_id=sec_dict.get("access_key_id") or cfg.get("access_key_id"),
                        secret_access_key=sec_dict.get("secret_access_key"),
                        session_token=sec_dict.get("session_token"),
                        connection_name=record.name,
                        include_discovery=False,
                    ),
                    timeout=20.0,
                )
            except TimeoutError:
                record.last_validation = {
                    "services": [],
                    "overall_status": "Auth Failed",
                    "warnings": [
                        "AWS STS validation probe timed out after 20 seconds. "
                        "Verify network connectivity or retry."
                    ],
                }
                record.status = "auth_failed"
                record.last_validated_at = datetime.now(UTC)
                return self._view(await self._repo.update(record))
            except AwsAuthenticationError as exc:
                record.last_validation = {
                    "services": [],
                    "overall_status": "Auth Failed",
                    "warnings": [str(exc)],
                }
                record.status = "auth_failed"
                record.last_validated_at = datetime.now(UTC)
                return self._view(await self._repo.update(record))
            aws_status_str = (
                "connected"
                if test_res_aws.overall_status in ("Connected", "Partially Connected")
                else (
                    "permission_denied"
                    if test_res_aws.overall_status == "Permission Denied"
                    else "auth_failed"
                )
            )
            record.last_validation = {
                "services": [s.model_dump(mode="json") for s in test_res_aws.services],
                "overall_status": test_res_aws.overall_status,
                "warnings": [
                    s.message
                    for s in test_res_aws.services
                    if s.status != AwsServiceConnectivityState.SUCCESS and s.message
                ],
            }
            record.status = aws_status_str
            record.last_validated_at = datetime.now(UTC)
            return self._view(await self._repo.update(record))

        secret = self._decrypt(record)
        cfg = record.integration_config
        validation = await self._validate(
            record.auth_method,
            record.credential_tenant_id,
            record.credential_client_id,
            secret,
            record.scope_id,
            cfg.get("databricks_workspace_url"),
            cfg.get("databricks_workspace_id"),
            cfg.get("fabric_workspace_id"),
        )
        validation.pop("token")
        record.last_validation = validation
        record.status = self._overall_status(validation)
        record.last_validated_at = datetime.now(UTC)
        return self._view(await self._repo.update(record))

    async def update(
        self, owner_key: str, connection_id: str, req: UpdateConnectionRequest
    ) -> CloudConnection:
        """Rename / change integrations / rotate the secret. Revalidated BEFORE anything is saved."""
        record = await self._owned(owner_key, connection_id)
        if record.provider == "aws":
            cfg = dict(record.integration_config or {})
            if req.name:
                record.name = req.name.strip()
            if req.aws_region:
                cfg["region"] = req.aws_region.strip()
                record.credential_tenant_id = req.aws_region.strip()
            for key in (
                "databricks_workspace_url",
                "databricks_workspace_id",
                "fabric_workspace_id",
            ):
                value = getattr(req, key)
                if value is not None:
                    cfg[key] = value or None
            record.integration_config = cfg
            has_new_creds = bool(
                req.aws_access_key_id
                or (req.aws_secret_access_key and req.aws_secret_access_key.get_secret_value())
                or req.aws_role_arn
            )
            if has_new_creds:
                return await self.renew_connection(
                    owner_key,
                    connection_id,
                    {
                        "name": req.name,
                        "aws_auth_method": req.aws_auth_method
                        or ("iam_role" if req.aws_role_arn else "access_keys"),
                        "aws_access_key_id": req.aws_access_key_id,
                        "aws_secret_access_key": (
                            req.aws_secret_access_key.get_secret_value()
                            if req.aws_secret_access_key
                            else None
                        ),
                        "aws_session_token": (
                            req.aws_session_token.get_secret_value()
                            if req.aws_session_token
                            else None
                        ),
                        "aws_role_arn": req.aws_role_arn,
                        "aws_external_id": req.aws_external_id,
                        "aws_region": req.aws_region,
                        "credential_expires_at": req.credential_expires_at,
                    },
                )
            saved = await self._repo.update(record)
            return self._view(saved)
        target_method = req.auth_method or record.auth_method
        if target_method == AUTH_CLI and self._settings.is_production():  # type: ignore[attr-defined]
            raise _err(
                403,
                "CLI_DISABLED_IN_PRODUCTION",
                "Azure CLI authentication is only available in local development.",
            )
        client_id = record.credential_client_id
        if req.azure_client_id:
            client_id = require_guid(req.azure_client_id, "azure_client_id")
        new_secret = req.azure_client_secret.get_secret_value() if req.azure_client_secret else None
        secret: str | None = None
        if target_method == AUTH_SP:
            secret = new_secret if new_secret is not None else self._decrypt(record)
        cfg = dict(record.integration_config)
        for key in ("databricks_workspace_url", "databricks_workspace_id", "fabric_workspace_id"):
            value = getattr(req, key)
            if value is not None:
                cfg[key] = value or None
        validation = await self._validate(
            target_method,
            record.credential_tenant_id,
            client_id,
            secret,
            record.scope_id,
            cfg.get("databricks_workspace_url"),
            cfg.get("databricks_workspace_id"),
            cfg.get("fabric_workspace_id"),
        )
        validation.pop("token")
        if target_method == AUTH_SP and new_secret is not None:
            record.secret_ciphertext, record.secret_kid = self._cipher().encrypt(
                new_secret, record.id, owner_key
            )
        record.auth_method = target_method
        record.credential_client_id = client_id
        record.integration_config = cfg
        if req.name:
            record.name = req.name.strip()
        record.last_validation = validation
        record.status = self._overall_status(validation)
        record.last_validated_at = datetime.now(UTC)
        try:
            saved = await self._repo.update(record)
        except DuplicateConnectionError:
            raise _err(
                409, "DUPLICATE_CONNECTION", "Another connection already uses this client."
            ) from None
        logger.info("connection_updated", connection_id=saved.id, rotated=new_secret is not None)
        return self._view(saved)

    async def delete(self, owner_key: str, connection_id: str) -> None:
        if not await self._repo.delete(owner_key, connection_id):
            raise _err(404, "CONNECTION_NOT_FOUND", "The connection was not found.")
        if self._sessions is not None:
            self._sessions.discard(connection_id)  # drop any cached Azure token immediately
        logger.info("connection_deleted", connection_id=connection_id)

    # ------------------------------------------------------- use by data endpoints

    async def activate_session(self, owner_key: str, connection_id: str) -> AzureSession:
        """Mint a fresh Azure token from the stored credential and register it for data calls."""
        if self._sessions is None:
            raise _err(500, "SESSION_STORE_UNAVAILABLE", "Session store is not available.")
        record = await self._owned(owner_key, connection_id)
        secret = self._decrypt(record)
        try:
            token = await self._token(
                record.auth_method,
                record.credential_tenant_id,
                record.credential_client_id,
                secret,
                ARM_SCOPE,
            )
        except AzureCredentialError as exc:
            raise _err(
                502 if exc.upstream else 400,
                "ENTRA_UNAVAILABLE" if exc.upstream else "STORED_CREDENTIAL_REJECTED",
                exc.message
                + (" Update the connection with a new client secret." if not exc.upstream else ""),
                category=exc.category,
            ) from None
        return self._sessions.create(
            owner_key,
            record.credential_tenant_id or "",
            record.credential_client_id or "",
            token,
            connection_id=record.id,
        )

    # ------------------------------------------------------------- GCP Methods

    async def create_gcp(
        self,
        owner_key: str,
        name: str,
        project_id: str,
        service_account_json: str,
    ) -> GcpConnectionResponse:
        if not name or not name.strip() or len(name.strip()) < 2 or len(name.strip()) > 100:
            raise _err(
                422,
                "INVALID_CONNECTION_NAME",
                "Connection name must be between 2 and 100 characters.",
            )
        clean_project = (project_id or "").strip()
        if not clean_project or len(clean_project) < 4 or len(clean_project) > 30:
            raise _err(
                422,
                "INVALID_PROJECT_ID",
                "GCP project ID must be between 4 and 30 characters.",
            )

        existing = await self._repo.list(owner_key)
        for ec in existing:
            if ec.provider == "gcp" and ec.scope_id.lower() == clean_project.lower():
                raise _err(
                    409,
                    "DUPLICATE_CONNECTION",
                    f"A connection for GCP project '{clean_project}' already exists.",
                )

        from cloud_recommender.services.gcp.connectivity_service import (
            get_gcp_connectivity_service,
        )

        conn_service = get_gcp_connectivity_service()
        test_res = await conn_service.test_connection(
            service_account_json=service_account_json,
            project_id=clean_project,
            connection_name=name.strip(),
        )
        if not test_res.success and test_res.overall_status in (
            "Authentication Failed",
            "Permission Denied",
        ):
            raise _err(
                400,
                "GCP_VALIDATION_FAILED",
                test_res.error_summary
                or f"Failed to validate GCP project '{project_id}': {test_res.overall_status}",
            )

        if await self._repo.count(owner_key) >= self._settings.connections_max_per_user:
            raise _err(
                409,
                "CONNECTION_LIMIT_REACHED",
                "Maximum number of connections reached. Delete one first.",
            )

        cipher = self._cipher()
        connection_id = str(uuid.uuid4())
        ciphertext, kid = cipher.encrypt(service_account_json.strip(), connection_id, owner_key)

        status_str = (
            "connected"
            if test_res.overall_status in ("Connected", "Partially Connected")
            else (
                "permission_denied"
                if test_res.overall_status == "Permission Denied"
                else "auth_failed"
            )
        )
        record = StoredConnection(
            id=connection_id,
            owner_key=owner_key,
            provider="gcp",
            auth_method="service_account",
            name=name.strip(),
            scope_id=test_res.project_id,
            credential_tenant_id=None,
            credential_client_id=test_res.client_email,
            secret_ciphertext=ciphertext,
            secret_kid=kid,
            integration_config={
                "private_key_id": test_res.private_key_id,
                "client_email": test_res.client_email,
                "token_uri": "https://oauth2.googleapis.com/token",
            },
            last_validation={
                "services": [s.model_dump(mode="json") for s in test_res.services],
                "overall_status": test_res.overall_status,
                "warnings": [
                    s.message
                    for s in test_res.services
                    if s.status != GcpServiceConnectivityState.SUCCESS and s.message
                ],
            },
            status=status_str,
            last_validated_at=datetime.now(UTC),
        )
        try:
            stored = await self._repo.add(record)
        except DuplicateConnectionError:
            raise _err(
                409,
                "DUPLICATE_CONNECTION",
                "You already have a connection for this GCP project and Service Account.",
            ) from None
        logger.info(
            "gcp_connection_created",
            connection_id=stored.id,
            project_id=stored.scope_id,
            client_email=stored.credential_client_id,
        )
        return to_gcp_connection_response(stored)

    async def list_gcp(self, owner_key: str) -> builtins.list[GcpConnectionResponse]:
        records = await self._repo.list(owner_key)
        return [to_gcp_connection_response(r) for r in records if r.provider == "gcp"]

    async def get_gcp(self, owner_key: str, connection_id: str) -> GcpConnectionResponse:
        record = await self._owned(owner_key, connection_id)
        if record.provider != "gcp":
            raise _err(
                404,
                "CONNECTION_NOT_FOUND",
                f"Connection '{connection_id}' is not a GCP connection.",
            )
        return to_gcp_connection_response(record)

    async def decrypt_gcp_secret(
        self, owner_key: str, connection_id: str
    ) -> tuple[StoredConnection, str]:
        record = await self._owned(owner_key, connection_id)
        if record.provider != "gcp":
            raise _err(
                404,
                "CONNECTION_NOT_FOUND",
                f"Connection '{connection_id}' is not a GCP connection.",
            )
        secret = self._decrypt(record)
        if not secret:
            raise _err(
                400, "MISSING_CREDENTIALS", "Stored GCP Service Account credentials not found."
            )
        return record, secret

    # ------------------------------------------------------------- AWS Methods

    async def create_aws(
        self,
        owner_key: str,
        name: str,
        account_id: str = "",
        default_region: str = "eu-north-1",
        auth_method: str = "access_keys",
        profile_name: str | None = None,
        role_arn: str | None = None,
        external_id: str | None = None,
        access_key_id: str | None = None,
        secret_access_key: str | None = None,
        session_token: str | None = None,
        persist_connection: bool = True,
        databricks_workspace_url: str | None = None,
        databricks_auth_method: str = "oauth_m2m",
        databricks_client_id: str | None = None,
        databricks_client_secret: str | None = None,
        databricks_warehouse_id: str | None = None,
    ) -> AwsConnectionResponse:
        if not name or not name.strip() or len(name.strip()) < 2 or len(name.strip()) > 100:
            raise _err(
                422,
                "INVALID_CONNECTION_NAME",
                "Connection name must be between 2 and 100 characters.",
            )
        clean_account = (account_id or "").strip()
        if clean_account and not re.match(r"^\d{12}$", clean_account):
            raise _err(
                422,
                "INVALID_ACCOUNT_ID",
                "AWS Account ID must be a 12-digit number.",
            )

        from cloud_recommender.services.aws.connectivity_service import (
            get_aws_connectivity_service,
        )

        conn_service = get_aws_connectivity_service()
        test_res = await conn_service.test_connection(
            account_id=clean_account or None,
            default_region=default_region,
            auth_method=auth_method,
            profile_name=profile_name,
            role_arn=role_arn,
            external_id=external_id,
            access_key_id=access_key_id,
            secret_access_key=secret_access_key,
            session_token=session_token,
            connection_name=name.strip(),
            include_discovery=False,
        )
        if not test_res.success and test_res.overall_status in (
            "Authentication Failed",
            "Access Denied",
        ):
            raise _err(
                400,
                "AWS_VALIDATION_FAILED",
                test_res.error_summary
                or f"Failed to validate AWS account '{clean_account or 'unknown'}': {test_res.overall_status}",
            )

        discovered_account = test_res.account_id or clean_account
        if persist_connection:
            existing = await self._repo.list(owner_key)
            for ec in existing:
                if ec.provider == "aws" and ec.scope_id.lower() == discovered_account.lower():
                    raise _err(
                        409,
                        "DUPLICATE_CONNECTION",
                        f"A connection for AWS account '{discovered_account}' already exists.",
                    )
            if await self._repo.count(owner_key) >= self._settings.connections_max_per_user:
                raise _err(
                    409,
                    "CONNECTION_LIMIT_REACHED",
                    "Maximum number of connections reached. Delete one first.",
                )

        # Optional Databricks child integration (independent; failure never invalidates AWS)
        child_integrations: dict[str, Any] | None = None
        if databricks_workspace_url:
            dbx_state = "not_configured"
            dbx_msg = "Databricks URL configured; OAuth M2M credentials not supplied."
            if (
                databricks_auth_method == "oauth_m2m"
                and databricks_client_id
                and databricks_client_secret
            ):
                try:
                    async with httpx.AsyncClient(timeout=8.0) as dbx_http:
                        r = await dbx_http.get(
                            f"{databricks_workspace_url.rstrip('/')}/api/2.0/clusters/list-node-types"
                        )
                        if r.status_code in (401, 403):
                            dbx_state = "auth_failed"
                            dbx_msg = "Databricks endpoint reachable; OAuth M2M token validation required."
                        else:
                            dbx_state = "connected"
                            dbx_msg = "Databricks workspace endpoint reachable."
                except Exception as exc:
                    dbx_state = "unavailable"
                    dbx_msg = f"Databricks reachability check failed ({type(exc).__name__}); AWS connection remains valid."
            child_integrations = {
                "databricks": {
                    "workspace_url": databricks_workspace_url.rstrip("/"),
                    "auth_method": databricks_auth_method,
                    "client_id": databricks_client_id,
                    "warehouse_id": databricks_warehouse_id,
                    "status": dbx_state,
                    "message": dbx_msg,
                }
            }

        connection_id = str(uuid.uuid4())
        secret_payload = json.dumps(
            {
                "secret_access_key": secret_access_key or "",
                "session_token": session_token or "",
                "databricks_client_secret": databricks_client_secret or "",
            }
        )

        status_str = (
            "connected"
            if test_res.overall_status in ("Connected", "Partially Connected")
            else (
                "permission_denied" if test_res.overall_status == "Access Denied" else "auth_failed"
            )
        )
        if not persist_connection:
            session_record = StoredConnection(
                id=connection_id,
                owner_key=owner_key,
                provider="aws",
                auth_method=auth_method,
                name=name.strip(),
                scope_id=discovered_account,
                credential_tenant_id=None,
                credential_client_id=test_res.arn,
                secret_ciphertext=b"",
                secret_kid="session-only",
                integration_config={
                    "profile_name": profile_name,
                    "role_arn": role_arn,
                    "external_id": external_id,
                    "access_key_id": access_key_id,
                    "default_region": default_region,
                    "session_only": True,
                    **(child_integrations or {}),
                },
                last_validation={
                    "services": [s.model_dump(mode="json") for s in test_res.services],
                    "overall_status": test_res.overall_status,
                    "warnings": [
                        s.message
                        for s in test_res.services
                        if s.status != AwsServiceConnectivityState.SUCCESS and s.message
                    ],
                },
                status=status_str,
                last_validated_at=datetime.now(UTC),
            )
            get_session_secret_store().put(
                owner_key, connection_id, secret_payload, {"record": session_record}
            )
            return to_aws_connection_response(session_record)

        # Enforce the production Key Vault fail-closed policy, but encrypt with the manager's own
        # cipher: decrypt_aws_secret/_decrypt read with self._cipher(), so both sides must share it.
        VaultBackedSecretStore(self._settings)
        ciphertext, kid = self._cipher().encrypt(secret_payload, connection_id, owner_key)
        record = StoredConnection(
            id=connection_id,
            owner_key=owner_key,
            provider="aws",
            auth_method=auth_method,
            name=name.strip(),
            scope_id=discovered_account,
            credential_tenant_id=None,
            credential_client_id=test_res.arn,
            secret_ciphertext=ciphertext,
            secret_kid=kid,
            integration_config={
                "profile_name": profile_name,
                "role_arn": role_arn,
                "external_id": external_id,
                "access_key_id": access_key_id,
                "default_region": default_region,
                **(child_integrations or {}),
            },
            last_validation={
                "services": [s.model_dump(mode="json") for s in test_res.services],
                "overall_status": test_res.overall_status,
                "warnings": [
                    s.message
                    for s in test_res.services
                    if s.status != AwsServiceConnectivityState.SUCCESS and s.message
                ],
            },
            status=status_str,
            last_validated_at=datetime.now(UTC),
        )
        try:
            stored = await self._repo.add(record)
        except DuplicateConnectionError:
            raise _err(
                409,
                "DUPLICATE_CONNECTION",
                "You already have a connection for this AWS account.",
            ) from None
        logger.info(
            "aws_connection_created",
            connection_id=stored.id,
            account_id=stored.scope_id,
            arn=stored.credential_client_id,
        )
        return to_aws_connection_response(stored)

    async def disconnect(self, owner_key: str, connection_id: str) -> CloudConnection:
        """Disconnect an owned or session-only connection without losing saved config."""
        if get_session_secret_store().delete(owner_key, connection_id):
            return CloudConnection(
                id=connection_id,
                name="Session Connection",
                provider=CloudProvider.AWS,
                scope_id="disconnected",
                display_name="Disconnected Session",
                auth_method="session_only",
                status="ready_to_connect",
                is_live=False,
                ownership="owned",
            )
        record = await self._owned(owner_key, connection_id)
        record.status = "ready_to_connect"
        record.last_validation = {
            **(record.last_validation or {}),
            "warnings": ["Disconnected by user; saved configuration retained."],
        }
        updated = await self._repo.update(record)
        return self._view(updated)

    async def list_aws(self, owner_key: str) -> builtins.list[AwsConnectionResponse]:
        records = await self._repo.list(owner_key)
        return [to_aws_connection_response(r) for r in records if r.provider == "aws"]

    async def get_aws(self, owner_key: str, connection_id: str) -> AwsConnectionResponse:
        record = await self._owned(owner_key, connection_id)
        if record.provider != "aws":
            raise _err(
                404,
                "CONNECTION_NOT_FOUND",
                f"Connection '{connection_id}' is not an AWS connection.",
            )
        return to_aws_connection_response(record)

    async def get_owned_aws_record(self, owner_key: str, connection_id: str) -> StoredConnection:
        """Return an owned AWS connection metadata record without decrypting secrets."""
        record = await self._owned(owner_key, connection_id)
        if record.provider != "aws":
            raise _err(
                404,
                "CONNECTION_NOT_FOUND",
                f"Connection '{connection_id}' is not an AWS connection.",
            )
        return record

    async def decrypt_aws_secret(
        self, owner_key: str, connection_id: str
    ) -> tuple[StoredConnection, dict[str, Any]]:
        record = await self._owned(owner_key, connection_id)
        if record.provider != "aws":
            raise _err(
                404,
                "CONNECTION_NOT_FOUND",
                f"Connection '{connection_id}' is not an AWS connection.",
            )
        secret = self._decrypt(record)
        data: dict[str, Any] = {}
        if secret:
            try:
                data = json.loads(secret)
            except Exception:
                pass
        return record, data

    async def renew_connection(
        self, owner_key: str, connection_id: str, payload: dict[str, Any]
    ) -> CloudConnection:
        """In-place credential renewal using the same connection UUID (D2)."""
        record = await self._owned(owner_key, connection_id)
        now_utc = datetime.now(UTC)

        if record.provider == "aws":
            from cloud_recommender.services.aws.connectivity_service import (
                get_aws_connectivity_service,
            )

            svc = get_aws_connectivity_service()
            ak = payload.get("aws_access_key_id")
            sk = payload.get("aws_secret_access_key")
            st = payload.get("aws_session_token")
            role_arn = payload.get("aws_role_arn")
            ext_id = payload.get("aws_external_id")
            raw_method = str(payload.get("aws_auth_method") or "").strip()
            if raw_method:
                auth_method = raw_method
            elif ak and sk:
                auth_method = "access_keys"
            elif role_arn:
                auth_method = "iam_role"
            elif record.auth_method and record.auth_method != "profile":
                auth_method = record.auth_method
            else:
                auth_method = "access_keys"
            region = str(
                payload.get("aws_region")
                or record.credential_tenant_id
                or (record.integration_config or {}).get("region")
                or "eu-north-1"
            )

            test_res = await svc.test_connection(
                account_id=record.scope_id,
                default_region=region,
                auth_method=auth_method,
                role_arn=role_arn,
                external_id=ext_id,
                access_key_id=ak,
                secret_access_key=sk,
                session_token=st,
                connection_name=str(payload.get("name") or record.name),
                include_discovery=False,
            )
            if not test_res.success:
                raise _err(
                    400,
                    "RENEWAL_VALIDATION_FAILED",
                    test_res.message or "AWS credential validation failed.",  # type: ignore[attr-defined]
                )
            if test_res.account_id and test_res.account_id != record.scope_id:
                raise _err(
                    409,
                    "SCOPE_MISMATCH",
                    f"Renewed credentials belong to AWS account {test_res.account_id}, not {record.scope_id}. Create a separate connection.",
                )
            secret_payload = json.dumps(
                {
                    "auth_method": auth_method,
                    "access_key_id": ak,
                    "secret_access_key": sk,
                    "session_token": st,
                    "role_arn": role_arn,
                    "external_id": ext_id,
                }
            )
            ciphertext, kid = self._cipher().encrypt(secret_payload, record.id, owner_key)
            cfg = dict(record.integration_config or {})
            cfg["region"] = region
            if ak:
                cfg["access_key_id"] = ak
            if role_arn:
                cfg["role_arn"] = role_arn
            if ext_id:
                cfg["external_id"] = ext_id
            if auth_method != "profile":
                cfg.pop("profile_name", None)
            if payload.get("name"):
                record.name = str(payload["name"]).strip()
            record.credential_tenant_id = region
            record.integration_config = cfg
            record.secret_ciphertext = ciphertext
            record.secret_kid = kid
            record.auth_method = auth_method
            record.status = "connected"
            record.last_validated_at = now_utc
            exp_raw = payload.get("credential_expires_at")
            exp_dt: datetime | None = getattr(record, "credential_expires_at", None)
            if isinstance(exp_raw, str) and exp_raw.strip():
                try:
                    exp_dt = datetime.fromisoformat(exp_raw.strip().replace("Z", "+00:00"))
                    if hasattr(record, "credential_expires_at"):
                        record.credential_expires_at = exp_dt
                except ValueError:
                    pass
            elif exp_raw is None and st:
                exp_dt = None
                if hasattr(record, "credential_expires_at"):
                    record.credential_expires_at = None
            record.last_validation = {
                **(record.last_validation or {}),
                "services": [
                    {
                        "service": "sts",
                        "service_name": "AWS Security Token Service (STS)",
                        "status": "SUCCESS",
                        "details": {"account_id": test_res.account_id or record.scope_id},
                    }
                ],
                "overall_status": "Connected",
                "renewed_at": now_utc.isoformat(),
                "credential_expires_at": exp_dt.isoformat() if exp_dt else exp_raw,
                "warnings": [],
            }
            updated = await self._repo.update(record)
            return self._view(updated)

        if record.provider == "azure":
            from cloud_recommender.services.azure_live.credentials import (
                AzureCredentialError,
                acquire_service_principal_token,
            )

            t_id = str(payload.get("azure_tenant_id") or record.credential_tenant_id or "").strip()
            c_id = str(payload.get("azure_client_id") or record.credential_client_id or "").strip()
            c_sec = str(payload.get("azure_client_secret") or "").strip()
            sub_id = str(payload.get("azure_subscription_id") or record.scope_id).strip()
            if sub_id.lower() != record.scope_id.lower():
                raise _err(
                    409,
                    "SCOPE_MISMATCH",
                    f"Renewed credentials target subscription {sub_id}, not {record.scope_id}. Create a separate connection.",
                )
            if not (t_id and c_id and c_sec):
                raise _err(
                    422,
                    "MISSING_CREDENTIALS",
                    "Tenant ID, Client ID, and Client Secret are required.",
                )
            try:
                tok = await acquire_service_principal_token(
                    authority_url=self._settings.azure_authority_url,
                    tenant_id=t_id,
                    client_id=c_id,
                    client_secret=c_sec,
                    timeout=float(self._settings.azure_live_request_timeout_seconds),
                    transport=self._transport,
                )
            except AzureCredentialError as exc:
                raise _err(400, "RENEWAL_VALIDATION_FAILED", exc.message) from None

            ciphertext, kid = self._cipher().encrypt(c_sec, record.id, owner_key)
            record.credential_tenant_id = t_id
            record.credential_client_id = c_id
            record.secret_ciphertext = ciphertext
            record.secret_kid = kid
            record.status = "connected"
            record.last_validated_at = now_utc
            record.last_validation = {
                **(record.last_validation or {}),
                "renewed_at": now_utc.isoformat(),
                "token_expires_at": datetime.fromtimestamp(tok.expires_at, UTC).isoformat(),
                "warnings": [],
            }
            updated = await self._repo.update(record)
            return self._view(updated)

        raise _err(
            422,
            "RENEWAL_NOT_SUPPORTED",
            f"In-place renewal is not supported for {record.provider}.",
        )

    # ----------------------------------------------------------------- Phase 05.8-D lifecycle

    async def rotate_credentials(
        self,
        owner_key: str,
        connection_id: str,
        payload: dict[str, Any],
    ) -> dict[str, Any]:
        """Atomically validate and rotate credentials, preserving existing working secrets on failure."""
        record = await self._owned(owner_key, connection_id)
        now_utc = datetime.now(UTC)

        if record.provider == "azure":
            from cloud_recommender.services.azure_live.autonomous_auth import (
                get_autonomous_azure_auth,
            )
            from cloud_recommender.services.azure_live.credentials import AzureCredentialError

            t_id = str(payload.get("azure_tenant_id") or record.credential_tenant_id or "").strip()
            c_id = str(payload.get("azure_client_id") or record.credential_client_id or "").strip()
            c_sec = str(payload.get("azure_client_secret") or "").strip()
            cert_pem = str(payload.get("azure_certificate_pem") or "").strip()
            method = (
                str(payload.get("auth_method") or record.auth_method or "service_principal")
                .strip()
                .lower()
            )
            secret_material = c_sec or cert_pem
            if not (t_id and c_id and secret_material):
                raise _err(
                    422,
                    "MISSING_CREDENTIALS",
                    "Azure credential rotation requires Tenant ID, Client ID, and Client Secret or Certificate.",
                )
            try:
                tok_info = get_autonomous_azure_auth().get_access_token(
                    tenant_id=owner_key,
                    connection_id=record.id,
                    auth_method=method,
                    app_env=self._settings.app_env,
                    azure_tenant_id=t_id,
                    client_id=c_id,
                    client_secret=c_sec or None,
                    certificate_pem=cert_pem.encode("utf-8") if cert_pem else None,
                    credential_version=(record.credential_version or 1) + 1,
                )
            except AzureCredentialError as exc:
                raise _err(400, "ROTATION_VALIDATION_FAILED", exc.message) from None

            ciphertext, kid = self._cipher().encrypt(secret_material, record.id, owner_key)
            record.auth_method = method
            record.credential_tenant_id = t_id
            record.credential_client_id = c_id
            record.secret_ciphertext = ciphertext
            record.secret_kid = kid
            record.credential_version = (record.credential_version or 1) + 1
            record.credential_rotation_at = now_utc
            record.credential_expires_at = payload.get("credential_expires_at")
            record.status = "connected"
            record.authentication_status = "CONNECTED"
            record.failure_category = None
            record.last_validated_at = now_utc
            get_autonomous_azure_auth().invalidate_connection(owner_key, record.id)
            updated = await self._repo.update(record)
            return {
                "connection_id": updated.id,
                "status": "CONNECTED",
                "authentication_status": "CONNECTED",
                "credential_version": updated.credential_version,
                "credential_expires_at": updated.credential_expires_at,
                "message": "Azure credentials rotated and validated successfully.",
                "details": {"token_expires_at": tok_info["token_expires_at"].isoformat()},
            }

        if record.provider == "aws":
            from cloud_recommender.services.aws.auth_service import AwsAuthenticationError
            from cloud_recommender.services.aws.autonomous_auth import get_autonomous_aws_auth

            method = (
                str(payload.get("auth_method") or record.auth_method or "cross_account_role")
                .strip()
                .lower()
            )
            role_arn = str(payload.get("aws_role_arn") or record.role_arn or "").strip() or None
            ext_id = str(payload.get("aws_external_id") or record.external_id or "").strip() or None
            ak = str(payload.get("aws_access_key_id") or "").strip() or None
            sk = str(payload.get("aws_secret_access_key") or "").strip() or None
            st = str(payload.get("aws_session_token") or "").strip() or None
            region = (
                record.credential_tenant_id
                or (record.integration_config or {}).get("region")
                or "eu-north-1"
            )

            try:
                sess_info = get_autonomous_aws_auth().resolve_session(
                    tenant_id=owner_key,
                    connection_id=record.id,
                    auth_method=method,
                    app_env=self._settings.app_env,
                    region_name=region,
                    expected_account_id=record.scope_id,
                    role_arn=role_arn,
                    external_id=ext_id,
                    access_key_id=ak,
                    secret_access_key=sk,
                    session_token=st,
                    credential_version=(record.credential_version or 1) + 1,
                )
            except AwsAuthenticationError as exc:
                raise _err(400, exc.error_code or "ROTATION_VALIDATION_FAILED", str(exc)) from None

            sec_blob = json.dumps(
                {
                    k: v
                    for k, v in {
                        "role_arn": role_arn,
                        "external_id": ext_id,
                        "access_key_id": ak,
                        "secret_access_key": sk,
                        "session_token": st,
                    }.items()
                    if v is not None
                }
            )
            ciphertext, kid = self._cipher().encrypt(sec_blob, record.id, owner_key)
            record.auth_method = method
            record.role_arn = role_arn
            record.external_id = ext_id
            record.secret_ciphertext = ciphertext
            record.secret_kid = kid
            record.credential_version = (record.credential_version or 1) + 1
            record.credential_rotation_at = now_utc
            record.credential_expires_at = sess_info.get("expires_at")
            record.status = "connected"
            record.authentication_status = "CONNECTED"
            record.failure_category = None
            record.last_validated_at = now_utc
            get_autonomous_aws_auth().invalidate_connection(owner_key, record.id)
            updated = await self._repo.update(record)
            return {
                "connection_id": updated.id,
                "status": "CONNECTED",
                "authentication_status": "CONNECTED",
                "credential_version": updated.credential_version,
                "credential_expires_at": updated.credential_expires_at,
                "message": "AWS credentials rotated and verified via STS.",
                "details": {
                    "account_id": sess_info["account_id"],
                    "renewable": sess_info["renewable"],
                },
            }

        raise _err(
            422, "ROTATION_NOT_SUPPORTED", f"Rotation is not supported for {record.provider}."
        )

    async def set_connection_enabled(
        self, owner_key: str, connection_id: str, *, enabled: bool
    ) -> dict[str, Any]:
        """Disable or re-enable a connection without deleting historical data."""
        record = await self._owned(owner_key, connection_id)
        now_utc = datetime.now(UTC)
        if enabled:
            record.disabled_at = None
            record.status = "connected"
            record.authentication_status = "CONNECTED"
            msg = "Connection re-enabled."
        else:
            record.disabled_at = now_utc
            record.status = "disabled"
            record.authentication_status = "DISABLED"
            msg = "Connection disabled; scheduled background ingestion paused."
        updated = await self._repo.update(record)
        return {
            "connection_id": updated.id,
            "status": "CONNECTED" if enabled else "DISABLED",
            "authentication_status": "CONNECTED" if enabled else "DISABLED",
            "credential_version": updated.credential_version,
            "disabled_at": updated.disabled_at,
            "message": msg,
        }

    async def archive_connection(self, owner_key: str, connection_id: str) -> dict[str, Any]:
        """Archive a connection while preserving historical billing and audit lineage."""
        record = await self._owned(owner_key, connection_id)
        now_utc = datetime.now(UTC)
        record.archived_at = now_utc
        record.disabled_at = record.disabled_at or now_utc
        record.status = "disabled"
        record.authentication_status = "DISABLED"
        updated = await self._repo.update(record)
        return {
            "connection_id": updated.id,
            "status": "DISABLED",
            "authentication_status": "DISABLED",
            "credential_version": updated.credential_version,
            "disabled_at": updated.disabled_at,
            "archived_at": updated.archived_at,
            "message": "Connection archived with historical records preserved.",
        }


def is_persistent_connection_id(value: str) -> bool:
    return is_guid(value)
