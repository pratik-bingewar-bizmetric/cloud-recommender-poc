"""Explicitly provisioned machine identities for POST /auth/connect (Phase 05.8-H.2, decision D1).

Application authentication is separate from cloud connector credentials:

- A service principal that authenticates successfully against Entra ID / ARM proves possession of a
  *cloud* credential only. It never yields an application session, organization membership or
  application role by itself.
- Only identities listed in ``SERVICE_PRINCIPAL_LOGIN_IDENTITIES_JSON`` (tenant + client id, bound
  to one organization and scoped roles) may obtain a session. Everything else is rejected (deny by
  default). There is no fallback to another authentication method.
- Machine identities can never hold ``FinOpsAdmin``: administrative operations require a human
  login (password or Entra). Allowed machine roles: ``FinOpsAnalyst``; no role means viewer.
- AWS credentials have no application-login path at all; they are connector credentials only.
"""

from __future__ import annotations

import json
import re
from dataclasses import dataclass

import structlog

from cloud_recommender.core.config import Settings

logger = structlog.get_logger(__name__)

_GUID = re.compile(r"^[0-9a-fA-F]{8}-[0-9a-fA-F]{4}-[0-9a-fA-F]{4}-[0-9a-fA-F]{4}-[0-9a-fA-F]{12}$")
_ORG = re.compile(r"^[A-Za-z0-9_.-]{1,80}$")

# Roles a machine identity may be provisioned with (FinOpsAdmin is deliberately excluded).
ALLOWED_MACHINE_ROLES: frozenset[str] = frozenset({"FinOpsAnalyst"})


@dataclass(frozen=True)
class ProvisionedMachineIdentity:
    tenant_id: str
    client_id: str
    organization: str
    roles: tuple[str, ...]


def load_provisioned_machine_identities(settings: Settings) -> list[ProvisionedMachineIdentity]:
    """Parse and validate the provisioning list. Invalid entries are dropped (never widened)."""
    raw = (getattr(settings, "service_principal_login_identities_json", None) or "").strip()
    if not raw:
        return []
    try:
        data = json.loads(raw)
    except ValueError:
        logger.warning("service_principal_login_identities_invalid_json")
        return []
    if not isinstance(data, list):
        logger.warning("service_principal_login_identities_not_a_list")
        return []
    out: list[ProvisionedMachineIdentity] = []
    for item in data:
        if not isinstance(item, dict):
            continue
        tid = str(item.get("tenant_id") or "").strip().lower()
        cid = str(item.get("client_id") or "").strip().lower()
        org = str(item.get("organization") or "").strip().lower()
        if not (_GUID.match(tid) and _GUID.match(cid) and _ORG.match(org)):
            logger.warning("service_principal_login_identity_rejected", reason="invalid_fields")
            continue
        requested = [str(r) for r in (item.get("roles") or []) if isinstance(r, str)]
        dropped = [r for r in requested if r not in ALLOWED_MACHINE_ROLES]
        if dropped:
            logger.warning(
                "service_principal_login_identity_roles_dropped",
                organization=org,
                dropped=sorted(set(dropped)),
            )
        roles = tuple(sorted({r for r in requested if r in ALLOWED_MACHINE_ROLES}))
        out.append(ProvisionedMachineIdentity(tid, cid, org, roles))
    return out


def find_provisioned_machine_identity(
    settings: Settings, *, tenant_id: str, client_id: str
) -> ProvisionedMachineIdentity | None:
    """Exact (tenant, client) match against the provisioning list; ``None`` means deny."""
    tid, cid = tenant_id.strip().lower(), client_id.strip().lower()
    for ident in load_provisioned_machine_identities(settings):
        if ident.tenant_id == tid and ident.client_id == cid:
            return ident
    return None
