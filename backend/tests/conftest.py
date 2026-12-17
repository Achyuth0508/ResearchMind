"""Shared fixtures.

`integration` tests run against the configured dev Postgres with real RLS policies. Each test
runs inside one outer transaction that is ALWAYS rolled back (route commits become savepoints),
so no data persists. They are skipped automatically when the database is not configured.
"""
from collections.abc import Callable, Generator
import uuid

import pytest
from fastapi import Request
from fastapi.testclient import TestClient
from sqlalchemy import create_engine, text
from sqlalchemy.orm import Session

from app.api.auth import AuthenticatedUser, get_current_user
from app.core.config import get_settings
from app.db.session import get_db, sqlalchemy_connect_args, sqlalchemy_database_url
from app.main import app


@pytest.fixture(scope="session")
def engine():
    settings = get_settings()
    if not settings.database_configured:
        pytest.skip("Database not configured; skipping integration tests.")
    engine = create_engine(
        sqlalchemy_database_url(settings.database_url),
        connect_args=sqlalchemy_connect_args(settings.database_url, settings.database_ssl_ca_cert),
    )
    yield engine
    engine.dispose()


@pytest.fixture
def db_session(engine) -> Generator[Session, None, None]:
    connection = engine.connect()
    outer = connection.begin()
    session = Session(bind=connection, join_transaction_mode="create_savepoint", expire_on_commit=False)
    try:
        yield session
    finally:
        session.close()
        outer.rollback()
        connection.close()


@pytest.fixture
def make_user(db_session: Session) -> Callable[[], AuthenticatedUser]:
    """Create a throwaway auth user (rolled back); the signup trigger creates the profile."""

    def factory() -> AuthenticatedUser:
        db_session.execute(text("RESET ROLE"))
        user_id = uuid.uuid4()
        email = f"pytest-{user_id.hex[:12]}@example.test"
        db_session.execute(
            text(
                "INSERT INTO auth.users (id, email, aud, role, raw_user_meta_data) "
                "VALUES (:id, :email, 'authenticated', 'authenticated', '{}'::jsonb)"
            ),
            {"id": user_id, "email": email},
        )
        return AuthenticatedUser(id=user_id, email=email)

    return factory


@pytest.fixture
def client_for(db_session: Session):
    """Return a function giving a TestClient authenticated as the given user."""
    users: dict[str, AuthenticatedUser] = {}

    def override_db() -> Generator[Session, None, None]:
        # A previous request may have switched role; each request starts as the connection owner.
        db_session.execute(text("RESET ROLE"))
        yield db_session

    def override_user(request: Request) -> AuthenticatedUser:
        return users[request.headers["x-test-user"]]

    app.dependency_overrides[get_db] = override_db
    app.dependency_overrides[get_current_user] = override_user

    def factory(user: AuthenticatedUser) -> TestClient:
        users[str(user.id)] = user
        return TestClient(app, headers={"x-test-user": str(user.id)})

    yield factory
    app.dependency_overrides.clear()


@pytest.fixture(autouse=True)
def no_real_ai_keys(monkeypatch):
    """Unit tests never call real model APIs, even when the developer's .env has keys."""
    from app.core.config import get_settings
    from app.services.ai import providers

    settings = get_settings()
    monkeypatch.setattr(settings, "gemini_api_key", "")
    monkeypatch.setattr(settings, "fallback_chat_api_key", "")
    providers._default_chat.cache_clear()
    providers._default_embedding.cache_clear()
    yield
    providers._default_chat.cache_clear()
    providers._default_embedding.cache_clear()
