# Phase 05.8-H.1 Decision 1: route authorization decisions

17 December 2026. Branch `feat/databricks-integration`, working tree on top of `23b611e`.

## What exists now

- **Inventory.** `route_inventory.json` lists all 242 registered operations from `create_app()`. Each entry gives the method, path, endpoint, auth dependency, runtime class and category.
- **Reviewed classification.** `backend/tests/route_authorization_classification.py` maps every operation to a category and a runtime class:
  - `P` is public.
  - `U` is any authenticated user.
  - `R` is FinOpsAdmin only.
- **Deny-by-default review gate.** `test_every_registered_route_is_classified` fails on any unclassified or stale route. At runtime, any unlisted non-GET route still requires FinOpsAdmin, and daemon tokens are limited to four read-only endpoints.

| Category | Operations | Runtime class |
|---|---|---|
| minimal_health | 5 | P |
| public_reference (catalog) | 3 | P |
| public_auth_initiation | 3 | P |
| oauth_callback | 1 | P |
| authenticated_application | 15 | U |
| tenant_scoped_resource | 145 | U |
| customer_administrator | 45 | R |
| credential_management | 25 | 17 U (owner-bound), 8 R |
| internal_service_only | 0 | Daemon allow-list: 4 read-only GETs, also readable by users |

## The routes reachable without a token

| Route | Purpose | Decision |
|---|---|---|
| `POST /api/v1/auth/connect` | Service-principal login. It validates the SP with Entra ID and ARM, then issues a `finops_sess_` session. | Stays public, because it is the credential-submission login. It is rate limited by tenant and client. Removed from `USER_NON_GET_ENDPOINTS`, where it was listed but never enforced. |
| `POST /api/v1/auth/login` | Username and password login (Argon2id). It sets HttpOnly session and CSRF cookies. | Stays public. It is rate limited by IP and username. |
| `GET /api/v1/auth/microsoft/callback` | OAuth redirect target for delegated Graph Mail.Send. | Stays public by protocol. Hardened: see below. |
| `GET /api/v1/auth/me` | Session probe. It returns 401 unless the session cookie is valid. | Public probe that validates itself. |

### OAuth callback review

These checks were already in place in `microsoft_sso_service.py`:
- The state is single-use, expires after 10 minutes and is stored server-side, bound to the initiating owner key and tenant.
- PKCE uses S256 and the verifier is stored server-side.
- The OIDC nonce is checked.
- The `tid` must match the configured SSO tenant.
- `redirect_uri` comes from configuration only.
- `return_to` is restricted to a relative path and always prefixed with the configured base URL.
- Tokens are encrypted and never placed in URLs.

**Gap fixed: login CSRF / session swap.** The state had no browser binding. An attacker could start a flow under their own FinOps account and send the authorization URL to a victim. The victim's Microsoft Mail.Send tokens would then have been stored under the attacker's account.

- `POST /auth/microsoft/login` now sets the `finops_ms_oauth_binding` cookie. It holds the SHA-256 of the state and is HttpOnly, SameSite=Lax, path `/api/v1/auth/microsoft`, with a 10-minute lifetime.
- The callback rejects a missing or mismatched binding with `STATE_BINDING_MISMATCH` and does not consume the state.
- The cookie is cleared after the flow is processed.

**Remaining note:** the ID token is decoded without signature verification. It comes directly from the token endpoint over TLS, which is accepted under OIDC core 3.1.3.7. A service change would be needed to verify it against the JWKS.

## Gaps fixed

1. **`/auth/session`, `/auth/logout`, `/auth/users` and `/auth/bootstrap` used `get_current_user` only.** They skipped the approved-client and scope checks and the daemon restriction. They now depend on `enforce_route_policy`.
2. **`/auth/users` always created accounts in organization `bizmetric`.** Any FinOpsAdmin could do this, including a service-principal session from a foreign Azure tenant, which is a privilege-escalation path. Accounts are now created in the administrator's own organization, taken from the validated token's `tid`. The request fails with 403 when there is no tenant context; the dev identity keeps `bizmetric`.
3. **Refresh presence heartbeat and logout were FinOpsAdmin-only.** This was the default for unlisted POSTs, so viewers could not hold presence and automatic refresh silently stopped for them. Both are now `U`. The tenant and user come from the token only.

## Open decisions (chosen default, rationale)

| # | Route(s) | Question | Chosen default | Rationale |
|---|---|---|---|---|
| D1 | `POST /auth/connect` | Should any Azure tenant's service principal be able to log in and receive `FinOpsAdmin`? | Unchanged: any tenant, role FinOpsAdmin, session bound to that tenant. | Product design. Recommend an allow-list of SP-login tenants. It needs a `core/config.py` setting (not owned by this change). |
| D2 | `/finops/*` dashboards, `/finops/billing/*`, `GET /finops/cost-explorer/csv` (export), `/configuration/{connection_id}`, `/ingestion/{connection_id}/*` | The data is keyed by a client-supplied `connection_id` with no owner or tenant check. Only the response caches are tenant-keyed. | Authenticated and approved client required; no tenant binding of the data. | Organization (deployment) Databricks data. Fixing this needs connection→tenant resolution in `FinOpsAnalyticsService`, `ConfigurationService` and the ingestion orchestrator (`services/**`, not owned here). **Cross-tenant export isolation is therefore NOT proven. This matters because of D1.** |
| D3 | `POST /refresh/trigger` | Should a viewer be able to start a manual refresh? | FinOpsAdmin only (unchanged). | It can cause provider calls and cost. The CLAUDE.md contract says a manual refresh "respects authorization and budgets". Make it `U` only with budget gating. |
| D4 | `PATCH /notifications/preferences`, `/{id}/read`, `/read-all`, push subscribe/delete/test | These are per-user, owner-scoped records but require FinOpsAdmin. | Unchanged (FinOpsAdmin). | Not weakened without a product decision. Recommend `U`, because the handlers use `owner_key_for`. |
| D5 | `POST /connections/{id}/rotate`, `/renew`, `/disconnect`; Databricks credential save and update | The owner can create or delete a connection (`U`) but needs FinOpsAdmin to rotate or renew it. | Unchanged. | Conservative for credential replacement. Consider owner-or-admin. |
| D6 | `POST /connections/migrate-demo-ownership` | Any FinOpsAdmin (any tenant) can claim `dev:local-development` demo records. | Unchanged (admin plus an inline check). | No demo records should exist in production. Recommend disabling the route outside development. |
| D7 | `GET /api/v1/catalog/*` | Public service catalog without auth. | Public (`public_reference`). | Static reference data, no tenant data. Kept from the previous frozen policy. |
| D8 | Daemon (`FinOpsDaemon`) | Are there any internal-only HTTP routes? | None. The daemon allow-list has 4 read-only GETs. | The worker runs in-process. |
