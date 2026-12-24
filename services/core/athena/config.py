"""Runtime settings, read from environment variables (App Platform sets them; ADR-0051)."""

from functools import lru_cache
from pathlib import Path

from pydantic_settings import BaseSettings, SettingsConfigDict


def find_upwards(relative: str, start: Path | None = None) -> Path:
    """The nearest ``relative`` path in a parent of this package: the repository in development,
    /app in the container. Falls back to the closest candidate so a missing file fails on use,
    not on import."""
    here = (start or Path(__file__)).resolve()
    for parent in here.parents:
        if (parent / relative).exists():
            return parent / relative
    return here.parent / relative


class Settings(BaseSettings):
    model_config = SettingsConfigDict(env_prefix="ATHENA_", env_file=None)

    # Postgres connection string, for example postgresql://user:pass@host:5432/db
    database_url: str = "postgresql://postgres@127.0.0.1:54329/athena"
    # Connection pools are small: the dev database allows about 20 connections in all, shared by the
    # API process and the worker process (each with a SQLAlchemy pool and a queue pool), and by the
    # old container while App Platform swaps in a new one (ADR-0052).
    db_pool_size: int = 3
    db_max_overflow: int = 2
    db_pool_timeout_seconds: int = 15
    queue_pool_max: int = 2

    # Sign-in (ADR-0080): every person has a named account with their own password, made from an
    # invite link. Google sign-in is offered as well when both values are set; it signs in only people
    # an admin has already added. Invite and reset links last this many days.
    google_client_id: str = ""
    google_client_secret: str = ""
    account_link_days: int = 7
    # The app's public address, for OAuth redirect URIs. Empty: taken from the request.
    public_url: str = ""
    # Reminder emails (ADR-0016): the sender, e.g. "Athena <athena@your-domain>" on a domain verified
    # in Resend, and the days a gate may wait before each reminder. No sender: no emails are sent.
    email_from: str = ""
    reminder_after_days: str = "2,7"
    # A campaign waiting for a person this many days is archived: nothing is lost, it can be resumed.
    archive_after_days: int = 30

    # Session cookie (ADR-0045): idle and absolute lifetimes in hours.
    session_idle_hours: int = 12
    session_absolute_hours: int = 168
    cookie_secure: bool = True
    # Web search and page reading (ADR-0057): the default order, Parallel's free server first and the
    # paid key as the fallback, or false for the paid API first. Settings in the console override it.
    parallel_free_first: bool = True

    # Outbound webhooks and the read-only public API (ADR-0018). Off until the owner decides: ADR-0032
    # deferred both while Athena is an internal tool. Settings in the console override these.
    webhooks_enabled: bool = False
    public_api_enabled: bool = False

    # The signed client review link (ADR-0042). Off until an admin switches it on here or in Settings.
    # The signing key is derived from ATHENA_SECRETS_KEY, never stored.
    client_links_enabled: bool = False

    # Login throttling: failures allowed per window before a lockout.
    login_max_failures: int = 5
    login_window_minutes: int = 15

    # Run engine (ADR-0002). A running step heartbeats every step_heartbeat_seconds; the reaper
    # requeues it when the heartbeat is older than step_stale_after_seconds or the step has run past
    # its own timeout, and re-sends queued steps whose job went missing after step_requeue_after_seconds.
    step_heartbeat_seconds: float = 10.0
    step_stale_after_seconds: float = 45.0
    step_requeue_after_seconds: float = 120.0
    step_max_attempts: int = 5

    # Prompt files (ADR-0011) and the model routing table (ADR-0006). The container sets both paths.
    prompts_dir: str = str(find_upwards("prompts/README.md").parent)
    models_config: str = str(find_upwards("config/models.yaml"))

    # Master key for provider credentials stored in the console (ADR-0053): 32 random bytes,
    # url-safe base64. An App Platform secret; without it keys can only come from DigitalOcean.
    secrets_key: str = ""

    # File storage (ADR-0051): a private Spaces bucket when keys are set, else a local folder.
    spaces_key: str = ""
    spaces_secret: str = ""
    spaces_bucket: str = "athena-dev-files"
    spaces_region: str = "sgp1"
    local_blob_dir: str = "/tmp/athena-blobs"

    # Single agency organisation for now (ADR-0032); every tenant-scoped row carries it.
    tenant_id: str = "00000000-0000-0000-0000-000000000001"


@lru_cache
def get_settings() -> Settings:
    return Settings()
