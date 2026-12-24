"""Request and response bodies for webhooks, API keys and the read-only public API (ADR-0018)."""

from datetime import datetime
from typing import Any, Literal
from uuid import UUID

from pydantic import BaseModel, Field

# --- staff: Settings, Webhooks and API keys (admins only) ----------------------------------------


class EventInfo(BaseModel):
    name: str
    help: str


class ScopeInfo(BaseModel):
    name: str
    help: str


class IntegrationsStatus(BaseModel):
    """Whether webhooks and the public API are on, and what can be chosen. Both start off (ADR-0032)."""

    webhooks_enabled: bool
    public_api_enabled: bool
    can_store_secrets: bool = Field(
        description="The server's encryption key is set, so signing secrets can be kept."
    )
    events: list[EventInfo]
    scopes: list[ScopeInfo]
    updated_by: str | None = None


class IntegrationsIn(BaseModel):
    webhooks_enabled: bool | None = None
    public_api_enabled: bool | None = None


class WebhookEndpointOut(BaseModel):
    id: UUID
    workspace_id: UUID
    workspace_name: str
    url: str
    label: str
    events: list[str] = Field(description="Empty means every event.")
    active: bool
    secret_suffix: str
    created_by: str
    created_at: datetime
    last_delivery_status: Literal["pending", "succeeded", "failed"] | None = None
    last_delivery_at: datetime | None = None


class WebhookEndpointIn(BaseModel):
    workspace_id: UUID
    url: str = Field(max_length=500)
    label: str = Field(default="", max_length=120)
    events: list[str] = []


class WebhookEndpointPatch(BaseModel):
    url: str | None = Field(default=None, max_length=500)
    label: str | None = Field(default=None, max_length=120)
    events: list[str] | None = None
    active: bool | None = None


class WebhookEndpointCreated(WebhookEndpointOut):
    secret: str = Field(description="The signing secret. Shown this once; Athena keeps it sealed.")


class WebhookAttempt(BaseModel):
    at: datetime
    status: int | None = None
    error: str | None = None
    ms: int = 0


class WebhookDeliveryOut(BaseModel):
    id: UUID
    endpoint_id: UUID
    event_id: UUID
    event: str
    status: Literal["pending", "succeeded", "failed"]
    attempts: int
    next_attempt_at: datetime | None = None
    last_status: int | None = None
    last_error: str | None = None
    created_at: datetime
    delivered_at: datetime | None = None
    replay_of: UUID | None = None
    payload: dict[str, Any]
    attempt_log: list[WebhookAttempt]


class ApiKeyOut(BaseModel):
    id: UUID
    name: str
    prefix: str
    workspace_id: UUID | None = None
    workspace_name: str | None = Field(default=None, description="null: every client.")
    scopes: list[str]
    rate_limit_per_min: int
    created_by: str
    created_at: datetime
    last_used_at: datetime | None = None
    revoked_at: datetime | None = None


class ApiKeyIn(BaseModel):
    name: str = Field(min_length=1, max_length=120)
    workspace_id: UUID | None = Field(default=None, description="null: every client.")
    scopes: list[str] = Field(min_length=1)
    rate_limit_per_min: int = Field(default=60, ge=1, le=6000)


class ApiKeyCreated(ApiKeyOut):
    key: str = Field(description="The key. Shown this once; Athena keeps only a hash.")


# --- the public API: /v1, read-only, with an API key ---------------------------------------------


class PublicRun(BaseModel):
    id: UUID
    workspace_id: UUID | None
    kind: str
    state: str
    created_at: datetime
    updated_at: datetime


class PublicRunPage(BaseModel):
    data: list[PublicRun]
    next_cursor: str | None = None


class PublicArtifact(BaseModel):
    id: UUID
    workspace_id: UUID | None
    run_id: UUID | None
    kind: str
    schema_version: int
    version: int
    lineage_id: UUID
    created_at: datetime


class PublicArtifactFull(PublicArtifact):
    body: dict[str, Any]


class PublicArtifactPage(BaseModel):
    data: list[PublicArtifact]
    next_cursor: str | None = None
