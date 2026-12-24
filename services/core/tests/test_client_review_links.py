"""The signed client review link (ADR-0042): off by default, signed, expiring and revocable, showing
only what the team cleared, recording client decisions with stage=client, and refusing in plain words."""

from __future__ import annotations

import uuid
from collections.abc import Iterator
from datetime import UTC, datetime, timedelta

import pytest
from fastapi.testclient import TestClient
from sqlalchemy import select, text

from athena import app_settings, client_links
from athena.api import routes_review
from athena.api.app import create_app
from athena.artifacts import NewArtifact, write_artifact
from athena.config import get_settings
from athena.db.engine import get_engine, get_sessionmaker
from athena.db.tables import (
    Artifact,
    AuditEvent,
    Campaign,
    ClientReviewLink,
    PipelineRun,
    StepRun,
    WorkItem,
    Workspace,
)
from athena.schemas.planning import Concept, FrameBrief, GateDecision, PlacementCopy, PostCopy
from athena.secrets.crypto import new_master_key
from tests.conftest import ADMIN, PASSWORD
from tests.test_row_level_security import _as, plain_role  # noqa: F401  (fixture)

TENANT = uuid.UUID(get_settings().tenant_id)
MARK = "link-test"


def _wipe() -> None:
    ws = f"(SELECT id FROM workspace WHERE created_by = '{MARK}')"
    runs = f"(SELECT id FROM pipeline_run WHERE workspace_id IN {ws})"
    arts = f"(SELECT artifact_id FROM artifact WHERE workspace_id IN {ws})"
    with get_engine().begin() as conn:
        for stmt in (
            "DELETE FROM client_review_link",
            f"DELETE FROM artifact_input WHERE artifact_id IN {arts}",
            f"DELETE FROM provenance WHERE artifact_id IN {arts}",
            f"DELETE FROM artifact WHERE workspace_id IN {ws}",
            f"DELETE FROM run_event WHERE run_id IN {runs}",
            f"DELETE FROM step_run WHERE run_id IN {runs}",
            f"DELETE FROM work_item WHERE run_id IN {runs}",
            f"DELETE FROM campaign WHERE workspace_id IN {ws}",
            f"DELETE FROM pipeline_run WHERE workspace_id IN {ws}",
            "DELETE FROM app_setting WHERE key = 'client_links.enabled'",
            "DELETE FROM audit_event",
            f"DELETE FROM workspace WHERE created_by = '{MARK}'",
        ):
            conn.execute(text(stmt))


@pytest.fixture(autouse=True)
def clean(monkeypatch: pytest.MonkeyPatch) -> Iterator[None]:
    monkeypatch.setenv("ATHENA_SECRETS_KEY", new_master_key())
    get_settings.cache_clear()
    client_links.reset_limits()
    _wipe()
    yield
    _wipe()
    get_settings.cache_clear()


@pytest.fixture
def named_accounts() -> None:
    """Every person has a named account (ADR-0080), so nothing holds client links back."""


def staff() -> TestClient:
    c = TestClient(create_app())
    assert c.post("/api/auth/login", json={"username": ADMIN, "password": PASSWORD}).status_code == 200
    return c


def public() -> TestClient:
    return TestClient(create_app())


def switch(on: bool = True) -> None:
    with get_sessionmaker().begin() as s:
        app_settings.save(s, client_links.ENABLED_KEY, on, "test")


def concept(cid: str, hook: str) -> dict[str, object]:
    return Concept(
        id=cid,
        slot_id=f"s-{cid}",
        date="2026-12-01",
        channel="instagram_feed",
        hook=hook,
        angle="Why",
        ratios=["4:5"],
        frames=[FrameBrief(headline=f"Headline {cid}", subline="Sub", visual_note="SECRET visual note")],
    ).model_dump(mode="json")


def seed(
    name: str = "Kampong Crumb", state: str = "awaiting_gate_2", review: str = "gate_2"
) -> dict[str, object]:
    """A run waiting at a gate with four posts: c1 approved, c2 rejected, c3 edited, c4 undecided."""
    with get_sessionmaker().begin() as s:
        ws = Workspace(tenant_id=TENANT, name=name, created_by=MARK, client_review=review)
        s.add(ws)
        s.flush()
        run = PipelineRun(tenant_id=TENANT, workspace_id=ws.id, kind="campaign", state=state)
        s.add(run)
        s.flush()
        camp = Campaign(
            workspace_id=ws.id, name="Lunar New Year", status="briefed", created_by=MARK, run_id=run.id
        )
        s.add(camp)
        s.flush()

        def put(kind: str, body: dict[str, object]) -> None:
            write_artifact(
                s, NewArtifact(kind=kind, body=body), tenant_id=TENANT, producer="import",
                workspace_id=ws.id, run_id=run.id,
            )  # fmt: skip

        for cid in ("c1", "c2", "c3", "c4"):
            put("Concept", concept(cid, f"Hook {cid}"))
            put(
                "PostCopy",
                PostCopy(
                    concept_id=cid, placements=[PlacementCopy(placement="feed", caption=f"Caption {cid}")]
                ).model_dump(mode="json"),
            )
        gate = 2 if state == "awaiting_gate_2" else 1
        ids = {"campaign": str(camp.id), "run": run.id, "ws": ws.id}
    # One transaction each, as in the app: decisions in a single transaction share a creation time, and
    # "the latest decision" would then depend on how Postgres happens to order the tie.
    for cid, action, comment in (
        ("c1", "approve", ""),
        ("c2", "reject", "INTERNAL: off brand"),
        ("c3", "approve", ""),
        ("c3", "edit", "INTERNAL: tweak"),
    ):
        d = GateDecision(gate=gate, concept_id=cid, action=action, comment=comment, by="Sam")  # type: ignore[arg-type]
        with get_sessionmaker().begin() as s:
            write_artifact(
                s,
                NewArtifact(kind="GateDecision", body=d.model_dump(mode="json")),
                tenant_id=TENANT,
                producer="import",
                workspace_id=ids["ws"],  # type: ignore[arg-type]
                run_id=ids["run"],  # type: ignore[arg-type]
            )
    return ids


def make_link(c: TestClient, campaign: object, **body: object) -> dict[str, object]:
    r = c.post(f"/api/campaigns/{campaign}/review-links", json={"label": "Mei Lin", "days": 7} | body)
    assert r.status_code == 201, r.text
    return r.json()  # type: ignore[no-any-return]


def token_of(link: dict[str, object]) -> str:
    return str(link["url"]).split("#t=")[1]


def head(link: dict[str, object]) -> dict[str, str]:
    return {"X-Review-Token": token_of(link)}


def decisions(run: object, stage: str | None = None) -> list[GateDecision]:
    with get_sessionmaker()() as s:
        rows = s.scalars(
            select(Artifact)
            .where(Artifact.run_id == run, Artifact.kind == "GateDecision")
            .order_by(Artifact.created_at)
        )
        out = [GateDecision.model_validate(a.body) for a in rows]
    return [d for d in out if stage is None or d.stage == stage]


# --- off by default (ADR-0045) -------------------------------------------------------------------------


def test_links_are_off_by_default_and_everything_refuses_in_words() -> None:
    made = seed()
    c = staff()
    st = c.get("/api/settings/client-links").json()
    assert st["enabled"] is False and st["usable"] is False and "switched off" in st["note"]
    r = c.post(f"/api/campaigns/{made['campaign']}/review-links", json={"label": "Mei"})
    assert r.status_code == 409 and "switched off" in r.json()["detail"]
    listed = c.get(f"/api/campaigns/{made['campaign']}/review-links").json()
    assert listed["can_create"] is False and "switched off" in listed["note"]
    r = public().get("/api/review/page", headers={"X-Review-Token": "anything"})
    assert r.status_code == 403 and "switched off" in r.json()["detail"]


def test_env_default_is_off_and_the_missing_signing_key_is_explained(
    monkeypatch: pytest.MonkeyPatch, named_accounts: None
) -> None:
    assert get_settings().client_links_enabled is False
    made = seed()
    c = staff()
    monkeypatch.delenv("ATHENA_SECRETS_KEY")
    get_settings.cache_clear()
    r = c.put("/api/settings/client-links", json={"enabled": True})
    assert r.status_code == 409 and "ATHENA_SECRETS_KEY" in r.json()["detail"]
    switch(True)
    r = c.post(f"/api/campaigns/{made['campaign']}/review-links", json={"label": "Mei"})
    assert r.status_code == 409 and "encryption key" in r.json()["detail"]
    assert public().get("/api/review/page", headers={"X-Review-Token": "x"}).status_code == 403


def test_an_admin_switches_it_on_and_off_and_it_is_audited(named_accounts: None) -> None:
    c = staff()
    r = c.put("/api/settings/client-links", json={"enabled": True})
    assert r.status_code == 200 and r.json()["usable"] is True
    assert c.put("/api/settings/client-links", json={"enabled": False}).json()["usable"] is False
    with get_sessionmaker()() as s:
        actions = list(
            s.scalars(select(AuditEvent.action).where(AuditEvent.action == "settings.client_links"))
        )
    assert len(actions) == 2


# --- what the link shows ---------------------------------------------------------------------------------


def test_the_link_shows_only_posts_the_team_approved(named_accounts: None) -> None:
    made = seed()
    switch()
    link = make_link(staff(), made["campaign"])
    assert link["gate"] == 2 and link["status"] == "active" and "/review/#t=" in str(link["url"])
    r = public().get("/api/review/page", headers=head(link))
    assert r.status_code == 200, r.text
    page = r.json()
    assert [i["id"] for i in page["items"]] == ["c1"]  # not c2 (rejected), c3 (edited after approval), c4
    assert (page["client_name"], page["campaign_name"], page["stage_title"]) == (
        "Kampong Crumb",
        "Lunar New Year",
        "Finished posts",
    )
    assert page["open"] is True and page["waiting"] == 1
    item = page["items"][0]
    assert item["copy"][0]["caption"] == "Caption c1" and item["frames"][0]["headline"] == "Headline c1"
    body = r.text
    for secret in (
        "INTERNAL",
        "SECRET visual note",
        "Hook c2",
        "Headline c4",
        "cost",
        "estimate",
        "reasons",
        "qa",
    ):
        assert secret not in body, secret
    assert r.headers["cache-control"] == "no-store" and r.headers["referrer-policy"] == "no-referrer"


def picture(made: dict[str, object], concept_id: str, ratio: str, state: str, sha: str) -> None:
    """A made picture of a post: its request, its work item, and a finished Asset with provenance."""
    from athena.schemas.production import PostRequest, TextLayers

    with get_sessionmaker().begin() as s:
        wi = WorkItem(run_id=made["run"], kind="post", state=state)  # type: ignore[arg-type]
        s.add(wi)
        s.flush()
        req = PostRequest(
            work_item_id=str(wi.id), source="plate", ratio=ratio, family="brand-panel",  # type: ignore[arg-type]
            text=TextLayers(headline="H"), concept_id=concept_id,
        )  # fmt: skip

        def put(kind: str, body: dict[str, object]) -> uuid.UUID:
            return write_artifact(
                s, NewArtifact(kind=kind, body=body), tenant_id=TENANT, producer="import",
                workspace_id=made["ws"], run_id=made["run"],  # type: ignore[arg-type]
            )  # fmt: skip

        put("PostRequest", req.model_dump(mode="json"))
        run_step = StepRun(
            run_id=made["run"],  # type: ignore[arg-type]
            work_item_id=wi.id,
            step="media.prepare",
            idempotency_key=uuid.uuid4().hex,
            status="succeeded",
        )
        s.add(run_step)
        s.flush()
        write_artifact(
            s,
            NewArtifact(
                kind="Asset",
                body={
                    "blob_sha256": sha,
                    "width": 1080,
                    "height": 1350,
                    "aspect_ratio": ratio,
                    "plate_source": "generated",
                    "plate_sha256": sha,
                    "template_family": "brand-panel",
                    "template_version": "1",
                    "layers": {},
                },
            ),
            tenant_id=TENANT,
            producer="import",
            workspace_id=made["ws"],  # type: ignore[arg-type]
            run_id=made["run"],  # type: ignore[arg-type]
            step="media.prepare",
            step_run_id=run_step.id,
        )


def test_gate_two_shows_the_finished_pictures_of_cleared_posts_only(named_accounts: None) -> None:
    made = seed()
    switch()
    picture(made, "c1", "4:5", "ready", "a" * 64)
    picture(made, "c1", "9:16", "needs_attention", "b" * 64)  # not finished: never shown
    picture(made, "c2", "4:5", "ready", "c" * 64)  # rejected internally: never shown
    link = make_link(staff(), made["campaign"])
    page = public().get("/api/review/page", headers=head(link)).json()
    [item] = page["items"]
    assert [(p["ratio"], p["url"].startswith("/api/blob?")) for p in item["pictures"]] == [("4:5", True)]
    assert "c" * 64 not in str(page) and "b" * 64 not in str(page)


def test_a_gate_one_link_works_the_same_way(named_accounts: None) -> None:
    made = seed(state="awaiting_gate_1", review="gate_1_and_2")
    switch()
    link = make_link(staff(), made["campaign"])
    assert link["gate"] == 1
    page = public().get("/api/review/page", headers=head(link)).json()
    assert [i["id"] for i in page["items"]] == ["c1"] and page["stage_title"] == "Concepts"


def test_no_link_when_the_client_does_not_review_the_gate(named_accounts: None) -> None:
    switch()
    c = staff()
    gate_one = seed(name="Gate One Co", state="awaiting_gate_1", review="gate_2")
    r = c.post(f"/api/campaigns/{gate_one['campaign']}/review-links", json={"label": "Mei"})
    assert r.status_code == 409 and "does not review Gate 1" in r.json()["detail"]
    none = seed(name="Trusting Co", review="none")
    r = c.post(f"/api/campaigns/{none['campaign']}/review-links", json={"label": "Mei"})
    assert r.status_code == 409 and "does not review Gate 2" in r.json()["detail"]
    idle = seed(name="Idle Co", state="producing")
    r = c.post(f"/api/campaigns/{idle['campaign']}/review-links", json={"label": "Mei"})
    assert r.status_code == 409 and "Gate 1 or Gate 2" in r.json()["detail"]


# --- decisions ---------------------------------------------------------------------------------------------


def test_approving_records_a_client_stage_decision_through_the_link(named_accounts: None) -> None:
    made = seed()
    switch()
    link = make_link(staff(), made["campaign"], label="Mei Lin")
    r = public().post(
        "/api/review/items/c1/decision", headers=head(link), json={"action": "approve", "comment": "Love it"}
    )
    assert r.status_code == 200, r.text
    item = r.json()["items"][0]
    assert item["decision"] == "approve" and item["comment"] == "Love it" and r.json()["waiting"] == 0
    [d] = decisions(made["run"], "client")
    assert (d.stage, d.channel, d.action, d.gate, d.concept_id) == ("client", "link", "approve", 2, "c1")
    assert "Mei Lin" in d.by and d.quote == "Love it"
    assert not d.by.startswith("auto")
    with get_sessionmaker()() as s:
        producer = s.scalars(select(Artifact.producer).order_by(Artifact.created_at.desc())).first()
        assert producer is not None and producer.startswith("client-link:")
    from athena.steps.export import cleared

    with get_sessionmaker()() as s:
        rows = list(
            s.scalars(
                select(Artifact)
                .where(Artifact.run_id == made["run"], Artifact.kind == "GateDecision")
                .order_by(Artifact.created_at)
            )
        )
        assert cleared(rows, 2, "gate_2") == {"c1"}  # approved internally and by the client


def test_a_rejection_needs_a_reason_and_goes_back_to_the_team_with_it(named_accounts: None) -> None:
    made = seed()
    switch()
    link = make_link(staff(), made["campaign"])
    p = public()
    r = p.post("/api/review/items/c1/decision", headers=head(link), json={"action": "reject"})
    assert r.status_code == 422 and "what should change" in r.json()["detail"]
    r = p.post(
        "/api/review/items/c1/decision",
        headers=head(link),
        json={"action": "reject", "comment": "Wrong tarts"},
    )
    assert r.status_code == 200
    assert r.json()["items"] == []  # back with the team: no longer on the link
    [client_side] = decisions(made["run"], "client")
    assert (client_side.action, client_side.comment) == ("reject", "Wrong tarts")
    internal = [d for d in decisions(made["run"], "internal") if d.concept_id == "c1"]
    assert internal[-1].action == "request_changes" and "Wrong tarts" in internal[-1].comment
    # The campaign view the team sees reflects it: the internal stage holds the post again.
    from athena.steps.export import latest_decisions

    with get_sessionmaker()() as s:
        rows = list(
            s.scalars(
                select(Artifact)
                .where(Artifact.run_id == made["run"], Artifact.kind == "GateDecision")
                .order_by(Artifact.created_at)
            )
        )
        assert latest_decisions(rows, 2)["c1"].action == "request_changes"
    # Once the team approves it again it is back on the link, undecided.
    with get_sessionmaker().begin() as s:
        again = GateDecision(gate=2, concept_id="c1", action="approve", by="Sam")
        write_artifact(
            s,
            NewArtifact(kind="GateDecision", body=again.model_dump(mode="json")),
            tenant_id=TENANT,
            producer="staff:Sam",
            workspace_id=made["ws"],  # type: ignore[arg-type]
            run_id=made["run"],  # type: ignore[arg-type]
        )
    page = p.get("/api/review/page", headers=head(link)).json()
    assert [(i["id"], i["decision"]) for i in page["items"]] == [("c1", None)]


def test_posts_not_on_the_link_cannot_be_decided_and_are_not_confirmed(named_accounts: None) -> None:
    made = seed()
    switch()
    link = make_link(staff(), made["campaign"])
    p = public()
    answers = {
        cid: p.post(f"/api/review/items/{cid}/decision", headers=head(link), json={"action": "approve"})
        for cid in ("c2", "c3", "c4", "nope")
    }
    assert {r.status_code for r in answers.values()} == {404}
    assert len({r.text for r in answers.values()}) == 1  # rejected, edited, undecided, unknown: one answer
    assert decisions(made["run"], "client") == []


def test_auto_actors_never_write_the_client_stage() -> None:
    """ADR-0042: the client stage is never automatic; only the link route writes it (as a client)."""
    import inspect

    from athena import automode

    source = inspect.getsource(automode)
    assert (
        'stage="client"' not in source
        and "stage='client'" not in source
        and '"stage": "client"' not in source
    )


# --- signing, expiry, revoking -----------------------------------------------------------------------------


def test_forged_altered_and_foreign_tokens_get_one_plain_404(named_accounts: None) -> None:
    made = seed()
    switch()
    link = make_link(staff(), made["campaign"])
    tok = token_of(link)
    link_id, expires, sig = tok.split(".")
    bad = [
        "",
        "garbage",
        f"{link_id}.{expires}.{'A' * len(sig)}",
        f"{link_id}.{int(expires) + 86400 * 365}.{sig}",  # a longer life than it was signed for
        f"{uuid.uuid4().hex}.{expires}.{sig}",  # another link's id
        f"{link_id}.{expires}",
        tok + "x",
    ]
    # Non-ASCII signature (sent as latin-1 bytes, as a browser could): the same 404, never a 500.
    odd = [f"{link_id}.{expires}.\u00e9", f"{link_id}.{expires}.{sig[:-1]}\u00e9"]
    p = public()
    texts = set()
    for t in [*bad, *odd]:
        h = {"X-Review-Token": t.encode("latin-1") if t in odd else t}
        r = p.get("/api/review/page", headers=h)  # type: ignore[arg-type]
        assert r.status_code == 404, t
        texts.add(r.text)
    assert len(texts) == 1 and client_links.BAD_LINK in texts.pop()
    # A token signed under another server key is no good either.
    other = client_links.token_for(_row(link["id"]))
    import os

    os.environ["ATHENA_SECRETS_KEY"] = new_master_key()
    get_settings.cache_clear()
    assert p.get("/api/review/page", headers={"X-Review-Token": other}).status_code == 404


def _row(link_id: object) -> ClientReviewLink:
    with get_sessionmaker()() as s:
        row = s.get(ClientReviewLink, uuid.UUID(str(link_id)))
        assert row is not None
        return row


def test_an_expired_link_is_refused_in_words(named_accounts: None) -> None:
    made = seed()
    switch()
    link = make_link(staff(), made["campaign"])
    with get_sessionmaker().begin() as s:
        row = s.get(ClientReviewLink, uuid.UUID(str(link["id"])))
        assert row is not None
        row.expires_at = datetime.now(UTC) - timedelta(minutes=1)
    r = public().get("/api/review/page", headers=head(link))
    assert r.status_code == 410 and "expired" in r.json()["detail"]
    assert (
        public()
        .post("/api/review/items/c1/decision", headers=head(link), json={"action": "approve"})
        .status_code
        == 410
    )
    listed = staff().get(f"/api/campaigns/{made['campaign']}/review-links").json()
    assert listed["links"][0]["status"] == "expired" and listed["links"][0]["url"] is None


def test_a_link_signed_for_a_past_time_is_refused_even_if_its_row_says_otherwise(
    named_accounts: None,
) -> None:
    made = seed()
    switch()
    with get_sessionmaker().begin() as s:
        camp = s.get(Campaign, uuid.UUID(str(made["campaign"])))
        ws = s.get(Workspace, made["ws"])  # type: ignore[arg-type]
        run = s.get(PipelineRun, made["run"])  # type: ignore[arg-type]
        assert camp and ws and run
        row = client_links.create_link(s, camp, ws, run, 2, label="Old", email=None, days=1, created_by="t")
        past = int(datetime.now(UTC).timestamp()) - 10
        sig = client_links._signature(TENANT, row.id, past)  # pyright: ignore[reportPrivateUsage]
        tok = f"{row.id.hex}.{past}.{sig}"
    r = public().get("/api/review/page", headers={"X-Review-Token": tok})
    assert r.status_code == 410 and "expired" in r.json()["detail"]


def test_revoking_stops_the_link_at_once_and_shows_in_the_status(named_accounts: None) -> None:
    made = seed()
    switch()
    c = staff()
    link = make_link(c, made["campaign"])
    p = public()
    assert p.get("/api/review/page", headers=head(link)).status_code == 200
    r = c.post(f"/api/review-links/{link['id']}/revoke")
    assert r.status_code == 200 and r.json()["status"] == "revoked" and r.json()["url"] is None
    gone = p.get("/api/review/page", headers=head(link))
    assert gone.status_code == 410 and "switched this review link off" in gone.json()["detail"]
    assert (
        p.post("/api/review/items/c1/decision", headers=head(link), json={"action": "approve"}).status_code
        == 410
    )
    assert decisions(made["run"], "client") == []
    assert c.post("/api/review-links/not-a-uuid/revoke").status_code == 404
    with get_sessionmaker()() as s:
        assert s.scalars(select(AuditEvent.action).where(AuditEvent.action.like("review_link.%"))).all()


def test_the_status_counts_views_and_decisions_and_the_link_can_be_copied_again(named_accounts: None) -> None:
    made = seed()
    switch()
    c = staff()
    link = make_link(c, made["campaign"])
    p = public()
    p.get("/api/review/page", headers=head(link))
    p.post("/api/review/items/c1/decision", headers=head(link), json={"action": "approve"})
    [row] = c.get(f"/api/campaigns/{made['campaign']}/review-links").json()["links"]
    assert (row["views"], row["items"], row["decided"], row["status"]) == (1, 1, 1, "active")
    assert row["url"] == link["url"]  # rebuilt from the row: the same address to copy again
    assert row["last_viewed_at"] is not None and row["created_by"].startswith(ADMIN)


def test_a_link_closes_when_the_campaign_moves_on(named_accounts: None) -> None:
    made = seed()
    switch()
    c = staff()
    link = make_link(c, made["campaign"])
    with get_sessionmaker().begin() as s:
        run = s.get(PipelineRun, made["run"])
        assert run is not None
        run.state = "producing"
    p = public()
    page = p.get("/api/review/page", headers=head(link)).json()
    assert page["open"] is False
    r = p.post("/api/review/items/c1/decision", headers=head(link), json={"action": "approve"})
    assert r.status_code == 409 and "closed" in r.json()["detail"]
    assert c.get(f"/api/campaigns/{made['campaign']}/review-links").json()["links"][0]["status"] == "closed"


def test_a_decision_on_a_deleted_campaign_is_gone_and_writes_nothing(named_accounts: None) -> None:
    made = seed()
    switch()
    link = make_link(staff(), made["campaign"])
    with get_sessionmaker().begin() as s:
        camp = s.get(Campaign, uuid.UUID(str(made["campaign"])))
        assert camp is not None
        camp.deleted_at = datetime.now(UTC)
    p = public()
    assert p.get("/api/review/page", headers=head(link)).status_code == 410
    for action in ("reject", "approve"):
        r = p.post(
            "/api/review/items/c1/decision", headers=head(link), json={"action": action, "comment": "no"}
        )
        assert r.status_code == 410, r.text
    assert decisions(made["run"], "client") == []
    assert [d for d in decisions(made["run"]) if d.concept_id == "c1" and d.stage == "client"] == []


def test_listing_links_survives_a_deleted_campaign(named_accounts: None) -> None:
    made = seed()
    switch()
    c = staff()
    make_link(c, made["campaign"])
    with get_sessionmaker().begin() as s:
        camp = s.get(Campaign, uuid.UUID(str(made["campaign"])))
        assert camp is not None
        camp.deleted_at = datetime.now(UTC)
        link = s.scalars(select(ClientReviewLink)).one()
        # The staff listing builds each row from the link itself: it must not raise.
        out = client_links.link_out(s, link)
        assert out.status == "closed" and out.items == 0 and out.url is None
        assert client_links.active_count(s, link.run_id) == 0


def test_a_link_never_reaches_another_clients_run(named_accounts: None) -> None:
    a = seed("Client A")
    b = seed("Client B")
    switch()
    link_a = make_link(staff(), a["campaign"])
    p = public()
    r = p.post(
        "/api/review/items/c1/decision", headers=head(link_a), json={"action": "approve", "comment": "A only"}
    )
    assert r.status_code == 200
    assert len(decisions(a["run"], "client")) == 1 and decisions(b["run"], "client") == []
    page = p.get("/api/review/page", headers=head(link_a)).json()
    assert page["client_name"] == "Client A" and "Client B" not in str(page)


# --- limits ------------------------------------------------------------------------------------------------


def test_public_requests_are_rate_limited_per_address_and_per_bad_guess(
    monkeypatch: pytest.MonkeyPatch, named_accounts: None
) -> None:
    made = seed()
    switch()
    link = make_link(staff(), made["campaign"])
    monkeypatch.setattr(routes_review, "BAD_LIMIT", 3)
    p = public()
    codes = [p.get("/api/review/page", headers={"X-Review-Token": "guess"}).status_code for _ in range(5)]
    assert codes == [404, 404, 404, 429, 429]
    limited = p.get("/api/review/page", headers={"X-Review-Token": "guess"})
    assert int(limited.headers["retry-after"]) >= 1 and "Wait a minute" in limited.json()["detail"]
    client_links.reset_limits()
    monkeypatch.setattr(routes_review, "IP_LIMIT", 2)
    codes = [p.get("/api/review/page", headers=head(link)).status_code for _ in range(4)]
    assert codes == [200, 200, 429, 429]


def test_a_spoofed_forwarded_for_entry_does_not_get_a_fresh_bucket(
    monkeypatch: pytest.MonkeyPatch, named_accounts: None
) -> None:
    switch()
    monkeypatch.setattr(routes_review, "BAD_LIMIT", 3)
    p = public()
    # The proxy appends the real address last; whatever the caller put before it is ignored.
    codes = [
        p.get(
            "/api/review/page",
            headers={"X-Review-Token": "guess", "X-Forwarded-For": f"198.51.100.{i}, 203.0.113.9"},
        ).status_code
        for i in range(5)
    ]
    assert codes == [404, 404, 404, 429, 429]
    other = p.get("/api/review/page", headers={"X-Review-Token": "guess", "X-Forwarded-For": "203.0.113.10"})
    assert other.status_code == 404  # a different real address has its own bucket


def test_hit_counts_a_sliding_minute() -> None:
    t0 = datetime(2026, 11, 9, 8, 0, 30, tzinfo=UTC)
    at = [t0, t0 + timedelta(seconds=1)]
    assert [client_links.hit("t", 2, now=t) for t in at] == [0, 0]
    assert client_links.hit("t", 2, now=t0 + timedelta(seconds=2)) == 59  # until the first ages out
    assert client_links.hit("t", 2, now=t0 + timedelta(seconds=61.5)) == 0  # the first hit has aged out


# --- the organisation boundary ---------------------------------------------------------------


def test_links_follow_row_level_security(named_accounts: None, plain_role: str) -> None:  # noqa: F811
    made = seed()
    switch()
    link = make_link(staff(), made["campaign"])
    find = "SELECT id FROM client_review_link WHERE id = :id"
    assert _as(plain_role, str(TENANT), find, id=link["id"]) == [uuid.UUID(str(link["id"]))]
    assert _as(plain_role, str(uuid.uuid4()), find, id=link["id"]) == []  # another organisation
    assert _as(plain_role, None, find, id=link["id"]) == []  # no tenant setting: nothing


def test_staff_routes_need_the_signed_in_account(named_accounts: None) -> None:
    made = seed()
    switch()
    p = public()
    assert p.get(f"/api/campaigns/{made['campaign']}/review-links").status_code == 401
    assert p.post(f"/api/campaigns/{made['campaign']}/review-links", json={"label": "x"}).status_code == 401
    assert p.post(f"/api/review-links/{uuid.uuid4()}/revoke").status_code == 401
    assert p.get("/api/settings/client-links").status_code == 401
