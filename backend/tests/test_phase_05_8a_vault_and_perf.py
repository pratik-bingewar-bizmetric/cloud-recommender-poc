"""Phase 05.8a: AWS Vault AAD integrity & FinOps warmed-cache concurrency tests.

Verifies:
1. ``CredentialCipher`` AES-256-GCM AAD binding (``connection_id|owner_key``),
   cross-owner / wrong-connection-id ``VaultError`` rejection, and key-ring rotation
   without modifying ``.local-secrets/connection.key`` or PostgreSQL rows.
2. ``warm_live_metadata`` cache-hit fast path (no thundering-herd discovery when caches
   are populated) and consistent ``FinOpsAnalyticsService`` warmed-cache p95 latency
   across 10, 25, 50, and 100 concurrent async requests.
"""

from __future__ import annotations

import asyncio
import secrets
import time
from datetime import UTC, datetime
from pathlib import Path
from unittest.mock import AsyncMock, patch

import pytest

from cloud_recommender.api.routes import finops as finops_routes
from cloud_recommender.core.config import Settings
from cloud_recommender.core.secret_vault import (
    KEY_BYTES,
    CredentialCipher,
    KeyRing,
    LocalFileKeyProvider,
    VaultError,
)
from cloud_recommender.schemas.databricks import (
    CategoryDiscoveryStatus,
    DatabricksResourceState,
    SystemTablesMetadataResponse,
    UnityCatalogMetadataResponse,
)
from cloud_recommender.schemas.finops import ExecutiveOverviewResponse, KpiStatus
from tests.fixtures.live_inventory import make_analytics_service


def test_credential_cipher_aad_roundtrip_and_mismatch_rejection(tmp_path: Path) -> None:
    """AAD binds ciphertext to both connection_id and owner_key; any mismatch raises VaultError."""
    key_path = tmp_path / "connection.key"
    ring = LocalFileKeyProvider(key_path).load()
    cipher = CredentialCipher(ring)

    logical_cid = "databricks-finops-dev"
    row_uuid = "80763f2a-7db3-4485-8fda-3145eb1324f0"
    owner_key = "bizmetric:admin"
    synthetic_secret = "dapi-synthetic-test-token-0000"

    blob, kid = cipher.encrypt(synthetic_secret, logical_cid, owner_key)
    assert kid == "local-1"
    assert cipher.decrypt(blob, kid, logical_cid, owner_key) == synthetic_secret

    # Cross-owner / dev-identity AAD mismatch must fail authentication
    for wrong_owner in ("dev:local-development", "other-tenant:other-user", "organization"):
        with pytest.raises(VaultError, match="could not be authenticated"):
            cipher.decrypt(blob, kid, logical_cid, wrong_owner)

    # Connection-id AAD mismatch (e.g., DB row UUID vs logical connection_id) must fail authentication
    with pytest.raises(VaultError, match="could not be authenticated"):
        cipher.decrypt(blob, kid, row_uuid, owner_key)

    # Unknown key id must fail cleanly
    with pytest.raises(VaultError, match="not available"):
        cipher.decrypt(blob, "missing-kid", logical_cid, owner_key)


def test_key_ring_rotation_preserves_prior_key_decryption() -> None:
    """Rotating active_kid keeps prior keys available for decrypting existing blobs."""
    k1 = secrets.token_bytes(KEY_BYTES)
    k2 = secrets.token_bytes(KEY_BYTES)
    old_cipher = CredentialCipher(KeyRing({"k1": k1}, active_kid="k1"))
    blob, kid = old_cipher.encrypt("aws-secret-value", "conn-1", "bizmetric:admin")
    assert kid == "k1"

    rotated_cipher = CredentialCipher(KeyRing({"k1": k1, "k2": k2}, active_kid="k2"))
    assert rotated_cipher.active_kid == "k2"
    assert rotated_cipher.decrypt(blob, "k1", "conn-1", "bizmetric:admin") == "aws-secret-value"


@pytest.mark.asyncio
async def test_warm_live_metadata_skips_discovery_when_all_caches_warm() -> None:
    """Pre-warmed discovery, UC, and system-table caches avoid discovery and background refresh."""
    service = make_analytics_service(with_billing=False)
    ws = service.workspace_service
    cid = "databricks-azure-dev"
    now = datetime.now(UTC)

    ws._uc_cache[cid] = UnityCatalogMetadataResponse(
        connection_id=cid,
        workspace_id="642006393507276",
        workspace_url="https://adb-642006393507276.16.azuredatabricks.net",
        status=CategoryDiscoveryStatus.AVAILABLE,
        discovery_state=DatabricksResourceState.NO_DATA,
        retrieved_at=now,
    )
    ws._system_tables_cache[cid] = SystemTablesMetadataResponse(
        connection_id=cid,
        workspace_id="642006393507276",
        workspace_url="https://adb-642006393507276.16.azuredatabricks.net",
        status=CategoryDiscoveryStatus.AVAILABLE,
        discovery_state=DatabricksResourceState.NO_DATA,
        retrieved_at=now,
    )

    discover_spy = AsyncMock()
    refresh_spy = AsyncMock()
    dev_settings = Settings(app_env="development")

    with (
        patch.object(finops_routes, "get_finops_service", return_value=service),
        patch.object(ws, "get_or_discover_workspace", discover_spy),
        patch(
            "cloud_recommender.services.databricks.refresher.MetadataRefresher.refresh_once",
            refresh_spy,
        ),
    ):
        await finops_routes.warm_live_metadata(connection_id=cid, settings=dev_settings)

    discover_spy.assert_not_awaited()
    refresh_spy.assert_not_awaited()


@pytest.mark.asyncio
@pytest.mark.parametrize("concurrency", [10, 25, 50, 100])
async def test_finops_analytics_warmed_cache_concurrent_throughput(concurrency: int) -> None:
    """Warmed-cache FinOpsAnalyticsService scales consistently at 10/25/50/100 concurrent calls."""
    service = make_analytics_service(with_billing=True)

    async def _invoke() -> tuple[ExecutiveOverviewResponse, float]:
        t0 = time.perf_counter()
        resp = await asyncio.to_thread(
            service.get_executive_overview,
            connection_id="databricks-azure-dev",
            period="all",
        )
        return resp, time.perf_counter() - t0

    results = await asyncio.gather(*(_invoke() for _ in range(concurrency)))
    latencies = sorted(lat for _, lat in results)
    p95_idx = max(0, min(len(latencies) - 1, int(0.95 * len(latencies)) - 1))
    p95_seconds = latencies[p95_idx]

    for resp, _ in results:
        assert isinstance(resp, ExecutiveOverviewResponse)
        assert resp.kpis["total_spend"].status == KpiStatus.CALCULATED

    assert p95_seconds < 1.5, (
        f"p95 latency {p95_seconds:.3f}s exceeded 1.5s at concurrency={concurrency}"
    )
