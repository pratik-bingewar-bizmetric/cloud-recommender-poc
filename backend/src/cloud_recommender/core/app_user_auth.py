"""Phase D1: Simple Argon2id Application Authentication & Persistent PostgreSQL Sessions."""

from __future__ import annotations

import hashlib
import secrets
from datetime import UTC, datetime, timedelta
from typing import Any

import structlog
from argon2 import PasswordHasher
from argon2.exceptions import VerifyMismatchError
from sqlalchemy import or_, select
from sqlalchemy.ext.asyncio import AsyncSession

from cloud_recommender.core.config import Settings
from cloud_recommender.core.definer_paths import definer_function_available
from cloud_recommender.db.models import AppUserModel, AppUserSessionModel

logger = structlog.get_logger(__name__)

_PH = PasswordHasher()
_AUTH_TABLES_ENSURED = False


async def ensure_auth_tables(db: AsyncSession) -> None:
    """Ensure app_users and app_user_sessions exist in PostgreSQL."""
    global _AUTH_TABLES_ENSURED
    if _AUTH_TABLES_ENSURED:
        return
    conn = await db.connection()
    await conn.run_sync(lambda sc: AppUserModel.__table__.create(sc, checkfirst=True))  # type: ignore[attr-defined]
    await conn.run_sync(lambda sc: AppUserSessionModel.__table__.create(sc, checkfirst=True))  # type: ignore[attr-defined]
    _AUTH_TABLES_ENSURED = True


def hash_password(password: str) -> str:
    """Hash a password using Argon2id."""
    return _PH.hash(password)


def verify_password(password_hash: str, plain_password: str) -> bool:
    """Verify a password against its Argon2id hash."""
    try:
        return _PH.verify(password_hash, plain_password)
    except VerifyMismatchError:
        return False
    except Exception:
        return False


def _hash_session_token(raw_token: str) -> str:
    return hashlib.sha256(raw_token.encode("utf-8")).hexdigest()


def owner_key_for_app_user(user: AppUserModel) -> str:
    """Deterministic single-colon owner key matching ConnectionRepository.split_owner."""
    return f"{user.organization.lower()}:{user.username.lower()}"


async def ensure_bootstrap_admin(db: AsyncSession, settings: Settings) -> AppUserModel | None:
    """Idempotently provision the configured bootstrap administrator account."""
    await ensure_auth_tables(db)
    pw = (
        settings.app_bootstrap_password.get_secret_value().strip()
        if settings.app_bootstrap_password
        else ""
    )
    if not pw:
        return None

    username = settings.app_bootstrap_username.strip().lower() or "admin"
    stmt = select(AppUserModel).where(AppUserModel.username == username)
    existing = (await db.execute(stmt)).scalar_one_or_none()
    if existing is not None:
        return existing

    user = AppUserModel(
        username=username,
        email=(settings.app_bootstrap_email or f"{username}@bizmetric.com").strip().lower(),
        display_name="Bizmetric FinOps Admin",
        organization="bizmetric",
        password_hash=hash_password(pw),
        roles=["FinOpsAdmin"],
        is_active=True,
        must_rotate_password=settings.app_env == "production",
    )
    db.add(user)
    await db.commit()
    await db.refresh(user)
    logger.info("bootstrap_app_user_provisioned", username=username)
    return user


async def create_user_account(
    db: AsyncSession,
    *,
    username: str,
    email: str | None,
    display_name: str,
    password: str,
    organization: str = "bizmetric",
    roles: list[str] | None = None,
) -> AppUserModel:
    """Admin-controlled user provisioning (never public self-registration)."""
    await ensure_auth_tables(db)
    user = AppUserModel(
        username=username.strip().lower(),
        email=email.strip().lower() if email else None,
        display_name=display_name.strip() or username.strip(),
        organization=organization.strip().lower() or "bizmetric",
        password_hash=hash_password(password),
        roles=roles or ["FinOpsViewer"],
        is_active=True,
    )
    db.add(user)
    await db.commit()
    await db.refresh(user)
    return user


async def authenticate_user(
    db: AsyncSession,
    *,
    username_or_email: str,
    password: str,
    remember_me: bool,
    settings: Settings,
) -> tuple[str, str, AppUserModel, datetime] | None:
    """Verify credentials with Argon2id and create a persistent PostgreSQL session."""
    await ensure_auth_tables(db)
    await ensure_bootstrap_admin(db, settings)

    ident = username_or_email.strip().lower()
    if not ident or not password:
        return None

    stmt = select(AppUserModel).where(
        or_(AppUserModel.username == ident, AppUserModel.email == ident)
    )
    user = (await db.execute(stmt)).scalar_one_or_none()
    if user is None or not user.is_active:
        return None
    if not verify_password(user.password_hash, password):
        return None

    now = datetime.now(UTC)
    ttl = (
        timedelta(days=settings.remember_me_days)
        if remember_me
        else timedelta(hours=settings.session_ttl_hours)
    )
    expires_at = now + ttl
    raw_token = secrets.token_urlsafe(48)
    csrf_token = secrets.token_hex(32)
    owner_key = owner_key_for_app_user(user)

    sess = AppUserSessionModel(
        session_token_hash=_hash_session_token(raw_token),
        csrf_token=csrf_token,
        user_id=user.id,
        username=user.username,
        owner_key=owner_key,
        remember_me=remember_me,
        expires_at=expires_at,
    )
    user.last_login_at = now
    if _is_postgres(db):
        # app_user_sessions is tenant-RLS protected (0033): the new row is written under the
        # authenticated user's organization, which is also its owner_key prefix (WITH CHECK).
        from cloud_recommender.db.session import set_tenant_context

        await set_tenant_context(db, owner_key.split(":", 1)[0])
    db.add(sess)
    await db.commit()
    return raw_token, csrf_token, user, expires_at


def _is_postgres(db: AsyncSession) -> bool:
    bind = db.get_bind()
    return getattr(getattr(bind, "dialect", None), "name", "") == "postgresql"


async def _lookup_active_session(db: AsyncSession, tok_hash: str) -> AppUserSessionModel | None:
    """Pre-authentication session lookup by token hash.

    On PostgreSQL the tenant is not known yet, so the RLS-protected table is read only through the
    narrow SECURITY DEFINER function ``finops_app_session_lookup`` (0033), which returns the
    minimal columns of one active, unrevoked, unexpired session for that exact hash.
    """
    if await definer_function_available(db, "finops_app_session_lookup(text)"):
        from sqlalchemy import text

        row = (
            await db.execute(
                text(
                    "SELECT session_id, user_id, username, owner_key, csrf_token, remember_me, "
                    "expires_at FROM finops_app_session_lookup(:h)"
                ),
                {"h": tok_hash},
            )
        ).first()
        if row is None:
            return None
        import uuid as _uuid

        return AppUserSessionModel(
            id=_uuid.UUID(row[0]),
            session_token_hash=tok_hash,
            user_id=_uuid.UUID(row[1]),
            username=row[2],
            owner_key=row[3],
            csrf_token=row[4],
            remember_me=bool(row[5]),
            expires_at=row[6],
            revoked_at=None,
        )
    stmt = select(AppUserSessionModel).where(AppUserSessionModel.session_token_hash == tok_hash)
    return (await db.execute(stmt)).scalar_one_or_none()


async def validate_session_cookie(
    db: AsyncSession, raw_token: str
) -> tuple[AppUserModel, AppUserSessionModel] | None:
    """Validate an HTTP-only session cookie against PostgreSQL."""
    if not raw_token:
        return None
    await ensure_auth_tables(db)
    tok_hash = _hash_session_token(raw_token)
    sess = await _lookup_active_session(db, tok_hash)
    if sess is None or sess.revoked_at is not None:
        return None
    exp = sess.expires_at
    if exp.tzinfo is None:
        exp = exp.replace(tzinfo=UTC)
    if exp <= datetime.now(UTC):
        return None

    u_stmt = select(AppUserModel).where(AppUserModel.id == sess.user_id)
    user = (await db.execute(u_stmt)).scalar_one_or_none()
    if user is None or not user.is_active:
        return None
    # Organization membership is re-checked on every request: a session minted for another
    # organization (e.g. before the user was moved) is not valid for the user's current one.
    if sess.owner_key.split(":", 1)[0] != (user.organization or "").lower():
        return None
    return user, sess


async def revoke_session(db: AsyncSession, raw_token: str) -> bool:
    """Revoke an active PostgreSQL session on logout."""
    if not raw_token:
        return False
    await ensure_auth_tables(db)
    tok_hash = _hash_session_token(raw_token)
    stmt = select(AppUserSessionModel).where(AppUserSessionModel.session_token_hash == tok_hash)
    sess = (await db.execute(stmt)).scalar_one_or_none()
    if sess is None or sess.revoked_at is not None:
        return False
    sess.revoked_at = datetime.now(UTC)
    await db.commit()
    return True


def serialize_app_user(user: AppUserModel, sess: AppUserSessionModel) -> dict[str, Any]:
    return {
        "id": str(user.id),
        "username": user.username,
        "email": user.email,
        "display_name": user.display_name,
        "organization": user.organization,
        "roles": list(user.roles or []),
        "owner_key": sess.owner_key,
        "remember_me": sess.remember_me,
        "expires_at": sess.expires_at.isoformat(),
    }
