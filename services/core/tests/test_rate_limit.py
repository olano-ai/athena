"""ADR-0018: request limits are held in Postgres, so every container sees the same count."""

from __future__ import annotations

from collections.abc import Iterator
from datetime import UTC, datetime, timedelta

import pytest
from sqlalchemy import create_engine, text

from athena import rate_limit
from athena.db.engine import sqlalchemy_url
from tests.conftest import TEST_URL

T0 = datetime(2026, 11, 9, 8, 0, 30, tzinfo=UTC)


@pytest.fixture(autouse=True)
def clean() -> Iterator[None]:
    rate_limit.reset_limits()
    yield
    rate_limit.reset_limits()


def test_the_limit_is_shared_by_every_container(monkeypatch: pytest.MonkeyPatch) -> None:
    """Two containers are two connection pools on one database: the second sees the first's hits."""
    other = create_engine(sqlalchemy_url(TEST_URL))
    try:
        assert [rate_limit.hit("key:a", 3, now=T0 + timedelta(seconds=n)) for n in range(2)] == [0, 0]
        monkeypatch.setattr(rate_limit, "get_engine", lambda: other)  # the second container
        assert rate_limit.hit("key:a", 3, now=T0 + timedelta(seconds=2)) == 0
        assert rate_limit.hit("key:a", 3, now=T0 + timedelta(seconds=3)) == 58
        assert rate_limit.hit("key:b", 3, now=T0 + timedelta(seconds=3)) == 0  # its own bucket
    finally:
        other.dispose()


def test_a_refused_request_is_not_counted_and_old_rows_are_cleared() -> None:
    assert rate_limit.hit("ip:x", 1, now=T0) == 0
    for n in range(1, 5):  # refused while the first is younger than a minute, never recorded
        assert rate_limit.hit("ip:x", 1, now=T0 + timedelta(seconds=n)) > 0
    assert rate_limit.hit("ip:x", 1, now=T0 + timedelta(seconds=60, milliseconds=1)) == 0
    from athena.db.engine import get_engine

    with get_engine().connect() as c:
        rows = c.execute(text("SELECT count(*) FROM rate_hit WHERE bucket = 'ip:x'")).scalar_one()
    assert rows == 1  # the first, aged out, was cleared when the bucket was next used
