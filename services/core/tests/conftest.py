"""Test fixtures: a fresh Postgres schema per test session, migrated with Alembic."""

import os
from collections.abc import Iterator

import pytest
from fastapi.testclient import TestClient
from sqlalchemy import create_engine, text

TEST_URL = os.environ.get("ATHENA_TEST_DATABASE_URL", "postgresql://postgres@127.0.0.1:54329/athena_test")
PASSWORD = "correct horse battery staple"
ADMIN = "ada@agency.example"  # the test admin, made after migrating (ADR-0080: no shared account)

os.environ["ATHENA_DATABASE_URL"] = TEST_URL
os.environ["ATHENA_COOKIE_SECURE"] = "false"

# Tests never spend money (ADR-0020): no provider key reaches them, whatever the shell holds, and
# no real outbound HTTP request leaves the machine. Provider code is tested against MockTransport
# fakes and recorded shapes; a test that needs a key sets a dummy one itself.
_PAID_KEYS = ("API_KEY", "_SECRET", "_TOKEN", "HIGGSFIELD", "FIRECRAWL", "PARALLEL", "DATAFORSEO")
for _name in list(os.environ):
    paid = _name.startswith(("ATHENA_", "OPENAI", "ANTHROPIC", "GEMINI", "GOOGLE_AI")) and any(
        k in _name for k in _PAID_KEYS
    )
    if paid:
        del os.environ[_name]

import httpx  # noqa: E402

_LOCAL = ("localhost", "127.0.0.1", "::1", "testserver")
_real_handle = httpx.HTTPTransport.handle_request


def _no_network(self: httpx.HTTPTransport, request: httpx.Request) -> httpx.Response:
    if request.url.host not in _LOCAL and not request.url.host.endswith(".test"):  # .test never resolves
        raise RuntimeError(f"tests must not call real services (tried {request.url.host}); use a fake")
    return _real_handle(self, request)


httpx.HTTPTransport.handle_request = _no_network  # type: ignore[method-assign]


@pytest.fixture
def real_network(monkeypatch: pytest.MonkeyPatch) -> None:
    """For the few free, opt-in network tests (ATHENA_NETWORK_TESTS=1): real HTTP, still no keys."""
    monkeypatch.setattr(httpx.HTTPTransport, "handle_request", _real_handle)


from athena.auth.passwords import hash_password  # noqa: E402
from athena.config import get_settings  # noqa: E402
from athena.db.engine import get_engine, get_sessionmaker, sqlalchemy_url  # noqa: E402


@pytest.fixture(scope="session", autouse=True)
def migrated_database() -> Iterator[None]:
    from alembic import command
    from alembic.config import Config

    engine = create_engine(sqlalchemy_url(TEST_URL))
    with engine.begin() as conn:
        conn.execute(text("DROP SCHEMA IF EXISTS public CASCADE; CREATE SCHEMA public;"))
    engine.dispose()
    get_settings.cache_clear()
    get_engine.cache_clear()
    get_sessionmaker.cache_clear()
    here = os.path.dirname(os.path.dirname(__file__))
    cfg = Config(os.path.join(here, "alembic.ini"))
    cfg.set_main_option("script_location", os.path.join(here, "migrations"))
    command.upgrade(cfg, "head")
    from tests.fixture_pipeline import ensure_fake_provider

    with get_engine().begin() as conn:
        ensure_fake_provider(conn)
        conn.execute(
            text(
                "INSERT INTO app_user (id, username, display_name, role, is_active, password_hash) "
                "VALUES (gen_random_uuid(), :u, 'Ada Admin', 'admin', true, :h)"
            ),
            {"u": ADMIN, "h": hash_password(PASSWORD)},
        )
    yield


@pytest.fixture(autouse=True)
def clean_tables() -> Iterator[None]:
    yield
    with get_engine().begin() as conn:
        conn.execute(
            text("DELETE FROM staff_session; DELETE FROM login_attempt; DELETE FROM provider_breaker;")
        )


@pytest.fixture
def client() -> Iterator[TestClient]:
    from athena.api.app import create_app

    with TestClient(create_app()) as c:
        yield c
