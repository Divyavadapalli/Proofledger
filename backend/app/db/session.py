"""Database engine and FastAPI session dependency for ProofLedger."""

from __future__ import annotations

from collections.abc import Generator
from functools import lru_cache

from fastapi import Depends, HTTPException, status
from sqlalchemy import create_engine
from sqlalchemy.engine import Engine
from sqlalchemy.orm import Session, sessionmaker

from app.config import Settings, get_settings


def build_engine(database_url: str) -> Engine:
    """Create a SQLAlchemy engine for PostgreSQL or local SQLite testing."""
    connect_args = {"check_same_thread": False} if database_url.startswith("sqlite") else {}
    return create_engine(
        database_url,
        pool_pre_ping=True,
        connect_args=connect_args,
    )


@lru_cache
def _cached_session_factory(database_url: str) -> sessionmaker[Session]:
    engine = build_engine(database_url)
    return sessionmaker(bind=engine, autoflush=False, autocommit=False, expire_on_commit=False)


def get_db_session(
    settings: Settings = Depends(get_settings),
) -> Generator[Session, None, None]:
    """Yield a SQLAlchemy Session when PROOFLEDGER_DATABASE_URL is configured."""
    db_url = settings.database_url.strip()
    if not db_url:
        raise HTTPException(
            status_code=status.HTTP_503_SERVICE_UNAVAILABLE,
            detail="Database persistence is not configured. Set PROOFLEDGER_DATABASE_URL.",
        )

    session_factory = _cached_session_factory(db_url)
    session = session_factory()
    try:
        yield session
    finally:
        session.close()


def get_optional_db_session(
    settings: Settings = Depends(get_settings),
) -> Generator[Session | None, None, None]:
    """Yield a database session when configured, otherwise yield ``None``."""
    db_url = settings.database_url.strip()
    if not db_url:
        yield None
        return
    session = _cached_session_factory(db_url)()
    try:
        yield session
    finally:
        session.close()
