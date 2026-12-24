"""Print a one-time link to set a password, for someone locked out (ADR-0080).

Admins make these links on the Team page. This script is for when nobody can sign in, for example
the only admin forgot their password. Run it where the backend runs (on App Platform: Apps → your
app → Console → backend):

    python scripts/account_link.py person@example.com

The person must already have an account. The link works once, for ATHENA_ACCOUNT_LINK_DAYS days.
"""

from __future__ import annotations

import sys

from sqlalchemy import select

from athena.auth import accounts
from athena.config import get_settings
from athena.db.engine import get_sessionmaker
from athena.db.tables import AppUser, AuditEvent


def main(argv: list[str]) -> int:
    if len(argv) != 1:
        print(__doc__)
        return 2
    email = accounts.normalise_email(argv[0])
    settings = get_settings()
    with get_sessionmaker().begin() as db:
        user = db.scalar(select(AppUser).where(AppUser.username == email))
        if user is None or not user.is_active:
            print(f"No active account for {email}.", file=sys.stderr)
            return 1
        token = accounts.make_link(db, user, "reset", "console script", settings)
        db.add(AuditEvent(actor="console script", action="team.reset_link", target=str(user.id), detail={}))
    url = accounts.link_url(token, settings)
    if not settings.public_url:
        url = f"<your app address>{url}"
    print(url)
    return 0


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
