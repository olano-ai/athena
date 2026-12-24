"""Table definitions (ADR-0002, ADR-0005, ADR-0020, ADR-0044, ADR-0045).

Artifacts and their provenance are insert-only; a database trigger rejects updates.
Mutable state (artifact status, run and work item states) lives in separate tables.
"""

import uuid
from datetime import datetime
from typing import Any

from sqlalchemy import (
    BigInteger,
    Boolean,
    DateTime,
    ForeignKey,
    Index,
    Integer,
    LargeBinary,
    String,
    Text,
    UniqueConstraint,
    func,
    text,
)
from sqlalchemy.dialects.postgresql import JSONB, UUID
from sqlalchemy.orm import DeclarativeBase, Mapped, mapped_column


class Base(DeclarativeBase):
    pass


def _uuid() -> Mapped[uuid.UUID]:
    return mapped_column(UUID(as_uuid=True), primary_key=True, default=uuid.uuid4)


def _now() -> Mapped[datetime]:
    return mapped_column(DateTime(timezone=True), server_default=func.now(), nullable=False)


# --- people and sessions (ADR-0080) ---------------------------------------------------------


class AppUser(Base):
    __tablename__ = "app_user"
    id: Mapped[uuid.UUID] = _uuid()
    username: Mapped[str] = mapped_column(String(80), unique=True, nullable=False)
    display_name: Mapped[str] = mapped_column(String(120), nullable=False)
    role: Mapped[str] = mapped_column(String(20), nullable=False)  # admin | approver | producer
    is_active: Mapped[bool] = mapped_column(Boolean, nullable=False, default=True)
    # argon2id hash of the person's own password (ADR-0080); None until they set one from an invite
    # link, or for someone who only signs in with Google.
    password_hash: Mapped[str | None] = mapped_column(Text)
    created_at: Mapped[datetime] = _now()


class AccountLink(Base):
    """ADR-0080: a one-time link that lets a person set their password (an invite or a reset).
    Only the SHA-256 of the token is stored; the link itself is shown once, to the admin."""

    __tablename__ = "account_link"
    token_hash: Mapped[str] = mapped_column(String(64), primary_key=True)
    user_id: Mapped[uuid.UUID] = mapped_column(
        ForeignKey("app_user.id", ondelete="CASCADE"), nullable=False, index=True
    )
    purpose: Mapped[str] = mapped_column(String(10), nullable=False)  # invite | reset
    created_by: Mapped[str] = mapped_column(String(200), nullable=False)
    created_at: Mapped[datetime] = _now()
    expires_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), nullable=False)
    used_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))


class StaffAssignment(Base):
    """ADR-0032: which clients a non-admin member of staff works on. Admins see every client."""

    __tablename__ = "staff_assignment"
    user_id: Mapped[uuid.UUID] = mapped_column(
        ForeignKey("app_user.id", ondelete="CASCADE"), primary_key=True
    )
    workspace_id: Mapped[uuid.UUID] = mapped_column(
        ForeignKey("workspace.id", ondelete="CASCADE"), primary_key=True
    )
    created_by: Mapped[str] = mapped_column(String(120), nullable=False)
    created_at: Mapped[datetime] = _now()


class ChannelConnection(Base):
    """ADR-0043: a client's Facebook Page and Instagram account for publishing. Token sealed (ADR-0028)."""

    __tablename__ = "channel_connection"
    workspace_id: Mapped[uuid.UUID] = mapped_column(
        ForeignKey("workspace.id", ondelete="CASCADE"), primary_key=True
    )
    provider: Mapped[str] = mapped_column(String(20), primary_key=True)
    page_id: Mapped[str] = mapped_column(String(40), nullable=False)
    ig_user_id: Mapped[str | None] = mapped_column(String(40))
    label: Mapped[str] = mapped_column(String(200), nullable=False)
    token_sealed: Mapped[bytes] = mapped_column(LargeBinary, nullable=False)
    token_suffix: Mapped[str] = mapped_column(String(4), nullable=False)
    created_by: Mapped[str] = mapped_column(String(120), nullable=False)
    created_at: Mapped[datetime] = _now()
    checked_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))


class UserConnection(Base):
    """ADR-0074: one person's own account at a provider (Higgsfield through MCP), connected by OAuth.

    While ``status`` is pending, ``state`` and the PKCE verifier wait for the callback. Tokens are
    sealed (ADR-0028), never logged, never returned and never put in a model's context.
    """

    __tablename__ = "user_connection"
    user_id: Mapped[uuid.UUID] = mapped_column(
        ForeignKey("app_user.id", ondelete="CASCADE"), primary_key=True
    )
    provider: Mapped[str] = mapped_column(String(30), primary_key=True)
    status: Mapped[str] = mapped_column(String(12), nullable=False)  # pending | connected
    state: Mapped[str | None] = mapped_column(String(80), index=True)
    verifier_sealed: Mapped[bytes | None] = mapped_column(LargeBinary)
    client_id: Mapped[str] = mapped_column(String(300), nullable=False)
    token_endpoint: Mapped[str] = mapped_column(String(500), nullable=False)
    access_sealed: Mapped[bytes | None] = mapped_column(LargeBinary)
    refresh_sealed: Mapped[bytes | None] = mapped_column(LargeBinary)
    expires_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    account_label: Mapped[str | None] = mapped_column(String(200))
    created_at: Mapped[datetime] = _now()
    updated_at: Mapped[datetime] = _now()


class StaffSession(Base):
    __tablename__ = "staff_session"
    token_hash: Mapped[str] = mapped_column(String(64), primary_key=True)  # sha256 of the cookie value
    user_id: Mapped[uuid.UUID] = mapped_column(ForeignKey("app_user.id"), nullable=False)
    actor_note: Mapped[str | None] = mapped_column(String(80))  # the person's first name, for audit rows
    created_at: Mapped[datetime] = _now()
    last_seen_at: Mapped[datetime] = _now()
    expires_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), nullable=False)


class LoginAttempt(Base):
    __tablename__ = "login_attempt"
    id: Mapped[int] = mapped_column(BigInteger, primary_key=True, autoincrement=True)
    username: Mapped[str] = mapped_column(String(80), nullable=False)
    client_ip: Mapped[str] = mapped_column(String(64), nullable=False)
    succeeded: Mapped[bool] = mapped_column(Boolean, nullable=False)
    at: Mapped[datetime] = _now()


# --- clients (ADR-0032: one organisation, a workspace per client) ---------------------------


class Workspace(Base):
    """A client of the agency (ADR-0032). Its brand library and campaigns hang off it."""

    __tablename__ = "workspace"
    id: Mapped[uuid.UUID] = _uuid()
    tenant_id: Mapped[uuid.UUID] = mapped_column(UUID(as_uuid=True), nullable=False)
    name: Mapped[str] = mapped_column(String(200), nullable=False)
    website_url: Mapped[str | None] = mapped_column(String(500))
    instagram: Mapped[str | None] = mapped_column(String(200))
    facebook: Mapped[str | None] = mapped_column(String(200))
    notes: Mapped[str | None] = mapped_column(Text)
    # Revision rounds (ADR-0054): included per campaign, and the default outcome beyond them.
    round_allowance: Mapped[int] = mapped_column(Integer, nullable=False, default=2, server_default=text("2"))
    round_outcome: Mapped[str] = mapped_column(
        String(20), nullable=False, default="billable", server_default=text("'billable'")
    )
    archived: Mapped[bool] = mapped_column(
        Boolean, nullable=False, default=False, server_default=text("false")
    )
    # Which gates the client reviews after the internal stage (ADR-0042): none | gate_2 | gate_1_and_2.
    client_review: Mapped[str] = mapped_column(
        String(20), nullable=False, default="gate_2", server_default=text("'gate_2'")
    )
    # Auto mode (ADR-0034): off by default; it clears the internal stage only, within budgets.
    auto_gate1: Mapped[bool] = mapped_column(
        Boolean, nullable=False, default=False, server_default=text("false")
    )
    auto_gate1_hours: Mapped[int] = mapped_column(
        Integer, nullable=False, default=24, server_default=text("24")
    )
    auto_gate2: Mapped[bool] = mapped_column(
        Boolean, nullable=False, default=False, server_default=text("false")
    )
    auto_regenerate: Mapped[bool] = mapped_column(
        Boolean, nullable=False, default=False, server_default=text("false")
    )
    # ADR-0041: languages besides English this client's posts usually go out in (zh, ms, ta).
    languages: Mapped[list[str]] = mapped_column(
        JSONB, nullable=False, default=list, server_default=text("'[]'::jsonb")
    )
    # ADR-0072: every other place the client lives online: [{platform, url, label, note}].
    links: Mapped[list[dict[str, str]]] = mapped_column(
        JSONB, nullable=False, default=list, server_default=text("'[]'::jsonb")
    )
    # ADR-0042: who holds each review stage: {"internal": [user ids], "client": [user ids]}.
    stage_assignees: Mapped[dict[str, list[str]]] = mapped_column(
        JSONB, nullable=False, default=dict, server_default=text("'{}'::jsonb")
    )
    created_by: Mapped[str | None] = mapped_column(String(120))
    created_at: Mapped[datetime] = _now()


# --- artifacts, lineage, blobs, provenance (ADR-0005) ---------------------------------------


class Artifact(Base):
    __tablename__ = "artifact"
    __table_args__ = (UniqueConstraint("lineage_id", "version"),)
    artifact_id: Mapped[uuid.UUID] = _uuid()
    tenant_id: Mapped[uuid.UUID] = mapped_column(UUID(as_uuid=True), nullable=False)
    workspace_id: Mapped[uuid.UUID | None] = mapped_column(ForeignKey("workspace.id"))
    run_id: Mapped[uuid.UUID | None] = mapped_column(ForeignKey("pipeline_run.id"))
    kind: Mapped[str] = mapped_column(String(60), nullable=False)
    schema_version: Mapped[int] = mapped_column(Integer, nullable=False)
    lineage_id: Mapped[uuid.UUID] = mapped_column(UUID(as_uuid=True), nullable=False)
    version: Mapped[int] = mapped_column(Integer, nullable=False)
    body: Mapped[dict[str, Any]] = mapped_column(JSONB, nullable=False)
    content_hash: Mapped[bytes] = mapped_column(LargeBinary, nullable=False)
    producer: Mapped[str] = mapped_column(String(120), nullable=False)  # step:<name> | human:<id> | import
    created_at: Mapped[datetime] = _now()


class ArtifactInput(Base):
    __tablename__ = "artifact_input"
    artifact_id: Mapped[uuid.UUID] = mapped_column(ForeignKey("artifact.artifact_id"), primary_key=True)
    input_artifact_id: Mapped[uuid.UUID] = mapped_column(ForeignKey("artifact.artifact_id"), primary_key=True)
    role: Mapped[str] = mapped_column(String(60), nullable=False)


class Blob(Base):
    __tablename__ = "blob"
    sha256: Mapped[bytes] = mapped_column(LargeBinary, primary_key=True)
    tenant_id: Mapped[uuid.UUID] = mapped_column(UUID(as_uuid=True), nullable=False)
    mime: Mapped[str] = mapped_column(String(120), nullable=False)
    bytes: Mapped[int] = mapped_column(BigInteger, nullable=False)
    width: Mapped[int | None] = mapped_column(Integer)
    height: Mapped[int | None] = mapped_column(Integer)
    duration_ms: Mapped[int | None] = mapped_column(Integer)
    storage_uri: Mapped[str] = mapped_column(Text, nullable=False)
    created_at: Mapped[datetime] = _now()


class ArtifactBlob(Base):
    __tablename__ = "artifact_blob"
    artifact_id: Mapped[uuid.UUID] = mapped_column(ForeignKey("artifact.artifact_id"), primary_key=True)
    role: Mapped[str] = mapped_column(String(60), primary_key=True)
    blob_sha256: Mapped[bytes] = mapped_column(ForeignKey("blob.sha256"), nullable=False)


class Provenance(Base):
    __tablename__ = "provenance"
    artifact_id: Mapped[uuid.UUID] = mapped_column(ForeignKey("artifact.artifact_id"), primary_key=True)
    step: Mapped[str | None] = mapped_column(String(80))
    step_run_id: Mapped[uuid.UUID | None] = mapped_column(ForeignKey("step_run.id"))
    prompt_name: Mapped[str | None] = mapped_column(String(120))
    prompt_version: Mapped[str | None] = mapped_column(String(40))
    model_provider: Mapped[str | None] = mapped_column(String(60))
    model_id: Mapped[str | None] = mapped_column(String(120))
    model_params: Mapped[dict[str, Any] | None] = mapped_column(JSONB)
    renderer: Mapped[str | None] = mapped_column(String(80))
    renderer_version: Mapped[str | None] = mapped_column(String(40))
    cost_usd_micros: Mapped[int] = mapped_column(BigInteger, nullable=False, default=0)
    input_tokens: Mapped[int | None] = mapped_column(Integer)
    output_tokens: Mapped[int | None] = mapped_column(Integer)
    duration_ms: Mapped[int | None] = mapped_column(Integer)
    attempt: Mapped[int] = mapped_column(Integer, nullable=False, default=0)
    tool_calls: Mapped[dict[str, Any] | None] = mapped_column(JSONB)
    seed: Mapped[int | None] = mapped_column(BigInteger)
    extra: Mapped[dict[str, Any] | None] = mapped_column(JSONB)


class AssetExternalRef(Base):
    """ADR-0026, reserved: which ad-platform creative an asset became, for joining performance later."""

    __tablename__ = "asset_external_ref"
    __table_args__ = (UniqueConstraint("platform", "external_id", name="uq_asset_external_ref"),)
    id: Mapped[int] = mapped_column(BigInteger, primary_key=True, autoincrement=True)
    artifact_id: Mapped[uuid.UUID] = mapped_column(ForeignKey("artifact.artifact_id"), nullable=False)
    platform: Mapped[str] = mapped_column(String(40), nullable=False)
    external_id: Mapped[str] = mapped_column(String(200), nullable=False)
    created_at: Mapped[datetime] = _now()


class ArtifactStatus(Base):
    __tablename__ = "artifact_status"
    id: Mapped[int] = mapped_column(BigInteger, primary_key=True, autoincrement=True)
    artifact_id: Mapped[uuid.UUID] = mapped_column(ForeignKey("artifact.artifact_id"), nullable=False)
    status: Mapped[str] = mapped_column(String(40), nullable=False)  # stale | superseded | deleted ...
    reason: Mapped[str | None] = mapped_column(Text)
    at: Mapped[datetime] = _now()
    by: Mapped[str] = mapped_column(String(120), nullable=False)


# --- orchestration state (ADR-0002) ----------------------------------------------------------


class PipelineRun(Base):
    __tablename__ = "pipeline_run"
    id: Mapped[uuid.UUID] = _uuid()
    tenant_id: Mapped[uuid.UUID] = mapped_column(UUID(as_uuid=True), nullable=False)
    workspace_id: Mapped[uuid.UUID | None] = mapped_column(ForeignKey("workspace.id"))
    kind: Mapped[str] = mapped_column(String(60), nullable=False)
    state: Mapped[str] = mapped_column(String(60), nullable=False)
    created_at: Mapped[datetime] = _now()
    updated_at: Mapped[datetime] = _now()


class WorkItem(Base):
    __tablename__ = "work_item"
    __table_args__ = (Index("ix_work_item_run_id_state", "run_id", "state"),)
    id: Mapped[uuid.UUID] = _uuid()
    run_id: Mapped[uuid.UUID] = mapped_column(ForeignKey("pipeline_run.id"), nullable=False)
    kind: Mapped[str] = mapped_column(String(60), nullable=False)
    state: Mapped[str] = mapped_column(String(60), nullable=False)
    attempt: Mapped[int] = mapped_column(Integer, nullable=False, default=0)
    created_at: Mapped[datetime] = _now()
    updated_at: Mapped[datetime] = _now()


class StepRun(Base):
    __tablename__ = "step_run"
    __table_args__ = (
        Index("ix_step_run_status_heartbeat", "status", "heartbeat_at"),
        Index("ix_step_run_run_id", "run_id"),
    )
    id: Mapped[uuid.UUID] = _uuid()
    run_id: Mapped[uuid.UUID] = mapped_column(ForeignKey("pipeline_run.id"), nullable=False)
    work_item_id: Mapped[uuid.UUID | None] = mapped_column(ForeignKey("work_item.id"))
    step: Mapped[str] = mapped_column(String(80), nullable=False)
    idempotency_key: Mapped[str] = mapped_column(String(64), unique=True, nullable=False)
    status: Mapped[str] = mapped_column(
        String(30), nullable=False
    )  # queued|running|succeeded|failed|cancelled|awaiting_callback
    attempt: Mapped[int] = mapped_column(Integer, nullable=False, default=0)
    timeout_s: Mapped[int] = mapped_column(Integer, nullable=False, default=600)
    queued_at: Mapped[datetime] = _now()
    started_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    heartbeat_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    claimed_by: Mapped[str | None] = mapped_column(String(120))  # host:pid of the worker
    provider_job_id: Mapped[str | None] = mapped_column(String(200))
    error: Mapped[dict[str, Any] | None] = mapped_column(JSONB)
    # How far a running step has got, for the screen: {done, total, note, items} (StepContext.tally).
    progress: Mapped[dict[str, Any] | None] = mapped_column(JSONB)
    created_at: Mapped[datetime] = _now()
    finished_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))


class RunEvent(Base):
    __tablename__ = "run_event"
    __table_args__ = (Index("ix_run_event_run_id", "run_id", "id"),)
    id: Mapped[int] = mapped_column(BigInteger, primary_key=True, autoincrement=True)
    run_id: Mapped[uuid.UUID] = mapped_column(ForeignKey("pipeline_run.id"), nullable=False)
    event: Mapped[str] = mapped_column(String(80), nullable=False)
    from_state: Mapped[str | None] = mapped_column(String(60))
    to_state: Mapped[str | None] = mapped_column(String(60))
    data: Mapped[dict[str, Any] | None] = mapped_column(JSONB)
    at: Mapped[datetime] = _now()


# --- money (ADR-0020, ADR-0044) --------------------------------------------------------------


class UsageEvent(Base):
    __tablename__ = "usage_event"
    __table_args__ = (Index("ix_usage_event_workspace_at", "workspace_id", "at"),)
    id: Mapped[int] = mapped_column(BigInteger, primary_key=True, autoincrement=True)
    tenant_id: Mapped[uuid.UUID] = mapped_column(UUID(as_uuid=True), nullable=False)
    workspace_id: Mapped[uuid.UUID | None] = mapped_column(ForeignKey("workspace.id"))
    run_id: Mapped[uuid.UUID | None] = mapped_column(ForeignKey("pipeline_run.id"))
    step_run_id: Mapped[uuid.UUID | None] = mapped_column(ForeignKey("step_run.id"))
    # Spend attribution (ADR-0058): no workspace = the agency's own; a campaign when staff chose one.
    campaign_id: Mapped[uuid.UUID | None] = mapped_column(ForeignKey("campaign.id"))
    provider: Mapped[str] = mapped_column(String(60), nullable=False)
    endpoint: Mapped[str] = mapped_column(String(120), nullable=False)
    units: Mapped[int] = mapped_column(BigInteger, nullable=False)
    unit_type: Mapped[str] = mapped_column(String(40), nullable=False)
    cost_usd_micros: Mapped[int] = mapped_column(BigInteger, nullable=False)
    funding_source: Mapped[str] = mapped_column(String(60), nullable=False, default="agency")
    idempotency_key: Mapped[str] = mapped_column(String(128), unique=True, nullable=False)
    at: Mapped[datetime] = _now()


class Budget(Base):
    __tablename__ = "budget"
    id: Mapped[uuid.UUID] = _uuid()
    workspace_id: Mapped[uuid.UUID] = mapped_column(ForeignKey("workspace.id"), nullable=False)
    scope: Mapped[str] = mapped_column(String(30), nullable=False)  # workspace_month | campaign
    period: Mapped[str] = mapped_column(String(40), nullable=False)  # e.g. 2026-12, or a campaign id
    amount_usd_micros: Mapped[int] = mapped_column(BigInteger, nullable=False)
    soft_alert_pct: Mapped[int] = mapped_column(Integer, nullable=False, default=80)
    created_at: Mapped[datetime] = _now()


# --- prompt registry (ADR-0011) --------------------------------------------------------------


class PromptVersion(Base):
    """Every prompt version ever deployed. A name@version never changes its body."""

    __tablename__ = "prompt_version"
    name: Mapped[str] = mapped_column(String(120), primary_key=True)
    version: Mapped[str] = mapped_column(String(20), primary_key=True)
    body_sha256: Mapped[str] = mapped_column(String(64), nullable=False)
    body: Mapped[str] = mapped_column(Text, nullable=False)
    status: Mapped[str] = mapped_column(String(20), nullable=False)
    tier: Mapped[str] = mapped_column(String(10), nullable=False)
    meta: Mapped[dict[str, Any]] = mapped_column(JSONB, nullable=False)
    eval_run_id: Mapped[str | None] = mapped_column(String(80))
    eval_score: Mapped[dict[str, Any] | None] = mapped_column(JSONB)
    promoted_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    promoted_by: Mapped[str | None] = mapped_column(String(120))
    synced_at: Mapped[datetime] = _now()


# --- settings (ADR-0053) ---------------------------------------------------------------------


class ProviderCredential(Base):
    """A provider key or OAuth token entered in the console, envelope-encrypted. Never returned."""

    __tablename__ = "provider_credential"
    __table_args__ = (UniqueConstraint("tenant_id", "provider"),)
    id: Mapped[uuid.UUID] = _uuid()
    tenant_id: Mapped[uuid.UUID] = mapped_column(UUID(as_uuid=True), nullable=False)
    provider: Mapped[str] = mapped_column(String(40), nullable=False)
    kind: Mapped[str] = mapped_column(String(20), nullable=False)  # api_key | oauth
    sealed: Mapped[bytes] = mapped_column(LargeBinary, nullable=False)
    suffix: Mapped[str] = mapped_column(String(8), nullable=False)
    account_label: Mapped[str | None] = mapped_column(String(200))
    set_by: Mapped[str] = mapped_column(String(120), nullable=False)
    last_checked_ok: Mapped[bool | None] = mapped_column(Boolean)
    last_check_note: Mapped[str | None] = mapped_column(String(300))
    # When DigitalOcean also holds a key: True uses this one, False uses DigitalOcean's (ADR-0053).
    use_over_env: Mapped[bool] = mapped_column(
        Boolean, nullable=False, default=True, server_default=text("true")
    )
    created_at: Mapped[datetime] = _now()
    updated_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), server_default=func.now(), onupdate=func.now(), nullable=False
    )


class AuditEvent(Base):
    """Who changed which setting, and when. Never holds secret values."""

    __tablename__ = "audit_event"
    id: Mapped[int] = mapped_column(BigInteger, primary_key=True, autoincrement=True)
    actor: Mapped[str] = mapped_column(String(120), nullable=False)
    action: Mapped[str] = mapped_column(String(80), nullable=False)
    target: Mapped[str] = mapped_column(String(120), nullable=False)
    detail: Mapped[dict[str, Any] | None] = mapped_column(JSONB)
    at: Mapped[datetime] = _now()


class ModelRoutingVersion(Base):
    """One saved set of model choices per task type (ADR-0053). Insert-only; the latest wins."""

    __tablename__ = "model_routing_version"
    id: Mapped[int] = mapped_column(BigInteger, primary_key=True, autoincrement=True)
    routes: Mapped[dict[str, Any]] = mapped_column(JSONB, nullable=False)
    saved_by: Mapped[str] = mapped_column(String(120), nullable=False)
    note: Mapped[str | None] = mapped_column(String(300))
    created_at: Mapped[datetime] = _now()


class Upload(Base):
    """A file staff uploaded for a client: a brief, client feedback, brand material or media (ADR-0054)."""

    __tablename__ = "upload"
    __table_args__ = (Index("ix_upload_workspace", "workspace_id", "created_at"),)
    id: Mapped[uuid.UUID] = _uuid()
    workspace_id: Mapped[uuid.UUID] = mapped_column(ForeignKey("workspace.id"), nullable=False)
    blob_sha256: Mapped[bytes] = mapped_column(ForeignKey("blob.sha256"), nullable=False)
    filename: Mapped[str] = mapped_column(String(255), nullable=False)
    kind: Mapped[str] = mapped_column(
        String(20), nullable=False
    )  # pdf | pptx | docx | email | text | image | video
    mime: Mapped[str] = mapped_column(String(120), nullable=False)
    size: Mapped[int] = mapped_column(BigInteger, nullable=False)
    purpose: Mapped[str] = mapped_column(String(20), nullable=False)  # brief | feedback | brand | media
    segments: Mapped[list[dict[str, Any]] | None] = mapped_column(JSONB)  # [{ref, text}] read from documents
    rights_attested: Mapped[bool] = mapped_column(Boolean, nullable=False, default=False)
    shows_people: Mapped[bool | None] = mapped_column(Boolean)
    # ADR-0024: the people shown agreed to AI-edited or animated versions of this photo.
    people_consent: Mapped[bool] = mapped_column(
        Boolean, nullable=False, default=False, server_default=text("false")
    )
    # Media library (ADR-0037): what a photo or clip shows, for the planner to find it.
    tags: Mapped[list[str]] = mapped_column(
        JSONB, nullable=False, default=list, server_default=text("'[]'::jsonb")
    )
    offering: Mapped[str | None] = mapped_column(String(160))  # the product or service it shows
    # ADR-0069: the web page, Instagram or Facebook image an imported photo was downloaded from.
    source_url: Mapped[str | None] = mapped_column(String(2000))
    uploaded_by: Mapped[str] = mapped_column(String(120), nullable=False)
    created_at: Mapped[datetime] = _now()


class Campaign(Base):
    """A client's campaign, started from its brief (ADR-0054). Its brief lives as artifacts."""

    __tablename__ = "campaign"
    __table_args__ = (Index("ix_campaign_workspace", "workspace_id", "created_at"),)
    id: Mapped[uuid.UUID] = _uuid()
    workspace_id: Mapped[uuid.UUID] = mapped_column(ForeignKey("workspace.id"), nullable=False)
    name: Mapped[str] = mapped_column(String(200), nullable=False)
    status: Mapped[str] = mapped_column(String(30), nullable=False)  # brief_draft | briefed
    source_artifact_id: Mapped[uuid.UUID | None] = mapped_column(ForeignKey("artifact.artifact_id"))
    draft_artifact_id: Mapped[uuid.UUID | None] = mapped_column(ForeignKey("artifact.artifact_id"))
    brief_artifact_id: Mapped[uuid.UUID | None] = mapped_column(ForeignKey("artifact.artifact_id"))
    # The current planning run (ADR-0029): directions, strategy, calendar, concepts, copy, gates.
    run_id: Mapped[uuid.UUID | None] = mapped_column(ForeignKey("pipeline_run.id"))
    # campaign | always_on (ADR-0029): an always-on campaign plans one month at a time.
    mode: Mapped[str] = mapped_column(
        String(20), nullable=False, default="campaign", server_default=text("'campaign'")
    )
    # ADR-0042: what the client reviews for this campaign; None follows the client's setting.
    client_review: Mapped[str | None] = mapped_column(String(20))
    created_by: Mapped[str] = mapped_column(String(120), nullable=False)
    created_at: Mapped[datetime] = _now()
    updated_at: Mapped[datetime] = _now()
    # Deleting a campaign hides it; its brief artifacts stay (ADR-0005) and it can be restored.
    deleted_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    deleted_by: Mapped[str | None] = mapped_column(String(120))


class BrandLibrary(Base):
    """The confirmed brand library of a client: which artifact versions are current (ADR-0030).

    The artifacts themselves are immutable; confirming or editing writes new versions and moves
    these pointers. Runs pin the versions they used by artifact id.
    """

    __tablename__ = "brand_library"
    workspace_id: Mapped[uuid.UUID] = mapped_column(ForeignKey("workspace.id"), primary_key=True)
    version: Mapped[int] = mapped_column(Integer, nullable=False)
    run_id: Mapped[uuid.UUID | None] = mapped_column(ForeignKey("pipeline_run.id"))
    brand_kit_id: Mapped[uuid.UUID] = mapped_column(ForeignKey("artifact.artifact_id"), nullable=False)
    company_profile_id: Mapped[uuid.UUID] = mapped_column(ForeignKey("artifact.artifact_id"), nullable=False)
    offering_ids: Mapped[list[str]] = mapped_column(JSONB, nullable=False)
    social_profile_ids: Mapped[list[str]] = mapped_column(
        JSONB, nullable=False, default=list, server_default=text("'[]'::jsonb")
    )
    confirmed_by: Mapped[str] = mapped_column(String(120), nullable=False)
    confirmed_at: Mapped[datetime] = _now()


class CampaignMonth(Base):
    """One month of an always-on campaign: its own run, so costs and approvals stay per month."""

    __tablename__ = "campaign_month"
    campaign_id: Mapped[uuid.UUID] = mapped_column(ForeignKey("campaign.id"), primary_key=True)
    month: Mapped[str] = mapped_column(String(7), primary_key=True)  # YYYY-MM
    run_id: Mapped[uuid.UUID] = mapped_column(ForeignKey("pipeline_run.id"), nullable=False)
    started_by: Mapped[str] = mapped_column(String(120), nullable=False)
    created_at: Mapped[datetime] = _now()


class CampaignAsset(Base):
    """A file attached to a campaign: product photos, references, videos for this campaign (ADR-0054)."""

    __tablename__ = "campaign_asset"
    campaign_id: Mapped[uuid.UUID] = mapped_column(ForeignKey("campaign.id"), primary_key=True)
    upload_id: Mapped[uuid.UUID] = mapped_column(
        ForeignKey("upload.id", ondelete="CASCADE"), primary_key=True
    )
    role: Mapped[str] = mapped_column(String(20), nullable=False)  # product | reference | other
    note: Mapped[str | None] = mapped_column(String(300))
    added_by: Mapped[str] = mapped_column(String(120), nullable=False)
    created_at: Mapped[datetime] = _now()


class ProviderBreaker(Base):
    """ADR-0006: a circuit breaker per (provider, model). Shared by the web app and the worker."""

    __tablename__ = "provider_breaker"
    provider: Mapped[str] = mapped_column(String(40), primary_key=True)
    model_id: Mapped[str] = mapped_column(String(120), primary_key=True)
    failures: Mapped[int] = mapped_column(Integer, nullable=False, default=0)  # consecutive outage faults
    opened_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    last_error: Mapped[str | None] = mapped_column(String(300))
    updated_at: Mapped[datetime] = _now()


class RevisionRound(Base):
    """A round of the client's change requests on a campaign (ADR-0054), counted against the allowance."""

    __tablename__ = "revision_round"
    __table_args__ = (UniqueConstraint("campaign_id", "number", name="uq_revision_round_number"),)
    id: Mapped[uuid.UUID] = _uuid()
    campaign_id: Mapped[uuid.UUID] = mapped_column(ForeignKey("campaign.id"), nullable=False)
    number: Mapped[int] = mapped_column(Integer, nullable=False)
    concept_ids: Mapped[list[str]] = mapped_column(JSONB, nullable=False, default=list)
    feedback: Mapped[list[dict[str, Any]]] = mapped_column(JSONB, nullable=False, default=list)
    outcome: Mapped[str] = mapped_column(
        String(20), nullable=False
    )  # within | include | billable | admin | decline
    status: Mapped[str] = mapped_column(String(20), nullable=False, default="open")  # open | closed
    opened_by: Mapped[str] = mapped_column(String(120), nullable=False)
    opened_at: Mapped[datetime] = _now()
    closed_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))


class AssistantThread(Base):
    """One of a staff member's conversations with the assistant (ADR-0035, ADR-0066). Not an artifact:
    confirmed actions are."""

    __tablename__ = "assistant_thread"
    __table_args__ = (Index("ix_assistant_thread_user", "user_id", "updated_at"),)
    id: Mapped[uuid.UUID] = _uuid()
    tenant_id: Mapped[uuid.UUID] = mapped_column(UUID(as_uuid=True), nullable=False)
    user_id: Mapped[uuid.UUID] = mapped_column(ForeignKey("app_user.id"), nullable=False)
    workspace_id: Mapped[uuid.UUID | None] = mapped_column(ForeignKey("workspace.id"))
    title: Mapped[str | None] = mapped_column(String(120))  # set by the user; else the first question
    deleted_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    created_at: Mapped[datetime] = _now()
    updated_at: Mapped[datetime] = _now()


class AssistantMessage(Base):
    __tablename__ = "assistant_message"
    __table_args__ = (Index("ix_assistant_message_thread", "thread_id", "created_at"),)
    id: Mapped[uuid.UUID] = _uuid()
    thread_id: Mapped[uuid.UUID] = mapped_column(ForeignKey("assistant_thread.id"), nullable=False)
    role: Mapped[str] = mapped_column(String(12), nullable=False)  # user | assistant
    text: Mapped[str] = mapped_column(Text, nullable=False)
    tools: Mapped[list[dict[str, Any]] | None] = mapped_column(JSONB)
    proposal: Mapped[dict[str, Any] | None] = mapped_column(JSONB)
    # [{id, filename, kind, mime, size}] as sent; the files themselves are assistant_attachment rows.
    attachments: Mapped[list[dict[str, Any]] | None] = mapped_column(JSONB)
    # Sent by the panel itself in Auto mode after it applied a change ("carry on"), not typed (ADR-0056).
    automatic: Mapped[bool] = mapped_column(Boolean, nullable=False, default=False, server_default="false")
    cost_usd_micros: Mapped[int] = mapped_column(BigInteger, nullable=False, default=0)
    # The largest prompt the model read while writing this answer, in tokens: the context it used.
    input_tokens: Mapped[int | None] = mapped_column(Integer)
    # Buttons offered under a reply, [{label, message}] (ADR-0073).
    choices: Mapped[list[dict[str, Any]] | None] = mapped_column(JSONB)
    # The moment the row is written, so a question and its answer in one transaction keep their order.
    created_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), server_default=func.clock_timestamp(), nullable=False
    )


class AssistantPreference(Base):
    """What a person told the companion (ADR-0073): "not now" for a while, or "don't ask again"."""

    __tablename__ = "assistant_preference"
    __table_args__ = (Index("ix_assistant_preference_user", "user_id", "key"),)
    id: Mapped[uuid.UUID] = _uuid()
    user_id: Mapped[uuid.UUID] = mapped_column(ForeignKey("app_user.id"), nullable=False)
    key: Mapped[str] = mapped_column(String(120), nullable=False)
    client_id: Mapped[uuid.UUID | None] = mapped_column(UUID(as_uuid=True))
    snooze_until: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    never: Mapped[bool] = mapped_column(Boolean, nullable=False, default=False, server_default="false")
    created_at: Mapped[datetime] = _now()


class AppSetting(Base):
    """A setting staff change in the console, overriding its App Platform default. Changes are audited."""

    __tablename__ = "app_setting"
    tenant_id: Mapped[uuid.UUID] = mapped_column(UUID(as_uuid=True), primary_key=True)
    key: Mapped[str] = mapped_column(String(80), primary_key=True)
    value: Mapped[Any] = mapped_column(JSONB, nullable=False)
    updated_by: Mapped[str] = mapped_column(String(120), nullable=False)
    updated_at: Mapped[datetime] = _now()


class StudioJob(Base):
    """An image or video made outside a post (ADR-0058): from the assistant or the studio API.

    The result is an assistant attachment (shown in the panel). Spend is attributed to the agency, a
    client, or a client's campaign.
    """

    __tablename__ = "studio_job"
    __table_args__ = (Index("ix_studio_job_user", "user_id", "created_at"),)
    id: Mapped[uuid.UUID] = _uuid()
    tenant_id: Mapped[uuid.UUID] = mapped_column(UUID(as_uuid=True), nullable=False)
    user_id: Mapped[uuid.UUID] = mapped_column(ForeignKey("app_user.id"), nullable=False)
    kind: Mapped[str] = mapped_column(String(10), nullable=False)  # image | video
    status: Mapped[str] = mapped_column(String(12), nullable=False)  # running | done | failed
    prompt: Mapped[str] = mapped_column(Text, nullable=False)
    model_ref: Mapped[str] = mapped_column(String(120), nullable=False)
    params: Mapped[dict[str, Any]] = mapped_column(JSONB, nullable=False, default=dict)
    workspace_id: Mapped[uuid.UUID | None] = mapped_column(ForeignKey("workspace.id"))
    campaign_id: Mapped[uuid.UUID | None] = mapped_column(ForeignKey("campaign.id"))
    request_id: Mapped[str | None] = mapped_column(String(200))
    status_url: Mapped[str | None] = mapped_column(Text)
    result_id: Mapped[uuid.UUID | None] = mapped_column(ForeignKey("assistant_attachment.id"))
    estimate_usd_micros: Mapped[int] = mapped_column(BigInteger, nullable=False, default=0)
    cost_usd_micros: Mapped[int] = mapped_column(BigInteger, nullable=False, default=0)
    error: Mapped[str | None] = mapped_column(Text)
    created_by: Mapped[str] = mapped_column(String(120), nullable=False)
    created_at: Mapped[datetime] = _now()
    finished_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))


class AssistantAttachment(Base):
    """A file a staff member attached in the assistant panel. Untrusted input (ADR-0023)."""

    __tablename__ = "assistant_attachment"
    __table_args__ = (Index("ix_assistant_attachment_user", "user_id", "created_at"),)
    id: Mapped[uuid.UUID] = _uuid()
    tenant_id: Mapped[uuid.UUID] = mapped_column(UUID(as_uuid=True), nullable=False)
    user_id: Mapped[uuid.UUID] = mapped_column(ForeignKey("app_user.id"), nullable=False)
    blob_sha256: Mapped[bytes] = mapped_column(ForeignKey("blob.sha256"), nullable=False)
    filename: Mapped[str] = mapped_column(String(255), nullable=False)
    kind: Mapped[str] = mapped_column(String(20), nullable=False)  # image | audio | video | document | file
    mime: Mapped[str] = mapped_column(String(120), nullable=False)
    size: Mapped[int] = mapped_column(BigInteger, nullable=False)
    text: Mapped[str | None] = mapped_column(Text)  # what Athena could read from it, for the model
    created_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), server_default=func.clock_timestamp(), nullable=False
    )


# --- webhooks and the read-only public API (ADR-0018) -----------------------------------------


class WebhookEndpoint(Base):
    """A client's webhook endpoint (ADR-0018): where Athena posts its events. The signing secret is
    sealed (ADR-0028) and shown once, when it is made or rotated."""

    __tablename__ = "webhook_endpoint"
    id: Mapped[uuid.UUID] = _uuid()
    tenant_id: Mapped[uuid.UUID] = mapped_column(UUID(as_uuid=True), nullable=False)
    workspace_id: Mapped[uuid.UUID] = mapped_column(
        ForeignKey("workspace.id", ondelete="CASCADE"), nullable=False
    )
    url: Mapped[str] = mapped_column(String(500), nullable=False)
    label: Mapped[str] = mapped_column(String(120), nullable=False)
    events: Mapped[list[str]] = mapped_column(
        JSONB, nullable=False, default=list, server_default=text("'[]'::jsonb")
    )
    secret_sealed: Mapped[bytes] = mapped_column(LargeBinary, nullable=False)
    secret_suffix: Mapped[str] = mapped_column(String(4), nullable=False)
    active: Mapped[bool] = mapped_column(Boolean, nullable=False, default=True, server_default=text("true"))
    created_by: Mapped[str] = mapped_column(String(120), nullable=False)
    created_at: Mapped[datetime] = _now()
    updated_at: Mapped[datetime] = _now()


class WebhookDelivery(Base):
    """One event owed to one endpoint, with every attempt to deliver it (the delivery log)."""

    __tablename__ = "webhook_delivery"
    id: Mapped[uuid.UUID] = _uuid()
    endpoint_id: Mapped[uuid.UUID] = mapped_column(
        ForeignKey("webhook_endpoint.id", ondelete="CASCADE"), nullable=False
    )
    tenant_id: Mapped[uuid.UUID] = mapped_column(UUID(as_uuid=True), nullable=False)
    workspace_id: Mapped[uuid.UUID] = mapped_column(UUID(as_uuid=True), nullable=False)
    event_id: Mapped[uuid.UUID] = mapped_column(UUID(as_uuid=True), nullable=False)
    event: Mapped[str] = mapped_column(String(60), nullable=False)
    payload: Mapped[dict[str, Any]] = mapped_column(JSONB, nullable=False)
    status: Mapped[str] = mapped_column(
        String(12), nullable=False, default="pending", server_default="pending"
    )
    attempts: Mapped[int] = mapped_column(Integer, nullable=False, default=0, server_default="0")
    next_attempt_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    expires_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), nullable=False)
    last_status: Mapped[int | None] = mapped_column(Integer)
    last_error: Mapped[str | None] = mapped_column(String(300))
    attempt_log: Mapped[list[dict[str, Any]]] = mapped_column(
        JSONB, nullable=False, default=list, server_default=text("'[]'::jsonb")
    )
    replay_of: Mapped[uuid.UUID | None] = mapped_column(UUID(as_uuid=True))
    created_at: Mapped[datetime] = _now()
    delivered_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))


class ApiKey(Base):
    """A key for the read-only public API (ADR-0018, ADR-0019): shown once, stored as a SHA-256 hash."""

    __tablename__ = "api_key"
    id: Mapped[uuid.UUID] = _uuid()
    tenant_id: Mapped[uuid.UUID] = mapped_column(UUID(as_uuid=True), nullable=False)
    workspace_id: Mapped[uuid.UUID | None] = mapped_column(ForeignKey("workspace.id", ondelete="CASCADE"))
    name: Mapped[str] = mapped_column(String(120), nullable=False)
    prefix: Mapped[str] = mapped_column(String(16), nullable=False)
    key_hash: Mapped[str] = mapped_column(String(64), unique=True, nullable=False)
    scopes: Mapped[list[str]] = mapped_column(
        JSONB, nullable=False, default=list, server_default=text("'[]'::jsonb")
    )
    rate_limit_per_min: Mapped[int] = mapped_column(Integer, nullable=False, default=60, server_default="60")
    created_by: Mapped[str] = mapped_column(String(120), nullable=False)
    created_at: Mapped[datetime] = _now()
    last_used_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    revoked_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))


class ClientReviewLink(Base):
    """A signed, expiring, revocable link to one gate of one run for a client reviewer (ADR-0042).

    The token is not stored: it is rebuilt from this row and the server's signing key, so staff can
    copy it again while the link lives, and a revoked or expired row stops working at once.
    """

    __tablename__ = "client_review_link"
    __table_args__ = (Index("ix_client_review_link_campaign", "campaign_id", "created_at"),)
    id: Mapped[uuid.UUID] = _uuid()
    tenant_id: Mapped[uuid.UUID] = mapped_column(UUID(as_uuid=True), nullable=False)
    workspace_id: Mapped[uuid.UUID] = mapped_column(
        ForeignKey("workspace.id", ondelete="CASCADE"), nullable=False
    )
    campaign_id: Mapped[uuid.UUID] = mapped_column(
        ForeignKey("campaign.id", ondelete="CASCADE"), nullable=False
    )
    run_id: Mapped[uuid.UUID] = mapped_column(
        ForeignKey("pipeline_run.id", ondelete="CASCADE"), nullable=False
    )
    gate: Mapped[int] = mapped_column(Integer, nullable=False)
    label: Mapped[str] = mapped_column(String(120), nullable=False)  # who it is for
    reviewer_email: Mapped[str | None] = mapped_column(String(200))
    expires_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), nullable=False)
    revoked_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    revoked_by: Mapped[str | None] = mapped_column(String(120))
    created_by: Mapped[str] = mapped_column(String(120), nullable=False)
    created_at: Mapped[datetime] = _now()
    last_viewed_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    views: Mapped[int] = mapped_column(Integer, nullable=False, default=0, server_default="0")
