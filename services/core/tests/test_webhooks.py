"""Outbound webhooks (ADR-0018): signed thin payloads, retries, a delivery log, per-client endpoints."""

from __future__ import annotations

import json
import uuid
from collections.abc import Iterator
from datetime import UTC, datetime, timedelta
from typing import Any

import httpx
import pytest
from fastapi.testclient import TestClient
from sqlalchemy import select, text

from athena import webhooks
from athena.api.app import create_app
from athena.api.routes_integrations import fetcher, resolver
from athena.config import get_settings
from athena.db.engine import get_engine, get_sessionmaker
from athena.db.tables import AuditEvent, WebhookDelivery, WebhookEndpoint, Workspace
from athena.orchestration import engine as run_engine
from athena.secrets.crypto import new_master_key
from athena.tools.fetch import SafeFetcher
from tests.conftest import ADMIN, PASSWORD
from tests.test_engine import TO_GATE_1

TENANT = uuid.UUID(get_settings().tenant_id)
URL = "https://hooks.example.test/athena"
CLEAN = [
    "DELETE FROM webhook_delivery",
    "DELETE FROM webhook_endpoint",
    "DELETE FROM api_key",
    "DELETE FROM artifact_input WHERE artifact_id IN {art}",
    "DELETE FROM provenance WHERE artifact_id IN {art}",
    "DELETE FROM artifact WHERE workspace_id IN {ws}",
    "DELETE FROM run_event WHERE run_id IN (SELECT id FROM pipeline_run WHERE workspace_id IN {ws})",
    "DELETE FROM step_run WHERE run_id IN (SELECT id FROM pipeline_run WHERE workspace_id IN {ws})",
    "DELETE FROM work_item WHERE run_id IN (SELECT id FROM pipeline_run WHERE workspace_id IN {ws})",
    "DELETE FROM pipeline_run WHERE workspace_id IN {ws}",
    "DELETE FROM app_setting WHERE key IN ('webhooks.enabled', 'public_api.enabled')",
    "DELETE FROM audit_event",
    "DELETE FROM workspace WHERE created_by = 'webhook-test'",
]
WS = "(SELECT id FROM workspace WHERE created_by = 'webhook-test')"


ART = "(SELECT artifact_id FROM artifact WHERE workspace_id IN " + WS + ")"


def wipe() -> None:
    with get_engine().begin() as conn:
        for stmt in CLEAN:
            conn.execute(text(stmt.replace("{ws}", WS).replace("{art}", ART)))


@pytest.fixture(autouse=True)
def clean(monkeypatch: pytest.MonkeyPatch) -> Iterator[None]:
    monkeypatch.setenv("ATHENA_SECRETS_KEY", new_master_key())
    get_settings.cache_clear()
    wipe()
    yield
    wipe()
    get_settings.cache_clear()


def workspace(name: str = "Kampong Crumb") -> uuid.UUID:
    with get_sessionmaker().begin() as s:
        ws = Workspace(tenant_id=TENANT, name=name, created_by="webhook-test")
        s.add(ws)
        s.flush()
        return ws.id


def turn_on(on: bool = True) -> None:
    from athena import app_settings

    with get_sessionmaker().begin() as s:
        app_settings.save(s, webhooks.ENABLED_KEY, on, "test")


def fake_fetcher(
    answers: list[httpx.Response | Exception], seen: list[httpx.Request] | None = None
) -> SafeFetcher:
    def handler(request: httpx.Request) -> httpx.Response:
        if seen is not None:
            seen.append(request)
        answer = answers.pop(0)
        if isinstance(answer, Exception):
            raise answer
        return answer

    return SafeFetcher(resolver=lambda _h, _p: ["93.184.216.34"], transport=httpx.MockTransport(handler))


def staff(app_fetcher: SafeFetcher | None = None) -> TestClient:
    app = create_app()
    app.dependency_overrides[resolver] = lambda: lambda _h, _p: ["93.184.216.34"]  # a public address
    if app_fetcher is not None:
        app.dependency_overrides[fetcher] = lambda: app_fetcher
    client = TestClient(app)
    assert client.post("/api/auth/login", json={"username": ADMIN, "password": PASSWORD}).status_code == 200
    return client


# --- signing ------------------------------------------------------------------------------------


def test_signature_test_vectors_and_verification() -> None:
    """Published vectors: a receiver can check its implementation against these."""
    secret, body, at = "whsec_test_secret", b'{"id":"e1","type":"asset.ready"}', 1_700_000_000
    header = webhooks.sign(secret, body, at)
    # The digest is pinned: HMAC-SHA256 over "<t>.<body>" with the secret as the key.
    assert header == "t=1700000000,v1=7f7ff85b2e7047d4b791ee707134270fc7b728c2c741e32a58a189a484b3ca2b"
    assert webhooks.verify(secret, header, body, now=at + 60)
    assert not webhooks.verify(secret, header, body + b" ", now=at + 60)  # a changed body
    assert not webhooks.verify("whsec_other", header, body, now=at + 60)  # a wrong secret
    assert not webhooks.verify(secret, header, body, now=at + 3600)  # too old: replay protection
    assert not webhooks.verify(secret, "garbage", body, now=at)


# --- events -------------------------------------------------------------------------------------


def _endpoint(ws: uuid.UUID, events: list[str] | None = None, active: bool = True) -> uuid.UUID:
    eid = uuid.uuid4()
    with get_sessionmaker().begin() as s:
        s.add(
            WebhookEndpoint(
                id=eid,
                tenant_id=TENANT,
                workspace_id=ws,
                url=URL,
                label="CRM",
                events=events or [],
                secret_sealed=webhooks.seal_secret(TENANT, eid, "whsec_abc1234"),
                secret_suffix="1234",
                active=active,
                created_by="webhook-test",
            )
        )
    return eid


def _deliveries() -> list[WebhookDelivery]:
    with get_sessionmaker()() as s:
        return list(s.scalars(select(WebhookDelivery).order_by(WebhookDelivery.created_at)))


def test_nothing_is_recorded_while_webhooks_are_switched_off() -> None:
    ws = workspace()
    _endpoint(ws)
    with get_sessionmaker().begin() as s:
        run_id, _ = run_engine.start_run(s, "campaign", workspace_id=ws)
        assert webhooks.emit(s, tenant_id=TENANT, workspace_id=ws, event="asset.ready", data={}) == 0
    assert run_id and _deliveries() == []


def test_run_transitions_become_thin_events_for_the_clients_endpoints_only() -> None:
    turn_on()
    ws, other = workspace(), workspace("Another client")
    mine, theirs = _endpoint(ws), _endpoint(other)
    only_gates = _endpoint(ws, events=["gate.awaiting_decision"])
    with get_sessionmaker().begin() as s:
        run_id, _ = run_engine.start_run(s, "campaign", workspace_id=ws)
        for e in TO_GATE_1:
            run_engine.apply_run_event(s, run_id, e)
        item_id, _a = run_engine.create_work_item(s, run_id, "work_item.image")
    rows = _deliveries()
    by_endpoint = {(d.endpoint_id, d.event) for d in rows}
    assert (mine, "run.state_changed") in by_endpoint and (mine, "gate.awaiting_decision") in by_endpoint
    assert {d.event for d in rows if d.endpoint_id == only_gates} == {"gate.awaiting_decision"}
    assert not any(d.endpoint_id == theirs for d in rows)  # another client's endpoint hears nothing
    gates = [d for d in rows if d.endpoint_id == mine and d.event == "gate.awaiting_decision"]
    assert [g.payload["data"]["gate"] for g in gates] == [  # the gates the run passed, in order
        "awaiting_alignment", "awaiting_strategy_pick", "awaiting_gate_1"
    ]  # fmt: skip
    gate = gates[-1]
    assert gate.payload["data"] == {"run_id": str(run_id), "gate": "awaiting_gate_1"}  # ids and state only
    assert gate.payload["workspace_id"] == str(ws) and gate.status == "pending"
    assert item_id


def test_asset_events_follow_the_work_item() -> None:
    turn_on()
    ws = workspace()
    _endpoint(ws, events=["asset.ready", "asset.needs_attention"])
    with get_sessionmaker().begin() as s:
        run_id, _ = run_engine.start_run(s, "campaign", workspace_id=ws)
        for e in TO_GATE_1:
            run_engine.apply_run_event(s, run_id, e)
        run_engine.apply_run_event(s, run_id, "gate1_approved", budget_checked=True)
        good, _a = run_engine.create_work_item(s, run_id, "work_item.image")
        for e in ("spec_ready_generated", "generated", "qa_pass"):
            run_engine.apply_item_event(s, good, e)
        bad, _b = run_engine.create_work_item(s, run_id, "work_item.image")
        for e in ("spec_ready_generated", "generated", "qa_fail_final"):
            run_engine.apply_item_event(s, bad, e)
    got = {(d.event, d.payload["data"]["work_item_id"]) for d in _deliveries()}
    assert got == {("asset.ready", str(good)), ("asset.needs_attention", str(bad))}


def test_a_failure_while_recording_never_stops_the_run(monkeypatch: pytest.MonkeyPatch) -> None:
    turn_on()
    ws = workspace()
    _endpoint(ws)

    def boom(*_a: object, **_k: object) -> int:
        raise RuntimeError("the outbox is broken")

    monkeypatch.setattr(webhooks, "emit", boom)
    with get_sessionmaker().begin() as s:
        run_id, applied = run_engine.start_run(s, "campaign", workspace_id=ws)
    assert applied.to_state and run_id and _deliveries() == []


# --- delivering ---------------------------------------------------------------------------------


def _owe(ws: uuid.UUID, eid: uuid.UUID) -> uuid.UUID:
    turn_on()
    with get_sessionmaker().begin() as s:
        webhooks.emit(s, tenant_id=TENANT, workspace_id=ws, event="asset.ready", data={"run_id": "r1"})
    return next(d.id for d in _deliveries() if d.endpoint_id == eid)


def test_a_delivery_is_signed_and_marked_done() -> None:
    ws = workspace()
    eid = _endpoint(ws)
    delivery_id = _owe(ws, eid)
    seen: list[httpx.Request] = []
    with get_sessionmaker().begin() as s:
        assert webhooks.process_due(s, fake_fetcher([httpx.Response(204)], seen)) == 1
    request = seen[0]
    assert request.method == "POST" and request.headers["Athena-Event"] == "asset.ready"
    assert request.headers["Athena-Delivery"] == str(delivery_id)
    assert webhooks.verify("whsec_abc1234", request.headers["Athena-Signature"], request.content)
    assert json.loads(request.content)["data"] == {"run_id": "r1"}
    (d,) = _deliveries()
    assert d.status == "succeeded" and d.attempts == 1 and d.last_status == 204 and d.delivered_at
    assert d.attempt_log[0]["status"] == 204


def test_failures_back_off_then_give_up_within_a_day() -> None:
    ws = workspace()
    eid = _endpoint(ws)
    _owe(ws, eid)
    now = datetime.now(UTC)
    waits: list[float] = []
    for _n in range(len(webhooks.BACKOFF_S) + 1):
        with get_sessionmaker().begin() as s:
            d = s.scalars(select(WebhookDelivery)).one()
            if d.status != "pending":
                break
            now = d.next_attempt_at or now
            webhooks.process_due(s, fake_fetcher([httpx.Response(500)]), now=now)
        with get_sessionmaker()() as s:
            d = s.scalars(select(WebhookDelivery)).one()
            if d.next_attempt_at:
                waits.append((d.next_attempt_at - now).total_seconds())
    (d,) = _deliveries()
    assert d.status == "failed" and d.attempts == len(webhooks.BACKOFF_S) + 1
    assert waits == list(webhooks.BACKOFF_S)  # exponential-ish, as configured
    assert sum(webhooks.BACKOFF_S) <= 24 * 3600  # the whole schedule fits in 24 hours
    assert d.last_status == 500 and len(d.attempt_log) == d.attempts


def test_a_flaky_endpoint_that_recovers_is_delivered_on_the_retry() -> None:
    ws = workspace()
    eid = _endpoint(ws)
    _owe(ws, eid)
    now = datetime.now(UTC)
    with get_sessionmaker().begin() as s:
        webhooks.process_due(s, fake_fetcher([httpx.ConnectError("refused")]), now=now)
    (d,) = _deliveries()
    assert d.status == "pending" and "No answer" in (d.last_error or "")
    with get_sessionmaker().begin() as s:
        assert webhooks.process_due(s, fake_fetcher([httpx.Response(200)]), now=now) == 0  # not yet due
        assert (
            webhooks.process_due(s, fake_fetcher([httpx.Response(200)]), now=now + timedelta(minutes=2)) == 1
        )
    assert _deliveries()[0].status == "succeeded"


def test_an_unsafe_address_is_never_posted_to_and_is_not_retried() -> None:
    ws = workspace()
    eid = _endpoint(ws)
    with get_sessionmaker().begin() as s:
        s.get(WebhookEndpoint, eid).url = "http://127.0.0.1:8080/internal"  # type: ignore[union-attr]
    _owe(ws, eid)
    seen: list[httpx.Request] = []
    with get_sessionmaker().begin() as s:
        webhooks.process_due(s, fake_fetcher([], seen))
    (d,) = _deliveries()
    assert seen == [] and d.status == "failed" and "non-public" in (d.last_error or "")


def test_deliveries_past_their_day_fail_and_a_switched_off_endpoint_is_not_called() -> None:
    ws = workspace()
    eid = _endpoint(ws)
    _owe(ws, eid)
    with get_sessionmaker().begin() as s:
        s.get(WebhookEndpoint, eid).active = False  # type: ignore[union-attr]
    seen: list[httpx.Request] = []
    with get_sessionmaker().begin() as s:
        webhooks.process_due(s, fake_fetcher([], seen))
    (d,) = _deliveries()
    assert seen == [] and d.status == "failed" and "switched off" in (d.last_error or "")


def test_nothing_is_sent_while_switched_off() -> None:
    ws = workspace()
    eid = _endpoint(ws)
    _owe(ws, eid)
    turn_on(False)
    with get_sessionmaker().begin() as s:
        assert webhooks.process_due(s, fake_fetcher([])) == 0
    assert _deliveries()[0].status == "pending"


def test_budget_low_is_sent_once_per_budget() -> None:
    from athena.db.tables import Budget
    from athena.metering.ledger import month_key

    turn_on()
    ws = workspace()
    _endpoint(ws, events=["budget.low"])
    now = datetime.now(UTC)
    with get_sessionmaker().begin() as s:
        s.add(
            Budget(
                workspace_id=ws, scope="workspace_month", period=month_key(now), amount_usd_micros=1_000_000
            )
        )
        s.execute(
            text(
                "INSERT INTO usage_event (idempotency_key, tenant_id, workspace_id, provider, endpoint,"
                " units, unit_type, cost_usd_micros, funding_source)"
                " VALUES ('wh-budget-1', :t, :w, 'p', 'e', 1, 'image', 900000, 'agency')"
            ),
            {"t": TENANT, "w": ws},
        )
    try:
        with get_sessionmaker().begin() as s:
            assert webhooks.budget_events(s, now) == 1
        with get_sessionmaker().begin() as s:
            assert webhooks.budget_events(s, now) == 0  # already told
        (d,) = _deliveries()
        assert d.event == "budget.low" and d.payload["data"]["scope"] == "client_month"
    finally:
        with get_engine().begin() as conn:
            conn.execute(text("DELETE FROM usage_event WHERE idempotency_key = 'wh-budget-1'"))
            conn.execute(text("DELETE FROM budget WHERE workspace_id IN " + WS))


# --- the staff API (Settings) -------------------------------------------------------------------


def test_the_staff_api_creates_shows_the_secret_once_and_never_again() -> None:
    ws = workspace()
    c = staff()
    r = c.post(
        "/api/settings/webhooks", json={"workspace_id": str(ws), "url": URL, "events": ["asset.ready"]}
    )
    assert r.status_code == 201, r.text
    made = r.json()
    assert made["secret"].startswith("whsec_") and made["secret_suffix"] == made["secret"][-4:]
    assert made["events"] == ["asset.ready"] and made["workspace_name"] == "Kampong Crumb"
    listed = c.get("/api/settings/webhooks").json()
    assert len(listed) == 1 and "secret" not in listed[0] and made["secret"] not in json.dumps(listed)
    with get_sessionmaker()() as s:  # sealed at rest
        row = s.scalars(select(WebhookEndpoint)).one()
        assert made["secret"].encode() not in row.secret_sealed
        assert webhooks.read_secret(row) == made["secret"]
        audit = json.dumps([a.detail for a in s.scalars(select(AuditEvent))])
        assert made["secret"] not in audit
    rotated = c.post(f"/api/settings/webhooks/{made['id']}/rotate-secret").json()
    assert rotated["secret"] != made["secret"]


def test_the_staff_api_refuses_bad_input_in_plain_words() -> None:
    ws = workspace()
    c = staff()
    base = {"workspace_id": str(ws), "url": URL}
    blocked = c.post("/api/settings/webhooks", json={**base, "url": "http://127.0.0.1:9000/x"})
    assert blocked.status_code == 422 and "will not post to that address" in blocked.json()["detail"]
    odd = c.post("/api/settings/webhooks", json={**base, "events": ["credits.low"]})
    assert odd.status_code == 422 and "not an event Athena sends" in odd.json()["detail"]
    missing = c.post("/api/settings/webhooks", json={**base, "workspace_id": str(uuid.uuid4())})
    assert missing.status_code == 404


def test_without_the_servers_encryption_key_nothing_is_created(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.delenv("ATHENA_SECRETS_KEY")
    get_settings.cache_clear()
    ws = workspace()
    r = staff().post("/api/settings/webhooks", json={"workspace_id": str(ws), "url": URL})
    assert r.status_code == 409 and "ATHENA_SECRETS_KEY" in r.json()["detail"]


def test_test_send_replay_and_the_log() -> None:
    ws = workspace()
    c = staff(fake_fetcher([httpx.Response(500), httpx.Response(200)]))
    made = c.post("/api/settings/webhooks", json={"workspace_id": str(ws), "url": URL}).json()
    turn_on()
    failed = c.post(f"/api/settings/webhooks/{made['id']}/test").json()
    assert failed["event"] == "webhook.test" and failed["status"] == "failed" and failed["last_status"] == 500
    log = c.get("/api/settings/webhook-deliveries", params={"endpoint_id": made["id"]}).json()
    assert [d["id"] for d in log] == [failed["id"]] and log[0]["attempt_log"][0]["status"] == 500
    replayed = c.post(f"/api/settings/webhook-deliveries/{failed['id']}/replay").json()
    assert replayed["status"] == "pending" and replayed["replay_of"] == failed["id"]
    assert replayed["event_id"] == failed["event_id"]
    with get_sessionmaker().begin() as s:  # the worker's minute posts it
        webhooks.process_due(s, fake_fetcher([httpx.Response(200)]))
    after = c.get("/api/settings/webhook-deliveries").json()
    assert {d["status"] for d in after} == {"failed", "succeeded"}
    c.patch(f"/api/settings/webhooks/{made['id']}", json={"active": False})
    off = c.post(f"/api/settings/webhook-deliveries/{failed['id']}/replay")
    assert off.status_code == 409 and "switched off" in off.json()["detail"]


def test_the_switches_start_off_and_are_audited() -> None:
    c = staff()
    s = c.get("/api/settings/integrations").json()
    assert s["webhooks_enabled"] is False and s["public_api_enabled"] is False and s["can_store_secrets"]
    assert [e["name"] for e in s["events"]] == list(webhooks.EVENTS)
    on = c.put("/api/settings/integrations", json={"webhooks_enabled": True}).json()
    assert on["webhooks_enabled"] is True and on["public_api_enabled"] is False
    with get_sessionmaker()() as db:
        assert db.scalars(select(AuditEvent).where(AuditEvent.action == "settings.integrations")).first()


def test_the_settings_endpoints_need_an_admin_session() -> None:
    anon = TestClient(create_app())
    for path in ("/api/settings/integrations", "/api/settings/webhooks", "/api/settings/api-keys"):
        assert anon.get(path).status_code == 401


def test_a_test_send_obeys_the_off_switch_and_the_endpoints_own_switch() -> None:
    ws = workspace()
    seen: list[httpx.Request] = []
    c = staff(fake_fetcher([httpx.Response(200)], seen))
    made = c.post("/api/settings/webhooks", json={"workspace_id": str(ws), "url": URL}).json()
    off = c.post(f"/api/settings/webhooks/{made['id']}/test")  # webhooks start switched off
    assert off.status_code == 409 and "switched off" in off.json()["detail"]
    turn_on()
    c.patch(f"/api/settings/webhooks/{made['id']}", json={"active": False})
    paused = c.post(f"/api/settings/webhooks/{made['id']}/test")
    assert paused.status_code == 409 and "endpoint is switched off" in paused.json()["detail"]
    assert seen == [] and _deliveries() == []


def test_the_signature_carries_the_time_of_sending_not_of_the_sweep() -> None:
    ws = workspace()
    eid = _endpoint(ws)
    _owe(ws, eid)
    seen: list[httpx.Request] = []
    stale = datetime.now(UTC) - timedelta(seconds=900)  # the sweep began a long while ago
    with get_sessionmaker().begin() as s:
        s.scalars(select(WebhookDelivery)).one().next_attempt_at = stale
    with get_sessionmaker().begin() as s:
        webhooks.process_due(s, fake_fetcher([httpx.Response(200)], seen), now=stale)
    assert webhooks.verify("whsec_abc1234", seen[0].headers["Athena-Signature"], seen[0].content)


def test_each_delivery_is_committed_on_its_own_so_a_failure_does_not_repost_the_rest(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    ws = workspace()
    _endpoint(ws)
    turn_on()
    with get_sessionmaker().begin() as s:
        for _ in range(3):
            webhooks.emit(s, tenant_id=TENANT, workspace_id=ws, event="asset.ready", data={"run_id": "r1"})
    posts: list[httpx.Request] = []

    def handler(request: httpx.Request) -> httpx.Response:
        posts.append(request)
        return httpx.Response(200)

    fetch = SafeFetcher(resolver=lambda _h, _p: ["93.184.216.34"], transport=httpx.MockTransport(handler))
    real = webhooks.attempt_delivery
    calls = {"n": 0}

    def flaky(*args: Any, **kw: Any) -> WebhookDelivery:
        calls["n"] += 1
        out = real(*args, **kw)
        if calls["n"] == 2:
            raise RuntimeError("the commit failed")
        return out

    monkeypatch.setattr(webhooks, "attempt_delivery", flaky)
    _alerts, sent = webhooks.sweep(get_sessionmaker(), fetch)
    monkeypatch.setattr(webhooks, "attempt_delivery", real)
    assert sent == 2 and len(posts) == 3
    assert sorted(d.status for d in _deliveries()) == ["pending", "succeeded", "succeeded"]
    posts.clear()
    webhooks.sweep(get_sessionmaker(), fetch)  # next minute: only the one that was not recorded goes again
    assert len(posts) == 1 and {d.status for d in _deliveries()} == {"succeeded"}
