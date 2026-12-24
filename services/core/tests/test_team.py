"""Staff see only the clients they are assigned to (ADR-0032); admins see every client."""

from __future__ import annotations

import uuid

from fastapi.testclient import TestClient

from athena.api.app import create_app
from athena.auth.sessions import COOKIE_NAME, create_session
from athena.config import get_settings
from athena.db.engine import get_sessionmaker
from athena.db.tables import AppUser, Campaign
from tests.test_clients import _new, client  # noqa: F401  (fixture)


def _producer() -> tuple[str, str]:
    """A named non-admin account and a session cookie for it."""
    with get_sessionmaker().begin() as s:
        user = AppUser(username=f"p{uuid.uuid4().hex[:8]}@example.com", display_name="Pat", role="producer")
        s.add(user)
        s.flush()
        token = create_session(s, user, get_settings())
        return str(user.id), token


def test_a_producer_sees_only_assigned_clients(client: TestClient) -> None:  # noqa: F811
    mine = _new(client, "Assigned Bakery")
    other = _new(client, "Other Bakery")
    with get_sessionmaker().begin() as s:
        camp = Campaign(
            workspace_id=uuid.UUID(other["id"]), name="Hidden CNY", status="briefed", created_by="t"
        )
        s.add(camp)
        s.flush()
        camp_id = str(camp.id)
    assert client.get(f"/api/campaigns/{camp_id}").status_code == 200  # the admin sees it
    user_id, token = _producer()
    pat = TestClient(create_app())
    pat.cookies.set(COOKIE_NAME, token)

    assert pat.get("/api/clients").json() == []  # nothing assigned yet
    assert pat.get(f"/api/clients/{mine['id']}").status_code == 404
    assert pat.get("/api/team").status_code == 403  # assigning is for admins

    r = client.put(f"/api/team/{user_id}/clients", json={"client_ids": [mine["id"]]})
    assert r.status_code == 200 and r.json()["client_ids"] == [mine["id"]] and not r.json()["sees_all"]
    assert [c["name"] for c in pat.get("/api/clients").json()] == ["Assigned Bakery"]
    assert pat.get(f"/api/clients/{mine['id']}").status_code == 200
    assert pat.get(f"/api/clients/{other['id']}").status_code == 404  # not assigned: not found
    assert [c["name"] for c in pat.get("/api/overview").json()["clients"]] == ["Assigned Bakery"]
    assert pat.get(f"/api/campaigns/{camp_id}").status_code == 404  # another client's campaign
    # The admin still sees everything, and the team list shows who works on what.
    assert {c["name"] for c in client.get("/api/clients").json()} >= {"Assigned Bakery", "Other Bakery"}
    team = {m["id"]: m for m in client.get("/api/team").json()}
    assert team[user_id]["client_ids"] == [mine["id"]]
    assert client.put(f"/api/team/{uuid.uuid4()}/clients", json={"client_ids": []}).status_code == 404
