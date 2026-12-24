"""Google sign-in for named staff (ADR-0045, ADR-0052), with Google's token endpoint faked."""

import base64
import json
import time
from collections.abc import Iterator
from urllib.parse import parse_qs, urlsplit

import httpx
import pytest
from fastapi.testclient import TestClient
from sqlalchemy import text

from athena.api.app import create_app
from athena.auth import google
from athena.config import get_settings
from athena.db.engine import get_engine

CLIENT_ID = "test-client.apps.googleusercontent.com"
EMAIL = "sam@agency.example"


def _jwt(claims: dict[str, object]) -> str:
    enc = lambda d: base64.urlsafe_b64encode(json.dumps(d).encode()).rstrip(b"=").decode()  # noqa: E731
    return f"{enc({'alg': 'RS256'})}.{enc(claims)}.sig"


@pytest.fixture
def app(monkeypatch: pytest.MonkeyPatch) -> Iterator[TestClient]:
    monkeypatch.setenv("ATHENA_GOOGLE_CLIENT_ID", CLIENT_ID)
    monkeypatch.setenv("ATHENA_GOOGLE_CLIENT_SECRET", "test-secret")
    monkeypatch.setenv("ATHENA_PUBLIC_URL", "https://athena.example")
    monkeypatch.setenv("ATHENA_COOKIE_SECURE", "false")
    get_settings.cache_clear()
    with get_engine().begin() as conn:
        # ADR-0080: only people already on the team may sign in with Google.
        conn.execute(
            text("DELETE FROM staff_session WHERE user_id IN (SELECT id FROM app_user WHERE username = :u)"),
            {"u": EMAIL},
        )
        conn.execute(text("DELETE FROM app_user WHERE username = :u"), {"u": EMAIL})
        conn.execute(
            text(
                "INSERT INTO app_user (id, username, display_name, role, is_active) "
                "VALUES (gen_random_uuid(), :u, 'Sam Lee', 'admin', true)"
            ),
            {"u": EMAIL},
        )
    yield TestClient(create_app(), follow_redirects=False)
    google.transport = None
    get_settings.cache_clear()
    with get_engine().begin() as conn:  # leave no extra admin behind for other tests
        conn.execute(
            text("DELETE FROM staff_session WHERE user_id IN (SELECT id FROM app_user WHERE username = :u)"),
            {"u": EMAIL},
        )
        conn.execute(text("DELETE FROM app_user WHERE username = :u"), {"u": EMAIL})


def _fake_google(claims: dict[str, object], seen: list[dict[str, list[str]]]) -> None:
    def handler(request: httpx.Request) -> httpx.Response:
        form = parse_qs(request.content.decode())
        seen.append(form)
        return httpx.Response(200, json={"id_token": _jwt(claims), "access_token": "x"})

    google.transport = httpx.MockTransport(handler)


def _sign_in(
    c: TestClient, claims: dict[str, object] | None, seen: list[dict[str, list[str]]]
) -> httpx.Response:
    start = c.get("/api/auth/google/start")
    assert start.status_code == 303
    q = parse_qs(urlsplit(start.headers["location"]).query)
    assert q["redirect_uri"] == ["https://athena.example/api/auth/google/callback"]
    assert q["code_challenge_method"] == ["S256"] and q["scope"] == ["openid email profile"]
    base: dict[str, object] = {
        "iss": "https://accounts.google.com",
        "aud": CLIENT_ID,
        "exp": time.time() + 600,
        "nonce": q["nonce"][0],
        "email": "sam@agency.example",
        "email_verified": True,
        "name": "Sam Lee",
    }
    _fake_google({**base, **(claims or {})}, seen)
    return c.get(f"/api/auth/google/callback?code=abc&state={q['state'][0]}")


def test_methods_say_what_is_set_up(app: TestClient) -> None:
    assert app.get("/api/auth/methods").json()["google"] is True


def test_an_allow_listed_account_signs_in(app: TestClient) -> None:
    seen: list[dict[str, list[str]]] = []
    r = _sign_in(app, None, seen)
    assert r.status_code == 303 and r.headers["location"] == "/"
    assert seen[0]["code_verifier"] and seen[0]["grant_type"] == ["authorization_code"]
    me = app.get("/api/auth/me").json()
    assert me == {
        "username": "sam@agency.example",
        "display_name": "Sam Lee",
        "role": "admin",
        "working_as": "Sam",
        "view": "advanced",  # an admin's default view (ADR-0033)
    }


@pytest.mark.parametrize(
    ("claims", "error"),
    [
        ({"email": "stranger@elsewhere.example"}, "google_not_allowed"),
        ({"email_verified": False}, "google_not_allowed"),
        ({"aud": "someone-else"}, "google_failed"),
        ({"nonce": "replayed"}, "google_failed"),
        ({"exp": time.time() - 10}, "google_failed"),
    ],
)
def test_anything_else_is_refused(app: TestClient, claims: dict[str, object], error: str) -> None:
    r = _sign_in(app, claims, [])
    assert r.headers["location"] == f"/sign-in/?error={error}"
    assert app.get("/api/auth/me").status_code == 401


def test_a_forged_state_is_refused(app: TestClient) -> None:
    app.get("/api/auth/google/start")
    r = app.get("/api/auth/google/callback?code=abc&state=forged")
    assert r.headers["location"] == "/sign-in/?error=google_failed"


def test_off_until_the_owner_sets_it_up(app: TestClient, monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setenv("ATHENA_GOOGLE_CLIENT_ID", "")
    get_settings.cache_clear()
    assert app.get("/api/auth/methods").json()["google"] is False
    assert app.get("/api/auth/google/start").headers["location"] == "/sign-in/?error=google_not_set_up"


def test_a_switched_off_account_cannot_sign_in_with_google(app: TestClient) -> None:
    with get_engine().begin() as conn:
        conn.execute(text("UPDATE app_user SET is_active = false WHERE username = :u"), {"u": EMAIL})
    r = _sign_in(app, None, [])
    assert r.headers["location"] == "/sign-in/?error=google_not_allowed"
