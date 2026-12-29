"""Application configuration management using Pydantic Settings."""

import logging
import os
import re
import sys
from collections.abc import Mapping
from decimal import Decimal
from functools import lru_cache
from pathlib import Path
from typing import Annotated, Any, Literal

import structlog
from dotenv import dotenv_values
from pydantic import Field, SecretStr, field_validator, model_validator
from pydantic_settings import BaseSettings, NoDecode, SettingsConfigDict

_GUID_PATTERN = re.compile(
    r"^[0-9a-fA-F]{8}-[0-9a-fA-F]{4}-[0-9a-fA-F]{4}-[0-9a-fA-F]{4}-[0-9a-fA-F]{12}$"
)
_INSECURE_SECRET_MARKERS: tuple[str, ...] = (
    "insecure",
    "default",
    "placeholder",
    "changeme",
    "change-me",
    "change_me",
    "change-in-production",
    "replace",
    "your_",
    "your-",
    "xxx",
    "example",
    "{{secrets/",
)
MIN_PRODUCTION_SECRET_LENGTH = 32
_LOCAL_ORIGIN_PATTERN = re.compile(
    r"^https?://(localhost|127\.0\.0\.1|0\.0\.0\.0|\[::1\])(:\d+)?(/.*)?$", re.IGNORECASE
)


VALID_APP_ENVIRONMENTS: tuple[str, ...] = ("development", "testing", "staging", "production")
# Environment variables set by hosting platforms. Development authentication is refused when any
# of them is present, so a dev flag copied into a hosted deployment cannot take effect.
HOSTED_RUNTIME_MARKERS: tuple[str, ...] = (
    "CONTAINER_APP_NAME",
    "WEBSITE_SITE_NAME",
    "DATABRICKS_APP_PORT",
    "KUBERNETES_SERVICE_HOST",
    "FUNCTIONS_WORKER_RUNTIME",
)


def is_hosted_runtime() -> bool:
    """Return True when the process appears to run on a managed hosting platform."""
    return any(os.environ.get(marker) for marker in HOSTED_RUNTIME_MARKERS)


class InsecureConfigurationError(RuntimeError):
    """Raised at startup when production security settings are missing or unsafe.

    Deliberately NOT a ``ValueError``: pydantic echoes ``input_value`` for ValueErrors raised in
    validators, which would copy secret values into logs. Messages here name variables only.
    """


def is_insecure_secret(value: str | None) -> bool:
    """Return True when a secret is missing, too short, low-entropy or a known placeholder."""
    if value is None:
        return True
    cleaned = value.strip()
    if len(cleaned) < MIN_PRODUCTION_SECRET_LENGTH or len(set(cleaned)) < 8:
        return True
    lowered = cleaned.lower()
    return any(marker in lowered for marker in _INSECURE_SECRET_MARKERS)


def is_local_origin(origin: str) -> bool:
    """Return True for localhost / loopback CORS origins."""
    return bool(_LOCAL_ORIGIN_PATTERN.match(origin.strip()))


# backend/src/cloud_recommender/core/config.py -> parents[4] is the repository root.
_REPO_ROOT = Path(__file__).resolve().parents[4]


def resolve_env_files(
    repo_root: Path = _REPO_ROOT, environ: Mapping[str, str] | None = None
) -> tuple[str, ...]:
    """Absolute ``.env`` files to load, independent of the launch directory (repo root or backend/).

    Deterministic config isolation (Phase 05.8-H.2): the files are resolved to absolute paths so the
    repository-root and ``backend/`` working directories load the SAME configuration, and the lookup
    is disabled entirely under ``APP_ENV=testing`` so automated tests never ingest a developer's real
    ``.env`` (which carries CORS origins and cloud secrets). Priority is unchanged (later overrides
    earlier): repo-root ``.env`` then ``backend/.env``. Deployment behaviour is preserved: a non-test
    runtime still loads the documented files, now regardless of the directory it was started from.
    """
    env = os.environ if environ is None else environ
    if env.get("APP_ENV", "").strip().lower() == "testing":
        return ()
    candidates = (repo_root / ".env", repo_root / "backend" / ".env")
    return tuple(str(p) for p in candidates if p.is_file())


class Settings(BaseSettings):
    """Central application settings validated at runtime."""

    # Application Core
    app_name: str = Field(default="cloud-recommender", description="Application service name")
    # APP_ENV must be provided explicitly (enforced by ``require_explicit_environment``); the
    # default exists only to satisfy typing and is never used to start the application.
    app_env: Literal["development", "testing", "staging", "production"] = Field(
        default="development",
        description="Application runtime environment (must be set explicitly via APP_ENV).",
    )
    debug: bool = Field(default=False, description="Enable debug mode")
    api_host: str = Field(default="0.0.0.0", description="API server bind host")
    api_port: int = Field(default=8000, ge=1, le=65535, description="API server bind port")
    api_v1_str: str = Field(default="/api/v1", description="Prefix for version 1 API routes")
    # NoDecode: App Service settings are plain strings (comma separated); validate_cors_origins
    # accepts both a JSON array and a comma list. Without it pydantic-settings JSON-decodes first
    # and the app crashes at startup on a comma-separated CORS_ORIGINS.
    cors_origins: Annotated[list[str], NoDecode] = Field(
        default_factory=lambda: [
            "http://localhost:3000",
            "http://127.0.0.1:3000",
            "http://localhost:5173",
            "http://127.0.0.1:5173",
            "http://localhost:5174",
            "http://127.0.0.1:5174",
            "https://app.fabric.microsoft.com",
            "https://true-holly-e4e36b6da6-northcentralus.webapp.fabricapps.net",
        ],
        description="Allowed CORS origins",
    )
    secret_key: str = Field(
        default="insecure-default-development-secret-key-change-in-production",
        description="Application secret key",
    )

    # Simple Application Login & Persistent Sessions (Phase D1)
    app_auth_enabled: bool = Field(
        default=False,
        description="Enable simple username/email + Argon2id password authentication with PostgreSQL sessions.",
    )
    app_bootstrap_username: str = Field(
        default="admin",
        description="Default bootstrap administrator username (overridable via APP_BOOTSTRAP_USERNAME).",
    )
    app_bootstrap_email: str | None = Field(
        default="admin@bizmetric.com",
        description="Default bootstrap administrator email.",
    )
    app_bootstrap_password: SecretStr | None = Field(
        default=None,
        description="Initial bootstrap password supplied via environment / Key Vault (never hardcoded).",
    )
    session_secret: SecretStr | None = Field(
        default=None,
        description="Cryptographic secret for signing/deriving session cookies in production.",
    )
    session_cookie_name: str = Field(default="finops_session")
    csrf_cookie_name: str = Field(default="finops_csrf")
    cookie_samesite: Literal["lax", "none", "strict"] = Field(
        default="lax",
        description=(
            "SameSite attribute for session and CSRF cookies. "
            "Set to 'none' when frontend and backend are on different registrable domains "
            "(requires Secure=true). Keep 'lax' for same-site deployments and local dev."
        ),
    )
    session_ttl_hours: int = Field(default=12, ge=1, le=168)
    remember_me_days: int = Field(default=14, ge=1, le=90)

    # Microsoft Entra ID Authentication & Authorization
    entra_auth_enabled: bool = Field(
        default=False,
        description="Enable cryptographic Microsoft Entra ID JWT verification for protected API routes.",
    )
    entra_tenant_id: str | None = Field(
        default=None,
        description="Target Microsoft Entra ID tenant GUID (no default; must be configured).",
    )
    entra_audience: str | None = Field(
        default=None,
        description="Expected audience (client ID or API URI) for incoming Entra ID JWTs.",
    )
    entra_required_scopes: Annotated[list[str], NoDecode] = Field(
        default_factory=lambda: ["access_as_user"],
        description=(
            "Delegated scopes (`scp`) accepted for API access; a token needs at least one. "
            "Tokens without `scp` (application tokens) need an application role instead."
        ),
    )
    entra_allowed_client_ids: Annotated[list[str], NoDecode] = Field(
        default_factory=list,
        description=(
            "Approved calling applications (`azp`/`appid` claim GUIDs). Mandatory in production; "
            "when non-empty, tokens from any other client are rejected with 403."
        ),
    )
    entra_jwks_cache_ttl_hours: int = Field(
        default=24,
        ge=1,
        le=168,
        description="Cache time-to-live for Microsoft published JWKS public keys in hours.",
    )

    dev_auth_enabled: bool = Field(
        default=False,
        description=(
            "Explicit opt-in local-development identity used ONLY when Entra auth is disabled "
            "and a request carries no bearer token. Rejected when APP_ENV=production/staging."
        ),
    )
    dev_auth_roles: Annotated[list[str], NoDecode] = Field(
        default_factory=list,
        description=(
            "Application roles granted to the development identity (none by default; add "
            "FinOpsAdmin locally to exercise restricted operations)."
        ),
    )
    # Phase 05.8-H.2 (D1/D2): explicit provisioning, deny by default. Parsed and validated in
    # core/machine_identity.py and services/connections/authorization.py.
    service_principal_login_identities_json: str | None = Field(
        default=None,
        description=(
            "JSON array of explicitly provisioned machine identities allowed to obtain an "
            "application session via POST /auth/connect: "
            '[{"tenant_id": "<guid>", "client_id": "<guid>", "organization": "<org>", '
            '"roles": ["FinOpsAnalyst"]}]. Unlisted service principals are rejected; a successful '
            "cloud authentication never grants application roles by itself."
        ),
    )
    organization_connection_tenants_json: str | None = Field(
        default=None,
        description=(
            "JSON object binding deployment-registered (configuration-defined) connection ids, "
            'such as Databricks workspaces, to their owning organization: {"databricks-azure-dev": '
            '"bizmetric"}. Unbound deployment connections are not visible to any real user.'
        ),
    )

    # Relational Database (PostgreSQL with asyncpg)
    database_url: str = Field(
        default="postgresql+asyncpg://postgres:postgres@localhost:5432/cloud_recommender",
        description="PostgreSQL async connection URI",
    )
    db_pool_size: int = Field(default=10, ge=1, le=50, description="DB connection pool size")
    db_max_overflow: int = Field(
        default=20, ge=0, le=50, description="DB connection pool max overflow"
    )
    db_echo: bool = Field(default=False, description="Echo SQL statements to logs")
    db_pool_pre_ping: bool = Field(
        default=True, description="Enable connection health check pre-ping"
    )
    db_pool_timeout: int = Field(
        default=30, ge=5, le=120, description="Database connection pool checkout timeout in seconds"
    )
    db_pool_recycle: int = Field(
        default=1800,
        ge=60,
        le=7200,
        description="Recycle database connections after N seconds (prevents firewall drops)",
    )
    db_ssl_mode: Literal["disable", "prefer", "require", "verify-ca", "verify-full"] = Field(
        default="prefer",
        description="TLS/SSL mode for PostgreSQL. Set to 'require' for Azure PostgreSQL Flexible Server.",
    )

    # LLM & Agent Orchestration (LangGraph)
    llm_provider: Literal["mock", "azure_openai", "openai", "gemini", "anthropic"] = Field(
        default="mock",
        description="Active LLM provider. Defaults to 'mock' for safe offline execution.",
    )
    llm_temperature: float = Field(default=0.1, ge=0.0, le=2.0)
    llm_max_tokens: int = Field(default=4096, ge=256, le=32768)
    llm_request_timeout_seconds: int = Field(default=45, ge=5, le=300)

    # Azure AI Foundry Configuration (Phase A AI Architect)
    azure_ai_foundry_endpoint: str | None = Field(
        default=None,
        description="Azure AI Foundry / Azure OpenAI inference endpoint URL.",
    )

    # Databricks FinOps & System Tables Ingestion (Milestone 3H / M1 Multi-Workspace)
    databricks_host: str = Field(
        default="https://adb-642006393507276.16.azuredatabricks.net",
        description="Primary Azure Databricks workspace host URL (Dev default)",
    )
    databricks_workspace_id: str = Field(
        default="642006393507276",
        description="Primary Azure Databricks workspace ID (Dev default)",
    )
    databricks_warehouse_id: str = Field(
        default="05ed10a52697a344",
        description="SQL Warehouse ID (Serverless Starter Warehouse)",
    )
    databricks_dev_workspace_id: str = Field(
        default="642006393507276",
        description="Azure Databricks Dev workspace ID",
    )
    databricks_dev_host: str = Field(
        default="https://adb-642006393507276.16.azuredatabricks.net",
        description="Azure Databricks Dev workspace host URL",
    )
    databricks_dev_warehouse_id: str | None = Field(
        default=None,
        description="Optional override SQL Warehouse ID for Dev workspace (falls back to databricks_warehouse_id)",
    )
    databricks_prod_workspace_id: str | None = Field(
        default="7405608085231210",
        description="Azure Databricks Prod workspace ID",
    )
    databricks_prod_host: str = Field(
        default="https://adb-7405608085231210.10.azuredatabricks.net",
        description="Azure Databricks Prod workspace host URL",
    )
    databricks_prod_warehouse_id: str | None = Field(
        default=None,
        description="SQL Warehouse ID for Prod workspace (configured via DATABRICKS_PROD_WAREHOUSE_ID)",
    )
    databricks_prod_profile: str = Field(
        default="azure-prod",
        description="Databricks CLI profile fallback for Prod workspace in local development",
    )
    databricks_workspaces_json: str | None = Field(
        default=None,
        description="Optional JSON array defining additional Databricks workspace registry entries",
    )
    databricks_excluded_workspace_ids: str = Field(
        default="7405608085231210",
        description="Comma-separated Databricks workspace IDs excluded from active local listing, navigation, and discovery",
    )
    databricks_auth_type: str = Field(
        default="azure-cli",
        description="Databricks authentication type: oauth, azure-cli, profile",
    )
    databricks_client_id: str | None = Field(
        default=None,
        description="OAuth Service Principal client ID",
    )
    databricks_client_secret: str | None = Field(
        default=None,
        description="OAuth Service Principal client secret",
    )
    databricks_profile: str = Field(
        default="azure-dev",
        description="Databricks CLI profile fallback for local development",
    )
    databricks_aws_cli_profile: str | None = Field(
        default=None,
        description="Optional AWS CLI profile for Databricks OAuth fallback.",
    )
    databricks_query_timeout_seconds: int = Field(
        default=30,
        ge=5,
        le=300,
        description="Read-only query timeout limit in seconds",
    )
    databricks_llm_provider: Literal["groq", "disabled"] = Field(
        default="groq",
        description="Selected LLM provider for Databricks Phase D6 optimization enrichment.",
    )
    groq_api_key: SecretStr | None = Field(
        default=None,
        description="Groq API key stored securely via SecretStr (backend-only).",
    )
    groq_model: str = Field(
        default="openai/gpt-oss-120b",
        description="Primary Groq model for Databricks optimization enrichment.",
    )
    groq_base_url: str = Field(
        default="https://api.groq.com/openai/v1",
        description="Groq OpenAI-compatible inference base URL (HTTPS required).",
    )
    groq_reasoning_effort: Literal["low", "medium", "high"] = Field(
        default="medium",
        description="Reasoning effort parameter for Groq structured output models.",
    )
    # Phase T1.3D: shared (non-Databricks) Groq controls. Additive and independent of DATABRICKS_LLM_* flags;
    # the API key, primary model, base URL and reasoning effort above are shared by both consumers.
    groq_enabled: bool = Field(
        default=False,
        description="Master flag for Groq recommendation generation outside Databricks (AWS and future clouds). Off by default.",
    )
    groq_fallback_model: str = Field(
        default="openai/gpt-oss-20b",
        description="Single fallback Groq model used once after a rate-limit or server failure on the primary model.",
    )
    groq_timeout_seconds: int = Field(
        default=30,
        ge=5,
        le=180,
        description="HTTP timeout in seconds for shared Groq recommendation requests.",
    )
    groq_max_completion_tokens: int = Field(
        default=2048,
        ge=256,
        le=8192,
        description="Maximum completion tokens per shared Groq recommendation request.",
    )
    aws_ai_recovery_max_requests: int = Field(
        default=10,
        ge=1,
        le=10,
        description="Hard server-side ceiling on Cost Explorer requests per recovery operation.",
    )
    aws_ai_recovery_max_charge_usd: Decimal = Field(
        default=Decimal("0.10"),
        gt=0,
        le=Decimal("0.10"),
        description="Hard server-side ceiling on estimated Cost Explorer charge per recovery operation.",
    )
    aws_cloudwatch_retrieval_max_requests: int = Field(
        default=12,
        ge=1,
        le=12,
        description="Hard server-side ceiling on CloudWatch GetMetricData requests per operation.",
    )
    aws_cloudwatch_retrieval_max_charge_usd: Decimal = Field(
        default=Decimal("0.05"),
        gt=0,
        le=Decimal("0.05"),
        description="Hard server-side ceiling on estimated CloudWatch charge per operation.",
    )
    groq_max_generations_per_hour: int = Field(
        default=3,
        ge=1,
        le=60,
        description="Per owner and connection cap on external Groq recommendation generations per hour.",
    )
    databricks_llm_enabled: bool = Field(
        default=False,
        description="Master feature flag enabling live Databricks AI enrichment (disabled by default).",
    )
    databricks_source_ai_enabled: bool = Field(
        default=False,
        description="Feature flag enabling Mode B source-assisted AI analysis (disabled by default).",
    )
    databricks_llm_timeout_seconds: int = Field(
        default=30,
        ge=5,
        le=180,
        description="HTTP timeout in seconds for Groq Databricks optimization inference.",
    )
    databricks_llm_max_tokens: int = Field(
        default=2048,
        ge=256,
        le=8192,
        description="Maximum completion tokens per Groq Databricks optimization request.",
    )
    databricks_llm_max_retries: int = Field(
        default=2,
        ge=0,
        le=5,
        description="Maximum retry attempts for transient Groq API errors.",
    )
    web_push_enabled: bool = Field(
        default=False,
        description="Master flag enabling server-originated Web Push delivery (disabled by default).",
    )
    web_push_vapid_public_key: str = Field(
        default="",
        description="VAPID applicationServerKey public key (URL-safe base64, safe to expose to authenticated clients).",
    )
    web_push_vapid_private_key: SecretStr | None = Field(
        default=None,
        description="VAPID private key (backend-only SecretStr, never exposed to frontend or logs).",
    )
    web_push_vapid_subject: str = Field(
        default="mailto:finops-alerts@example.com",
        description="VAPID contact URI (mailto: or https://).",
    )
    web_push_ttl_seconds: int = Field(
        default=300,
        ge=30,
        le=86400,
        description="Push service message time-to-live in seconds.",
    )
    web_push_max_retries: int = Field(
        default=2,
        ge=0,
        le=5,
        description="Maximum bounded retry attempts for transient Web Push failures.",
    )
    web_push_max_devices_per_user: int = Field(
        default=10,
        ge=1,
        le=50,
        description="Maximum active registered Web Push device subscriptions per authenticated user.",
    )
    web_push_worker_poll_seconds: float = Field(
        default=2.0,
        ge=0.5,
        le=60.0,
        description="Polling interval in seconds for the PostgreSQL notification outbox worker.",
    )
    # Phase D9 — Enterprise Access Request Email & Governance Settings
    email_provider: Literal["mock", "smtp", "graph"] = Field(
        default="mock",
        description="Email transport provider for access request notifications (mock, smtp, or graph).",
    )
    email_sender_address: str = Field(
        default="finops-access-requests@example.com",
        description="Approved sender mailbox address for outgoing access request notifications.",
    )
    email_sender_name: str = Field(
        default="Bizmetric FinOps Access Governance",
        description="Display name for outgoing access request notifications.",
    )
    smtp_host: str | None = Field(
        default=None,
        description="Approved organizational SMTP relay hostname.",
    )
    smtp_port: int = Field(
        default=587,
        ge=1,
        le=65535,
        description="SMTP relay port (587 for STARTTLS, 465 for SSL, 25 for relay).",
    )
    smtp_username: str | None = Field(
        default=None,
        description="Optional SMTP authentication username.",
    )
    smtp_password: SecretStr | None = Field(
        default=None,
        description="Optional SMTP authentication password (never logged).",
    )
    smtp_use_tls: bool = Field(
        default=True,
        description="Use STARTTLS when connecting to the configured SMTP relay.",
    )
    graph_tenant_id: str | None = Field(
        default=None,
        description="Microsoft Entra tenant ID for Microsoft Graph Mail.Send.",
    )
    graph_client_id: str | None = Field(
        default=None,
        description="Microsoft Entra client ID for Microsoft Graph Mail.Send.",
    )
    graph_client_secret: SecretStr | None = Field(
        default=None,
        description="Microsoft Entra client secret for Microsoft Graph Mail.Send (never logged).",
    )
    graph_sender_user_id: str | None = Field(
        default=None,
        description="Approved sender mailbox UPN/ID for Microsoft Graph Mail.Send.",
    )
    microsoft_sso_enabled: bool = Field(
        default=False,
        description="Enable optional Microsoft organizational SSO for delegated Graph Mail.Send.",
    )
    microsoft_sso_tenant_id: str | None = Field(
        default=None,
        description="Approved Microsoft Entra organizational tenant GUID for delegated SSO.",
    )
    microsoft_sso_client_id: str | None = Field(
        default=None,
        description="Microsoft Entra application (client) ID for delegated OAuth2/PKCE flow.",
    )
    microsoft_sso_client_secret: SecretStr | None = Field(
        default=None,
        description="Optional confidential client secret for backend authorization code exchange (never logged).",
    )
    microsoft_sso_redirect_uri: str = Field(
        default="http://localhost:3000/api/v1/auth/microsoft/callback",
        description="Exact registered OAuth2 redirect URI for Microsoft SSO callback.",
    )
    microsoft_sso_scopes: Annotated[list[str], NoDecode] = Field(
        default_factory=lambda: [
            "openid",
            "profile",
            "email",
            "offline_access",
            "User.Read",
            "Mail.Send",
        ],
        description="Minimum necessary delegated Microsoft Graph & OIDC scopes.",
    )
    microsoft_sso_app_return_url: str = Field(
        default="http://localhost:3000/?view=settings&section=microsoft-account",
        description="Frontend Settings URL to restore after Microsoft SSO callback.",
    )
    email_max_retries: int = Field(
        default=3,
        ge=1,
        le=10,
        description="Maximum bounded retry attempts for failed access request email deliveries.",
    )
    access_request_app_base_url: str = Field(
        default="http://localhost:3000",
        description="Base application URL used in access request review deep links.",
    )
    access_request_reminder_cooldown_hours: int = Field(
        default=24,
        ge=1,
        le=168,
        description="Minimum cooldown in hours between follow-up reminders for a pending request.",
    )
    access_request_fallback_approver_email: str | None = Field(
        default=None,
        description="Configured platform access administrator email when workload owner cannot be resolved.",
    )
    access_request_fallback_approver_name: str | None = Field(
        default=None,
        description="Configured platform access administrator display name.",
    )
    finops_signing_secret: str | None = Field(
        default=None,
        description="Explicit HMAC-SHA256 secret for signing live execution approval tokens",
    )
    databricks_inventory_refresh_seconds: int = Field(
        default=60,
        ge=0,
        description="Background refresh interval for workspace inventory/health (0 disables)",
    )
    databricks_metadata_refresh_seconds: int = Field(
        default=600,
        ge=0,
        description="Background refresh interval for slower Unity Catalog / system-table metadata",
    )
    finops_monthly_budget_usd: float | None = Field(
        default=None,
        ge=0,
        description="Configured monthly Databricks budget in USD; budgets are never invented.",
    )
    finops_signing_kid: str = Field(
        default="k1-2026",
        description="Key identifier for the active token signing secret",
    )
    finops_verification_keys: str | None = Field(
        default=None,
        description="JSON dictionary mapping kid to secret key for verification key ring and rotation",
    )
    azure_ai_foundry_api_key: str | None = Field(
        default=None,
        description="API key for authenticating with Azure AI Foundry model deployment.",
    )
    azure_ai_foundry_deployment_name: str | None = Field(
        default=None,
        description="Model deployment name in Azure AI Foundry (e.g. 'gpt-4o' or 'gpt-4o-mini').",
    )
    azure_ai_foundry_api_version: str = Field(
        default="2024-05-01-preview",
        description="API version for Azure AI Foundry model inference.",
    )
    azure_ai_foundry_auth_type: Literal["api_key", "bearer_token"] = Field(
        default="api_key",
        description="Authentication method for Azure AI Foundry.",
    )
    azure_retail_prices_api_url: str = Field(
        default="https://prices.azure.com/api/retail/prices",
        description="Official public Azure Retail Prices API endpoint.",
    )

    # Azure Integration (Phase B - Strictly Read-Only)
    azure_auth_method: Literal["service_principal", "default_azure_credential", "azure_cli"] = (
        Field(default="service_principal")
    )
    azure_tenant_id: str | None = Field(default=None)
    azure_client_id: str | None = Field(default=None)
    azure_client_secret: str | None = Field(default=None)
    azure_subscription_id: str | None = Field(default=None)
    azure_authority_url: str = Field(
        default="https://login.microsoftonline.com",
        description="Microsoft Entra authority used for user-supplied service principal tokens.",
    )
    # Persistent connections (owner-bound, encrypted credentials)
    connection_store: Literal["database", "memory"] = Field(
        default="database",
        description=(
            "Where connections are persisted. 'memory' is NOT persistent and is accepted only in "
            "development/testing."
        ),
    )
    connection_key_provider: Literal["keyvault", "env", "local_file"] = Field(
        default="local_file",
        description="Source of the credential encryption key (local_file: development only).",
    )
    connection_encryption_keys: SecretStr | None = Field(
        default=None,
        description='JSON key ring {"kid": "<base64 32 bytes>"} for the "env" provider.',
    )
    connection_active_key_id: str | None = Field(
        default=None, description="Active key id (env provider)."
    )
    key_vault_url: str | None = Field(
        default=None, description="Key Vault URL (keyvault provider)."
    )
    connection_key_secret_name: str | None = Field(
        default=None, description="Key Vault secret holding the base64 master key."
    )
    connections_max_per_user: int = Field(default=10, ge=1, le=100)
    connection_reject_write_principals: bool = Field(
        default=True,
        description="Reject service principals that hold write permissions (read-only policy).",
    )
    allow_cli_connections: bool = Field(
        default=False,
        description="Allow the explicit, local-development-only Azure CLI authentication method.",
    )
    aws_platform_principal_arn: str | None = Field(
        default=None,
        description="Deployment-level AWS IAM principal ARN used by the platform for STS AssumeRole.",
    )
    aws_bootstrap_access_key_id: SecretStr | None = Field(
        default=None,
        description="Optional explicit local-dev IAM bootstrap Access Key ID used only to call STS AssumeRole.",
    )
    aws_bootstrap_secret_access_key: SecretStr | None = Field(
        default=None,
        description="Optional explicit local-dev IAM bootstrap Secret Access Key used only to call STS AssumeRole.",
    )
    aws_default_region: str = Field(
        default="eu-north-1",
        description="Default AWS region for STS and regional discovery when not specified per connection.",
    )
    aws_assume_role_duration_seconds: int = Field(
        default=3600,
        ge=900,
        le=43200,
        description="STS AssumeRole temporary session duration in seconds.",
    )
    db_identity_mode: str = Field(
        default="runtime_role",
        pattern=r"^(runtime_role|direct_restricted)$",
        description=(
            "Database identity architecture. "
            "'runtime_role': connections SET ROLE to a NOLOGIN group role (enterprise model, "
            "requires finops_app_runtime to exist). "
            "'direct_restricted': the login identity is used directly with RLS tenant context — "
            "no role-switching, no requirement for a separate NOLOGIN role. "
            "Both modes enforce NOSUPERUSER/NOBYPASSRLS and tenant isolation via "
            "app.current_tenant_id."
        ),
    )
    db_enforce_runtime_role: bool | None = Field(
        default=None,
        description=(
            "Run every application DB connection as the restricted NOLOGIN finops_app_runtime role "
            "(SET ROLE on connect) and verify role + tenant context on every transaction. "
            "Unset = enforced in staging/production when db_identity_mode=runtime_role, "
            "off in development/testing. Ignored when db_identity_mode=direct_restricted. "
            "The login identity must be a dedicated restricted LOGIN role that is a member of "
            "the runtime role."
        ),
    )
    db_runtime_role: str = Field(
        default="finops_app_runtime",
        pattern=r"^[a-z_][a-z0-9_]{0,62}$",
        description="Restricted NOLOGIN role that owns no data and is subject to forced RLS.",
    )
    migration_database_url: SecretStr | None = Field(
        default=None,
        description="Administrator DSN used ONLY by Alembic migrations; never by API or worker.",
    )
    finops_worker_concurrency: int = Field(default=4, ge=1, le=32)
    finops_refresh_tokens_seconds: int = Field(default=300, ge=60, le=86400)
    finops_refresh_inventory_seconds: int = Field(default=3600, ge=300, le=86400)
    finops_refresh_pricing_seconds: int = Field(default=86400, ge=3600, le=604800)
    fabric_api_base_url: str = Field(
        default="https://api.fabric.microsoft.com",
        description="Microsoft Fabric REST API base URL used for workspace/lakehouse/capacity checks.",
    )
    azure_live_session_ttl_seconds: int = Field(
        default=3300,
        ge=60,
        le=3600,
        description="Maximum lifetime of a live Azure connection session (also bounded by token).",
    )
    azure_live_max_connections_per_user: int = Field(
        default=10, ge=1, le=100, description="Maximum active live Azure connections per user."
    )
    azure_live_connect_attempts_per_minute: int = Field(
        default=5, ge=1, le=100, description="Connect/validate attempts per user per minute."
    )
    azure_live_max_resources: int = Field(
        default=5000, ge=100, le=50000, description="Maximum resources/groups returned per call."
    )
    azure_live_request_timeout_seconds: int = Field(
        default=30, ge=5, le=120, description="Timeout for Entra and Azure calls."
    )
    azure_arm_base_url: str = Field(
        default="https://management.azure.com",
        description="Azure Resource Manager read-only endpoint.",
    )

    # GCP Integration (Public Pricing vs. Read-Only Project/Resource Inventory)
    gcp_cloud_api_key: str | None = Field(
        default=None,
        description="Public Google Cloud Billing Catalog API key (strictly for SKU pricing, never for inventory).",
    )
    gcp_billing_catalog_api_url: str = Field(
        default="https://cloudbilling.googleapis.com/v1",
        description="Official Google Cloud Billing Catalog API v1 endpoint.",
    )
    gcp_project_id: str | None = Field(
        default=None,
        description="Default GCP Project ID for read-only resource discovery.",
    )
    gcp_access_token: str | None = Field(
        default=None,
        description="Optional short-lived OAuth2 access token for read-only GCP inventory discovery.",
    )
    google_application_credentials: str | None = Field(
        default=None,
        description="Path to read-only Google Cloud service account JSON or ADC file.",
    )

    # Microsoft Fabric Analytics (Phase B - Lakehouse)
    fabric_enabled: bool = Field(
        default=False,
        description="Enable live Microsoft Fabric Lakehouse integration. Disabled by default.",
    )
    fabric_tenant_id: str | None = Field(default=None)
    fabric_client_id: str | None = Field(default=None)
    fabric_client_secret: str | None = Field(default=None)
    fabric_workspace_id: str | None = Field(default=None)
    fabric_lakehouse_id: str | None = Field(default=None)

    # Multi-Cloud Pricing Engine & Service Catalog
    offline_pricing_mode: bool = Field(
        default=True,
        description="Use local cached pricing datasets rather than external live APIs.",
    )
    catalog_offline_mode: bool = Field(
        default=False,
        description="Force service catalog into offline fixture mode without database queries.",
    )
    allow_demo_fixtures: bool = Field(
        default=False,
        description=(
            "Opt-in (tests/demos only): when Azure authentication is missing or expired, return "
            "labelled mock_fixture inventory instead of failing closed with HTTP 401."
        ),
    )
    pricing_cache_ttl_hours: int = Field(default=24, ge=1, le=168)
    pricing_refresh_cooldown_seconds: int = Field(
        default=900,
        ge=0,
        le=86400,
        description="Minimum seconds between pricing refreshes per connection/subscription scope.",
    )

    # File Ingestion Limits
    max_document_size_mb: int = Field(default=25, ge=1, le=100)
    max_code_archive_size_mb: int = Field(default=100, ge=1, le=500)

    # Logging & Observability
    log_level: Literal["DEBUG", "INFO", "WARNING", "ERROR", "CRITICAL"] = Field(default="INFO")
    log_format: Literal["json", "console"] = Field(default="json")

    @model_validator(mode="before")
    @classmethod
    def require_explicit_environment(cls, data: Any) -> Any:
        """Refuse to start unless APP_ENV is explicitly set to a known environment.

        A missing/invalid value must never silently become "development". Only variable names
        and the allowed set are reported, never other configuration values.
        """
        value = data.get("app_env") if isinstance(data, dict) else None
        if not isinstance(value, str) or value.strip().lower() not in VALID_APP_ENVIRONMENTS:
            raise InsecureConfigurationError(
                "APP_ENV must be set explicitly to one of: "
                + ", ".join(VALID_APP_ENVIRONMENTS)
                + "."
            )
        return data

    @field_validator(
        "entra_required_scopes", "entra_allowed_client_ids", "dev_auth_roles", mode="before"
    )
    @classmethod
    def split_entra_lists(cls, v: object) -> list[str]:
        """Accept JSON arrays or comma/space separated strings for list settings.

        Needed because ``reload_settings()`` passes raw ``.env`` strings as init arguments (no
        JSON decoding), and so a plain ``FinOpsAdmin`` works in the process environment too.
        """
        import json

        if isinstance(v, str):
            text = v.strip()
            if text.startswith("["):
                try:
                    parsed = json.loads(text)
                    if isinstance(parsed, list):
                        return [str(i).strip() for i in parsed if str(i).strip()]
                except ValueError:
                    pass
            return [i for i in re.split(r"[,\s]+", text) if i]
        if isinstance(v, list):
            return [str(i).strip() for i in v if str(i).strip()]
        return []

    @field_validator("cors_origins", mode="before")
    @classmethod
    def validate_cors_origins(cls, v: object) -> list[str]:
        """Support JSON arrays, comma-separated strings, or string lists for CORS origins.

        Normalizes origins by stripping surrounding whitespace, quotes, and trailing slashes.
        """
        import json

        def _normalize(origin: object) -> str:
            return str(origin).strip().strip("'\"").rstrip("/")

        if isinstance(v, str):
            v_str = v.strip()
            if v_str.startswith("[") and v_str.endswith("]"):
                try:
                    parsed = json.loads(v_str)
                    if isinstance(parsed, list):
                        return [_normalize(origin) for origin in parsed if _normalize(origin)]
                except Exception:
                    pass
            return [_normalize(origin) for origin in v.split(",") if _normalize(origin)]
        if isinstance(v, list):
            return [_normalize(origin) for origin in v if _normalize(origin)]
        return []

    @field_validator("debug", mode="before")
    @classmethod
    def validate_debug(cls, v: object) -> bool:
        """Handle boolean conversion robustly, accommodating non-standard values like 'release'."""
        if isinstance(v, str):
            return v.strip().lower() in ("true", "1", "yes", "on", "debug")
        return bool(v)

    @field_validator("database_url")
    @classmethod
    def validate_database_url(cls, v: str) -> str:
        """Ensure database URL specifies an async driver for PostgreSQL."""
        if v.startswith("postgres://"):
            v = v.replace("postgres://", "postgresql+asyncpg://", 1)
        elif v.startswith("postgresql://") and not v.startswith("postgresql+asyncpg://"):
            v = v.replace("postgresql://", "postgresql+asyncpg://", 1)
        return v

    @model_validator(mode="after")
    def validate_security_configuration(self) -> "Settings":
        """Construction-time consistency checks (apply to the API *and* operational scripts).

        - Entra auth requires a tenant GUID and an audience in every environment.
        - Development authentication is allowed only in development/testing and never on a
          managed hosting platform.
        Messages name variables only; values are never echoed.
        """
        problems: list[str] = []

        if self.entra_auth_enabled:
            if not self.entra_tenant_id or not _GUID_PATTERN.match(self.entra_tenant_id.strip()):
                problems.append("ENTRA_TENANT_ID must be set to a valid tenant GUID")
            if not self.entra_audience or not self.entra_audience.strip():
                problems.append("ENTRA_AUDIENCE must be set when ENTRA_AUTH_ENABLED=true")

        if self.dev_auth_enabled:
            if self.app_env not in ("development", "testing"):
                problems.append(
                    "DEV_AUTH_ENABLED is only permitted when APP_ENV is development/testing"
                )
            if is_hosted_runtime():
                problems.append("DEV_AUTH_ENABLED is not permitted on a managed hosting platform")

        if self.allow_demo_fixtures and self.app_env == "production":
            problems.append("ALLOW_DEMO_FIXTURES must never be enabled when APP_ENV is production")

        if self.allow_demo_fixtures and self.app_env == "production":
            problems.append("ALLOW_DEMO_FIXTURES must never be enabled when APP_ENV is production")

        if problems:
            raise InsecureConfigurationError(
                "Insecure security configuration: " + "; ".join(problems) + "."
            )
        return self

    @property
    def runtime_role_enforced(self) -> bool:
        """Restricted runtime DB role is mandatory in staging/production unless explicitly set.

        Returns ``False`` when ``db_identity_mode=direct_restricted`` regardless of environment,
        since that mode validates the login identity directly without requiring a NOLOGIN group role.
        """
        if self.db_identity_mode == "direct_restricted":
            return False
        if self.db_enforce_runtime_role is not None:
            if not self.db_enforce_runtime_role and (self.app_env or "").lower() in (
                "staging",
                "production",
            ):
                raise InsecureConfigurationError(
                    "DB_ENFORCE_RUNTIME_ROLE=false is not allowed in staging/production "
                    "when DB_IDENTITY_MODE=runtime_role."
                )
            return self.db_enforce_runtime_role
        return (self.app_env or "").lower() in ("staging", "production")

    def validate_for_serving(self) -> None:
        """Enforce the web-server security requirements (called when the API app is built).

        Operational scripts (migrations, audits) construct ``Settings`` without calling this, so
        they need only their own configuration; the running API can never skip it because
        ``create_app`` and the lifespan both invoke it.
        """
        if self.app_env != "production":
            return
        problems: list[str] = []
        if not self.app_auth_enabled and not self.entra_auth_enabled:
            problems.append("APP_AUTH_ENABLED must be true in production")
        if self.app_auth_enabled:
            sess_val = self.session_secret.get_secret_value() if self.session_secret else ""
            if is_insecure_secret(sess_val):
                problems.append(
                    f"SESSION_SECRET must be a non-default secret of at least "
                    f"{MIN_PRODUCTION_SECRET_LENGTH} characters"
                )
            boot_pw = (
                self.app_bootstrap_password.get_secret_value().strip()
                if self.app_bootstrap_password
                else ""
            )
            if boot_pw and (
                len(boot_pw) < 12
                or boot_pw.lower()
                in {
                    "admin",
                    "admin123",
                    "password",
                    "demo123",
                    "changeme",
                    "bizmetric123",
                    "123456",
                }
            ):
                problems.append("APP_BOOTSTRAP_PASSWORD must be strong (>=12 chars) in production")
        if "localhost" in self.database_url.lower() or "127.0.0.1" in self.database_url:
            problems.append("DATABASE_URL must not point to localhost/127.0.0.1 in production")
        if self.entra_auth_enabled:
            if not self.entra_tenant_id or not _GUID_PATTERN.match(self.entra_tenant_id.strip()):
                problems.append("ENTRA_TENANT_ID must be explicitly set to a valid tenant GUID")
            if not self.entra_audience or not self.entra_audience.strip():
                problems.append("ENTRA_AUDIENCE must be set in production")
            if not self.entra_required_scopes:
                problems.append("ENTRA_REQUIRED_SCOPES must contain at least one scope")
            if not self.entra_allowed_client_ids:
                problems.append(
                    "ENTRA_ALLOWED_CLIENT_IDS must list the approved client applications"
                )
            elif any(not _GUID_PATTERN.match(c) for c in self.entra_allowed_client_ids):
                problems.append("ENTRA_ALLOWED_CLIENT_IDS must contain only GUIDs")
        if is_insecure_secret(self.secret_key):
            problems.append(
                f"SECRET_KEY must be a non-default secret of at least "
                f"{MIN_PRODUCTION_SECRET_LENGTH} characters"
            )
        if is_insecure_secret(self.finops_signing_secret):
            problems.append(
                f"FINOPS_SIGNING_SECRET must be a non-default secret of at least "
                f"{MIN_PRODUCTION_SECRET_LENGTH} characters"
            )
        if "cors_origins" not in self.model_fields_set or not self.cors_origins:
            problems.append("CORS_ORIGINS must be set explicitly in production")
        elif any(is_local_origin(o) or o.strip() == "*" for o in self.cors_origins):
            problems.append(
                "CORS_ORIGINS must not contain localhost or wildcard origins in production"
            )
        elif any(not o.strip().lower().startswith("https://") for o in self.cors_origins):
            problems.append("CORS_ORIGINS must use https:// origins in production")
        if self.debug:
            problems.append("DEBUG must be false in production")
        if self.connection_store != "database":
            problems.append("CONNECTION_STORE must be 'database' in production")
        if self.connection_key_provider == "local_file":
            problems.append("CONNECTION_KEY_PROVIDER must be 'keyvault' or 'env' in production")
        elif self.connection_key_provider == "keyvault" and not (
            self.key_vault_url and self.connection_key_secret_name
        ):
            problems.append("KEY_VAULT_URL and CONNECTION_KEY_SECRET_NAME must be set")
        elif self.connection_key_provider == "env" and not self.connection_encryption_keys:
            problems.append("CONNECTION_ENCRYPTION_KEYS must be set")
        if self.allow_cli_connections:
            problems.append("ALLOW_CLI_CONNECTIONS must be false in production")
        if problems:
            raise InsecureConfigurationError(
                "Insecure security configuration: " + "; ".join(problems) + "."
            )

    model_config = SettingsConfigDict(
        # Absolute, cwd-independent, and empty under APP_ENV=testing (see resolve_env_files): both
        # the repository root and backend/ resolve the same config, and tests never read a
        # developer's .env. Resolved once at import; APP_ENV is set before this module is imported.
        env_file=resolve_env_files(),
        env_file_encoding="utf-8",
        case_sensitive=False,
        extra="ignore",
    )


_PLACEHOLDER_CREDENTIAL_PATTERNS: tuple[str, ...] = (
    "your_",
    "your-",
    "placeholder",
    "changeme",
    "change_me",
    "change-me",
    "change-in-production",
    "replace_me",
    "replace-me",
    "xxx",
    "{{secrets/",
)


def is_valid_credential_value(value: str | None) -> bool:
    """Return True if a credential value is non-empty, >= 10 chars, and not a placeholder."""
    if not value:
        return False
    cleaned = value.strip()
    if len(cleaned) < 10:
        return False
    if (cleaned.startswith("<") and cleaned.endswith(">")) or (
        cleaned.startswith("${") and cleaned.endswith("}")
    ):
        return False
    lowered = cleaned.lower()
    return not any(pattern in lowered for pattern in _PLACEHOLDER_CREDENTIAL_PATTERNS)


def has_valid_sp_credentials(*values: str | None) -> bool:
    """Return True only when all supplied Service Principal credential fields are valid."""
    return bool(values) and all(is_valid_credential_value(val) for val in values)


# Backwards-compatible alias: the resolver now lives above the Settings class (resolve_env_files).
default_env_files = resolve_env_files


@lru_cache
def get_settings() -> Settings:
    """Return cached application settings singleton.

    Passes the absolute env files explicitly (``()`` under testing) so the singleton is identical
    whether the process was launched from the repository root or ``backend/``, and never reads a
    developer ``.env`` in tests. ``_env_file=None`` disables dotenv for the empty (testing) case.
    """
    files = default_env_files()  # module-level name so tests may monkeypatch it
    # `_env_file` is a pydantic-settings init option that the type stubs do not declare.
    return Settings(_env_file=files or None)  # type: ignore[call-arg]


def get_operational_settings() -> Settings:
    """Settings for operational scripts (migrations, audits).

    Same construction-time safety checks (explicit APP_ENV, no dev auth, consistent Entra
    settings) but NOT the web-server serving requirements, and it never alters authentication
    behaviour of any running API. Scripts must not print values from this object.
    """
    return get_settings()


def redact_connection_string(text: str, database_url: str | None = None) -> str:
    """Remove credentials from DSN-like text before printing (``scheme://user:pw@host``)."""
    redacted = re.sub(r"(://[^/\s:@]*):[^@\s/]*@", r"\1:***@", text)
    if database_url:
        from urllib.parse import unquote, urlparse

        password = urlparse(database_url).password
        if password:
            for variant in {password, unquote(password)}:
                redacted = redacted.replace(variant, "***")
    return redacted


def reload_settings() -> Settings:
    """Re-read .env files fresh and return an updated Settings instance without mutating os.environ."""
    env_overrides: dict[str, str] = {}
    for env_path in (_REPO_ROOT / "backend" / ".env", _REPO_ROOT / ".env"):
        if env_path.is_file():
            for key, val in dotenv_values(env_path).items():
                if key and val is not None:
                    env_overrides[key.lower()] = val
    get_settings.cache_clear()
    valid_fields = set(Settings.model_fields.keys())
    filtered = {k: v for k, v in env_overrides.items() if k in valid_fields}
    return Settings(**filtered)  # type: ignore[arg-type]


def setup_logging(settings: Settings) -> None:
    """Configure structured logging based on application settings."""
    log_level = getattr(logging, settings.log_level.upper(), logging.INFO)

    shared_processors: list[structlog.types.Processor] = [
        structlog.contextvars.merge_contextvars,
        structlog.stdlib.add_logger_name,
        structlog.stdlib.add_log_level,
        structlog.processors.TimeStamper(fmt="iso"),
        structlog.processors.StackInfoRenderer(),
        structlog.processors.format_exc_info,
    ]

    if settings.log_format == "json":
        renderer: structlog.types.Processor = structlog.processors.JSONRenderer()
    else:
        renderer = structlog.dev.ConsoleRenderer(colors=True)

    structlog.configure(
        processors=[
            *shared_processors,
            structlog.stdlib.ProcessorFormatter.wrap_for_formatter,
        ],
        logger_factory=structlog.stdlib.LoggerFactory(),
        wrapper_class=structlog.stdlib.BoundLogger,
        cache_logger_on_first_use=True,
    )

    formatter = structlog.stdlib.ProcessorFormatter(
        foreign_pre_chain=shared_processors,
        processors=[
            structlog.stdlib.ProcessorFormatter.remove_processors_meta,
            renderer,
        ],
    )

    handler = logging.StreamHandler(sys.stdout)
    handler.setFormatter(formatter)

    root_logger = logging.getLogger()
    root_logger.handlers.clear()
    root_logger.addHandler(handler)
    root_logger.setLevel(log_level)

    # Quiet external loggers that can be excessively verbose
    logging.getLogger("uvicorn.access").setLevel(logging.WARNING)
