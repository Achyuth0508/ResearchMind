from dataclasses import dataclass
from functools import lru_cache
import hashlib
import logging
import threading
import time
from uuid import UUID

from fastapi import Depends, HTTPException, status
from fastapi.security import HTTPAuthorizationCredentials, HTTPBearer
from sqlalchemy import event, text
from sqlalchemy.orm import Session
from supabase import Client, create_client
from supabase_auth.errors import AuthApiError, AuthRetryableError

from app.core.config import get_settings

bearer_scheme = HTTPBearer(auto_error=False)
logger = logging.getLogger(__name__)


@dataclass(frozen=True)
class AuthenticatedUser:
    id: UUID
    email: str | None = None


@lru_cache
def _get_auth_client() -> Client:
    settings = get_settings()
    if not settings.supabase_auth_configured:
        raise HTTPException(
            status_code=status.HTTP_503_SERVICE_UNAVAILABLE,
            detail="Supabase authentication is not configured.",
        )
    return create_client(settings.supabase_url, settings.supabase_anon_key)


# Successful verifications are cached briefly (keyed by a hash of the token, never the token
# itself) so a page firing several API calls does not hit Supabase Auth once per call.
# Trade-off: a session revoked in Supabase stays usable here for at most VERIFY_CACHE_SECONDS.
VERIFY_CACHE_SECONDS = 60
_verify_cache: dict[str, tuple[float, "AuthenticatedUser"]] = {}
_verify_lock = threading.Lock()


def _token_expiry(token: str) -> float | None:
    """Read `exp` from the (already server-verified) JWT payload without trusting it for auth."""
    import base64
    import json

    try:
        payload = token.split(".")[1]
        payload += "=" * (-len(payload) % 4)
        return float(json.loads(base64.urlsafe_b64decode(payload))["exp"])
    except Exception:  # noqa: BLE001
        return None


def _verify_with_supabase(token: str):  # noqa: ANN202
    try:
        return _get_auth_client().auth.get_user(token)
    except AuthRetryableError:
        time.sleep(0.4)  # one retry for transient network/rate-limit blips
        return _get_auth_client().auth.get_user(token)


def get_current_user(
    credentials: HTTPAuthorizationCredentials | None = Depends(bearer_scheme),
) -> AuthenticatedUser:
    if credentials is None or credentials.scheme.lower() != "bearer":
        raise HTTPException(
            status_code=status.HTTP_401_UNAUTHORIZED,
            detail="Bearer token required.",
            headers={"WWW-Authenticate": "Bearer"},
        )

    key = hashlib.sha256(credentials.credentials.encode()).hexdigest()
    now = time.time()
    with _verify_lock:
        cached = _verify_cache.get(key)
        if cached and cached[0] > now:
            return cached[1]

    try:
        result = _verify_with_supabase(credentials.credentials)
        user = result.user
        if user is None:
            raise ValueError("Supabase returned no authenticated user.")
        verified = AuthenticatedUser(id=UUID(str(user.id)), email=user.email)
        expires = min(now + VERIFY_CACHE_SECONDS, _token_expiry(credentials.credentials) or now)
        with _verify_lock:
            if len(_verify_cache) > 5000:
                _verify_cache.clear()
            if expires > now:
                _verify_cache[key] = (expires, verified)
        return verified
    except HTTPException:
        raise
    except AuthApiError as exc:
        if 400 <= exc.status < 500:
            raise HTTPException(
                status_code=status.HTTP_401_UNAUTHORIZED,
                detail="Invalid or expired access token.",
                headers={"WWW-Authenticate": "Bearer"},
            ) from exc
        logger.warning("Supabase Auth returned HTTP %s while verifying a token.", exc.status)
        raise HTTPException(
            status_code=status.HTTP_502_BAD_GATEWAY,
            detail="Could not verify access token with Supabase Auth.",
        ) from exc
    except AuthRetryableError as exc:
        logger.warning("Supabase Auth is temporarily unavailable.")
        raise HTTPException(
            status_code=status.HTTP_503_SERVICE_UNAVAILABLE,
            detail="Supabase Auth is temporarily unavailable.",
        ) from exc
    except Exception as exc:
        logger.exception("Unexpected error while verifying a Supabase access token.")
        raise HTTPException(
            status_code=status.HTTP_502_BAD_GATEWAY,
            detail="Could not verify access token with Supabase Auth.",
        ) from exc


RLS_USER_KEY = "rls_user_id"


def _set_rls(connection_or_session, user_id: str) -> None:  # noqa: ANN001
    connection_or_session.execute(text("SET LOCAL ROLE authenticated"))
    connection_or_session.execute(
        text("SELECT set_config('request.jwt.claim.sub', :user_id, true)"),
        {"user_id": user_id},
    )


def apply_rls_context(db: Session, user: AuthenticatedUser) -> None:
    """Run this session's SQL as the `authenticated` role with auth.uid() = user.

    SET LOCAL only lasts for the current transaction, so the user is remembered on the session
    and re-applied at the start of every later transaction (e.g. after a commit).
    """
    db.info[RLS_USER_KEY] = str(user.id)
    _set_rls(db, str(user.id))


@event.listens_for(Session, "after_begin")
def _reapply_rls_context(session: Session, transaction, connection) -> None:  # noqa: ANN001
    user_id = session.info.get(RLS_USER_KEY)
    if user_id:
        _set_rls(connection, user_id)
