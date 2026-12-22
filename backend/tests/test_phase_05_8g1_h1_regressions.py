"""Phase 05.8-H.1 regressions found by the isolated browser acceptance run (no database needed)."""

from __future__ import annotations

import pytest

from cloud_recommender.api.routes.refresh import _presence_key
from cloud_recommender.core.auth import AuthenticatedUser
from cloud_recommender.services.testing.fake_provider import (
    FakeProviderDisabledError,
    build_fake_provider_handler,
    fake_provider_enabled,
)


def _app_session_user(oid: str, session_id: str) -> AuthenticatedUser:
    # Cookie / finops_sess_ users carry no sid/uti claim, only session_id.
    return AuthenticatedUser(
        sub=oid,
        oid=oid,
        tid="t1",
        raw_claims={"username": oid},
        is_session_token=True,
        session_id=session_id,
    )


def test_presence_key_is_bound_to_app_session_id() -> None:
    k1 = _presence_key(_app_session_user("alice", "sess-1"), "t1", "tab-1")[1]
    k2 = _presence_key(_app_session_user("alice", "sess-2"), "t1", "tab-1")[1]
    assert k1 != k2  # a re-login (new app session) never reuses the old lease key
    assert k1 == _presence_key(_app_session_user("alice", "sess-1"), "t1", "tab-1")[1]


def test_fake_provider_is_off_by_default_and_never_in_production() -> None:
    assert fake_provider_enabled({}) is False
    assert fake_provider_enabled({"APP_ENV": "testing"}) is False
    assert (
        fake_provider_enabled({"APP_ENV": "production", "FINOPS_FAKE_PROVIDER_ENABLED": "1"})
        is False
    )
    assert (
        fake_provider_enabled({"APP_ENV": "testing", "FINOPS_FAKE_PROVIDER_ENABLED": "1"}) is True
    )
    with pytest.raises(FakeProviderDisabledError):
        build_fake_provider_handler(object(), environ={"APP_ENV": "testing"})  # type: ignore[arg-type]
    with pytest.raises(FakeProviderDisabledError):
        build_fake_provider_handler(
            object(),  # type: ignore[arg-type]
            environ={"APP_ENV": "production", "FINOPS_FAKE_PROVIDER_ENABLED": "1"},
        )
