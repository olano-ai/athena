"""The address Higgsfield tells when a clip ends (ADR-0008, ADR-0047).

Each submission carries ``hf_webhook=<this address>``. The address names the clip's work item and a
signature only Athena can make, so a stranger cannot make Athena look at somebody else's clip. The
message itself is a hint and is never trusted: on receipt Athena asks Higgsfield for the request's
status. Without the app's public HTTPS address or the encryption key there is no address, nothing is
sent, and the per-minute reconciler does the work alone.
"""

from __future__ import annotations

import hashlib
import hmac
import uuid
from urllib.parse import urlencode

from athena.config import get_settings
from athena.secrets.crypto import SecretsUnavailable
from athena.secrets.providers import master_key

# Under /api because only /api reaches the backend on App Platform (infra/do/app.dev.yaml).
HOOK_PATH = "/api/hooks/video/higgsfield"


def _mac(item_id: str) -> str:
    return hmac.new(master_key(), f"athena:video-hook:{item_id}".encode(), hashlib.sha256).hexdigest()


def hook_url(item_id: uuid.UUID) -> str | None:
    """The webhook address for one clip, or None when Higgsfield could not reach it anyway."""
    public = get_settings().public_url.rstrip("/")
    if not public.startswith("https://"):
        return None
    try:
        sig = _mac(str(item_id))
    except SecretsUnavailable:
        return None
    return f"{public}{HOOK_PATH}?{urlencode({'item': str(item_id), 'sig': sig})}"


def valid(item_id: str, sig: str) -> bool:
    try:
        return hmac.compare_digest(_mac(item_id).encode(), sig.encode())
    except SecretsUnavailable:
        return False
