"""SQLAlchemy engine and session factory."""

from collections.abc import Iterator
from functools import lru_cache

from sqlalchemy import Engine, create_engine, event
from sqlalchemy.orm import Session, sessionmaker

from athena.config import get_settings


def sqlalchemy_url(url: str) -> str:
    """Use the psycopg 3 driver whatever form the URL arrives in (App Platform gives postgresql://)."""
    for prefix in ("postgresql+psycopg://", "postgresql://", "postgres://"):
        if url.startswith(prefix):
            return "postgresql+psycopg://" + url[len(prefix) :]
    return url


def set_tenant(dbapi_connection: object, tenant_id: str) -> None:
    """Row-level security (ADR-0019): every connection works for this deployment's one organisation.
    The setting lasts for the connection; policies match nothing without it."""
    cur = dbapi_connection.cursor()  # type: ignore[attr-defined]
    cur.execute("SELECT set_config('app.tenant_id', %s, false)", (tenant_id,))
    cur.close()
    dbapi_connection.commit()  # type: ignore[attr-defined]


@lru_cache
def get_engine() -> Engine:
    s = get_settings()
    engine = create_engine(
        sqlalchemy_url(s.database_url),
        pool_pre_ping=True,
        pool_size=s.db_pool_size,
        max_overflow=s.db_max_overflow,
        pool_timeout=s.db_pool_timeout_seconds,
        pool_recycle=1800,
    )
    event.listen(engine, "connect", lambda conn, _record: set_tenant(conn, s.tenant_id))
    return engine


@lru_cache
def get_sessionmaker() -> sessionmaker[Session]:
    return sessionmaker(bind=get_engine(), expire_on_commit=False)


def db_session() -> Iterator[Session]:
    """FastAPI dependency: one session per request, committed on success."""
    session = get_sessionmaker()()
    try:
        yield session
        session.commit()
    except Exception:
        session.rollback()
        raise
    finally:
        session.close()
