"""Google sign-in for named staff (ADR-0045, ADR-0052): OpenID Connect, authorisation code + PKCE.

The API does the whole flow, so the static web app needs no server. The ID token comes straight
from Google's token endpoint over TLS, which OpenID Connect Core 3.1.3.7 accepts in place of a
signature check; the issuer, audience, expiry, nonce and verified email are still checked. Only
allow-listed accounts get a session.
"""

from __future__ import annotations

import base64
import hashlib
import json
import secrets
import time
from dataclasses import dataclass
from typing import Any
from urllib.parse import urlencode

import httpx

from athena.config import Settings

AUTH_URL = "https://accounts.google.com/o/oauth2/v2/auth"
TOKEN_URL = "https://oauth2.googleapis.com/token"
ISSUERS = {"https://accounts.google.com", "accounts.google.com"}
CALLBACK_PATH = "/api/auth/google/callback"
FLOW_COOKIE = "athena_google_flow"

transport: httpx.BaseTransport | None = None  # tests inject a MockTransport


class GoogleSignInError(Exception):
    def __init__(self, code: str, message: str) -> None:
        super().__init__(message)
        self.code = code


@dataclass(frozen=True)
class Flow:
    state: str
    nonce: str
    verifier: str

    def cookie(self) -> str:
        return ".".join((self.state, self.nonce, self.verifier))

    @classmethod
    def from_cookie(cls, value: str | None) -> Flow | None:
        parts = (value or "").split(".")
        return cls(*parts) if len(parts) == 3 and all(parts) else None


def enabled(settings: Settings) -> bool:
    return bool(settings.google_client_id and settings.google_client_secret)


def start(settings: Settings, redirect_uri: str) -> tuple[str, Flow]:
    flow = Flow(secrets.token_urlsafe(24), secrets.token_urlsafe(24), secrets.token_urlsafe(48))
    challenge = (
        base64.urlsafe_b64encode(hashlib.sha256(flow.verifier.encode()).digest()).rstrip(b"=").decode()
    )
    query = {
        "client_id": settings.google_client_id,
        "redirect_uri": redirect_uri,
        "response_type": "code",
        "scope": "openid email profile",
        "state": flow.state,
        "nonce": flow.nonce,
        "code_challenge": challenge,
        "code_challenge_method": "S256",
        "prompt": "select_account",
    }
    return f"{AUTH_URL}?{urlencode(query)}", flow


def _claims(id_token: str) -> dict[str, Any]:
    try:
        payload = id_token.split(".")[1]
        return json.loads(base64.urlsafe_b64decode(payload + "=" * (-len(payload) % 4)))
    except (IndexError, ValueError) as exc:
        raise GoogleSignInError("failed", "Google's answer could not be read.") from exc


def finish(settings: Settings, flow: Flow, *, code: str, state: str, redirect_uri: str) -> tuple[str, str]:
    """Exchange the code; returns (email, name) for a verified Google account. Whether that person
    may sign in is the caller's check against the team (ADR-0080)."""
    if not secrets.compare_digest(state, flow.state):
        raise GoogleSignInError("failed", "The sign-in did not match this browser. Try again.")
    with httpx.Client(transport=transport, timeout=15) as http:
        try:
            r = http.post(
                TOKEN_URL,
                data={
                    "code": code,
                    "client_id": settings.google_client_id,
                    "client_secret": settings.google_client_secret,
                    "redirect_uri": redirect_uri,
                    "grant_type": "authorization_code",
                    "code_verifier": flow.verifier,
                },
            )
        except httpx.HTTPError as exc:
            raise GoogleSignInError("failed", "Google could not be reached.") from exc
    if r.status_code != 200 or "id_token" not in r.json():
        raise GoogleSignInError("failed", f"Google refused the sign-in ({r.status_code}).")
    c = _claims(str(r.json()["id_token"]))
    if c.get("iss") not in ISSUERS or c.get("aud") != settings.google_client_id:
        raise GoogleSignInError("failed", "The sign-in was not issued for Athena.")
    if not isinstance(c.get("exp"), int | float) or c["exp"] < time.time():
        raise GoogleSignInError("failed", "The sign-in expired. Try again.")
    if not secrets.compare_digest(str(c.get("nonce", "")), flow.nonce):
        raise GoogleSignInError("failed", "The sign-in did not match this browser. Try again.")
    email = str(c.get("email", "")).lower()
    if not email or c.get("email_verified") is not True:
        raise GoogleSignInError("not_allowed", "That Google account has no verified email.")
    return email, str(c.get("name") or email.split("@")[0])
