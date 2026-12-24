"""API keys and the read-only public API (ADR-0018, ADR-0019): scopes, one-client keys, limits."""

from __future__ import annotations

import uuid

import pytest
from fastapi.testclient import TestClient
from sqlalchemy import select

from athena import api_keys, app_settings
from athena.api.app import create_app
from athena.artifacts import NewArtifact, write_artifact
from athena.db.engine import get_sessionmaker
from athena.db.tables import ApiKey
from athena.orchestration import engine as run_engine
from tests.test_webhooks import TENANT, clean, staff, workspace  # noqa: F401  (clean is autouse)


def turn_on(on: bool = True) -> None:
    with get_sessionmaker().begin() as s:
        app_settings.save(s, api_keys.ENABLED_KEY, on, "test")
    api_keys.reset_limits()


def make_key(c: TestClient, **body: object) -> dict[str, object]:
    r = c.post(
        "/api/settings/api-keys",
        json={"name": "Reporting", "scopes": ["runs:read", "artifacts:read"]} | body,
    )
    assert r.status_code == 201, r.text
    return r.json()  # type: ignore[no-any-return]


def public() -> TestClient:
    return TestClient(create_app())


def auth(key: object) -> dict[str, str]:
    return {"Authorization": f"Bearer {key}"}


def seed(ws: uuid.UUID) -> tuple[uuid.UUID, list[uuid.UUID]]:
    with get_sessionmaker().begin() as s:
        run_id, _ = run_engine.start_run(s, "fixture", workspace_id=ws)
        ids = [
            write_artifact(
                s,
                NewArtifact(kind="Concept", body={"headline": f"Idea {n}"}),
                tenant_id=TENANT,
                producer="import",
                workspace_id=ws,
                run_id=run_id,
            )
            for n in range(3)
        ]
    return run_id, ids


def test_a_key_is_shown_once_and_stored_only_as_a_hash() -> None:
    c = staff()
    made = make_key(c)
    key = str(made["key"])
    assert key.startswith("ath_") and made["prefix"] == key[:12]
    assert "key" not in c.get("/api/settings/api-keys").json()[0]
    with get_sessionmaker()() as s:
        row = s.scalars(select(ApiKey)).one()
        assert row.key_hash == api_keys.hash_key(key) and key not in row.key_hash and len(row.key_hash) == 64


def test_the_public_api_is_off_until_switched_on() -> None:
    ws = workspace()
    run_id, _ = seed(ws)
    key = make_key(staff())["key"]
    r = public().get(f"/api/v1/runs/{run_id}", headers=auth(key))
    assert r.status_code == 403 and "switched off" in r.json()["detail"]
    turn_on()
    assert public().get(f"/api/v1/runs/{run_id}", headers=auth(key)).status_code == 200


def test_runs_and_artifacts_are_readable_with_the_right_scope() -> None:
    ws = workspace()
    run_id, artifact_ids = seed(ws)
    c, api = staff(), public()
    key = make_key(c)["key"]
    turn_on()
    run = api.get(f"/api/v1/runs/{run_id}", headers=auth(key)).json()
    assert run["id"] == str(run_id) and run["kind"] == "fixture" and run["workspace_id"] == str(ws)
    listed = api.get(
        "/api/v1/artifacts", params={"run_id": str(run_id)}, headers={"X-API-Key": str(key)}
    ).json()
    assert {a["id"] for a in listed["data"]} == {str(i) for i in artifact_ids} and "body" not in listed[
        "data"
    ][0]
    full = api.get(f"/api/v1/artifacts/{artifact_ids[0]}", headers=auth(key)).json()
    assert full["body"] == {"headline": "Idea 0"} and full["kind"] == "Concept"
    only_runs = make_key(c, name="Runs only", scopes=["runs:read"])["key"]
    assert api.get("/api/v1/runs", headers=auth(only_runs)).status_code == 200
    denied = api.get("/api/v1/artifacts", headers=auth(only_runs))
    assert denied.status_code == 403 and "artifacts:read" in denied.json()["detail"]


def test_a_missing_or_wrong_key_is_refused_and_there_is_no_write_endpoint() -> None:
    turn_on()
    api = public()
    assert api.get("/api/v1/runs").status_code == 401
    assert api.get("/api/v1/runs", headers=auth("ath_not-a-key")).status_code == 401
    assert api.get("/api/v1/runs", headers=auth("sk-other")).status_code == 401
    key = make_key(staff())["key"]
    for method in (api.post, api.put, api.patch, api.delete):
        assert method("/api/v1/runs", headers=auth(key)).status_code == 405  # read-only


def test_a_key_for_one_client_sees_only_that_client() -> None:
    mine, other = workspace(), workspace("Another client")
    my_run, my_artifacts = seed(mine)
    their_run, their_artifacts = seed(other)
    key = make_key(staff(), workspace_id=str(mine))["key"]
    turn_on()
    api = public()
    ids = {r["id"] for r in api.get("/api/v1/runs", headers=auth(key)).json()["data"]}
    assert ids == {str(my_run)}
    assert api.get(f"/api/v1/runs/{their_run}", headers=auth(key)).status_code == 404
    assert api.get(f"/api/v1/artifacts/{their_artifacts[0]}", headers=auth(key)).status_code == 404
    assert api.get(f"/api/v1/artifacts/{my_artifacts[0]}", headers=auth(key)).status_code == 200
    wide = make_key(staff(), name="Everything")["key"]
    both = {
        r["id"] for r in api.get("/api/v1/runs", params={"limit": 100}, headers=auth(wide)).json()["data"]
    }
    assert {str(my_run), str(their_run)} <= both  # other tests may have left runs of their own


def test_lists_page_with_cursors_newest_first() -> None:
    ws = workspace()
    _run, ids = seed(ws)
    key = make_key(staff(), workspace_id=str(ws))["key"]  # only this client: other tests leave artifacts
    turn_on()
    api = public()
    first = api.get("/api/v1/artifacts", params={"limit": 2}, headers=auth(key)).json()
    assert len(first["data"]) == 2 and first["next_cursor"]
    second = api.get(
        "/api/v1/artifacts", params={"limit": 2, "cursor": first["next_cursor"]}, headers=auth(key)
    ).json()
    seen = [a["id"] for a in first["data"]] + [a["id"] for a in second["data"]]
    assert set(seen) == {str(i) for i in ids} and len(seen) == 3 and second["next_cursor"] is None
    assert api.get("/api/v1/artifacts", params={"cursor": "nonsense"}, headers=auth(key)).status_code == 400


def test_each_key_has_a_rate_limit_and_is_told_when_to_retry() -> None:
    key = make_key(staff(), rate_limit_per_min=2)["key"]
    turn_on()
    api = public()
    assert api.get("/api/v1/runs", headers=auth(key)).status_code == 200
    assert api.get("/api/v1/runs", headers=auth(key)).status_code == 200
    third = api.get("/api/v1/runs", headers=auth(key))
    assert third.status_code == 429 and int(third.headers["Retry-After"]) >= 1
    other = make_key(staff(), name="Second")["key"]
    assert api.get("/api/v1/runs", headers=auth(other)).status_code == 200  # limits are per key


def test_rotating_replaces_the_secret_and_revoking_stops_the_key() -> None:
    c = staff()
    made = make_key(c)
    turn_on()
    api = public()
    old = made["key"]
    assert api.get("/api/v1/runs", headers=auth(old)).status_code == 200
    with get_sessionmaker()() as s:
        assert s.scalars(select(ApiKey)).one().last_used_at is not None  # last use is tracked
    new = c.post(f"/api/settings/api-keys/{made['id']}/rotate").json()["key"]
    assert new != old
    assert api.get("/api/v1/runs", headers=auth(old)).status_code == 401
    assert api.get("/api/v1/runs", headers=auth(new)).status_code == 200
    assert c.delete(f"/api/settings/api-keys/{made['id']}").status_code == 204
    assert api.get("/api/v1/runs", headers=auth(new)).status_code == 401
    assert c.get("/api/settings/api-keys").json()[0]["revoked_at"]
    again = c.post(f"/api/settings/api-keys/{made['id']}/rotate")  # revocation is final
    assert again.status_code == 409 and "revoked" in again.json()["detail"]
    assert api.get("/api/v1/runs", headers=auth(new)).status_code == 401
    assert c.get("/api/settings/api-keys").json()[0]["revoked_at"]


def test_bad_scopes_are_refused_in_plain_words() -> None:
    r = staff().post("/api/settings/api-keys", json={"name": "x", "scopes": ["runs:write"]})
    assert r.status_code == 422 and "not a scope" in r.json()["detail"]


@pytest.mark.parametrize("presented", ["", "ath_", "Bearer"])
def test_odd_headers_do_not_crash(presented: str) -> None:
    turn_on()
    assert public().get("/api/v1/runs", headers={"Authorization": presented}).status_code == 401
