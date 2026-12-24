"""Sign-in, sign-out, first-run setup and the signed-in user (ADR-0080)."""

from datetime import UTC, datetime
from typing import Annotated

from fastapi import APIRouter, Cookie, HTTPException, Request, Response, status
from fastapi.responses import RedirectResponse
from sqlalchemy import delete, select

from athena.api.deps import AppSettings, DbSession, SignedIn, client_ip
from athena.api.views import CurrentView
from athena.auth import accounts, google
from athena.auth.passwords import burn_time, hash_password, verify_password
from athena.auth.sessions import COOKIE_NAME, create_session, end_session
from athena.auth.throttle import is_locked, record_attempt
from athena.config import Settings
from athena.db.tables import AppUser, AuditEvent, StaffSession
from athena.schemas.api import (
    AccountLinkInfo,
    AuthMethods,
    LoginRequest,
    Me,
    SetPasswordRequest,
    SetupRequest,
)

router = APIRouter(prefix="/api/auth", tags=["auth"])


def _me(user: AppUser, working_as: str | None) -> Me:
    return Me.model_validate(
        {
            "username": user.username,
            "display_name": user.display_name,
            "role": user.role,
            "working_as": working_as,
        }
    )


@router.post("/login", response_model=Me)
def login(
    body: LoginRequest, request: Request, response: Response, db: DbSession, settings: AppSettings
) -> Me:
    ip = client_ip(request)
    email = accounts.normalise_email(body.username)
    if is_locked(db, email, ip, settings):
        raise HTTPException(
            status.HTTP_429_TOO_MANY_REQUESTS,
            f"Too many failed attempts. Try again in {settings.login_window_minutes} minutes.",
        )
    user = db.scalar(select(AppUser).where(AppUser.username == email, AppUser.is_active.is_(True)))
    if user is None or not user.password_hash:
        burn_time(body.password)
        ok = False
    else:
        ok = verify_password(user.password_hash, body.password)
    record_attempt(db, email, ip, ok)
    if not ok or user is None:
        db.commit()  # keep the failed attempt even though the request fails
        raise HTTPException(status.HTTP_401_UNAUTHORIZED, "That email and password do not match.")
    return _sign_in(db, user, response, settings)


def _sign_in(db: DbSession, user: AppUser, response: Response, settings: Settings) -> Me:
    note = accounts.first_name(user)
    _set_session_cookie(response, create_session(db, user, settings, actor_note=note), settings)
    return _me(user, note)


@router.post("/setup", response_model=Me)
def setup(body: SetupRequest, response: Response, db: DbSession, settings: AppSettings) -> Me:
    """Create the first admin on a fresh install; refused once any admin exists (ADR-0080)."""
    accounts.lock_setup(db)
    if not accounts.setup_needed(db):
        raise HTTPException(status.HTTP_409_CONFLICT, "Athena is already set up. Sign in instead.")
    email = accounts.normalise_email(body.email)
    user = db.scalar(select(AppUser).where(AppUser.username == email))
    if user is None:
        user = AppUser(username=email, display_name=body.display_name.strip(), role="admin")
        db.add(user)
    user.display_name, user.role, user.is_active = body.display_name.strip(), "admin", True
    user.password_hash = hash_password(body.password)
    db.flush()
    db.add(AuditEvent(actor=email, action="auth.setup", target=str(user.id), detail={"role": "admin"}))
    return _sign_in(db, user, response, settings)


@router.get("/link", response_model=AccountLinkInfo)
def link_info(token: str, db: DbSession) -> AccountLinkInfo:
    """Who an invite or reset link is for; 404 when it is used, expired or unknown."""
    found = accounts.open_link(db, token)
    if found is None:
        raise HTTPException(
            status.HTTP_404_NOT_FOUND,
            "This link has expired or was already used. Ask an admin for a new one.",
        )
    link, user = found
    return AccountLinkInfo.model_validate(
        {"email": user.username, "display_name": user.display_name, "purpose": link.purpose}
    )


@router.post("/password", response_model=Me)
def set_password(body: SetPasswordRequest, response: Response, db: DbSession, settings: AppSettings) -> Me:
    """Choose a password from an invite or reset link, then sign in."""
    found = accounts.open_link(db, body.token)
    if found is None:
        raise HTTPException(
            status.HTTP_404_NOT_FOUND,
            "This link has expired or was already used. Ask an admin for a new one.",
        )
    link, user = found
    link.used_at = datetime.now(UTC)
    user.password_hash = hash_password(body.password)
    db.execute(delete(StaffSession).where(StaffSession.user_id == user.id))  # a reset ends old sessions
    db.add(
        AuditEvent(
            actor=user.username, action=f"auth.password_{link.purpose}", target=str(user.id), detail={}
        )
    )
    db.flush()
    return _sign_in(db, user, response, settings)


def _set_session_cookie(response: Response, token: str, settings: Settings) -> None:
    response.set_cookie(
        COOKIE_NAME,
        token,
        max_age=settings.session_absolute_hours * 3600,
        httponly=True,
        secure=settings.cookie_secure,
        samesite="lax",
        path="/",
    )


@router.get("/methods", response_model=AuthMethods)
def methods(db: DbSession, settings: AppSettings) -> AuthMethods:
    """Which sign-in methods are set up, and whether the setup screen is needed."""
    return AuthMethods(password=True, google=google.enabled(settings), setup_needed=accounts.setup_needed(db))


def _redirect_uri(request: Request, settings: Settings) -> str:
    if settings.public_url:
        return settings.public_url.rstrip("/") + google.CALLBACK_PATH
    proto = request.headers.get("x-forwarded-proto", request.url.scheme)
    return f"{proto}://{request.url.netloc}{google.CALLBACK_PATH}"


def _back_to_sign_in(error: str) -> RedirectResponse:
    r = RedirectResponse(f"/sign-in/?error={error}", status_code=status.HTTP_303_SEE_OTHER)
    r.delete_cookie(google.FLOW_COOKIE, path="/api/auth/google")
    return r


@router.get("/google/start")
def google_start(request: Request, settings: AppSettings) -> RedirectResponse:
    if not google.enabled(settings):
        return _back_to_sign_in("google_not_set_up")
    url, flow = google.start(settings, _redirect_uri(request, settings))
    r = RedirectResponse(url, status_code=status.HTTP_303_SEE_OTHER)
    # Lax, so the cookie comes back on Google's top-level redirect to the callback.
    r.set_cookie(
        google.FLOW_COOKIE,
        flow.cookie(),
        max_age=600,
        httponly=True,
        secure=settings.cookie_secure,
        samesite="lax",
        path="/api/auth/google",
    )
    return r


@router.get("/google/callback")
def google_callback(
    request: Request,
    db: DbSession,
    settings: AppSettings,
    code: str = "",
    state: str = "",
    error: str = "",
    flow_cookie: Annotated[str | None, Cookie(alias=google.FLOW_COOKIE)] = None,
) -> RedirectResponse:
    flow = google.Flow.from_cookie(flow_cookie)
    if error or not code or flow is None or not google.enabled(settings):
        return _back_to_sign_in("google_cancelled" if error else "google_failed")
    try:
        email, name = google.finish(
            settings, flow, code=code, state=state, redirect_uri=_redirect_uri(request, settings)
        )
    except google.GoogleSignInError as exc:
        db.add(
            AuditEvent(
                actor="google", action="auth.google_refused", target="google", detail={"reason": str(exc)}
            )
        )
        db.commit()
        return _back_to_sign_in("google_not_allowed" if exc.code == "not_allowed" else "google_failed")
    # Only people an admin has added may sign in with Google (ADR-0080); the Team page is the list.
    user = db.scalar(select(AppUser).where(AppUser.username == email, AppUser.is_active.is_(True)))
    if user is None:
        db.add(
            AuditEvent(
                actor=email,
                action="auth.google_refused",
                target="google",
                detail={"reason": "not on the team"},
            )
        )
        db.commit()
        return _back_to_sign_in("google_not_allowed")
    if not user.display_name:
        user.display_name = name
    token = create_session(db, user, settings, actor_note=accounts.first_name(user))
    db.add(
        AuditEvent(actor=email, action="auth.google_sign_in", target=str(user.id), detail={"role": user.role})
    )
    r = RedirectResponse("/", status_code=status.HTTP_303_SEE_OTHER)
    r.delete_cookie(google.FLOW_COOKIE, path="/api/auth/google")
    _set_session_cookie(r, token, settings)
    return r


@router.post("/logout", status_code=status.HTTP_204_NO_CONTENT)
def logout(
    response: Response,
    db: DbSession,
    athena_session: Annotated[str | None, Cookie(alias=COOKIE_NAME)] = None,
) -> None:
    if athena_session:
        end_session(db, athena_session)
    response.delete_cookie(COOKIE_NAME, path="/")


@router.get("/me", response_model=Me)
def me(signed_in: SignedIn, view: CurrentView) -> Me:
    user, session = signed_in
    out = _me(user, session.actor_note)
    out.view = view
    return out
