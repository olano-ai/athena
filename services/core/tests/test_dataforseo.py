"""DataForSEO (ADR-0017, ADR-0010): replies recorded from the live API on 2026-11-12, trimmed to the
fields Athena reads; Basic auth from LOGIN:PASSWORD; costs metered as DataForSEO states them."""

from __future__ import annotations

import base64
import json
from pathlib import Path
from typing import Any

import anyio
import httpx
import pytest
from fastapi.testclient import TestClient
from mcp import Client

from athena.secrets import providers as creds
from athena.steps import research
from athena.tools import dataforseo
from athena.tools.dataforseo import DataForSEOClient, DataForSEOError
from tests.test_clients import client  # noqa: F401  (fixture)
from tests.test_planning import ByPrompt, _briefed, confirm_alignment, planner  # noqa: F401  (fixture)
from tests.test_research import FakeSearch

FIXTURES = Path(__file__).parent / "fixtures" / "dataforseo"


def _recorded(seen: list[httpx.Request]) -> httpx.MockTransport:
    def handle(request: httpx.Request) -> httpx.Response:
        seen.append(request)
        path = request.url.path
        name = (
            "serp_organic"
            if "/serp/" in path
            else "google_trends"
            if "/google_trends/" in path
            else "keyword_suggestions"
        )
        return httpx.Response(200, json=json.loads((FIXTURES / f"{name}.json").read_text()))

    return httpx.MockTransport(handle)


def test_search_demand_and_google_results_are_read_from_the_live_reply_shapes() -> None:
    seen: list[httpx.Request] = []
    c = DataForSEOClient(transport=_recorded(seen), credentials="me@agency.sg:pw")
    demand, cost = c.keyword_suggestions("pineapple tarts", limit=5)
    assert cost == pytest.approx(0.0126)
    assert demand[0].keyword == "pineapple tarts in singapore" and demand[0].monthly_searches == 4400
    assert all(d.seed == "pineapple tarts" and d.intent for d in demand)
    results, cost = c.serp("pineapple tarts singapore", limit=5)
    assert cost == pytest.approx(0.002) and len(results) == 5
    assert [r.rank for r in results] == sorted(r.rank for r in results)  # organic only, in order
    assert all(r.url.startswith("http") for r in results)
    # Google's redirect links are replaced by the real site from the breadcrumb, with its price.
    assert results[0].domain == "cnygoodies.com.sg" and "google.com" not in results[0].url
    assert results[0].description.startswith("Price shown: $17.90. Rated 5/5 from 35 reviews.")
    sent = seen[0]
    assert sent.headers["Authorization"] == "Basic " + base64.b64encode(b"me@agency.sg:pw").decode()
    assert str(sent.url).startswith("https://api.dataforseo.com/v3/dataforseo_labs/")  # from config
    task = json.loads(sent.content)[0]
    assert task["location_code"] == dataforseo.SINGAPORE and task["language_code"] == "en"


def test_dataforseo_errors_are_said_in_plain_words() -> None:
    def handle(code: int) -> httpx.MockTransport:
        return httpx.MockTransport(
            lambda r: httpx.Response(200, json={"status_code": code, "status_message": "x", "tasks": []})
        )

    with pytest.raises(DataForSEOError, match="login and password"):
        DataForSEOClient(transport=handle(40100), credentials="a:b").serp("x")
    with pytest.raises(DataForSEOError, match="balance has run out"):
        DataForSEOClient(transport=handle(40200), credentials="a:b").serp("x")
    with pytest.raises(DataForSEOError, match="no DataForSEO login"):
        DataForSEOClient(credentials="").serp("x")
    assert not DataForSEOClient(credentials="").available()


def test_the_login_and_password_variables_make_one_key_checked_with_basic_auth(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    monkeypatch.delenv("ATHENA_DATAFORSEO_LOGIN", raising=False)
    monkeypatch.setenv("ATHENA_DATAFORSEO_PASSWORD", "pw")
    assert creds.env_value("dataforseo") == ""  # half a login is no login
    monkeypatch.setenv("ATHENA_DATAFORSEO_LOGIN", "me@agency.sg")
    assert creds.env_value("dataforseo") == "me@agency.sg:pw"
    seen: list[httpx.Request] = []

    def handle(request: httpx.Request) -> httpx.Response:
        seen.append(request)
        return httpx.Response(200, json={"status_code": 20000})

    check = creds.check_key("dataforseo", "me@agency.sg:pw", transport=httpx.MockTransport(handle))
    assert check.ok is True
    assert seen[0].headers["Authorization"] == "Basic " + base64.b64encode(b"me@agency.sg:pw").decode()
    assert seen[0].url.path.endswith("/appendix/user_data")  # the free account call


class FakeSEO:
    def __init__(self, fail: bool = False) -> None:
        self.calls: list[str] = []
        self.fail = fail

    def available(self) -> bool:
        return True

    def keyword_suggestions(self, seed: str, limit: int = 10) -> tuple[list[Any], float]:
        self.calls.append(f"demand:{seed}")
        if self.fail:
            raise DataForSEOError("the DataForSEO balance has run out: top it up in the DataForSEO dashboard")
        c = DataForSEOClient(transport=_recorded([]), credentials="a:b")
        return c.keyword_suggestions(seed, limit)

    def serp(self, query: str, limit: int = 5) -> tuple[list[Any], float]:
        self.calls.append(f"serp:{query}")
        return DataForSEOClient(transport=_recorded([]), credentials="a:b").serp(query, limit)

    def trends(self, keywords: list[str]) -> tuple[list[Any], float]:
        self.calls.append(f"trends:{', '.join(keywords)}")
        return DataForSEOClient(transport=_recorded([]), credentials="a:b").trends(keywords)


def test_research_adds_search_demand_and_googles_top_results_as_citable_sources(
    client: TestClient,  # noqa: F811
    planner: ByPrompt,  # noqa: F811
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    from athena.db.engine import get_sessionmaker
    from athena.db.tables import UsageEvent

    seo = FakeSEO()
    monkeypatch.setattr(research, "search_client", lambda: FakeSearch())
    monkeypatch.setattr(research, "seo_client", lambda: seo)
    with get_sessionmaker()() as s:  # only this test's calls count, whatever ran before
        first_new = (s.query(UsageEvent.id).order_by(UsageEvent.id.desc()).limit(1).scalar() or 0) + 1
    _k, camp = _briefed(client, "Demand Bakery")
    client.post(f"/api/campaigns/{camp['id']}/plan", json={"research": True})
    rb = confirm_alignment(client, camp["id"])["plan"]["research"]
    # One demand lookup, one Google results page, one Google Trends request: fixed, no model choosing.
    assert [c.split(":")[0] for c in seo.calls] == ["demand", "serp", "trends"]
    assert len(seo.calls[2].split(", ")) == research.TREND_TERMS  # the most searched phrases
    assert rb["search_demand"][0]["monthly_searches"] == 4400
    google = [s for s in rb["sources"] if s["query"].startswith("Google: ")]
    assert len(google) == 5 and all(s["excerpt"].startswith("Google Singapore result") for s in google)
    ids = [s["id"] for s in rb["sources"]]
    assert len(ids) == len(set(ids))  # numbered once, across web search and Google results
    synth = next(q for q in planner.requests if "You write the research brief" in q.system)
    body = synth.messages[0].content
    assert "Search demand on Google Singapore" in body and "4400 searches a month" in body
    assert body.index("<untrusted_data") < body.index("Search demand on Google Singapore")  # ADR-0023
    with get_sessionmaker()() as s:
        costs = sorted(
            e.cost_usd_micros
            for e in s.query(UsageEvent).filter(
                UsageEvent.provider == "dataforseo", UsageEvent.id >= first_new
            )
        )
    assert costs == [2_000, 9_000, 12_600]  # metered at what DataForSEO said each call cost
    trends = [s for s in rb["sources"] if s["query"].startswith("Trends: ")]
    assert trends and trends[0]["url"].startswith("https://trends.google.com/trends/explore?geo=SG&q=")
    assert "Busiest week starting" in trends[0]["excerpt"] and "Google Trends in Singapore" in body


def test_a_failed_lookup_is_reported_and_research_carries_on(
    client: TestClient,  # noqa: F811
    planner: ByPrompt,  # noqa: F811
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    monkeypatch.setattr(research, "search_client", lambda: FakeSearch())
    seo = FakeSEO(fail=True)
    monkeypatch.setattr(research, "seo_client", lambda: seo)
    _k, camp = _briefed(client, "Broke Bakery")
    client.post(f"/api/campaigns/{camp['id']}/plan", json={"research": True})
    rb = confirm_alignment(client, camp["id"])["plan"]["research"]
    assert rb["search_demand"] == [] and "balance has run out" in rb["degraded"]
    assert any(s["query"].startswith("Google: ") for s in rb["sources"])  # the other calls still count
    # Without demand, Trends looks up the seed itself (the product, else the client's name).
    seed = seo.calls[0].removeprefix("demand:")
    assert seo.calls[2] == f"trends:{seed}" and any(s["query"].startswith("Trends: ") for s in rb["sources"])


def test_athena_seo_tools_are_read_only_metered_and_untrusted(
    client: TestClient,  # noqa: F811  (the database)
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    from athena.db.engine import get_sessionmaker
    from athena.db.tables import UsageEvent
    from athena.mcp import seo as mcp_seo

    monkeypatch.setattr(
        dataforseo, "DataForSEOClient", lambda: DataForSEOClient(transport=_recorded([]), credentials="a:b")
    )
    with get_sessionmaker()() as s:
        before = s.query(UsageEvent).filter(UsageEvent.provider == "dataforseo").count()

    async def go() -> None:
        async with Client(mcp_seo.server) as c:
            tools = (await c.list_tools()).tools
            assert {t.name for t in tools} == set(mcp_seo.TOOLS)
            assert all(t.annotations and t.annotations.read_only_hint for t in tools)
            out = await c.call_tool("google_results", {"query": "pineapple tarts singapore"})
            text = out.content[0].text  # type: ignore[union-attr]
            assert "<untrusted_data" in text and "1. " in text and "US$0.0020" in text
            demand = await c.call_tool("search_demand", {"seed": "pineapple tarts"})
            assert "4400 searches a month" in demand.content[0].text  # type: ignore[union-attr]
            trends = await c.call_tool("google_trends", {"keywords": ["pineapple tarts"]})
            assert "Busiest week starting" in trends.content[0].text  # type: ignore[union-attr]

    anyio.run(go)
    with get_sessionmaker()() as s:
        assert s.query(UsageEvent).filter(UsageEvent.provider == "dataforseo").count() == before + 3


def test_google_trends_reads_each_phrase_and_skips_missing_weeks() -> None:
    seen: list[httpx.Request] = []
    c = DataForSEOClient(transport=_recorded(seen), credentials="me@agency.sg:pw")
    trends, cost = c.trends(["pineapple tarts", " ", "pineapple tarts singapore", "a", "b", "c", "d"])
    task = json.loads(seen[0].content)[0]
    assert task["keywords"] == ["pineapple tarts", "pineapple tarts singapore", "a", "b", "c"]  # five at most
    assert task["location_code"] == dataforseo.SINGAPORE and task["time_range"] == "past_12_months"
    assert seen[0].url.path.endswith("/keywords_data/google_trends/explore/live") and cost == 0.009
    assert [t.keyword for t in trends] == ["pineapple tarts", "pineapple tarts singapore"]
    assert (
        trends[0].points[2] == ("2026-01-11", 100) and len(trends[0].points) == 8
    )  # the missing week left out


def test_a_trend_is_described_in_words_a_person_can_check() -> None:
    rising = dataforseo.trend_note(
        [("w1", 20), ("w2", 25), ("w3", 30), ("w4", 60), ("w5", 66), ("w6", 70), ("w7", 74)]
    )
    assert rising.startswith("Busiest week starting w7 (interest 74 of 100); year average 49")
    assert "last four weeks average 68; rising" in rising
    assert "falling" in dataforseo.trend_note(
        [("a", 100), ("b", 90), ("c", 80), ("d", 10), ("e", 10), ("f", 10), ("g", 10)]
    )
    assert "steady" in dataforseo.trend_note([("a", 50), ("b", 50), ("c", 50), ("d", 50)])
