from dataclasses import dataclass
from typing import Annotated, TypeVar
import uuid

from fastapi import Depends, HTTPException
from sqlalchemy import select
from sqlalchemy.orm import Session

from app.api.auth import AuthenticatedUser, apply_rls_context, get_current_user
from app.db.session import get_db

T = TypeVar("T")


@dataclass
class UserContext:
    """A verified user plus a DB session already scoped to that user via RLS."""

    user: AuthenticatedUser
    db: Session


def get_user_context(
    user: Annotated[AuthenticatedUser, Depends(get_current_user)],
    db: Annotated[Session, Depends(get_db)],
) -> UserContext:
    apply_rls_context(db, user)
    return UserContext(user=user, db=db)


CurrentContext = Annotated[UserContext, Depends(get_user_context)]


def get_owned_or_404(ctx: UserContext, model: type[T], object_id: uuid.UUID, label: str) -> T:
    """Fetch a row owned by the current user; unknown and foreign IDs are indistinguishable."""
    item = ctx.db.scalar(
        select(model).where(model.id == object_id, model.owner_user_id == ctx.user.id)  # type: ignore[attr-defined]
    )
    if item is None:
        raise HTTPException(status_code=404, detail=f"{label} not found.")
    return item


def commit_or_500(ctx: UserContext, detail: str) -> None:
    from sqlalchemy.exc import SQLAlchemyError
    import logging

    try:
        ctx.db.commit()
    except SQLAlchemyError as exc:
        ctx.db.rollback()
        logging.getLogger(__name__).exception("Database commit failed for user %s.", ctx.user.id)
        raise HTTPException(status_code=500, detail=detail) from exc


class RateLimiter:
    """In-memory sliding-window limit per user (fits the single-process local deployment;
    swap for a shared store if the API is ever scaled out)."""

    def __init__(self, max_calls: int, window_seconds: float) -> None:
        self.max_calls = max_calls
        self.window = window_seconds
        self.calls: dict[str, list[float]] = {}

    def __call__(self, ctx: "CurrentContext") -> None:
        import time

        now = time.monotonic()
        key = str(ctx.user.id)
        recent = [t for t in self.calls.get(key, []) if now - t < self.window]
        if len(recent) >= self.max_calls:
            raise HTTPException(status_code=429, detail="Too many AI requests. Please wait a few minutes and try again.")
        recent.append(now)
        self.calls[key] = recent


ai_rate_limit = RateLimiter(max_calls=30, window_seconds=600)
