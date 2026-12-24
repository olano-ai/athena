import uuid
from datetime import UTC, datetime

from athena.config import get_settings
from athena.db.engine import get_sessionmaker
from athena.db.tables import Budget, Workspace
from athena.metering.ledger import Usage, capture, check_workspace_month, month_key


def _usage(key: str, workspace_id: uuid.UUID, cost: int, funding: str = "agency") -> Usage:
    return Usage(
        idempotency_key=key,
        tenant_id=uuid.UUID(get_settings().tenant_id),
        workspace_id=workspace_id,
        provider="fake",
        endpoint="generate",
        units=1,
        unit_type="image",
        cost_usd_micros=cost,
        funding_source=funding,  # type: ignore[arg-type]
    )


def _workspace() -> uuid.UUID:
    with get_sessionmaker().begin() as s:
        ws = Workspace(tenant_id=uuid.UUID(get_settings().tenant_id), name="Kampong Crumb")
        s.add(ws)
        s.flush()
        return ws.id


def test_capture_is_idempotent_per_key() -> None:
    ws = _workspace()
    key = uuid.uuid4().hex
    with get_sessionmaker().begin() as s:
        assert capture(s, _usage(key, ws, 100))
        assert not capture(s, _usage(key, ws, 100))


def test_budget_check_counts_only_agency_spend_this_month() -> None:
    ws = _workspace()
    month = month_key(datetime.now(UTC))
    with get_sessionmaker().begin() as s:
        assert check_workspace_month(s, ws, month, 10_000_000).ok  # no budget set: unlimited
        s.add(Budget(workspace_id=ws, scope="workspace_month", period=month, amount_usd_micros=1_000_000))
        capture(s, _usage(uuid.uuid4().hex, ws, 700_000))
        capture(s, _usage(uuid.uuid4().hex, ws, 900_000, funding="client"))
    with get_sessionmaker()() as s:
        within = check_workspace_month(s, ws, month, 200_000)
        assert within.ok and within.soft_alert and within.spent_usd_micros == 700_000
        assert within.remaining_usd_micros == 300_000
        assert not check_workspace_month(s, ws, month, 300_001).ok
