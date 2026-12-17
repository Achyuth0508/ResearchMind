import pytest
from fastapi import HTTPException
from sqlalchemy import create_engine

from app.api.documents import validate_pdf
from app.db.session import sqlalchemy_connect_args, sqlalchemy_database_url


def test_validate_pdf_accepts_pdf_and_sanitizes_path() -> None:
    assert validate_pdf("C:\\fakepath\\paper.pdf", "application/pdf", b"%PDF-1.7 data") == "paper.pdf"


@pytest.mark.parametrize(
    ("filename", "content_type", "contents"),
    [
        ("paper.txt", "application/pdf", b"%PDF-1.7"),
        ("paper.pdf", "text/plain", b"%PDF-1.7"),
        ("paper.pdf", "application/pdf", b"not a pdf"),
    ],
)
def test_validate_pdf_rejects_invalid_files(
    filename: str,
    content_type: str,
    contents: bytes,
) -> None:
    with pytest.raises(HTTPException) as error:
        validate_pdf(filename, content_type, contents)
    assert error.value.status_code == 400


def test_health_endpoint_needs_no_supabase_credentials() -> None:
    from fastapi.testclient import TestClient

    from app.main import app

    response = TestClient(app).get("/health")
    assert response.status_code == 200
    assert response.json() == {"status": "ok"}


def test_document_api_requires_bearer_token() -> None:
    from fastapi.testclient import TestClient

    from app.main import app

    response = TestClient(app).get("/api/documents")
    assert response.status_code == 401


def test_postgres_url_uses_python_driver_and_tls() -> None:
    source = "postgresql://dbuser:p%40ssword@db.example.test:5432/research?sslmode=require"

    normalized = sqlalchemy_database_url(source)

    assert normalized.startswith("postgresql+pg8000://")
    assert "sslmode" not in normalized
    connect_args = sqlalchemy_connect_args(source)
    assert connect_args["ssl_context"] is not None
    engine = create_engine(normalized, connect_args=connect_args)
    assert engine.dialect.driver == "pg8000"
    engine.dispose()


def test_token_verification_is_cached_and_retried(monkeypatch) -> None:
    import base64
    import json
    import time
    import uuid

    from supabase_auth.errors import AuthRetryableError

    from app.api import auth

    calls = {"n": 0}
    user_id = uuid.uuid4()

    class FakeUser:
        id = user_id
        email = "a@example.test"

    class FakeAuth:
        def get_user(self, token):  # noqa: ANN001, ANN201
            calls["n"] += 1
            if calls["n"] == 1:
                raise AuthRetryableError("blip", 503)
            return type("R", (), {"user": FakeUser()})()

    monkeypatch.setattr(auth, "_get_auth_client", lambda: type("C", (), {"auth": FakeAuth()})())
    monkeypatch.setattr(auth.time, "sleep", lambda _: None)
    auth._verify_cache.clear()
    payload = base64.urlsafe_b64encode(json.dumps({"exp": time.time() + 3600}).encode()).decode().rstrip("=")
    creds = type("Creds", (), {"scheme": "Bearer", "credentials": f"h.{payload}.s"})()

    assert auth.get_current_user(creds).id == user_id  # retried after one transient failure
    assert auth.get_current_user(creds).id == user_id  # served from cache
    assert calls["n"] == 2
    auth._verify_cache.clear()
