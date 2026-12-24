import hashlib
import json
import uuid

import pytest
from sqlalchemy import text
from sqlalchemy.exc import DBAPIError

from athena.db.engine import get_engine

TENANT = "00000000-0000-0000-0000-000000000001"
INSERT_ARTIFACT = text(
    "INSERT INTO artifact (artifact_id, tenant_id, kind, schema_version, lineage_id, version,"
    " body, content_hash, producer)"
    " VALUES (:a, :t, 'Brief', 1, :l, :v, CAST(:b AS jsonb), :h, :p)"
)


def insert_artifact(conn, lineage: str | None = None, version: int = 1, producer: str = "import") -> str:
    artifact_id = str(uuid.uuid4())
    body = json.dumps({"goal": f"launch v{version}"})
    conn.execute(
        INSERT_ARTIFACT,
        {
            "a": artifact_id,
            "t": TENANT,
            "l": lineage or str(uuid.uuid4()),
            "v": version,
            "b": body,
            "h": hashlib.sha256(body.encode()).digest(),
            "p": producer,
        },
    )
    conn.execute(
        text("INSERT INTO provenance (artifact_id, cost_usd_micros, attempt) VALUES (:a, 0, 0)"),
        {"a": artifact_id},
    )
    return artifact_id


def test_artifacts_cannot_be_updated():
    with get_engine().begin() as conn:
        artifact_id = insert_artifact(conn)
    with pytest.raises(DBAPIError, match="immutable"), get_engine().begin() as conn:
        conn.execute(text("UPDATE artifact SET body = '{}' WHERE artifact_id = :a"), {"a": artifact_id})


def test_provenance_cannot_be_updated():
    with get_engine().begin() as conn:
        artifact_id = insert_artifact(conn)
    with pytest.raises(DBAPIError, match="immutable"), get_engine().begin() as conn:
        conn.execute(
            text("UPDATE provenance SET cost_usd_micros = 1 WHERE artifact_id = :a"), {"a": artifact_id}
        )


def test_a_new_version_is_a_new_row():
    lineage = str(uuid.uuid4())
    with get_engine().begin() as conn:
        insert_artifact(conn, lineage=lineage, version=1)
        insert_artifact(conn, lineage=lineage, version=2, producer="human:ada@agency.example")
        count = conn.execute(
            text("SELECT count(*) FROM artifact WHERE lineage_id = :l"), {"l": lineage}
        ).scalar()
    assert count == 2
