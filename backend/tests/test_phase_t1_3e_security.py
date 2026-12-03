"""Phase T1.3E security checks: dev identity / tenant_id fallback cannot undermine tenant isolation."""

from __future__ import annotations

import pytest

from cloud_recommender.core.auth import AuthenticatedUser, owner_key_for
from cloud_recommender.core.config import InsecureConfigurationError, Settings


def test_dev_auth_cannot_be_enabled_outside_development() -> None:
    for env in ("staging", "production"):
        with pytest.raises(InsecureConfigurationError):
            Settings(app_env=env, dev_auth_enabled=True)


def test_dev_identity_owner_key_cannot_collide_with_a_real_tenant_key() -> None:
    dev = AuthenticatedUser(
        sub="local-dev-user", is_authenticated=True, is_development_identity=True
    )
    real = AuthenticatedUser(
        sub="s",
        oid="11111111-1111-1111-1111-111111111111",
        tid="22222222-2222-2222-2222-222222222222",
        is_authenticated=True,
    )
    assert (
        owner_key_for(dev) == "dev:local-development"
    )  # dedicated prefix; real keys are "<tenant GUID>:<oid>"
    assert owner_key_for(dev) != owner_key_for(real)
    # The tenant_id="default" label used for tokenless identities is metadata only: every AWS query filters
    # on owner_key (tid:oid) and connection_id, never on tenant_id alone (see tenant/connection isolation tests).
    assert (dev.tid or "default") == "default"
    assert not owner_key_for(real).startswith("dev:")
