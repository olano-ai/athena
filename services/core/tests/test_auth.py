"""Named accounts (ADR-0080): per-person passwords, the first-run setup screen, invite and reset links."""

from datetime import UTC, datetime, timedelta
from urllib.parse import parse_qs, urlsplit

import pytest
from fastapi.testclient import TestClient
from sqlalchemy import text

from athena.db.engine import get_engine
from tests.conftest import ADMIN, PASSWORD

NEW_PASSWORD = "a brand new passphrase"


def login(client, password=PASSWORD, username=ADMIN, ip="203.0.113.7"):
    return client.post(
        "/api/auth/login",
        json={"username": username, "password": password},
        headers={"x-forwarded-for": ip},
    )


def _token(url: str) -> str:
    return parse_qs(urlsplit(url).query)["token"][0]


@pytest.fixture
def no_admins():
    """A fresh install: every admin switched off for the test, then restored."""
    with get_engine().begin() as conn:
        ids = [r[0] for r in conn.execute(text("SELECT id FROM app_user WHERE role = 'admin' AND is_active"))]
        conn.execute(text("UPDATE app_user SET is_active = false WHERE id = ANY(:ids)"), {"ids": ids})
    yield
    with get_engine().begin() as conn:
        conn.execute(text("DELETE FROM staff_session"))
        conn.execute(text("DELETE FROM app_user WHERE username LIKE 'first-%'"))
        conn.execute(text("UPDATE app_user SET is_active = true WHERE id = ANY(:ids)"), {"ids": ids})


@pytest.fixture
def cleanup_people():
    yield
    with get_engine().begin() as conn:
        conn.execute(text("DELETE FROM staff_session"))
        conn.execute(text("DELETE FROM app_user WHERE username LIKE 'new-%'"))


def test_signed_out_requests_are_refused(client):
    assert client.get("/api/auth/me").status_code == 401


def test_login_sets_a_session_and_me_works(client):
    response = login(client)
    assert response.status_code == 200
    assert response.json()["username"] == ADMIN
    cookie = response.headers["set-cookie"].lower()
    assert "httponly" in cookie and "samesite=lax" in cookie
    me = client.get("/api/auth/me").json()
    assert me["role"] == "admin" and me["working_as"] == "Ada"  # the person's first name


def test_email_is_matched_without_case(client):
    assert login(client, username=ADMIN.upper()).status_code == 200


def test_wrong_password_and_unknown_user_are_refused(client):
    assert login(client, password="nope").status_code == 401
    assert login(client, username="mallory@agency.example").status_code == 401
    assert client.get("/api/auth/me").status_code == 401


def test_repeated_failures_lock_sign_in(client):
    for _ in range(5):
        assert login(client, password="wrong", ip="198.51.100.9").status_code == 401
    assert login(client, ip="198.51.100.9").status_code == 429


def test_logout_ends_the_session(client):
    login(client)
    assert client.post("/api/auth/logout").status_code == 204
    assert client.get("/api/auth/me").status_code == 401


def test_idle_sessions_expire(client):
    login(client)
    stale = datetime.now(UTC) - timedelta(hours=13)
    with get_engine().begin() as conn:
        conn.execute(text("UPDATE staff_session SET last_seen_at = :t"), {"t": stale})
    assert client.get("/api/auth/me").status_code == 401


def test_the_working_as_switch_is_gone(client):
    login(client)
    assert client.put("/api/auth/working-as", json={"name": "Someone"}).status_code in (404, 405)


def test_methods_offer_setup_only_while_no_admin_exists(client, no_admins):
    assert client.get("/api/auth/methods").json() == {"password": True, "google": False, "setup_needed": True}
    body = {"email": "First-Admin@Agency.example", "display_name": "Grace Hopper", "password": NEW_PASSWORD}
    first = client.post("/api/auth/setup", json={**body, "email": "first-admin@agency.example"})
    assert (
        first.status_code == 200 and first.json()["role"] == "admin" and first.json()["working_as"] == "Grace"
    )
    assert client.get("/api/auth/me").json()["username"] == "first-admin@agency.example"
    assert client.get("/api/auth/methods").json()["setup_needed"] is False
    with TestClient(client.app) as other:  # a second visitor cannot become admin too
        again = other.post("/api/auth/setup", json={**body, "email": "first-intruder@agency.example"})
        assert again.status_code == 409


def test_setup_wants_a_real_email_and_a_long_password(client, no_admins):
    short = {"email": "first@agency.example", "display_name": "G", "password": "short"}
    assert client.post("/api/auth/setup", json=short).status_code == 422
    bad = {"email": "not-an-email", "display_name": "G", "password": NEW_PASSWORD}
    assert client.post("/api/auth/setup", json=bad).status_code == 422


def test_an_admin_invites_a_person_who_sets_a_password_once(client, cleanup_people):
    login(client)
    r = client.post(
        "/api/team", json={"email": "New-Pat@Agency.example", "display_name": "Pat Lee", "role": "producer"}
    )
    assert r.status_code == 201
    out = r.json()
    assert out["purpose"] == "invite" and out["expires_in_days"] == 7
    assert out["member"]["username"] == "new-pat@agency.example" and out["member"]["has_password"] is False
    token = _token(out["one_time_link"])
    assert out["one_time_link"].startswith("/set-password/?token=")
    from athena.assistant.api_access import scrub

    assert "one_time_link" not in scrub(out)  # the assistant's model never sees an invite link
    assert (
        client.post("/api/team", json={"email": "new-pat@agency.example", "display_name": "P"}).status_code
        == 409
    )

    with TestClient(client.app) as pat:
        assert login(pat, username="new-pat@agency.example", password=NEW_PASSWORD).status_code == 401
        info = pat.get("/api/auth/link", params={"token": token}).json()
        assert info == {"email": "new-pat@agency.example", "display_name": "Pat Lee", "purpose": "invite"}
        done = pat.post("/api/auth/password", json={"token": token, "password": NEW_PASSWORD})
        assert done.status_code == 200 and done.json()["role"] == "producer"
        assert pat.get("/api/auth/me").json()["working_as"] == "Pat"
        # used once: the same link no longer works
        assert pat.get("/api/auth/link", params={"token": token}).status_code == 404
        assert (
            pat.post(
                "/api/auth/password", json={"token": token, "password": "another passphrase"}
            ).status_code
            == 404
        )
        assert pat.get("/api/team").status_code == 403  # producers do not manage the team
    with TestClient(client.app) as fresh:
        assert login(fresh, username="new-pat@agency.example", password=NEW_PASSWORD).status_code == 200


def test_a_reset_link_replaces_the_password_and_ends_old_sessions(client, cleanup_people):
    login(client)
    pid = client.post("/api/team", json={"email": "new-sam@agency.example", "display_name": "Sam"}).json()[
        "member"
    ]["id"]
    first = _token(client.post(f"/api/team/{pid}/link").json()["one_time_link"])
    with TestClient(client.app) as sam:
        sam.post("/api/auth/password", json={"token": first, "password": NEW_PASSWORD})
        assert sam.get("/api/auth/me").status_code == 200
        reset = client.post(f"/api/team/{pid}/link").json()
        assert reset["purpose"] == "reset"
        with TestClient(client.app) as other:
            assert (
                other.post(
                    "/api/auth/password",
                    json={"token": _token(reset["one_time_link"]), "password": "the reset passphrase"},
                ).status_code
                == 200
            )
        assert sam.get("/api/auth/me").status_code == 401  # the reset ended Sam's old session


def test_switching_an_account_off_signs_the_person_out(client, cleanup_people):
    login(client)
    pid = client.post("/api/team", json={"email": "new-kim@agency.example", "display_name": "Kim"}).json()[
        "member"
    ]["id"]
    tok = _token(client.post(f"/api/team/{pid}/link").json()["one_time_link"])
    with TestClient(client.app) as kim:
        kim.post("/api/auth/password", json={"token": tok, "password": NEW_PASSWORD})
        off = client.patch(f"/api/team/{pid}", json={"active": False})
        assert off.status_code == 200 and off.json()["active"] is False
        assert kim.get("/api/auth/me").status_code == 401
        assert login(kim, username="new-kim@agency.example", password=NEW_PASSWORD).status_code == 401
    assert client.post(f"/api/team/{pid}/link").status_code == 409


def test_the_last_admin_cannot_be_removed(client):
    login(client)
    me = next(m for m in client.get("/api/team").json() if m["username"] == ADMIN)
    r = client.patch(f"/api/team/{me['id']}", json={"role": "producer"})
    assert r.status_code == 409 and "at least one active admin" in r.json()["detail"]
    assert client.patch(f"/api/team/{me['id']}", json={"active": False}).status_code == 409


def test_the_old_shared_account_is_gone(client):
    assert login(client, username="odysseus").status_code == 401
    with get_engine().begin() as conn:
        active = conn.execute(
            text("SELECT count(*) FROM app_user WHERE username = 'odysseus' AND is_active")
        ).scalar()
    assert active == 0
