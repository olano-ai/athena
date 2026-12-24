"""A small Model Context Protocol client over Streamable HTTP (ADR-0074).

One JSON-RPC request per POST; the server answers with JSON or with a short event stream, whose
``data:`` lines carry the messages. ``initialize`` returns a session id that later requests carry.
Only what Athena needs: initialize, tools/list and tools/call. Tool results are untrusted input.
"""

from __future__ import annotations

import itertools
import json
from dataclasses import dataclass, field
from typing import Any

import httpx


class MCPError(Exception):
    """The server refused the request or answered with a JSON-RPC error."""


class MCPUnauthorized(MCPError):
    """The access token was refused: refresh it, or the user connects again."""


@dataclass(frozen=True)
class MCPTool:
    name: str
    description: str
    input_schema: dict[str, Any]
    read_only: bool  # the server's readOnlyHint; unknown counts as not read-only


def _messages(r: httpx.Response) -> list[dict[str, Any]]:
    kind = r.headers.get("content-type", "").split(";")[0].strip().lower()
    if kind == "text/event-stream":
        out: list[dict[str, Any]] = []
        for line in r.text.splitlines():
            if line.startswith("data:"):
                payload = line[5:].strip()
                if payload:
                    out.append(json.loads(payload))
        return out
    body = r.json() if r.content else None
    if isinstance(body, list):
        return [m for m in body if isinstance(m, dict)]  # pyright: ignore[reportUnknownVariableType]
    return [body] if isinstance(body, dict) else []


def _tool(raw: dict[str, Any]) -> MCPTool:
    notes = raw.get("annotations")
    schema = raw.get("inputSchema")
    return MCPTool(
        name=str(raw["name"]),
        description=str(raw.get("description") or "")[:600],
        input_schema=schema if isinstance(schema, dict) else {},  # pyright: ignore[reportUnknownArgumentType]
        read_only=bool(notes.get("readOnlyHint")) if isinstance(notes, dict) else False,  # pyright: ignore[reportUnknownMemberType]
    )


@dataclass
class MCPClient:
    url: str
    token: str
    protocol_version: str = "2025-06-18"
    transport: httpx.BaseTransport | None = None
    timeout_s: float = 120.0
    session_id: str | None = None
    _ids: itertools.count[int] = field(default_factory=lambda: itertools.count(1))

    def _post(self, payload: dict[str, Any]) -> httpx.Response:
        headers = {
            "Authorization": f"Bearer {self.token}",
            "Accept": "application/json, text/event-stream",
            "Content-Type": "application/json",
            "MCP-Protocol-Version": self.protocol_version,
        }
        if self.session_id:
            headers["Mcp-Session-Id"] = self.session_id
        try:
            with httpx.Client(transport=self.transport, timeout=self.timeout_s) as http:
                r = http.post(self.url, headers=headers, json=payload)
        except httpx.HTTPError as exc:
            raise MCPError(f"Higgsfield could not be reached ({type(exc).__name__}).") from exc
        if r.status_code == 401:
            raise MCPUnauthorized("Higgsfield refused the connection's token.")
        if r.status_code >= 400:
            raise MCPError(f"Higgsfield answered {r.status_code}.")
        return r

    def _request(self, method: str, params: dict[str, Any] | None = None) -> dict[str, Any]:
        rid = next(self._ids)
        r = self._post({"jsonrpc": "2.0", "id": rid, "method": method, "params": params or {}})
        if method == "initialize" and r.headers.get("mcp-session-id"):
            self.session_id = r.headers["mcp-session-id"]
        for m in _messages(r):
            if m.get("id") != rid:
                continue
            if "error" in m:
                err = m["error"] if isinstance(m["error"], dict) else {}
                raise MCPError(str(err.get("message") or "the tool call failed")[:300])  # pyright: ignore[reportUnknownMemberType, reportUnknownArgumentType]
            result = m.get("result")
            return result if isinstance(result, dict) else {}  # pyright: ignore[reportUnknownVariableType]
        raise MCPError(f"Higgsfield sent no answer to {method}.")

    def initialize(self) -> dict[str, Any]:
        result = self._request(
            "initialize",
            {
                "protocolVersion": self.protocol_version,
                "capabilities": {},
                "clientInfo": {"name": "athena", "version": "1"},
            },
        )
        self._post({"jsonrpc": "2.0", "method": "notifications/initialized"})
        return result

    def list_tools(self) -> list[MCPTool]:
        tools: list[MCPTool] = []
        cursor: str | None = None
        for _ in range(20):  # pages
            result = self._request("tools/list", {"cursor": cursor} if cursor else {})
            for raw in result.get("tools") or []:
                if isinstance(raw, dict) and raw.get("name"):  # pyright: ignore[reportUnknownMemberType]
                    tools.append(_tool(raw))  # pyright: ignore[reportUnknownArgumentType]
            cursor = result.get("nextCursor")
            if not cursor:
                break
        return tools

    def call(self, name: str, arguments: dict[str, Any]) -> dict[str, Any]:
        return self._request("tools/call", {"name": name, "arguments": arguments})
