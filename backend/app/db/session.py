from collections.abc import Generator
from functools import lru_cache
import ssl

from fastapi import HTTPException, status
from sqlalchemy import create_engine
from sqlalchemy.engine import make_url
from sqlalchemy.orm import Session, sessionmaker

from app.core.config import get_settings


def sqlalchemy_database_url(database_url: str) -> str:
    url = make_url(database_url)
    if url.drivername in {"postgres", "postgresql", "postgresql+psycopg"}:
        query = dict(url.query)
        query.pop("sslmode", None)
        url = url.set(drivername="postgresql+pg8000", query=query)
    return url.render_as_string(hide_password=False)


def sqlalchemy_connect_args(
    database_url: str,
    ssl_ca_cert: str = "",
) -> dict[str, object]:
    url = make_url(sqlalchemy_database_url(database_url))
    if url.drivername == "postgresql+pg8000":
        return {"ssl_context": ssl.create_default_context(cafile=ssl_ca_cert or None)}
    return {}


@lru_cache
def get_session_factory() -> sessionmaker[Session]:
    settings = get_settings()
    if not settings.database_configured:
        raise HTTPException(
            status_code=status.HTTP_503_SERVICE_UNAVAILABLE,
            detail="Database is not configured.",
        )
    return sessionmaker(
        bind=create_engine(
            sqlalchemy_database_url(settings.database_url),
            connect_args=sqlalchemy_connect_args(
                settings.database_url,
                settings.database_ssl_ca_cert,
            ),
            pool_pre_ping=True,
        ),
        autoflush=False,
        autocommit=False,
        expire_on_commit=False,
    )


def get_db() -> Generator[Session, None, None]:
    db = get_session_factory()()
    try:
        yield db
    finally:
        db.close()
