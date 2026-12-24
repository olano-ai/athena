"""Each person's own Higgsfield account through MCP (ADR-0074): connect, status, tools, calls.

The person connects once with OAuth; the assistant then lists their Higgsfield tools and runs the
read-only ones itself. Anything that can spend their credits runs only here, after they confirm it
in the assistant's card (ADR-0035). Tokens never leave the server.
"""

from __future__ import annotations

import uuid
from datetime import UTC, datetime
from typing import Any
from urllib.parse import quote

from fastapi import APIRouter, HTTPException, status
from fastapi.responses import RedirectResponse
from pydantic import BaseModel, Field

from athena import higgsfield_mcp as hf
from athena.api.deps import DbSession, SignedIn, actor_label
from athena.config import get_settings
from athena.db.tables import AuditEvent, UserConnection
from athena.metering.ledger import Usage, capture
from athena.secrets.crypto import SecretsUnavailable

router = APIRouter(prefix="/api/me/higgsfield", tags=["higgsfield"])


class HiggsfieldStatus(BaseModel):
    connected: bool
    account: str | None = None
    connected_at: datetime | None = None
    server: str
    checked: str = Field(description="When Athena last checked Higgsfield's MCP facts.")


class ConnectStart(BaseModel):
    authorize_url: str


class HiggsfieldTool(BaseModel):
    name: str
    description: str
    read_only: bool
    arguments: list[str] = Field(default_factory=list[str], description="The tool's argument names.")


class HiggsfieldCallIn(BaseModel):
    tool: str = Field(min_length=1, max_length=120)
    arguments: dict[str, Any] = Field(default_factory=dict[str, Any])
    confirm: bool = Field(description="The person saw what it does and that it spends their credits.")


class HiggsfieldCallOut(BaseModel):
    text: str
    links: list[str]
    is_error: bool


def _redirect_uri() -> str:
    public = get_settings().public_url.rstrip("/")
    if not public.startswith("https://") and not public.startswith("http://localhost"):
        raise HTTPException(
            status.HTTP_409_CONFLICT,
            "Connecting Higgsfield needs the app's public address (ATHENA_PUBLIC_URL) set in DigitalOcean.",
        )
    return f"{public}/api/me/higgsfield/callback"


def _fail(exc: Exception) -> HTTPException:
    if isinstance(exc, SecretsUnavailable):
        return HTTPException(
            status.HTTP_409_CONFLICT, "Connections need the encryption key (ATHENA_SECRETS_KEY)."
        )
    return HTTPException(status.HTTP_424_FAILED_DEPENDENCY, str(exc))


@router.get("", response_model=HiggsfieldStatus)
def get_status(db: DbSession, who: SignedIn) -> HiggsfieldStatus:
    row = hf.connection(db, who[0].id)
    cfg = hf.config()
    return HiggsfieldStatus(
        connected=row is not None,
        account=row.account_label if row else None,
        connected_at=row.updated_at if row else None,
        server=cfg.server_url,
        checked=cfg.checked,
    )


@router.post("/connect", response_model=ConnectStart)
def connect(db: DbSession, who: SignedIn) -> ConnectStart:
    try:
        url = hf.start(db, who[0].id, _redirect_uri())
    except (hf.ConnectError, SecretsUnavailable) as exc:
        raise _fail(exc) from exc
    db.add(
        AuditEvent(
            actor=actor_label(who), action="higgsfield.connect_start", target=str(who[0].id), detail={}
        )
    )
    return ConnectStart(authorize_url=url)


@router.get("/callback", include_in_schema=False)
def callback(
    db: DbSession, who: SignedIn, state: str = "", code: str = "", error: str = ""
) -> RedirectResponse:
    """Where Higgsfield sends the person back; then on to Settings with the outcome."""
    back = get_settings().public_url.rstrip("/") + "/settings/"
    if error or not code:
        return RedirectResponse(
            f"{back}?higgsfield_error={quote(error or 'cancelled')}#higgsfield", status_code=303
        )
    try:
        row = hf.finish(db, state, code, _redirect_uri())
    except (hf.ConnectError, SecretsUnavailable) as exc:
        return RedirectResponse(
            f"{back}?higgsfield_error={quote(str(exc)[:200])}#higgsfield", status_code=303
        )
    if row.user_id != who[0].id:  # the state was issued to someone else: never attach their account
        db.rollback()
        return RedirectResponse(
            f"{back}?higgsfield_error={quote('Sign in as the person who started connecting.')}#higgsfield",
            status_code=303,
        )
    db.add(
        AuditEvent(
            actor=actor_label(who),
            action="higgsfield.connect",
            target=str(who[0].id),
            detail={"account": row.account_label},
        )
    )
    return RedirectResponse(f"{back}?higgsfield=connected#higgsfield", status_code=303)


@router.get("/tools", response_model=list[HiggsfieldTool])
def list_tools(db: DbSession, who: SignedIn) -> list[HiggsfieldTool]:
    try:
        found = hf.tools(db, who[0].id)
    except (hf.ConnectError, SecretsUnavailable) as exc:
        raise _fail(exc) from exc
    return [
        HiggsfieldTool(
            name=t.name,
            description=t.description,
            read_only=t.read_only,
            arguments=sorted((t.input_schema.get("properties") or {}).keys())[:30],
        )
        for t in found
    ]


@router.post("/call", response_model=HiggsfieldCallOut)
def call_tool(body: HiggsfieldCallIn, db: DbSession, who: SignedIn) -> HiggsfieldCallOut:
    """Run one Higgsfield tool on the person's own account, after they confirmed it (ADR-0035).
    Plan credits are Higgsfield's units, not USD: the call is recorded with no USD cost (ADR-0020)."""
    if not body.confirm:
        raise HTTPException(
            status.HTTP_422_UNPROCESSABLE_CONTENT, "Confirm the call: it spends your Higgsfield credits."
        )
    user = who[0]
    try:
        out = hf.call(db, user.id, body.tool, body.arguments, read_only=False)
    except (hf.ConnectError, SecretsUnavailable) as exc:
        raise _fail(exc) from exc
    capture(
        db,
        Usage(
            idempotency_key=f"higgsfield_mcp:{uuid.uuid4()}",
            tenant_id=uuid.UUID(get_settings().tenant_id),
            provider="higgsfield_mcp",
            endpoint=f"tools/call:{body.tool}"[:120],
            units=1,
            unit_type="calls on the person's own plan",
            cost_usd_micros=0,
            funding_source="client",
        ),
    )
    db.add(
        AuditEvent(
            actor=actor_label(who),
            action="higgsfield.call",
            target=str(user.id),
            detail={"tool": body.tool, "error": out.is_error, "at": datetime.now(UTC).isoformat()},
        )
    )
    return HiggsfieldCallOut(text=out.text, links=out.links, is_error=out.is_error)


@router.delete("", status_code=status.HTTP_204_NO_CONTENT)
def disconnect(db: DbSession, who: SignedIn) -> None:
    row = db.get(UserConnection, (who[0].id, hf.PROVIDER))
    if row is not None:
        db.delete(row)
        db.add(
            AuditEvent(
                actor=actor_label(who), action="higgsfield.disconnect", target=str(who[0].id), detail={}
            )
        )
