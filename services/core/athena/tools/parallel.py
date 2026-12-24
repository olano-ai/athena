"""Parallel web search and page reading (ADR-0010 as amended): Parallel's free MCP server first, the
paid API with a key only when the free one fails (the owner's choice, 2026-11-08). Settings, Web search
can put the paid key first instead, or use the paid key only (ADR-0057).

Results are untrusted web content (ADR-0023): they go into prompts only through
athena.llm.quote_untrusted, and URLs from them are fetched only through athena.tools.fetch.
Free keyless use is rate-limited; with ATHENA_PARALLEL_API_KEY (or a key in Settings) a failed free call
is retried on the API, at about US$0.001 per search and per page (checked 2026-11-08), metered by the
caller from ``ParallelClient.paid``.
"""

from __future__ import annotations

import json
import threading
from collections.abc import Callable
from dataclasses import dataclass, field
from typing import Any

import httpx

from athena.config import get_settings
from athena.db.engine import get_sessionmaker
from athena.secrets import providers as creds

API_URL = "https://api.parallel.ai/v1/search"
EXTRACT_URL = "https://api.parallel.ai/v1/extract"
PROTOCOL = "2025-06-18"


class ParallelError(Exception):
    pass


def _detail(r: httpx.Response) -> str:
    """A short reason from an error reply, for staff (never contains the key)."""
    try:
        body = r.json()
        detail = body.get("detail") or body.get("error") or body.get("message") or body
    except ValueError:
        detail = r.text
    return " ".join(str(detail).split())[:160]


def _sse_json(text: str) -> dict[str, Any]:
    """The JSON-RPC message from a Streamable HTTP reply, sent either as JSON or as SSE."""
    text = text.strip()
    try:
        if text.startswith("{"):
            return json.loads(text)
        # An SSE event's data may span several "data:" lines, joined with newlines; events end at a
        # blank line. Long results (a fetched page) arrive split this way.
        for event in text.replace("\r\n", "\n").replace("\r", "\n").split("\n\n"):
            # Split on real newlines only: str.splitlines() also breaks on U+2028 and friends, which
            # appear inside page text in the JSON.
            lines = [ln.removesuffix("\r") for ln in event.split("\n")]
            data = [ln[5:].removeprefix(" ") for ln in lines if ln.startswith("data:")]
            if data:
                return json.loads("\n".join(data))
    except ValueError as exc:
        raise ParallelError("the free server sent an unreadable reply") from exc
    raise ParallelError("empty reply")


@dataclass
class ParallelClient:
    """Parallel's free server first, the paid API (with a key) only when the free one fails.

    The free server is rate-limited but costs nothing, so it serves by default; a key is the fallback
    for when it refuses or is down. ``paid`` records which calls went to the paid API, for metering.
    """

    transport: httpx.BaseTransport | None = None
    timeout_s: float = 30.0
    paid: set[str] = field(default_factory=set[str])
    _lock: threading.Lock = field(default_factory=threading.Lock, repr=False)

    def _key(self) -> str | None:
        with get_sessionmaker()() as session:
            resolved = creds.resolve(session, "parallel")
        return resolved.value.get_secret_value() if resolved else None

    def _order(self) -> str:
        """The order chosen in Settings, else ATHENA_PARALLEL_FREE_FIRST (ADR-0057)."""
        from athena.app_settings import web_search_order

        try:
            with get_sessionmaker()() as session:
                return web_search_order(session)
        except Exception:  # noqa: BLE001 - no database (a script, a test seam): use the default
            return "free_first" if get_settings().parallel_free_first else "paid_first"

    def _paid_only(
        self, http: httpx.Client, label: str, paid: Callable[[httpx.Client, str], Any], key: str | None | bool
    ) -> Any:
        """ "Paid key only" in Settings: the API with the key, never the free server."""
        api_key = self._key() if key is True else (key or None)
        if not api_key:
            raise ParallelError(
                "Settings, Web search is set to use the paid key only, and no Parallel key is saved: add "
                "one under Settings, Providers, or choose the free server first"
            )
        try:
            out = paid(http, api_key)
        except httpx.HTTPError as exc:
            raise ParallelError(f"the API could not be reached ({type(exc).__name__})") from exc
        with self._lock:
            self.paid.add(label)
        return out

    def _either(
        self,
        label: str,
        free: Callable[[httpx.Client], Any],
        paid: Callable[[httpx.Client, str], Any],
        key: str | None | bool,
    ) -> Any:
        """Run the free call; on failure, the paid one if there is a key. Errors name both reasons.

        With "Paid key first" chosen in Settings (or ATHENA_PARALLEL_FREE_FIRST=false) and a key set,
        the paid API goes first and the free server is the fallback instead; with "Paid key only" the
        free server is not used at all (ADR-0057). ``key=None`` always means the free server only.
        """
        order = self._order() if key is not None else "free_first"
        with httpx.Client(transport=self.transport, timeout=self.timeout_s) as http:
            if order == "paid_only":
                return self._paid_only(http, label, paid, key)
            if order == "paid_first":
                api_key = self._key() if key is True else (key or None)
                if api_key:
                    try:
                        out = paid(http, api_key)
                    except (ParallelError, httpx.HTTPError):
                        pass  # the free server below is the fallback
                    else:
                        with self._lock:
                            self.paid.add(label)
                        return out
            try:
                return free(http)
            except (ParallelError, httpx.HTTPError) as exc:
                free_failure = (
                    str(exc) if isinstance(exc, ParallelError) else f"unreachable ({type(exc).__name__})"
                )
            api_key = self._key() if key is True else (key or None)
            if not api_key:
                raise ParallelError(f"the free server: {free_failure} (no paid key to fall back on)")
            try:
                out = paid(http, api_key)
            except httpx.HTTPError as exc:
                raise ParallelError(
                    f"the free server: {free_failure}; the API could not be reached ({type(exc).__name__})"
                ) from exc
            except ParallelError as exc:
                raise ParallelError(f"the free server: {free_failure}; {exc}") from exc
            with self._lock:
                self.paid.add(label)
            return out

    def search(
        self, objective: str, queries: list[str], *, max_results: int = 5, key: str | None | bool = True
    ) -> list[dict[str, Any]]:
        """Search the web. ``key=True`` looks the fallback key up; ``key=None`` uses the free server only."""

        def free(http: httpx.Client) -> list[dict[str, Any]]:
            out = self._keyless(http, "web_search", {"objective": objective, "search_queries": queries})
            return list(out.get("results", []))

        def paid(http: httpx.Client, api_key: str) -> list[dict[str, Any]]:
            r = http.post(
                API_URL,
                headers={"x-api-key": api_key},
                json={
                    "objective": objective,
                    "search_queries": queries,
                    "advanced_settings": {"max_results": max_results},
                },
            )
            if r.status_code != 200:
                raise ParallelError(f"the API answered {r.status_code}: {_detail(r)}")
            return list(r.json().get("results", []))

        return self._either(objective, free, paid, key)

    def extract(
        self, url: str, objective: str | None = None, *, key: str | None | bool = True
    ) -> tuple[str, str]:
        """A page's title and text as markdown (free web_fetch first, the paid Extract API as fallback)."""

        def first(body: dict[str, Any]) -> tuple[str, str]:
            results = body.get("results") or []
            if not results:
                errors = body.get("errors") or [{}]
                raise ParallelError(f"could not read the page ({errors[0].get('error_type', 'no result')})")
            r = results[0]
            text = r.get("full_content") or "\n\n".join(str(x) for x in r.get("excerpts") or [])
            if not str(text).strip():
                raise ParallelError("the page had no readable text")
            return str(r.get("title") or url), str(text)

        def free(http: httpx.Client) -> tuple[str, str]:
            args: dict[str, Any] = {"urls": [url], "full_content": True}
            if objective:
                args["objective"] = objective
            return first(self._keyless(http, "web_fetch", args))

        def paid(http: httpx.Client, api_key: str) -> tuple[str, str]:
            body: dict[str, Any] = {"urls": [url], "advanced_settings": {"full_content": True}}
            if objective:
                body["objective"] = objective
            r = http.post(EXTRACT_URL, headers={"x-api-key": api_key}, json=body)
            if r.status_code != 200:
                raise ParallelError(f"the API answered {r.status_code}: {_detail(r)}")
            return first(r.json())

        return self._either(url, free, paid, key)

    def _keyless(self, http: httpx.Client, tool: str, arguments: dict[str, Any]) -> dict[str, Any]:
        url = creds.provider_catalogue()["parallel"].keyless or "https://mcp.parallel.ai/mcp"
        headers = {"accept": "application/json, text/event-stream", "mcp-protocol-version": PROTOCOL}
        init = http.post(
            url,
            headers=headers,
            json={
                "jsonrpc": "2.0",
                "id": 1,
                "method": "initialize",
                "params": {
                    "protocolVersion": PROTOCOL,
                    "capabilities": {},
                    "clientInfo": {"name": "athena", "version": "0.1"},
                },
            },
        )
        if init.status_code != 200:
            raise ParallelError(f"the free server answered {init.status_code}")
        session = init.headers.get("mcp-session-id")
        if session:
            headers["mcp-session-id"] = session
        http.post(url, headers=headers, json={"jsonrpc": "2.0", "method": "notifications/initialized"})
        r = http.post(
            url,
            headers=headers,
            json={
                "jsonrpc": "2.0",
                "id": 2,
                "method": "tools/call",
                "params": {"name": tool, "arguments": arguments},
            },
        )
        if r.status_code != 200:
            raise ParallelError(f"the free server answered {r.status_code}")
        message = _sse_json(r.text)
        if "error" in message or message.get("result", {}).get("isError"):
            raise ParallelError("the free server refused the search (rate limit or bad request)")
        try:
            content = message["result"]["content"]
            return dict(json.loads(content[0]["text"]))
        except (IndexError, KeyError, ValueError, TypeError) as exc:
            raise ParallelError("the free server sent an unexpected reply") from exc
