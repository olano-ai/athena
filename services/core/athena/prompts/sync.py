"""Copy prompts/ into the prompt_version table at deploy (ADR-0011).

    python -m athena.prompts.sync

New versions are inserted. A deployed name@version whose text changed is an error: the deploy
stops, because provenance already points at the old text. The status follows the files, so
promoting or retiring a version is a front-matter change.
"""

from __future__ import annotations

import json
import sys
from datetime import UTC, date, datetime, time

from sqlalchemy import select
from sqlalchemy.orm import Session

from athena.db.engine import get_sessionmaker
from athena.db.tables import PromptVersion
from athena.prompts.registry import PromptError, load_all


def _promotion(meta: dict[str, object]) -> dict[str, object]:
    """The eval run a promoted prompt carries in its front-matter, as table columns."""
    out: dict[str, object] = {}
    if meta.get("eval_run"):
        out["eval_run_id"] = str(meta["eval_run"])
    if isinstance(meta.get("eval_score"), dict):
        out["eval_score"] = meta["eval_score"]
    if meta.get("promoted_on"):
        out["promoted_at"] = datetime.combine(
            date.fromisoformat(str(meta["promoted_on"])), time.min, tzinfo=UTC
        )
    return out


def sync(session: Session) -> tuple[list[str], list[str]]:
    added: list[str] = []
    updated: list[str] = []
    for prompt in load_all().values():
        row = session.scalars(
            select(PromptVersion)
            .where(PromptVersion.name == prompt.name, PromptVersion.version == prompt.version)
            .with_for_update()
        ).first()
        meta = json.loads(json.dumps(prompt.meta, default=str))
        if row is None:
            session.add(
                PromptVersion(
                    name=prompt.name,
                    version=prompt.version,
                    body_sha256=prompt.sha256,
                    body=prompt.body,
                    status=prompt.status,
                    tier=prompt.tier,
                    meta=meta,
                    **(_promotion(meta) if prompt.status == "active" else {}),
                )
            )
            added.append(prompt.ref)
        elif row.body_sha256 != prompt.sha256:
            raise PromptError(f"{prompt.ref} is already deployed with different text; bump its version")
        elif row.status != prompt.status:
            row.status = prompt.status
            for column, value in (_promotion(meta) if prompt.status == "active" else {}).items():
                setattr(row, column, value)
            updated.append(prompt.ref)
    return added, updated


def main() -> int:
    try:
        with get_sessionmaker().begin() as session:
            added, updated = sync(session)
    except PromptError as exc:
        print(f"prompt sync failed: {exc}", file=sys.stderr)
        return 1
    print(f"prompt sync: {len(added)} added {added}, {len(updated)} status changes {updated}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
