"""The assistant reaches everything Athena's API offers (ADR-0079), as the signed-in person.

- ``api_read``: a GET of any endpoint in the catalogue, sent in-process with the person's own session,
  so roles and client assignments apply exactly as on the screens (ADR-0019, ADR-0032).
- ``api_call``: any other method, only ever as a proposal the person applies (ADR-0035). The web app
  sends it through ``packages/api-client``.

The catalogue is built from the app's own OpenAPI, so a new endpoint is reachable from the chat the day
it ships; the few that are not are listed in EXCLUDED with the reason (a test keeps that honest).

Secrets never pass through a model (ADR-0028, CLAUDE.md rule 11): request fields that carry one are
listed in SECRET_INPUTS and must hold the placeholder ASK, which the card replaces with what the person
types; responses that return one (a new API key, a webhook signing secret) are listed in SECRET_OUTPUTS
and scrubbed before anything is shown to a model.
"""

from __future__ import annotations

import json
import re
from dataclasses import dataclass
from functools import lru_cache
from typing import Any

ASK = "<ask the person>"

# Paths the assistant never reaches, with why. Prefix match on the path template.
EXCLUDED: dict[str, str] = {
    "/api/auth/": "signing in and out belongs to the person, not the assistant",
    "/api/assistant/": "the assistant's own conversation (no calls to itself)",
    "/api/review/": "the client's signed review page, for clients, not staff",
    "/api/v1/": "the public API, which uses API keys rather than a staff session",
    "/api/hooks/": "provider callbacks (webhooks), signed by the provider",
    "/api/me/higgsfield/callback": "the browser's return from Higgsfield's sign-in page",
    "/api/health": "the load balancer's check",
    "/api/blob": "file bytes, not something to read in a chat",
}
# Endpoints that return a file rather than JSON: the assistant links to them instead of reading them.
FILES = re.compile(r"(\.csv|/logo|/download|/file|/preview|/thumb)(/|$)")

# Request fields that carry a secret: the model must leave them as ASK; the card asks the person.
SECRET_INPUTS: dict[tuple[str, str], tuple[str, ...]] = {
    ("PUT", "/api/settings/providers/{provider}/key"): ("value",),
    ("PUT", "/api/clients/{client_id}/meta"): ("token",),
}
# Response fields that carry a secret shown once: kept out of anything a model sees.
SECRET_OUTPUTS = frozenset({"key", "secret", "token", "password", "value", "one_time_link"})
SECRET_RESPONSES: dict[tuple[str, str], tuple[str, ...]] = {
    ("POST", "/api/settings/api-keys"): ("key",),
    ("POST", "/api/settings/api-keys/{key_id}/rotate"): ("key",),
    ("POST", "/api/settings/webhooks"): ("secret",),
    ("POST", "/api/settings/webhooks/{endpoint_id}/rotate-secret"): ("secret",),
    ("POST", "/api/team"): ("one_time_link",),  # an invite link signs a person in (ADR-0080)
    ("POST", "/api/team/{user_id}/link"): ("one_time_link",),
}

# Changes that may apply by themselves in Auto mode (ADR-0056): harmless, free and easy to undo.
# Everything else waits for the person's Apply, as the always-confirm list does for named actions.
AUTO_OK: frozenset[tuple[str, str]] = frozenset(
    {
        ("POST", "/api/suggestions/dismiss"),
        ("POST", "/api/ops/attention/handled"),
        ("POST", "/api/campaigns/{campaign_id}/feedback/read"),
        ("PUT", "/api/settings/web-search"),
    }
)


@dataclass(frozen=True)
class Endpoint:
    method: str
    path: str
    summary: str

    @property
    def pattern(self) -> re.Pattern[str]:
        return re.compile("^" + re.sub(r"\\\{[^}]+\\\}", "[^/]+", re.escape(self.path)) + "$")


def excluded(path: str) -> str | None:
    """Why a path is out of the assistant's reach, or None."""
    for prefix, why in EXCLUDED.items():
        if path == prefix.rstrip("/") or path.startswith(prefix):
            return why
    return None


@lru_cache
def catalogue() -> tuple[Endpoint, ...]:
    """Every endpoint the assistant may read or propose, from the app's own OpenAPI."""
    from athena.api.app import app

    out: list[Endpoint] = []
    for path, ops in app.openapi()["paths"].items():
        if excluded(path):
            continue
        for method, op in ops.items():
            summary = " ".join(str(op.get("description") or op.get("summary") or "").split())
            summary = summary.split(". ")[0][:100]
            out.append(Endpoint(method.upper(), path, summary))
    return tuple(sorted(out, key=lambda e: (e.path, e.method)))


def find(method: str, path: str) -> Endpoint | None:
    """The catalogue entry a path belongs to: ``/api/clients/abc`` is ``/api/clients/{client_id}``."""
    bare = path.split("?", 1)[0]
    for e in catalogue():
        if e.method == method.upper() and e.pattern.match(bare):
            return e
    return None


def listing() -> str:
    """The catalogue as the model reads it: one line per endpoint."""
    lines = []
    for e in catalogue():
        kind = " (a file: link to it, do not read it)" if FILES.search(e.path) else ""
        lines.append(f"  {e.method} {e.path}{' - ' + e.summary if e.summary else ''}{kind}")
    return "\n".join(lines)


def describe(method: str, path: str) -> str:
    """What one endpoint takes: its path and query parameters and the shape of its JSON body."""
    from athena.api.app import app

    entry = find(method, path) or next(
        (e for e in catalogue() if e.method == method.upper() and e.path == path), None
    )
    if entry is None:
        raise ApiAccessError(f"There is no {method.upper()} {path} in Athena's API; check the list.")
    spec = app.openapi()
    op = spec["paths"][entry.path][entry.method.lower()]
    schemas = spec.get("components", {}).get("schemas", {})

    def resolve(s: Any, depth: int = 0) -> Any:
        if depth > 8:
            return "..."
        if isinstance(s, dict):
            ref = s.get("$ref")  # pyright: ignore[reportUnknownMemberType]
            if isinstance(ref, str):
                return resolve(schemas.get(ref.rsplit("/", 1)[-1], {}), depth + 1)
            keep = {
                "type",
                "properties",
                "required",
                "items",
                "enum",
                "anyOf",
                "default",
                "maxLength",
                "description",
            }
            out_s: dict[str, Any] = {}
            for k, v in s.items():  # pyright: ignore[reportUnknownVariableType, reportUnknownMemberType]
                if k == "properties" and isinstance(v, dict):
                    out_s[k] = {name: resolve(f, depth + 1) for name, f in v.items()}  # pyright: ignore[reportUnknownVariableType, reportUnknownMemberType]
                elif k in keep:
                    out_s[str(k)] = resolve(v, depth + 1)  # pyright: ignore[reportUnknownArgumentType]
            return out_s
        if isinstance(s, list):
            return [resolve(v, depth + 1) for v in s]  # pyright: ignore[reportUnknownVariableType]
        return s

    params = [
        {"name": p.get("name"), "in": p.get("in"), "required": p.get("required", False)}
        for p in op.get("parameters", [])
        if p.get("in") != "cookie"
    ]
    body = (op.get("requestBody") or {}).get("content", {}).get("application/json", {}).get("schema")
    out: dict[str, Any] = {
        "endpoint": f"{entry.method} {entry.path}",
        "about": op.get("description") or op.get("summary") or "",
        "parameters": params,
    }
    if body:
        out["body"] = resolve(body)
    secret = SECRET_INPUTS.get((entry.method, entry.path))
    if secret:
        out["secret_fields"] = f'Leave {", ".join(secret)} as "{ASK}": the card asks the person for it.'
    return json.dumps(out, ensure_ascii=False, default=str)[:6000]


def scrub(value: Any) -> Any:
    """Drop fields that could hold a secret, at any depth, before a model sees a response."""
    if isinstance(value, dict):
        return {k: scrub(v) for k, v in value.items() if k.lower() not in SECRET_OUTPUTS}  # pyright: ignore[reportUnknownVariableType, reportUnknownMemberType]
    if isinstance(value, list):
        return [scrub(v) for v in value]  # pyright: ignore[reportUnknownVariableType]
    return value


class ApiAccessError(Exception):
    """Why the assistant cannot make this call, in words it can pass on."""


def read(path: str, session_cookie: str | None, *, limit: int = 6000) -> str:
    """GET ``path`` in-process as the person whose session this is, and return its JSON, scrubbed."""
    from fastapi.testclient import TestClient

    from athena.api.app import app
    from athena.auth.sessions import COOKIE_NAME

    if not path.startswith("/api/"):
        raise ApiAccessError("api_read takes an Athena API path starting with /api/, from the list.")
    why = excluded(path.split("?", 1)[0])
    if why:
        raise ApiAccessError(f"{path} is not available to the assistant: {why}.")
    entry = find("GET", path)
    if entry is None:
        raise ApiAccessError(f"There is no GET {path.split('?', 1)[0]} in Athena's API; check the list.")
    if FILES.search(entry.path):
        raise ApiAccessError(f"{path} is a file: give the person the link instead of reading it.")
    if not session_cookie:
        raise ApiAccessError("No signed-in session to read with.")
    # Not used as a context manager, so the app's startup does not run again for every read.
    http = TestClient(app, raise_server_exceptions=False, cookies={COOKIE_NAME: session_cookie})
    r = http.get(path)
    try:
        body: Any = r.json()
    except ValueError:
        body = r.text[:limit]
    if r.status_code >= 400:
        detail = body.get("detail") if isinstance(body, dict) else body  # pyright: ignore[reportUnknownMemberType]
        raise ApiAccessError(f"Athena answered {r.status_code}: {str(detail)[:300]}")
    return json.dumps(scrub(body), ensure_ascii=False, default=str)[:limit]


def check_call(method: str, path: str, body: Any) -> tuple[Endpoint, list[str]]:
    """Validate a proposed change; returns its endpoint and the fields the card must ask the person for."""
    method = method.upper()
    if method not in {"POST", "PUT", "PATCH", "DELETE"}:
        raise ApiAccessError("api_call is for changes (POST, PUT, PATCH, DELETE); read with api_read.")
    if not path.startswith("/api/"):
        raise ApiAccessError("api_call takes an Athena API path starting with /api/, from the list.")
    why = excluded(path.split("?", 1)[0])
    if why:
        raise ApiAccessError(f"{path} is not available to the assistant: {why}.")
    entry = find(method, path)
    if entry is None:
        raise ApiAccessError(f"There is no {method} {path.split('?', 1)[0]} in Athena's API; check the list.")
    if body is not None and not isinstance(body, dict):
        raise ApiAccessError("The body of an api_call is a JSON object.")
    secret = list(SECRET_INPUTS.get((method, entry.path), ()))
    for name in secret:
        if (body or {}).get(name) not in (None, "", ASK):  # pyright: ignore[reportUnknownMemberType]
            raise ApiAccessError(
                f"Leave '{name}' as \"{ASK}\": the card asks the person to type it, so it never passes "
                "through the chat."
            )
    return entry, secret


def auto_ok(method: str, path: str) -> bool:
    """Whether this change may apply by itself in Auto mode."""
    entry = find(method, path)
    return entry is not None and (entry.method, entry.path) in AUTO_OK
