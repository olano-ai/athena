"""Running one typed LLM call while serving a request (ADR-0003, ADR-0020, ADR-0044).

Checks the client's monthly budget first, holds no database transaction during the call, meters
each provider call as it happens, and turns failures into messages staff can act on.
"""

from __future__ import annotations

import uuid
from collections.abc import Callable
from datetime import UTC, datetime

from fastapi import HTTPException, status
from sqlalchemy.orm import Session

from athena.db.tables import Workspace
from athena.llm import AllModelsFailed, StructuredOutputError
from athena.llm.gateway import Meter, request_meter
from athena.metering.ledger import check_workspace_month, month_key
from athena.prompts.registry import PromptError


def with_llm[T](
    db: Session, ws: Workspace, estimate_usd_micros: int, call: Callable[[Meter], T], *, what: str
) -> T:
    from athena import actions

    getting_ready = actions.step(f"Get ready to {what}", "Checking the client's budget for this month")
    check = check_workspace_month(db, ws.id, month_key(datetime.now(UTC)), estimate_usd_micros)
    if not check.ok:
        actions.finish(getting_ready, "failed", check.refusal(ws.name))
        raise HTTPException(status.HTTP_409_CONFLICT, check.refusal(ws.name))
    tenant, workspace_id = ws.tenant_id, ws.id
    db.commit()  # hold no transaction open during the model call
    meter = request_meter(tenant_id=tenant, workspace_id=workspace_id, key_prefix=f"{what}:{uuid.uuid4()}")
    actions.finish(getting_ready, "succeeded", "Within the budget")
    try:
        return call(meter)
    except (AllModelsFailed, LookupError) as exc:
        raise HTTPException(
            status.HTTP_424_FAILED_DEPENDENCY,
            f"No AI model could {what}. Check Settings: a provider key, or the model chosen for this kind of "
            f"task. ({exc})",
        ) from exc
    except StructuredOutputError as exc:
        raise HTTPException(
            status.HTTP_424_FAILED_DEPENDENCY,
            "The AI model's answer did not fit, even after one retry. Try again.",
        ) from exc
    except PromptError as exc:
        raise HTTPException(status.HTTP_500_INTERNAL_SERVER_ERROR, str(exc)) from exc
