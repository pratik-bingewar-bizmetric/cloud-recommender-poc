"""Databricks workspace connection management and discovery orchestrator."""

import asyncio
import json
import os
import re
from datetime import UTC, datetime
from typing import Any

import structlog
from sqlalchemy import select

from cloud_recommender.core.config import Settings, reload_settings
from cloud_recommender.db.models import CloudConnectionModel
from cloud_recommender.db.session import get_session_factory
from cloud_recommender.schemas.databricks import (
    CategoryDiscoveryStatus,
    DatabricksCategoryPageResponse,
    DatabricksCloud,
    DatabricksConnectionHealthResponse,
    DatabricksConnectionResponse,
    DatabricksConnectionStatus,
    DatabricksConnectionTestRequest,
    DatabricksConnectionTestResponse,
    DatabricksConnectionUpsertRequest,
    DatabricksCredentialUpdateRequest,
    DatabricksResourceState,
    DatabricksWorkspaceDiscoveryResponse,
    LiveQueryHistoryResponse,
    SqlWarehouseStatus,
    SystemTablesMetadataResponse,
    UnityCatalogMetadataResponse,
    WorkspaceConnectionState,
)
from cloud_recommender.schemas.databricks_compute_cost import (
    ComputePerformanceResponse,
    CostAnalysisResponse,
    TelemetryCoverageStatus,
)
from cloud_recommender.schemas.databricks_jobs import (
    JobComplexity,
    JobIntelligenceResponse,
)
from cloud_recommender.schemas.databricks_optimization import (
    EnrichOptimizationRequest,
    FinancialBenefitsSummary,
    OptimizationAnalysisResponse,
    OptimizationRoadmapResponse,
    OptimizationSummaryMetrics,
    OptimizeJobRequest,
)
from cloud_recommender.schemas.databricks_source import (
    JobSourceDrilldownResponse,
    SourceIntelligenceResponse,
    SourceIntelligenceSummary,
)
from cloud_recommender.services.connections.secret_store import VaultBackedSecretStore
from cloud_recommender.services.databricks.auth import (
    DatabricksAuthService,
    classify_databricks_error,
)
from cloud_recommender.services.databricks.compute_cost_service import (
    DatabricksComputeCostService,
)
from cloud_recommender.services.databricks.discovery_service import (
    DatabricksDiscoveryService,
)
from cloud_recommender.services.databricks.job_intelligence_service import (
    DatabricksJobIntelligenceService,
)
from cloud_recommender.services.databricks.optimization_service import (
    RULE_VERSION,
    SCORING_VERSION,
    DatabricksOptimizationService,
)
from cloud_recommender.services.databricks.persistence_service import (
    DatabricksPersistenceService,
)
from cloud_recommender.services.databricks.source_intelligence_service import (
    DatabricksSourceIntelligenceService,
)

logger = structlog.get_logger(__name__)


def now_utc() -> datetime:
    return datetime.now(UTC)


def connection_state_for(conn: dict[str, Any]) -> WorkspaceConnectionState:
    """Map the registry status to the single normalized state shown everywhere."""
    if not conn.get("workspace_url"):
        return WorkspaceConnectionState.NOT_CONFIGURED
    status = conn.get("status")
    if status == DatabricksConnectionStatus.CONNECTED:
        return WorkspaceConnectionState.CONNECTED
    if status == DatabricksConnectionStatus.AUTH_FAILED:
        return WorkspaceConnectionState.AUTHENTICATION_REQUIRED
    if status == DatabricksConnectionStatus.PERMISSION_DENIED:
        return WorkspaceConnectionState.ACCESS_DENIED
    if status == DatabricksConnectionStatus.CONNECTION_ERROR:
        return WorkspaceConnectionState.ERROR
    return WorkspaceConnectionState.DISCONNECTED


class DatabricksWorkspaceService:
    """Service managing Databricks connections, validation, and discovery cache."""

    # Process-shared state keyed cleanly by connection_id for multi-workspace isolation
    _shared_workspaces: dict[str, dict[str, Any]] = {}
    _pat_credentials: dict[str, dict[str, Any]] = {}
    _discovery_cache: dict[str, DatabricksWorkspaceDiscoveryResponse] = {}
    _uc_cache: dict[str, UnityCatalogMetadataResponse] = {}
    _system_tables_cache: dict[str, SystemTablesMetadataResponse] = {}
    # Per-connection refresh bookkeeping: last_attempt_at / last_success_at / last_error
    _refresh_state: dict[str, dict[str, Any]] = {}

    def __init__(
        self,
        auth_service: DatabricksAuthService | None = None,
        discovery_service: DatabricksDiscoveryService | None = None,
        settings: Settings | None = None,
    ) -> None:
        self._explicit_settings = settings is not None
        self.settings = settings or reload_settings()
        self.auth_service = auth_service or DatabricksAuthService(settings=self.settings)
        self.discovery_service = discovery_service or DatabricksDiscoveryService(
            auth_service=self.auth_service
        )
        self.job_intelligence_service = DatabricksJobIntelligenceService(
            auth_service=self.auth_service, settings=self.settings
        )
        self.source_intelligence_service = DatabricksSourceIntelligenceService(
            auth_service=self.auth_service, settings=self.settings
        )
        self.compute_cost_service = DatabricksComputeCostService(
            auth_service=self.auth_service, settings=self.settings
        )
        self.persistence_service = DatabricksPersistenceService()
        self._vault_store: VaultBackedSecretStore | None = None
        self._owner_key: str | None = None
        self._workspaces = self._build_workspace_registry(self.settings)

    def _get_vault_store(self) -> VaultBackedSecretStore:
        if self._vault_store is None:
            self._vault_store = VaultBackedSecretStore(self.settings)
        return self._vault_store

    def _encrypt_pat(
        self, connection_id: str, owner_key: str, token: str, save_preference: str = "persistent"
    ) -> tuple[bytes, str]:
        """Encrypt a Databricks PAT bound to (connection_id, owner_key). Never stores plaintext."""
        ciphertext, kid = self._get_vault_store().encrypt_secret(token, connection_id, owner_key)
        self._pat_credentials[connection_id] = {
            "ciphertext": ciphertext,
            "kid": kid,
            "owner_key": owner_key,
            "aad_connection_id": connection_id,
            "save_preference": save_preference,
        }
        return ciphertext, kid

    def _decrypt_pat(
        self,
        connection_id: str,
        *,
        caller_owner_key: str | None = None,
    ) -> str | None:
        """Decrypt a stored Databricks PAT using its exact AAD (connection_id, owner_key).

        Enforces tenant/user ownership whenever ``caller_owner_key`` or ``self._owner_key``
        is set. Background workers with no caller context (both ``None``) decrypt using the
        stored ``owner_key`` and ``aad_connection_id`` from ``integration_config["connection_id"]``
        with fallback to ``row.id``.
        """
        cred = self._pat_credentials.get(connection_id)
        if not cred:
            return None
        effective_caller = caller_owner_key if caller_owner_key is not None else self._owner_key
        stored_owner = cred.get("owner_key")
        if effective_caller and stored_owner != effective_caller:
            return None
        if not stored_owner:
            return None
        aad_connection_id = str(cred.get("aad_connection_id") or connection_id)
        return self._get_vault_store().decrypt_secret(
            cred["ciphertext"],
            cred["kid"],
            aad_connection_id,
            stored_owner,
        )

    def _resolve_auth_args(self, conn: dict[str, Any]) -> tuple[str | None, str | None]:
        """Return (auth_type, decrypted_pat) for a connection. Never falls back to CLI for PAT."""
        auth_method = str(conn.get("auth_method") or "").strip().lower()
        if auth_method == "pat":
            return "pat", self._decrypt_pat(conn["connection_id"])
        return None, None

    def _effective_auth_method_label(
        self,
        settings: Settings,
        profile_name: str | None,
        environment: str = "development",
    ) -> str:
        """Describe configured auth mode without exposing credentials."""
        if environment in ("production", "prod"):
            return "oauth-m2m (service principal)"
        auth_type = (settings.databricks_auth_type or "").strip().lower()
        if auth_type in ("oauth", "oauth-m2m"):
            return "oauth-m2m (service principal)"
        if profile_name:
            return f"azure-cli / profile:{profile_name}"
        return "azure-cli (delegated)"

    def _build_workspace_registry(self, settings: Settings) -> dict[str, dict[str, Any]]:
        """Build configuration-driven workspace registry supporting Dev, Prod, and custom entries."""
        dev_id = (
            settings.databricks_dev_workspace_id
            or settings.databricks_workspace_id
            or "642006393507276"
        ).strip()
        dev_host = (
            (
                settings.databricks_dev_host
                or settings.databricks_host
                or "https://adb-642006393507276.16.azuredatabricks.net"
            )
            .strip()
            .rstrip("/")
        )
        dev_warehouse = (
            settings.databricks_dev_warehouse_id
            or settings.databricks_warehouse_id
            or "05ed10a52697a344"
        ).strip()

        is_prod_env = (settings.app_env or "").strip().lower() in ("production", "prod")
        raw_azure_profile = (settings.databricks_profile or "").strip()
        azure_profile = (
            None
            if is_prod_env
            else (
                os.environ.get("DATABRICKS_AZURE_CLI_PROFILE")
                or (
                    raw_azure_profile
                    if raw_azure_profile and raw_azure_profile != "azure-dev"
                    else "azure-databricks-finops"
                )
            )
        )
        registry: dict[str, dict[str, Any]] = {
            "databricks-azure-dev": {
                "connection_id": "databricks-azure-dev",
                "workspace_id": dev_id,
                "workspace_name": "adb-deaccelerator-dev"
                if dev_id == "642006393507276"
                else "Azure Databricks Dev",
                "workspace_url": dev_host,
                "cloud": DatabricksCloud.AZURE,
                "region": "centralindia" if dev_id == "642006393507276" else "northcentralus",
                "auth_method": (
                    f"cli-profile ({azure_profile})"
                    if azure_profile
                    else self._effective_auth_method_label(
                        settings, settings.databricks_profile, environment="development"
                    )
                ),
                "profile_name": azure_profile,
                "warehouse_id": dev_warehouse or None,
                "environment": "development",
                "status": DatabricksConnectionStatus.READY_TO_CONNECT,
                "last_connected_at": None,
                "last_error": None,
                "created_at": datetime.now(UTC),
                "updated_at": datetime.now(UTC),
            },
        }

        prod_id = (settings.databricks_prod_workspace_id or "").strip()
        prod_host = (settings.databricks_prod_host or "").strip().rstrip("/")
        if prod_id and prod_host:
            prod_wh = (settings.databricks_prod_warehouse_id or "").strip() or None
            registry["databricks-azure-prod"] = {
                "connection_id": "databricks-azure-prod",
                "workspace_id": prod_id,
                "workspace_name": "Azure Databricks Prod",
                "workspace_url": prod_host,
                "cloud": DatabricksCloud.AZURE,
                "region": "eastus",
                "auth_method": self._effective_auth_method_label(
                    settings, settings.databricks_prod_profile, environment="production"
                ),
                "profile_name": settings.databricks_prod_profile,
                "warehouse_id": prod_wh,
                "environment": "production",
                "status": DatabricksConnectionStatus.READY_TO_CONNECT,
                "last_connected_at": None,
                "last_error": None,
                "created_at": datetime.now(UTC),
                "updated_at": datetime.now(UTC),
            }

        aws_profile = (
            getattr(settings, "databricks_aws_cli_profile", None)
            or os.environ.get("DATABRICKS_AWS_CLI_PROFILE")
            or "aws-databricks-finops"
        )
        registry["databricks-finops-dev"] = {
            "connection_id": "databricks-finops-dev",
            "workspace_id": "2250283018608626",
            "workspace_name": "AWS Databricks FinOps",
            "workspace_url": "https://dbc-8e061b63-c3bf.cloud.databricks.com",
            "cloud": DatabricksCloud.AWS,
            "region": "us-east-1",
            "auth_method": f"cli-profile ({aws_profile})",
            "profile_name": aws_profile,
            "warehouse_id": (os.environ.get("DATABRICKS_AWS_WAREHOUSE_ID") or "").strip() or None,
            "environment": "development",
            "status": DatabricksConnectionStatus.READY_TO_CONNECT,
            "last_connected_at": None,
            "last_error": None,
            "created_at": datetime.now(UTC),
            "updated_at": datetime.now(UTC),
        }

        seen_workspace_ids = {v["workspace_id"] for v in registry.values()}
        raw_extra = (settings.databricks_workspaces_json or "").strip()
        if raw_extra:
            try:
                extra_entries = json.loads(raw_extra)
                if isinstance(extra_entries, list):
                    for item in extra_entries:
                        if not isinstance(item, dict):
                            continue
                        cid = str(item.get("connection_id") or "").strip()
                        wid = str(item.get("workspace_id") or "").strip()
                        if not cid or not wid or wid in seen_workspace_ids:
                            continue
                        seen_workspace_ids.add(wid)
                        wurl = str(item.get("workspace_url") or "").strip().rstrip("/")
                        if not (cid and wid and wurl):
                            continue
                        cloud_val = str(item.get("cloud") or "azure").lower()
                        registry[cid] = {
                            "connection_id": cid,
                            "workspace_id": wid,
                            "workspace_name": str(item.get("workspace_name") or cid),
                            "workspace_url": wurl,
                            "cloud": DatabricksCloud(cloud_val)
                            if cloud_val in ("azure", "aws", "gcp")
                            else DatabricksCloud.AZURE,
                            "region": item.get("region"),
                            "auth_method": str(
                                item.get("auth_method")
                                or self._effective_auth_method_label(
                                    settings, item.get("profile_name")
                                )
                            ),
                            "profile_name": item.get("profile_name"),
                            "warehouse_id": item.get("warehouse_id"),
                            "environment": item.get("environment"),
                            "status": DatabricksConnectionStatus.READY_TO_CONNECT,
                            "last_connected_at": None,
                            "last_error": None,
                            "created_at": datetime.now(UTC),
                            "updated_at": datetime.now(UTC),
                        }
            except Exception as exc:
                logger.warning("invalid_databricks_workspaces_json", error=str(exc))

        # One process-wide mutable entry per connection. Every service instance (the API creates
        # one per request) must mutate the SAME dict, otherwise a status written by a long-running
        # discovery is lost when the next instance replaces the shared entry with a copy.
        live_keys = {
            "status",
            "last_connected_at",
            "last_error",
            "updated_at",
            "created_at",
            "auth_method",
            "profile_name",
            "warehouse_id",
            "has_stored_token",
            "db_synced",
        }
        for cid, entry in list(registry.items()):
            prev = self._shared_workspaces.get(cid)
            if (
                prev
                and prev.get("workspace_id") == entry["workspace_id"]
                and prev.get("workspace_url") == entry["workspace_url"]
            ):
                for key, value in entry.items():
                    if key not in live_keys:
                        prev[key] = value  # refresh static configuration in place
                registry[cid] = prev
            else:
                self._shared_workspaces[cid] = entry

        return registry

    def _excluded_workspace_ids(self) -> set[str]:
        # Use the injected settings: reading the process-global settings here made the exclusion
        # list ignore the configuration this service was built with.
        raw = (self.settings.databricks_excluded_workspace_ids or "").strip()
        return {part.strip() for part in raw.split(",") if part.strip()}

    def list_connections(self) -> list[DatabricksConnectionResponse]:
        """List all configured Databricks workspace connections."""
        excluded = self._excluded_workspace_ids()
        return [
            DatabricksConnectionResponse(
                **{
                    **data,
                    "has_stored_token": data["connection_id"] in self._pat_credentials
                    or bool(data.get("has_stored_token")),
                }
            )
            for data in self._workspaces.values()
            if data.get("workspace_id") not in excluded
        ]

    def get_connection(self, connection_id: str) -> DatabricksConnectionResponse | None:
        """Fetch connection metadata by connection_id or workspace_id."""
        data = self._resolve_raw_connection(connection_id)
        if not data:
            return None
        return DatabricksConnectionResponse(
            **{
                **data,
                "has_stored_token": data["connection_id"] in self._pat_credentials
                or bool(data.get("has_stored_token")),
            }
        )

    def _resolve_raw_connection(self, identifier: str) -> dict[str, Any] | None:
        """Resolve mutable connection dict by connection_id or workspace_id."""
        excluded = self._excluded_workspace_ids()
        if identifier in self._workspaces:
            entry = self._workspaces[identifier]
            return None if entry.get("workspace_id") in excluded else entry
        for candidate in self._workspaces.values():
            if candidate["workspace_id"] == identifier:
                return None if candidate.get("workspace_id") in excluded else candidate
        return None

    def list_warehouses(self, connection_id: str) -> list[SqlWarehouseStatus]:
        """Discover SQL warehouses strictly scoped to the specified workspace connection."""
        raw = self._resolve_raw_connection(connection_id)
        if not raw:
            raise ValueError(f"Unknown Databricks connection '{connection_id}'.")
        cloud = raw["cloud"].value if hasattr(raw["cloud"], "value") else str(raw["cloud"])
        auth_type, pat_token = self._resolve_auth_args(raw)
        client = self.auth_service.create_workspace_client(
            host=raw["workspace_url"],
            cloud=cloud,
            profile=raw.get("profile_name"),
            auth_type=auth_type,
            environment=raw.get("environment"),
            token=pat_token,
        )
        warehouses: list[SqlWarehouseStatus] = []
        for wh in client.warehouses.list():
            wid = str(getattr(wh, "id", "") or "")
            if not wid:
                continue
            state_obj = getattr(wh, "state", None)
            state_str = (
                str(getattr(state_obj, "value", state_obj) or "UNKNOWN").rsplit(".", 1)[-1].upper()
            )
            warehouses.append(
                SqlWarehouseStatus(  # type: ignore[call-arg]
                    warehouse_id=wid,
                    name=str(getattr(wh, "name", wid) or wid),
                    state=state_str,
                    cluster_size=getattr(wh, "cluster_size", None),
                    auto_stop_mins=getattr(wh, "auto_stop_mins", None),
                    num_clusters=getattr(wh, "num_clusters", None),
                    warehouse_type=str(
                        getattr(
                            getattr(wh, "warehouse_type", None),
                            "value",
                            getattr(wh, "warehouse_type", None),
                        )
                        or ""
                    )
                    or None,
                    enable_serverless_compute=getattr(wh, "enable_serverless_compute", None),
                    jdbc_url=getattr(wh, "jdbc_url", None),
                )
            )
        if warehouses and not raw.get("warehouse_id"):
            raw["warehouse_id"] = warehouses[0].warehouse_id
        return warehouses

    def _status_from_error_text(self, error_text: str) -> DatabricksConnectionStatus:
        """Map an error diagnostic string to exact DatabricksConnectionStatus."""
        kind = classify_databricks_error(error_text)
        if kind == "permission_denied":
            return DatabricksConnectionStatus.PERMISSION_DENIED
        if kind == "auth_failed":
            return DatabricksConnectionStatus.AUTH_FAILED
        return DatabricksConnectionStatus.CONNECTION_ERROR

    async def test_connection(self, connection_id: str) -> DatabricksConnectionTestResponse:
        """Validate live credentials and connectivity against the target Databricks workspace."""
        conn = self._resolve_raw_connection(connection_id)
        now = datetime.now(UTC)
        if not conn:
            return DatabricksConnectionTestResponse(
                connection_id=connection_id,
                workspace_id="unknown",
                workspace_url="",
                success=False,
                status=DatabricksConnectionStatus.CONNECTION_ERROR,
                details=f"Databricks connection '{connection_id}' not found.",
                tested_at=now,
            )

        auth_type, pat_token = self._resolve_auth_args(conn)
        try:
            success, details, username = await asyncio.wait_for(
                asyncio.to_thread(
                    self.auth_service.test_connection,
                    host=conn["workspace_url"],
                    cloud=conn["cloud"].value,
                    profile=conn["profile_name"],
                    auth_type=auth_type,
                    environment=conn.get("environment"),
                    token=pat_token,
                ),
                timeout=18.0,
            )
        except TimeoutError:
            success = False
            username = None
            details = (
                "Databricks workspace connection test timed out after 18 seconds. "
                "Verify the workspace URL, network reachability, and credentials."
            )

        conn["updated_at"] = now
        if success:
            conn["status"] = DatabricksConnectionStatus.CONNECTED
            conn["last_connected_at"] = now
            conn["last_error"] = None
        else:
            conn["status"] = self._status_from_error_text(details)
            conn["last_error"] = details

        return DatabricksConnectionTestResponse(
            connection_id=conn["connection_id"],
            workspace_id=conn["workspace_id"],
            workspace_url=conn["workspace_url"],
            success=success,
            status=conn["status"],
            current_user=username,
            details=details,
            tested_at=now,
        )

    async def get_or_discover_workspace(
        self, connection_id: str, force_refresh: bool = False, keep_metadata: bool = False
    ) -> DatabricksWorkspaceDiscoveryResponse:
        """Retrieve cached discovery or execute fresh live workspace discovery."""
        conn = self._resolve_raw_connection(connection_id)
        now = datetime.now(UTC)
        if not conn:
            return DatabricksWorkspaceDiscoveryResponse(
                connection_id=connection_id,
                workspace_id="unknown",
                workspace_name="Unknown Workspace",
                workspace_url="",
                cloud=DatabricksCloud.AZURE,
                overall_status="failed",
                categories={},
                resources=[],
                total_resources_count=0,
                discovered_at=now,
            )

        canonical_cid = str(conn["connection_id"])
        if force_refresh:
            if not keep_metadata:
                self._uc_cache.pop(canonical_cid, None)
                self._system_tables_cache.pop(canonical_cid, None)
        elif canonical_cid in self._discovery_cache:
            return self._discovery_cache[canonical_cid]

        auth_type, pat_token = self._resolve_auth_args(conn)
        resp = await self.discovery_service.discover_workspace(
            connection_id=canonical_cid,
            host=conn["workspace_url"],
            cloud=conn["cloud"],
            workspace_id=conn["workspace_id"],
            workspace_name=conn["workspace_name"],
            profile=conn["profile_name"],
            environment=conn.get("environment"),
            auth_type=auth_type,
            token=pat_token,
        )

        # Update connection state based on discovery outcome without masking auth/permission failures
        conn["updated_at"] = now
        ws_cat = resp.categories.get("workspace")
        ws_err = ws_cat.error_message if ws_cat else None

        if resp.overall_status in ("completed", "partial_failure"):
            conn["status"] = DatabricksConnectionStatus.CONNECTED
            conn["last_connected_at"] = now
            conn["last_error"] = None
        else:
            first_err = ws_err or next(
                (c.error_message for c in resp.categories.values() if c.error_message),
                "Workspace discovery failed.",
            )
            if ws_cat and ws_cat.status == CategoryDiscoveryStatus.AUTH_FAILED:
                conn["status"] = DatabricksConnectionStatus.AUTH_FAILED
            elif ws_cat and ws_cat.status == CategoryDiscoveryStatus.PERMISSION_DENIED:
                conn["status"] = DatabricksConnectionStatus.PERMISSION_DENIED
            else:
                conn["status"] = self._status_from_error_text(first_err)
            conn["last_error"] = first_err

        state = self._refresh_state.setdefault(canonical_cid, {})
        state["last_attempt_at"] = now
        previous = self._discovery_cache.get(canonical_cid)
        if resp.overall_status == "failed":
            state["last_error"] = conn.get("last_error") or "Workspace discovery failed."
            if previous is not None and previous.overall_status != "failed":
                # Never replace a good inventory with an empty failed one: keep it, flag it stale.
                return previous
        else:
            state["last_success_at"] = resp.discovered_at
            state["last_error"] = None
        self._discovery_cache[canonical_cid] = resp
        return resp

    async def get_health(self, connection_id: str) -> DatabricksConnectionHealthResponse:
        """Return comprehensive health, permissions, and discovery summary for a connection."""
        conn = self._resolve_raw_connection(connection_id)
        if not conn:
            return DatabricksConnectionHealthResponse(
                connection_id=connection_id,
                workspace_id="unknown",
                cloud=DatabricksCloud.AZURE,
                status=DatabricksConnectionStatus.CONNECTION_ERROR,
                last_error=f"Connection ID '{connection_id}' not recognized.",
                limitations=["Connection ID not recognized."],
            )

        canonical_cid = str(conn["connection_id"])
        discovery = await self.get_or_discover_workspace(canonical_cid, force_refresh=False)
        cats_summary = {k: v.status for k, v in discovery.categories.items()}
        counts: dict[str, int] = {}
        for r in discovery.resources:
            counts[r.resource_type] = counts.get(r.resource_type, 0) + 1

        capabilities = [
            f"category:{k}"
            for k, v in discovery.categories.items()
            if v.status
            in (CategoryDiscoveryStatus.AVAILABLE, CategoryDiscoveryStatus.NO_RESOURCES_FOUND)
        ]
        limitations = [
            f"{k}: {v.error_message}" for k, v in discovery.categories.items() if v.error_message
        ]

        # Extract current user from workspace metadata item
        auth_user = None
        for r in discovery.resources:
            if r.resource_type == "workspace" and r.creator:
                auth_user = r.creator
                break

        refresh = self._refresh_state.get(canonical_cid, {})
        interval = max(int(self.settings.databricks_inventory_refresh_seconds), 1)
        last_ok = refresh.get("last_success_at") or (
            discovery.discovered_at if discovery.overall_status != "failed" else None
        )
        stale = bool(refresh.get("last_error")) or (
            last_ok is not None and (now_utc() - last_ok).total_seconds() > interval * 3
        )
        warehouses = [r for r in discovery.resources if r.resource_type == "warehouse"]
        target_wh = next(
            (w for w in warehouses if w.id == conn.get("warehouse_id")),
            warehouses[0] if warehouses else None,
        )
        sql_wh = SqlWarehouseStatus(
            warehouse_id=target_wh.id if target_wh else conn.get("warehouse_id"),
            warehouse_name=target_wh.name if target_wh else None,
            state=target_wh.status if target_wh else None,
            sql_available=bool(target_wh and target_wh.status == "RUNNING"),
            message=(
                "SQL warehouse is running."
                if target_wh and target_wh.status == "RUNNING"
                else f"SQL warehouse is {target_wh.status if target_wh else 'not discovered'}; "
                "it is never started automatically and requires explicit approval."
            ),
        )
        return DatabricksConnectionHealthResponse(
            connection_id=canonical_cid,
            workspace_id=conn["workspace_id"],
            cloud=conn["cloud"],
            status=conn["status"],
            connection_state=connection_state_for(conn),
            workspace_name=conn.get("workspace_name"),
            workspace_url=conn.get("workspace_url"),
            environment=conn.get("environment"),
            last_connected_at=conn.get("last_connected_at"),
            last_discovery_at=last_ok,
            last_discovery_attempt_at=refresh.get("last_attempt_at"),
            discovery_stale=stale,
            refresh_interval_seconds=interval,
            sql_warehouse=sql_wh,
            authenticated_user=auth_user,
            auth_method=conn["auth_method"],
            last_error=conn.get("last_error"),
            last_verified_at=conn["last_connected_at"],
            categories_summary=cats_summary,
            resource_counts_by_type=counts,
            capabilities=capabilities,
            limitations=limitations,
        )

    async def get_category_resources(
        self,
        connection_id: str,
        category: str,
        limit: int = 50,
        offset: int = 0,
        force_refresh: bool = False,
        job_id: int | None = None,
        page_token: str | None = None,
    ) -> DatabricksCategoryPageResponse:
        """Return paginated resources and state for a single workspace discovery category."""
        now = datetime.now(UTC)
        conn = self._resolve_raw_connection(connection_id)
        if not conn:
            return DatabricksCategoryPageResponse(
                connection_id=connection_id,
                workspace_id="unknown",
                workspace_name="Unknown Workspace",
                workspace_url="",
                category=category,
                status=CategoryDiscoveryStatus.CONNECTION_ERROR,
                discovery_state=DatabricksResourceState.UNAVAILABLE,
                source_api="databricks-sdk",
                retrieved_at=now,
                error_code="CONNECTION_NOT_FOUND",
                error_message=f"Databricks connection '{connection_id}' was not found.",
            )

        ws_env = conn.get("environment")
        if (job_id is not None and category == "job_runs") or (
            page_token and category in ("jobs", "job_runs")
        ):
            auth_type, pat_token = self._resolve_auth_args(conn)
            client, err_text, raw_exc = await asyncio.to_thread(
                self.discovery_service.init_client,
                host=conn["workspace_url"],
                cloud=conn["cloud"],
                profile=conn["profile_name"],
                auth_type=auth_type,
                environment=ws_env,
                token=pat_token,
            )
            if not client:
                cat_err = self.discovery_service._build_error_category_result(
                    category,
                    conn["workspace_id"],
                    f"databricks-sdk/{category}",
                    raw_exc or Exception(err_text or "Client unavailable"),
                    now,
                )
                return DatabricksCategoryPageResponse(
                    connection_id=str(conn["connection_id"]),
                    workspace_id=conn["workspace_id"],
                    workspace_name=conn["workspace_name"],
                    workspace_url=conn["workspace_url"],
                    environment=ws_env,
                    category=category,
                    status=cat_err.status,
                    discovery_state=cat_err.discovery_state or DatabricksResourceState.UNAVAILABLE,
                    source_api=cat_err.source_api or f"databricks-sdk/{category}",
                    retrieved_at=now,
                    http_status=cat_err.http_status,
                    error_code=cat_err.error_code,
                    error_message=cat_err.error_message,
                )
            if category == "jobs":
                cat_info, matching = await asyncio.to_thread(
                    self.discovery_service.discover_jobs,
                    client,
                    conn["workspace_id"],
                    now,
                    page_token=page_token,
                )
            else:
                cat_info, matching = await asyncio.to_thread(
                    self.discovery_service.discover_job_runs,
                    client,
                    conn["workspace_id"],
                    now,
                    max_items=max(1, min(limit, 500)),
                    job_id=job_id,
                    page_token=page_token,
                )
            safe_offset = max(0, offset)
            safe_limit = max(1, min(limit, 500))
            page_items = matching[safe_offset : safe_offset + safe_limit]
            has_more = (safe_offset + safe_limit) < len(matching) or cat_info.has_more
            next_token = (
                str(safe_offset + safe_limit)
                if (safe_offset + safe_limit) < len(matching)
                else None
            )
            return DatabricksCategoryPageResponse(
                connection_id=str(conn["connection_id"]),
                workspace_id=conn["workspace_id"],
                workspace_name=conn["workspace_name"],
                workspace_url=conn["workspace_url"],
                environment=ws_env,
                category=category,
                status=cat_info.status,
                discovery_state=cat_info.discovery_state or DatabricksResourceState.UNAVAILABLE,
                source_api=cat_info.source_api or f"databricks-sdk/{category}",
                retrieved_at=cat_info.discovered_at or now,
                items=page_items,
                total_returned=len(page_items),
                has_more=has_more,
                next_page_token=next_token or cat_info.next_page_token,
                empty_confirmed=cat_info.empty_confirmed,
                http_status=cat_info.http_status,
                error_code=cat_info.error_code,
                error_message=cat_info.error_message,
            )

        discovery = await self.get_or_discover_workspace(
            str(conn["connection_id"]), force_refresh=force_refresh
        )
        cached_cat = discovery.categories.get(category)
        if not cached_cat:
            return DatabricksCategoryPageResponse(
                connection_id=str(conn["connection_id"]),
                workspace_id=conn["workspace_id"],
                workspace_name=conn["workspace_name"],
                workspace_url=conn["workspace_url"],
                environment=ws_env,
                category=category,
                status=CategoryDiscoveryStatus.UNSUPPORTED,
                discovery_state=DatabricksResourceState.NOT_SUPPORTED,
                source_api="databricks-sdk",
                retrieved_at=discovery.discovered_at,
                error_code="UNKNOWN_CATEGORY",
                error_message=f"Category '{category}' is not supported.",
            )

        type_map: dict[str, set[str]] = {
            "workspace": {"workspace"},
            "clusters": {"cluster"},
            "cluster_policies": {"cluster_policy"},
            "instance_pools": {"instance_pool"},
            "warehouses": {"warehouse"},
            "jobs": {"job"},
            "job_runs": {"job_run"},
            "pipelines": {"pipeline"},
            "model_serving": {"serving_endpoint"},
            "mlflow": {"mlflow_experiment", "mlflow_run"},
            "unity_catalog": {"catalog"},
            "apps": {"app"},
        }
        allowed_types = type_map.get(category, set())
        matching = [r for r in discovery.resources if r.resource_type in allowed_types]
        safe_offset = max(0, offset)
        safe_limit = max(1, min(limit, 500))
        page_items = matching[safe_offset : safe_offset + safe_limit]
        has_more = (safe_offset + safe_limit) < len(matching) or cached_cat.has_more
        next_token = (
            str(safe_offset + safe_limit) if (safe_offset + safe_limit) < len(matching) else None
        )

        return DatabricksCategoryPageResponse(
            connection_id=str(conn["connection_id"]),
            workspace_id=conn["workspace_id"],
            workspace_name=conn["workspace_name"],
            workspace_url=conn["workspace_url"],
            environment=ws_env,
            category=category,
            status=cached_cat.status,
            discovery_state=cached_cat.discovery_state or DatabricksResourceState.UNAVAILABLE,
            source_api=cached_cat.source_api or f"databricks-sdk/{category}",
            retrieved_at=cached_cat.discovered_at or discovery.discovered_at,
            items=page_items,
            total_returned=len(page_items),
            has_more=has_more,
            next_page_token=next_token,
            empty_confirmed=cached_cat.empty_confirmed,
            http_status=cached_cat.http_status,
            error_code=cached_cat.error_code,
            error_message=cached_cat.error_message,
        )

    async def get_unity_catalog_metadata(
        self,
        connection_id: str,
        catalog_name: str | None = None,
        include_permissions: bool = True,
        force_refresh: bool = False,
    ) -> UnityCatalogMetadataResponse:
        """Fetch live Unity Catalog catalogs, schemas, tables, and effective grants."""
        now = datetime.now(UTC)
        conn = self._resolve_raw_connection(connection_id)
        if not conn:
            return UnityCatalogMetadataResponse(
                connection_id=connection_id,
                workspace_id="unknown",
                workspace_url="",
                status=CategoryDiscoveryStatus.CONNECTION_ERROR,
                discovery_state=DatabricksResourceState.UNAVAILABLE,
                retrieved_at=now,
                error_code="CONNECTION_NOT_FOUND",
                error_message=f"Databricks connection '{connection_id}' was not found.",
            )

        canonical_cid = str(conn["connection_id"])
        if not force_refresh and not catalog_name and canonical_cid in self._uc_cache:
            return self._uc_cache[canonical_cid]

        auth_type, pat_token = self._resolve_auth_args(conn)
        client, err_text, raw_exc = await asyncio.to_thread(
            self.discovery_service.init_client,
            host=conn["workspace_url"],
            cloud=conn["cloud"],
            profile=conn["profile_name"],
            auth_type=auth_type,
            environment=conn.get("environment"),
            token=pat_token,
        )
        res = await asyncio.to_thread(
            self.discovery_service.discover_unity_catalog_hierarchy,
            client=client,
            connection_id=canonical_cid,
            workspace_id=conn["workspace_id"],
            workspace_url=conn["workspace_url"],
            now=now,
            catalog_name=catalog_name,
            include_permissions=include_permissions,
            init_error=raw_exc,
            init_error_text=err_text,
            workspace_name=conn["workspace_name"],
            environment=conn.get("environment"),
        )
        if not catalog_name:
            self._uc_cache[canonical_cid] = res
        return res

    async def get_system_tables_metadata(
        self,
        connection_id: str,
        force_refresh: bool = False,
        warehouse_id: str | None = None,
    ) -> SystemTablesMetadataResponse:
        """Discover live System Tables schemas, table columns, and SELECT grants (zero SQL)."""
        now = datetime.now(UTC)
        conn = self._resolve_raw_connection(connection_id)
        if not conn:
            return SystemTablesMetadataResponse(
                connection_id=connection_id,
                workspace_id="unknown",
                workspace_url="",
                status=CategoryDiscoveryStatus.CONNECTION_ERROR,
                discovery_state=DatabricksResourceState.UNAVAILABLE,
                retrieved_at=now,
                error_code="CONNECTION_NOT_FOUND",
                error_message=f"Databricks connection '{connection_id}' was not found.",
            )

        canonical_cid = str(conn["connection_id"])
        if not force_refresh and not warehouse_id and canonical_cid in self._system_tables_cache:
            return self._system_tables_cache[canonical_cid]

        resolved_wh = (
            warehouse_id
            or conn.get("warehouse_id")
            or self.settings.databricks_warehouse_id
            or None
        )

        auth_type, pat_token = self._resolve_auth_args(conn)
        client, err_text, raw_exc = await asyncio.to_thread(
            self.discovery_service.init_client,
            host=conn["workspace_url"],
            cloud=conn["cloud"],
            profile=conn["profile_name"],
            auth_type=auth_type,
            environment=conn.get("environment"),
            token=pat_token,
        )
        res = await asyncio.to_thread(
            self.discovery_service.discover_system_tables_metadata,
            client=client,
            connection_id=canonical_cid,
            workspace_id=conn["workspace_id"],
            workspace_url=conn["workspace_url"],
            now=now,
            init_error=raw_exc,
            init_error_text=err_text,
            workspace_name=conn["workspace_name"],
            environment=conn.get("environment"),
            warehouse_id=resolved_wh,
        )
        if not warehouse_id:
            self._system_tables_cache[canonical_cid] = res
        return res

    async def get_query_history(
        self,
        connection_id: str,
        warehouse_id: str | None = None,
        status_filter: str | None = None,
        start_time_ms: int | None = None,
        end_time_ms: int | None = None,
        query_source: str | None = None,
        max_results: int = 50,
        page_token: str | None = None,
    ) -> LiveQueryHistoryResponse:
        """Fetch paginated live SQL query history via Query History REST API (zero SQL executed)."""
        now = datetime.now(UTC)
        conn = self._resolve_raw_connection(connection_id)
        if not conn:
            return LiveQueryHistoryResponse(
                connection_id=connection_id,
                workspace_id="unknown",
                workspace_url="",
                status=CategoryDiscoveryStatus.CONNECTION_ERROR,
                discovery_state=DatabricksResourceState.UNAVAILABLE,
                retrieved_at=now,
                error_code="CONNECTION_NOT_FOUND",
                error_message=f"Databricks connection '{connection_id}' was not found.",
            )

        auth_type, pat_token = self._resolve_auth_args(conn)
        client, err_text, raw_exc = await asyncio.to_thread(
            self.discovery_service.init_client,
            host=conn["workspace_url"],
            cloud=conn["cloud"],
            profile=conn["profile_name"],
            auth_type=auth_type,
            environment=conn.get("environment"),
            token=pat_token,
        )
        return await asyncio.to_thread(
            self.discovery_service.discover_query_history,
            client=client,
            connection_id=str(conn["connection_id"]),
            workspace_id=conn["workspace_id"],
            workspace_url=conn["workspace_url"],
            now=now,
            warehouse_id=warehouse_id,
            status_filter=status_filter,
            start_time_ms=start_time_ms,
            end_time_ms=end_time_ms,
            query_source=query_source,
            max_results=max(1, min(max_results, 100)),
            page_token=page_token,
            init_error=raw_exc,
            init_error_text=err_text,
            workspace_name=conn["workspace_name"],
            environment=conn.get("environment"),
        )

    async def get_job_intelligence(
        self,
        connection_id: str,
        runs_limit_per_job: int = 100,
        force_refresh: bool = False,
    ) -> JobIntelligenceResponse:
        """Retrieve persisted Job Intelligence (or refresh live if force_refresh=True)."""
        conn = self._resolve_raw_connection(connection_id)
        if not conn:
            return JobIntelligenceResponse(
                workspace_id="unknown",
                workspace_url="",
                cloud="aws",
                retrieved_at=now_utc(),
                total_jobs=0,
                jobs=[],
                observation_window_runs_per_job=runs_limit_per_job,
                sampling_notes=f"Databricks connection '{connection_id}' was not found.",
            )

        canonical_cid = str(conn["connection_id"])
        cloud_str = conn["cloud"].value if hasattr(conn["cloud"], "value") else str(conn["cloud"])

        if not force_refresh:
            persisted = await self.persistence_service.load_persisted_job_intelligence(
                connection_id=canonical_cid,
                workspace_id=conn["workspace_id"],
                workspace_url=conn["workspace_url"],
                cloud=cloud_str,
            )
            if persisted is not None:
                # Reconcile job complexity with canonical persisted D6 assessments (d6-complexity-v1)
                try:
                    opt_service = DatabricksOptimizationService(settings=self.settings)
                    session_factory = get_session_factory()
                    async with session_factory() as session:
                        d6 = await opt_service.get_persisted_analysis(
                            session,
                            tenant_id=str(conn.get("tenant_id", "default")),
                            connection_id=canonical_cid,
                            workspace_id=str(conn["workspace_id"]),
                            workspace_name=str(conn.get("display_name") or conn["workspace_id"]),
                            cloud=cloud_str,
                        )
                    by_job = {a.job_id: a for a in d6.complexity_assessments}
                    level_map = {
                        "Small": JobComplexity.SMALL,
                        "Medium": JobComplexity.MEDIUM,
                        "Large": JobComplexity.LARGE,
                        "Insufficient evidence": JobComplexity.INSUFFICIENT_EVIDENCE,
                    }
                    for jb in persisted.jobs:
                        if jb.job_id in by_job:
                            ca = by_job[jb.job_id]
                            jb.evidence.job_complexity = level_map.get(
                                ca.complexity_level, JobComplexity.INSUFFICIENT_EVIDENCE
                            )
                            jb.evidence.preliminary_classification = ca.is_preliminary
                except Exception as exc:
                    logger.warning("complexity_reconciliation_skipped", error=str(exc))
                return persisted
            return JobIntelligenceResponse(
                workspace_id=conn["workspace_id"],
                workspace_url=conn["workspace_url"],
                cloud=cloud_str,
                retrieved_at=now_utc(),
                total_jobs=0,
                jobs=[],
                observation_window_runs_per_job=runs_limit_per_job,
                data_source="not_yet_ingested",
                persistence_verified=True,
                sampling_notes="No persisted Job Intelligence snapshot yet. Click 'Refresh Runs' to ingest live metadata.",
            )

        return await self.refresh_job_intelligence(
            connection_id=canonical_cid,
            runs_limit_per_job=runs_limit_per_job,
        )

    async def refresh_job_intelligence(
        self,
        connection_id: str,
        runs_limit_per_job: int = 100,
    ) -> JobIntelligenceResponse:
        """Execute live Job, Task, and Run ingestion and persist idempotently to PostgreSQL."""
        conn = self._resolve_raw_connection(connection_id)
        if not conn:
            return JobIntelligenceResponse(
                workspace_id="unknown",
                workspace_url="",
                cloud="aws",
                retrieved_at=now_utc(),
                total_jobs=0,
                jobs=[],
                observation_window_runs_per_job=runs_limit_per_job,
                sampling_notes=f"Databricks connection '{connection_id}' was not found.",
            )

        canonical_cid = str(conn["connection_id"])
        cloud_str = conn["cloud"].value if hasattr(conn["cloud"], "value") else str(conn["cloud"])
        live_res = await self.job_intelligence_service.get_job_intelligence(
            host=conn["workspace_url"],
            cloud=cloud_str,
            profile=conn["profile_name"],
            workspace_id=conn["workspace_id"],
            runs_limit_per_job=runs_limit_per_job,
        )
        await self.persistence_service.persist_job_intelligence(canonical_cid, live_res)
        live_res.persistence_verified = True
        return live_res

    async def get_source_intelligence(
        self,
        connection_id: str,
        job_id: str | None = None,
    ) -> SourceIntelligenceResponse:
        """Load persisted Source Code Intelligence from PostgreSQL (never triggers live crawl on GET)."""
        conn = self._resolve_raw_connection(connection_id)
        if not conn:
            return SourceIntelligenceResponse(
                connection_id=connection_id,
                workspace_id="unknown",
                workspace_url="",
                data_source="not_found",
                persistence_verified=False,
                retrieved_at=now_utc(),
                summary=SourceIntelligenceSummary(),
                limitations=[f"Databricks connection '{connection_id}' was not found."],
            )

        canonical_cid = str(conn["connection_id"])
        persisted = await self.persistence_service.load_persisted_source_intelligence(
            connection_id=canonical_cid,
            workspace_id=conn["workspace_id"],
            workspace_url=conn["workspace_url"],
        )
        if persisted is None:
            return SourceIntelligenceResponse(
                connection_id=canonical_cid,
                workspace_id=conn["workspace_id"],
                workspace_url=conn["workspace_url"],
                data_source="not_yet_ingested",
                persistence_verified=True,
                retrieved_at=now_utc(),
                summary=SourceIntelligenceSummary(job_level_source_status="NOT_YET_ANALYZED"),
                limitations=[
                    "No persisted Source Code Intelligence snapshot yet. Trigger manual analysis refresh."
                ],
            )

        if job_id:
            persisted.records = [r for r in persisted.records if r.job_id == job_id]
        return persisted

    async def refresh_source_intelligence(
        self,
        connection_id: str,
        include_standalone_sample: bool = True,
    ) -> SourceIntelligenceResponse:
        """Retrieve authorized job-associated sources, run local static analysis, and persist to PostgreSQL."""
        conn = self._resolve_raw_connection(connection_id)
        if not conn:
            return SourceIntelligenceResponse(
                connection_id=connection_id,
                workspace_id="unknown",
                workspace_url="",
                data_source="not_found",
                persistence_verified=False,
                retrieved_at=now_utc(),
                summary=SourceIntelligenceSummary(),
                limitations=[f"Databricks connection '{connection_id}' was not found."],
            )

        canonical_cid = str(conn["connection_id"])
        cloud_str = conn["cloud"].value if hasattr(conn["cloud"], "value") else str(conn["cloud"])
        live_res = await self.source_intelligence_service.discover_and_analyze_workspace_sources(
            connection_id=canonical_cid,
            host=conn["workspace_url"],
            cloud=cloud_str,
            profile=conn["profile_name"],
            workspace_id=conn["workspace_id"],
            include_standalone_sample=include_standalone_sample,
        )
        await self.persistence_service.persist_source_intelligence(canonical_cid, live_res)
        live_res.persistence_verified = True
        return live_res

    async def get_job_source_drilldown(
        self,
        connection_id: str,
        job_id: str,
    ) -> JobSourceDrilldownResponse:
        """Return persisted job- and task-level Source Code Intelligence drill-down."""
        full = await self.get_source_intelligence(connection_id=connection_id, job_id=job_id)
        job_name = full.records[0].job_name if full.records else None
        total_findings = sum(r.finding_count for r in full.records)
        return JobSourceDrilldownResponse(
            connection_id=full.connection_id,
            workspace_id=full.workspace_id,
            job_id=job_id,
            job_name=job_name,
            retrieved_at=full.retrieved_at,
            records=full.records,
            total_findings=total_findings,
        )

    async def get_compute_performance(
        self, connection_id: str, job_id: str | None = None
    ) -> ComputePerformanceResponse:
        """Load persisted Compute Performance from PostgreSQL (zero outbound Databricks calls)."""
        conn = self._resolve_raw_connection(connection_id)
        if not conn:
            return ComputePerformanceResponse(
                connection_id=connection_id,
                workspace_id="unknown",
                workspace_url="",
                data_source="not_found",
                persistence_verified=False,
                retrieved_at=now_utc(),
                telemetry_coverage=TelemetryCoverageStatus.NO_DATA,
                telemetry_note=f"Databricks connection '{connection_id}' was not found.",
            )
        resp = await self.compute_cost_service.load_persisted_compute_performance(
            connection_id=str(conn["connection_id"]),
            workspace_id=conn["workspace_id"],
            workspace_url=conn["workspace_url"],
        )
        if job_id is not None:
            snaps = [s for s in resp.snapshots if s.job_id == job_id]
            cluster_ids = {s.cluster_id for s in snaps if s.cluster_id}
            utils = [u for u in resp.utilization_observations if u.cluster_id in cluster_ids]
            resp = resp.model_copy(
                update={
                    "total_compute_snapshots": len(snaps),
                    "serverless_count": sum(
                        1 for s in snaps if str(s.compute_type.value) == "SERVERLESS"
                    ),
                    "automated_job_compute_count": sum(
                        1 for s in snaps if str(s.compute_type.value) == "AUTOMATED_JOB_COMPUTE"
                    ),
                    "all_purpose_count": sum(
                        1 for s in snaps if str(s.compute_type.value) == "ALL_PURPOSE"
                    ),
                    "sql_warehouse_count": sum(
                        1 for s in snaps if str(s.compute_type.value) == "SQL_WAREHOUSE"
                    ),
                    "unknown_compute_count": sum(
                        1
                        for s in snaps
                        if str(s.compute_type.value)
                        not in (
                            "SERVERLESS",
                            "AUTOMATED_JOB_COMPUTE",
                            "ALL_PURPOSE",
                            "SQL_WAREHOUSE",
                        )
                    ),
                    "unique_physical_compute_count": len(
                        {
                            s.cluster_id or s.compute_name or f"{s.job_id}:{s.task_key}"
                            for s in snaps
                        }
                    ),
                    "snapshots": snaps,
                    "utilization_observations": utils,
                }
            )
        return resp

    async def refresh_compute_metadata(self, connection_id: str) -> ComputePerformanceResponse:
        """Refresh non-chargeable compute metadata & system table access assessment."""
        conn = self._resolve_raw_connection(connection_id)
        if not conn:
            return ComputePerformanceResponse(
                connection_id=connection_id,
                workspace_id="unknown",
                workspace_url="",
                data_source="not_found",
                persistence_verified=False,
                retrieved_at=now_utc(),
                telemetry_coverage=TelemetryCoverageStatus.NO_DATA,
                telemetry_note=f"Databricks connection '{connection_id}' was not found.",
            )
        cloud_str = conn["cloud"].value if hasattr(conn["cloud"], "value") else str(conn["cloud"])
        return await self.compute_cost_service.refresh_compute_metadata(
            connection_id=str(conn["connection_id"]),
            host=conn["workspace_url"],
            cloud=cloud_str,
            profile=conn["profile_name"],
            workspace_id=conn["workspace_id"],
        )

    async def get_cost_analysis(
        self, connection_id: str, job_id: str | None = None
    ) -> CostAnalysisResponse:
        """Load persisted Cost Analysis from PostgreSQL (zero outbound Databricks calls, zero SQL)."""
        conn = self._resolve_raw_connection(connection_id)
        if not conn:
            return CostAnalysisResponse(
                connection_id=connection_id,
                workspace_id="unknown",
                workspace_url="",
                data_source="not_found",
                persistence_verified=False,
                retrieved_at=now_utc(),
                limitations=[f"Databricks connection '{connection_id}' was not found."],
            )
        resp = await self.compute_cost_service.load_persisted_cost_analysis(
            connection_id=str(conn["connection_id"]),
            workspace_id=conn["workspace_id"],
            workspace_url=conn["workspace_url"],
        )
        if job_id is not None:
            job_attrs = [a for a in resp.attributions if a.job_id == job_id]
            resp = resp.model_copy(
                update={
                    "attributions": job_attrs,
                    "total_dbu_quantity": (
                        sum(a.dbu_quantity for a in job_attrs if a.dbu_quantity is not None)
                        if any(a.dbu_quantity is not None for a in job_attrs)
                        else None
                    ),
                    "total_catalog_estimated_cost_usd": (
                        sum(
                            a.catalog_estimated_cost_usd
                            for a in job_attrs
                            if a.catalog_estimated_cost_usd is not None
                        )
                        if any(a.catalog_estimated_cost_usd is not None for a in job_attrs)
                        else None
                    ),
                    "total_invoiced_cost_usd": (
                        sum(
                            a.invoiced_cost_usd
                            for a in job_attrs
                            if a.invoiced_cost_usd is not None
                        )
                        if any(a.invoiced_cost_usd is not None for a in job_attrs)
                        else None
                    ),
                    "total_cloud_infra_cost_usd": (
                        sum(
                            a.cloud_infra_cost_usd
                            for a in job_attrs
                            if a.cloud_infra_cost_usd is not None
                        )
                        if any(a.cloud_infra_cost_usd is not None for a in job_attrs)
                        else None
                    ),
                    "total_unattributed_cost_usd": None,
                    "reconciliation": None,
                }
            )
        return resp

    async def get_optimization_recommendations(
        self, connection_id: str, job_id: str | None = None
    ) -> OptimizationAnalysisResponse:
        """Load persisted Phase D6 optimization recommendations & complexity scores (zero outbound calls)."""
        opt_service = DatabricksOptimizationService(settings=self.settings)
        conn = self._resolve_raw_connection(connection_id)
        if not conn:
            return OptimizationAnalysisResponse(
                connection_id=connection_id,
                workspace_id="unknown",
                workspace_name="Unknown",
                cloud="unknown",
                analysis_status="not_generated",
                rule_version=RULE_VERSION,
                scoring_version=SCORING_VERSION,
                evidence_version="not-found",
                groq_readiness=opt_service.groq.get_readiness(),
                summary=OptimizationSummaryMetrics(
                    total_recommendations=0,
                    deterministic_count=0,
                    ai_enriched_count=0,
                    critical_or_high_count=0,
                    jobs_assessed=0,
                    complexity_distribution={},
                    standalone_samples_excluded=0,
                    estimated_monthly_savings_usd=None,
                    savings_availability_note="Connection not found.",
                ),
                limitations=[f"Databricks connection '{connection_id}' was not found."],
            )
        cloud_str = conn["cloud"].value if hasattr(conn["cloud"], "value") else str(conn["cloud"])
        session_factory = get_session_factory()
        async with session_factory() as session:
            return await opt_service.get_persisted_analysis(
                session,
                tenant_id=str(conn.get("tenant_id", "default")),
                connection_id=str(conn["connection_id"]),
                workspace_id=str(conn["workspace_id"]),
                workspace_name=str(conn.get("display_name") or conn["workspace_id"]),
                cloud=cloud_str,
                job_id=job_id,
            )

    async def generate_optimization_recommendations(
        self, connection_id: str
    ) -> OptimizationAnalysisResponse:
        """Generate & persist deterministic Phase D6 recommendations from persisted D3-D5 evidence."""
        conn = self._resolve_raw_connection(connection_id)
        if not conn:
            return await self.get_optimization_recommendations(connection_id)
        cloud_str = conn["cloud"].value if hasattr(conn["cloud"], "value") else str(conn["cloud"])
        jobs_resp = await self.get_job_intelligence(
            connection_id=connection_id, force_refresh=False
        )
        source_resp = await self.get_source_intelligence(connection_id=connection_id)
        compute_resp = await self.get_compute_performance(connection_id=connection_id)
        cost_resp = await self.get_cost_analysis(connection_id=connection_id)

        opt_service = DatabricksOptimizationService(settings=self.settings)
        session_factory = get_session_factory()
        async with session_factory() as session:
            result = await opt_service.generate_and_persist(
                session,
                tenant_id=str(conn.get("tenant_id", "default")),
                connection_id=str(conn["connection_id"]),
                workspace_id=str(conn["workspace_id"]),
                workspace_name=str(conn.get("display_name") or conn["workspace_id"]),
                cloud=cloud_str,
                jobs_resp=jobs_resp,
                source_resp=source_resp,
                compute_resp=compute_resp,
                cost_resp=cost_resp,
            )
            await session.commit()
            return result

    async def enrich_optimization_recommendations(
        self, connection_id: str, request: EnrichOptimizationRequest
    ) -> OptimizationAnalysisResponse:
        """Run approval-gated Groq AI enrichment on persisted D3-D6 evidence."""
        conn = self._resolve_raw_connection(connection_id)
        if not conn:
            raise ValueError(f"Databricks connection '{connection_id}' was not found.")
        cloud_str = conn["cloud"].value if hasattr(conn["cloud"], "value") else str(conn["cloud"])
        jobs_resp = await self.get_job_intelligence(
            connection_id=connection_id, force_refresh=False
        )
        source_resp = await self.get_source_intelligence(connection_id=connection_id)
        compute_resp = await self.get_compute_performance(connection_id=connection_id)
        cost_resp = await self.get_cost_analysis(connection_id=connection_id)

        opt_service = DatabricksOptimizationService(settings=self.settings)
        session_factory = get_session_factory()
        async with session_factory() as session:
            result = await opt_service.enrich_with_groq(
                session,
                tenant_id=str(conn.get("tenant_id", "default")),
                connection_id=str(conn["connection_id"]),
                workspace_id=str(conn["workspace_id"]),
                workspace_name=str(conn.get("display_name") or conn["workspace_id"]),
                cloud=cloud_str,
                request=request,
                jobs_resp=jobs_resp,
                source_resp=source_resp,
                compute_resp=compute_resp,
                cost_resp=cost_resp,
            )
            await session.commit()
            return result

    async def get_optimization_roadmap(
        self, connection_id: str, job_id: str | None = None
    ) -> OptimizationRoadmapResponse:
        """Build Phase D7 Financial Benefits & Phased Optimization Roadmap from persisted D5/D6 state."""
        opt_service = DatabricksOptimizationService(settings=self.settings)
        conn = self._resolve_raw_connection(connection_id)
        if not conn:
            return OptimizationRoadmapResponse(
                connection_id=connection_id,
                workspace_id="unknown",
                workspace_name="Unknown",
                cloud="unknown",
                analysis_status="not_generated",
                financial_benefits=FinancialBenefitsSummary(
                    billing_telemetry_available=False,
                    pricing_telemetry_available=False,
                    non_fabrication_notice=f"Databricks connection '{connection_id}' was not found.",
                    methodology="N/A",
                ),
                phases=[],
                total_items=0,
            )
        cloud_str = conn["cloud"].value if hasattr(conn["cloud"], "value") else str(conn["cloud"])
        cost_resp = await self.get_cost_analysis(connection_id=connection_id, job_id=job_id)
        session_factory = get_session_factory()
        async with session_factory() as session:
            return await opt_service.get_optimization_roadmap(
                session,
                tenant_id=str(conn.get("tenant_id", "default")),
                connection_id=str(conn["connection_id"]),
                workspace_id=str(conn["workspace_id"]),
                workspace_name=str(conn.get("display_name") or conn["workspace_id"]),
                cloud=cloud_str,
                cost_resp=cost_resp,
                job_id=job_id,
            )

    async def optimize_single_job(
        self, connection_id: str, job_id: str, request: OptimizeJobRequest
    ) -> OptimizationAnalysisResponse:
        """Coordinate deterministic optimization and optional approval-gated AI enrichment for one job."""
        conn = self._resolve_raw_connection(connection_id)
        if not conn:
            raise ValueError(f"Databricks connection '{connection_id}' was not found.")
        cloud_str = conn["cloud"].value if hasattr(conn["cloud"], "value") else str(conn["cloud"])
        jobs_resp = await self.get_job_intelligence(
            connection_id=connection_id, force_refresh=False
        )
        if not any(j.job_id == job_id for j in jobs_resp.jobs):
            raise ValueError(f"Job '{job_id}' was not found in connection '{connection_id}'.")

        source_resp = await self.get_source_intelligence(connection_id=connection_id)
        compute_resp = await self.get_compute_performance(connection_id=connection_id)
        cost_resp = await self.get_cost_analysis(connection_id=connection_id)
        opt_service = DatabricksOptimizationService(settings=self.settings)
        session_factory = get_session_factory()

        async with session_factory() as session:
            persisted = await opt_service.get_persisted_analysis(
                session,
                tenant_id=str(conn.get("tenant_id", "default")),
                connection_id=str(conn["connection_id"]),
                workspace_id=str(conn["workspace_id"]),
                workspace_name=str(conn.get("display_name") or conn["workspace_id"]),
                cloud=cloud_str,
                job_id=job_id,
            )
            if not persisted.recommendations or request.force_refresh:
                await opt_service.generate_and_persist(
                    session,
                    tenant_id=str(conn.get("tenant_id", "default")),
                    connection_id=str(conn["connection_id"]),
                    workspace_id=str(conn["workspace_id"]),
                    workspace_name=str(conn.get("display_name") or conn["workspace_id"]),
                    cloud=cloud_str,
                    jobs_resp=jobs_resp,
                    source_resp=source_resp,
                    compute_resp=compute_resp,
                    cost_resp=cost_resp,
                )
                await session.commit()

            if request.use_ai and opt_service.groq.get_readiness().live_inference_ready:
                if not request.human_approved:
                    raise PermissionError(
                        "Explicit human confirmation is required before sending job metadata to external AI."
                    )
                try:
                    await opt_service.enrich_with_groq(
                        session,
                        tenant_id=str(conn.get("tenant_id", "default")),
                        connection_id=str(conn["connection_id"]),
                        workspace_id=str(conn["workspace_id"]),
                        workspace_name=str(conn.get("display_name") or conn["workspace_id"]),
                        cloud=cloud_str,
                        request=EnrichOptimizationRequest(
                            analysis_mode="metadata_only",
                            human_approved=True,
                            approval_note=request.approval_note
                            or f"Single-job optimize ({job_id})",
                            job_ids=[job_id],
                        ),
                        jobs_resp=jobs_resp,
                        source_resp=source_resp,
                        compute_resp=compute_resp,
                        cost_resp=cost_resp,
                    )
                    await session.commit()
                except Exception as exc:
                    logger.warning(
                        "single_job_ai_enrichment_fallback", job_id=job_id, error=str(exc)
                    )

            return await opt_service.get_persisted_analysis(
                session,
                tenant_id=str(conn.get("tenant_id", "default")),
                connection_id=str(conn["connection_id"]),
                workspace_id=str(conn["workspace_id"]),
                workspace_name=str(conn.get("display_name") or conn["workspace_id"]),
                cloud=cloud_str,
                job_id=job_id,
            )

    # ------------------------------------------------------------------
    # Method B (PAT) & Dynamic Connection Management
    # ------------------------------------------------------------------

    @staticmethod
    def _normalize_workspace_slug(workspace_id: str, workspace_name: str, cloud: str) -> str:
        slug = re.sub(r"[^a-z0-9-]+", "-", workspace_id.strip().lower()).strip("-")
        if not slug:
            slug = (
                re.sub(r"[^a-z0-9-]+", "-", workspace_name.strip().lower()).strip("-")
                or "workspace"
            )
        return f"databricks-{cloud}-{slug}"[:64]

    def _list_warehouses_with_args(
        self,
        *,
        host: str,
        cloud: str,
        profile: str | None,
        auth_type: str | None,
        environment: str | None,
        token: str | None,
    ) -> list[SqlWarehouseStatus]:
        client = self.auth_service.create_workspace_client(
            host=host,
            cloud=cloud,
            profile=profile,
            auth_type=auth_type,
            environment=environment,
            token=token,
        )
        warehouses: list[SqlWarehouseStatus] = []
        for wh in client.warehouses.list():
            wid = str(getattr(wh, "id", "") or "")
            if not wid:
                continue
            state_obj = getattr(wh, "state", None)
            state_str = (
                str(getattr(state_obj, "value", state_obj) or "UNKNOWN").rsplit(".", 1)[-1].upper()
            )
            warehouses.append(
                SqlWarehouseStatus(  # type: ignore[call-arg]
                    warehouse_id=wid,
                    name=str(getattr(wh, "name", wid) or wid),
                    state=state_str,
                    cluster_size=getattr(wh, "cluster_size", None),
                    auto_stop_mins=getattr(wh, "auto_stop_mins", None),
                    num_clusters=getattr(wh, "num_clusters", None),
                    warehouse_type=str(
                        getattr(
                            getattr(wh, "warehouse_type", None),
                            "value",
                            getattr(wh, "warehouse_type", None),
                        )
                        or ""
                    )
                    or None,
                    enable_serverless_compute=getattr(wh, "enable_serverless_compute", None),
                    jdbc_url=getattr(wh, "jdbc_url", None),
                )
            )
        return warehouses

    async def sync_from_db(self, owner_tid: str, owner_oid: str) -> None:
        """Load persisted Databricks connections & encrypted PATs from PostgreSQL."""
        self._owner_key = f"{owner_tid}:{owner_oid}"
        try:
            session_factory = get_session_factory()
            async with session_factory() as session:
                stmt = select(CloudConnectionModel).where(
                    CloudConnectionModel.owner_tid == owner_tid,
                    CloudConnectionModel.owner_oid == owner_oid,
                    CloudConnectionModel.provider == "databricks",
                )
                rows = (await session.execute(stmt)).scalars().all()
                for row in rows:
                    cfg = dict(row.integration_config or {})
                    aad_connection_id = str(cfg.get("connection_id") or row.id)
                    cid = str(cfg.get("connection_id") or row.credential_client_id or row.id)
                    wid = str(row.scope_id)
                    existing = self._resolve_raw_connection(cid) or self._resolve_raw_connection(
                        wid
                    )
                    cloud_str = str(cfg.get("cloud") or "aws").lower()
                    cloud_enum = (
                        DatabricksCloud(cloud_str)
                        if cloud_str in ("azure", "aws", "gcp")
                        else DatabricksCloud.AWS
                    )
                    entry_cid = existing["connection_id"] if existing else cid
                    stored_owner_key = f"{row.owner_tid}:{row.owner_oid}"
                    if row.secret_ciphertext and row.secret_kid:
                        self._pat_credentials[entry_cid] = {
                            "ciphertext": row.secret_ciphertext,
                            "kid": row.secret_kid,
                            "owner_key": stored_owner_key,
                            "aad_connection_id": aad_connection_id,
                            "save_preference": "persistent",
                        }
                    if existing:
                        existing["auth_method"] = row.auth_method
                        if cfg.get("warehouse_id"):
                            existing["warehouse_id"] = cfg["warehouse_id"]
                        if row.auth_method == "pat":
                            existing["profile_name"] = None
                        elif cfg.get("profile_name") is not None:
                            existing["profile_name"] = cfg.get("profile_name")
                        existing["has_stored_token"] = bool(row.secret_ciphertext)
                        existing["db_synced"] = True
                        if row.last_validated_at and not existing.get("last_connected_at"):
                            existing["last_connected_at"] = row.last_validated_at
                        if (
                            row.status == "connected"
                            and existing.get("status")
                            == DatabricksConnectionStatus.READY_TO_CONNECT
                        ):
                            existing["status"] = DatabricksConnectionStatus.CONNECTED
                    else:
                        new_entry: dict[str, Any] = {
                            "connection_id": entry_cid,
                            "workspace_id": wid,
                            "workspace_name": row.name,
                            "workspace_url": str(cfg.get("workspace_url") or "").rstrip("/"),
                            "cloud": cloud_enum,
                            "region": cfg.get("region"),
                            "auth_method": row.auth_method,
                            "profile_name": cfg.get("profile_name"),
                            "warehouse_id": cfg.get("warehouse_id"),
                            "environment": cfg.get("environment") or "development",
                            "status": DatabricksConnectionStatus.READY_TO_CONNECT,
                            "last_connected_at": row.last_validated_at,
                            "last_error": None,
                            "has_stored_token": bool(row.secret_ciphertext),
                            "created_at": row.created_at,
                            "updated_at": row.updated_at,
                        }
                        self._shared_workspaces[entry_cid] = new_entry
                        self._workspaces[entry_cid] = new_entry
        except Exception as exc:
            logger.debug("databricks_db_sync_skipped", error=str(exc))

    async def _persist_connection_to_db(
        self,
        conn: dict[str, Any],
        owner_tid: str,
        owner_oid: str,
        ciphertext: bytes | None,
        kid: str | None,
    ) -> None:
        """Upsert Databricks connection & optional encrypted PAT into cloud_connections."""
        try:
            session_factory = get_session_factory()
            async with session_factory() as session:
                stmt = select(CloudConnectionModel).where(
                    CloudConnectionModel.owner_tid == owner_tid,
                    CloudConnectionModel.owner_oid == owner_oid,
                    CloudConnectionModel.provider == "databricks",
                    CloudConnectionModel.scope_id == str(conn["workspace_id"]),
                )
                row = (await session.execute(stmt)).scalars().first()
                cloud_val = (
                    conn["cloud"].value if hasattr(conn["cloud"], "value") else str(conn["cloud"])
                )
                cfg = {
                    "connection_id": conn["connection_id"],
                    "workspace_url": conn["workspace_url"],
                    "cloud": cloud_val,
                    "warehouse_id": conn.get("warehouse_id"),
                    "profile_name": conn.get("profile_name"),
                    "environment": conn.get("environment"),
                    "region": conn.get("region"),
                }
                if row is None:
                    row = CloudConnectionModel(
                        owner_tid=owner_tid,
                        owner_oid=owner_oid,
                        provider="databricks",
                        auth_method=str(conn["auth_method"]),
                        name=str(conn["workspace_name"]),
                        scope_id=str(conn["workspace_id"]),
                        credential_client_id=str(conn["connection_id"])[:64],
                        secret_ciphertext=ciphertext,
                        secret_kid=kid,
                        integration_config=cfg,
                        status=str(
                            conn["status"].value
                            if hasattr(conn["status"], "value")
                            else conn["status"]
                        ).lower(),
                        last_validated_at=conn.get("last_connected_at"),
                    )
                    session.add(row)
                else:
                    row.auth_method = str(conn["auth_method"])
                    row.name = str(conn["workspace_name"])
                    row.integration_config = cfg
                    row.status = str(
                        conn["status"].value if hasattr(conn["status"], "value") else conn["status"]
                    ).lower()
                    row.last_validated_at = conn.get("last_connected_at")
                    if ciphertext is not None and kid is not None:
                        row.secret_ciphertext = ciphertext
                        row.secret_kid = kid
                    elif conn["auth_method"] != "pat":
                        row.secret_ciphertext = None
                        row.secret_kid = None
                await session.commit()
        except Exception as exc:
            logger.warning("databricks_connection_db_persist_failed", error=str(exc))

    async def test_connection_payload(
        self, req: DatabricksConnectionTestRequest, owner_key: str
    ) -> DatabricksConnectionTestResponse:
        """Test CLI OAuth or PAT credentials without persisting or starting billable compute."""
        now = datetime.now(UTC)
        host_clean = req.workspace_url.strip().rstrip("/")
        cloud_str = req.cloud.value
        auth_type: str | None = "pat" if req.auth_method == "pat" else None
        token_val: str | None = None
        if req.auth_method == "pat":
            if req.pat_token is not None and req.pat_token.get_secret_value().strip():
                token_val = req.pat_token.get_secret_value().strip()
            elif req.connection_id:
                if not self._resolve_raw_connection(req.connection_id):
                    await self.sync_from_db()  # type: ignore[call-arg]
                existing = self._resolve_raw_connection(req.connection_id)
                if existing:
                    token_val = self._decrypt_pat(
                        existing["connection_id"], caller_owner_key=owner_key
                    )

        try:
            success, details, username = await asyncio.wait_for(
                asyncio.to_thread(
                    self.auth_service.test_connection,
                    host=host_clean,
                    cloud=cloud_str,
                    profile=req.profile_name,
                    auth_type=auth_type,
                    environment=req.environment,
                    token=token_val,
                ),
                timeout=18.0,
            )
        except TimeoutError:
            success = False
            username = None
            details = (
                "Databricks workspace connection test timed out after 18 seconds. "
                "Verify the workspace URL, network reachability, and PAT."
            )

        # Keep connection testing strictly focused on fast authentication/reachability;
        # SQL warehouse discovery runs separately after connection save or explicit discovery.
        warehouses: list[SqlWarehouseStatus] = []

        conn_status = (
            DatabricksConnectionStatus.CONNECTED
            if success
            else self._status_from_error_text(details)
        )
        return DatabricksConnectionTestResponse(
            connection_id=req.connection_id or "preview",
            workspace_id=req.workspace_id or "pending",
            workspace_url=host_clean,
            success=success,
            status=conn_status,
            current_user=username,
            details=details,
            tested_at=now,
            auth_method=req.auth_method,
            warehouses=warehouses,
        )

    async def save_connection_payload(
        self,
        req: DatabricksConnectionUpsertRequest,
        owner_tid: str,
        owner_oid: str,
        owner_key: str,
    ) -> DatabricksConnectionResponse:
        """Create or update a Databricks workspace connection with encrypted PAT storage."""
        now = datetime.now(UTC)
        host_clean = req.workspace_url.strip().rstrip("/")
        cloud_str = req.cloud.value
        existing = (
            self._resolve_raw_connection(req.connection_id) if req.connection_id else None
        ) or self._resolve_raw_connection(req.workspace_id)
        cid = (
            existing["connection_id"]
            if existing
            else (
                req.connection_id.strip()
                if req.connection_id
                else self._normalize_workspace_slug(req.workspace_id, req.workspace_name, cloud_str)
            )
        )

        ciphertext: bytes | None = None
        kid: str | None = None
        if req.auth_method == "pat":
            raw_tok = req.pat_token.get_secret_value().strip() if req.pat_token else ""
            if raw_tok:
                ciphertext, kid = self._encrypt_pat(cid, owner_key, raw_tok, req.save_preference)
            elif (
                cid in self._pat_credentials
                and self._pat_credentials[cid].get("owner_key") == owner_key
            ):
                ciphertext = self._pat_credentials[cid]["ciphertext"]
                kid = self._pat_credentials[cid]["kid"]
            else:
                raise ValueError("Personal Access Token (PAT) is required when auth_method='pat'.")
        else:
            self._pat_credentials.pop(cid, None)

        if existing:
            existing["workspace_name"] = req.workspace_name.strip()
            existing["workspace_url"] = host_clean
            existing["cloud"] = req.cloud
            existing["auth_method"] = req.auth_method
            existing["profile_name"] = (
                req.profile_name if req.auth_method == "databricks-cli" else None
            )
            if req.warehouse_id is not None:
                existing["warehouse_id"] = req.warehouse_id.strip() or None
            if req.environment is not None:
                existing["environment"] = req.environment
            existing["has_stored_token"] = cid in self._pat_credentials
            existing["updated_at"] = now
            target = existing
        else:
            target = {
                "connection_id": cid,
                "workspace_id": req.workspace_id.strip(),
                "workspace_name": req.workspace_name.strip(),
                "workspace_url": host_clean,
                "cloud": req.cloud,
                "region": None,
                "auth_method": req.auth_method,
                "profile_name": req.profile_name if req.auth_method == "databricks-cli" else None,
                "warehouse_id": (req.warehouse_id or "").strip() or None,
                "environment": req.environment or "development",
                "status": DatabricksConnectionStatus.READY_TO_CONNECT,
                "last_connected_at": None,
                "last_error": None,
                "has_stored_token": cid in self._pat_credentials,
                "created_at": now,
                "updated_at": now,
            }
            self._shared_workspaces[cid] = target
            self._workspaces[cid] = target

        self._discovery_cache.pop(cid, None)
        if req.save_preference == "persistent":
            await self._persist_connection_to_db(target, owner_tid, owner_oid, ciphertext, kid)

        return DatabricksConnectionResponse(**target)

    async def update_connection_credentials(
        self,
        connection_id: str,
        req: DatabricksCredentialUpdateRequest,
        owner_tid: str,
        owner_oid: str,
        owner_key: str,
    ) -> DatabricksConnectionResponse:
        """Replace PAT or switch auth method while preserving connection_id & historical data."""
        conn = self._resolve_raw_connection(connection_id)
        if not conn:
            raise LookupError(f"Databricks connection '{connection_id}' was not found.")
        cid = conn["connection_id"]
        now = datetime.now(UTC)

        ciphertext: bytes | None = None
        kid: str | None = None
        if req.auth_method == "pat":
            raw_tok = req.pat_token.get_secret_value().strip() if req.pat_token else ""
            if raw_tok:
                ciphertext, kid = self._encrypt_pat(cid, owner_key, raw_tok, req.save_preference)
            elif (
                cid in self._pat_credentials
                and self._pat_credentials[cid].get("owner_key") == owner_key
            ):
                ciphertext = self._pat_credentials[cid]["ciphertext"]
                kid = self._pat_credentials[cid]["kid"]
            else:
                raise ValueError("A new Personal Access Token (PAT) must be provided.")
            conn["profile_name"] = None
        else:
            self._pat_credentials.pop(cid, None)
            if req.profile_name is not None:
                conn["profile_name"] = req.profile_name.strip() or None

        conn["auth_method"] = req.auth_method
        if req.warehouse_id is not None:
            conn["warehouse_id"] = req.warehouse_id.strip() or None
        conn["has_stored_token"] = cid in self._pat_credentials
        conn["last_error"] = None
        conn["updated_at"] = now
        self._discovery_cache.pop(cid, None)

        if req.save_preference == "persistent":
            await self._persist_connection_to_db(conn, owner_tid, owner_oid, ciphertext, kid)

        return DatabricksConnectionResponse(**conn)
