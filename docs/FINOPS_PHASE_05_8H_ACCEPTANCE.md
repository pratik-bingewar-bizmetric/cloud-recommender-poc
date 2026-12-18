# Phase 05.8-H — Integrated Acceptance & Regression Closure (17 Dec 2026)

Branch `feat/databricks-integration`, HEAD `23b611e`, all work uncommitted. Not committed, pushed or frozen.

## Backend regression (per-file isolated runs, pytest timeout 120s)

| Run | Passed | Failed | Skipped | Hanging files |
|---|---|---|---|---|
| Baseline (start of H) | 1,041* | 48* | 1* | 3 |
| Final | 1,372 | 18 | 6 | 0 |

\* Baseline totals exclude results lost from hanging files. Raw logs: `docs/evidence/05_8h/`.

## Fixed root causes

| Priority | Root cause | Fix |
|---|---|---|
| P0 | `create_aws` encrypted with `VaultBackedSecretStore` but every read path decrypts with the manager's injected cipher, so persisted AWS secrets became unreadable (409) whenever the two differed | `connection_manager.py`: encrypt with `self._cipher()`; production Key Vault fail-closed check kept |
| P0 | Presence lease keyed on client-chosen tab id | `api/routes/refresh.py` `_presence_key`: SHA-256 of tenant, user, token `sid`/`uti`, tab id; new test `test_presence_lease_key_is_isolated_per_user_and_token_session` |
| P1 | `ExternalIdResponse.tenant_id` required, crashing `/connections/aws/bootstrap-status` for identities with no tenant claim | schema: `str \| None` |
| P1 (hang) | Worker test hung: G.1 presence gate returns `PAUSED_INACTIVE` with no lease | test seeds a heartbeat |
| P2 (hang) | Live Databricks test waited on network | opt-in `RUN_LIVE_DATABRICKS_TESTS=1`, reported skip |
| P2 (hang) | Export parity / benchmark file was slow (~45s), not hung | no change; timeout raised in the harness |
| P2 | Local `backend/.env` `APP_AUTH_ENABLED=true` leaked into legacy suites (~27 x 401) | `tests/conftest.py` sets `APP_AUTH_ENABLED=false` by default |
| P2 | Pooled asyncpg engine bound to closed event loop → 503 in `test_security_hardening` | per-test `dispose(close=False)` fixture |
| P2 | Stale assertions after intentional p0.4 error standardization, the 503-on-list contract, Entra unified 401 code, the 05.8-D External ID format, the AWS DEFERRED message and the CLI-refusal wording | tests updated to current contracts (still specific); `list_connections` docstring corrected |
| P2 | Redaction test sample had no `dapi` token | synthetic token added; redaction confirmed |
| P2 | Production-settings test inherited `ALLOW_DEMO_FIXTURES` | explicit `allow_demo_fixtures=False`, `_env_file=None` |

## Open (18 failures, all also failing on HEAD 23b611e)

- **Needs security review (6):** `test_route_authorization_policy.py`. The frozen route classification is stale by hundreds of routes. 3 login/OAuth operations (incl. `POST /api/v1/auth/connect`, Microsoft callback) are reachable without auth. Each route needs an owner decision; not auto-updated.
- **Needs financial sign-off (2):** `test_connections_and_tokens.py` token economics tests expect hardcoded $2.50/$10 per 1M token prices. The code returns unknown cost (no deterministic price source), which matches the pricing rule.
- **Environment/live-data dependent (10):** `test_databricks_workspace.py` (5, local workspace config), `test_live_finops_integration.py` (2), `test_milestone_3h_ingestion.py`, `test_phase_d4_source_intelligence.py` live ingestion, `test_phase_d5_compute_cost.py` live endpoint.

## Other verification

- G/G.1 targeted: presence + refresh tests pass (8).
- Frontend: 28 suites, typecheck, lint passed at the start of H. Frontend code was not changed in H; the build was not re-run.
- **Blocked:** live multi-tab Playwright. No presence spec exists in `frontend/e2e`. Running against the live stack would trigger real provider fetches (possibly paid Databricks SQL), so it needs an isolated DB plus fake provider adapters, or explicit approval.
