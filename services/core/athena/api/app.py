"""FastAPI application factory."""

from fastapi import FastAPI
from sqlalchemy import text

from athena.actions import ActionCancelled
from athena.api.deps import DbSession
from athena.api.routes_actions import cancelled_handler, track_actions
from athena.api.routes_actions import router as actions_router
from athena.api.routes_assets import router as assets_router
from athena.api.routes_assistant import router as assistant_router
from athena.api.routes_auth import router as auth_router
from athena.api.routes_auto import router as auto_router
from athena.api.routes_brand import router as brand_router
from athena.api.routes_campaigns import router as campaigns_router
from athena.api.routes_clients import router as clients_router
from athena.api.routes_competitors import router as competitors_router
from athena.api.routes_funding import router as funding_router
from athena.api.routes_gates import router as gates_router
from athena.api.routes_higgsfield import router as higgsfield_router
from athena.api.routes_impact import router as impact_router
from athena.api.routes_integrations import router as integrations_router
from athena.api.routes_kits import router as kits_router
from athena.api.routes_media import router as media_router
from athena.api.routes_models import router as models_router
from athena.api.routes_ops import router as ops_router
from athena.api.routes_plan import router as plan_router
from athena.api.routes_posts import router as posts_router
from athena.api.routes_presets import router as presets_router
from athena.api.routes_public import router as public_router
from athena.api.routes_publish import router as publish_router
from athena.api.routes_reels import router as reels_router
from athena.api.routes_review import router as review_router
from athena.api.routes_schedule import router as schedule_router
from athena.api.routes_settings import router as settings_router
from athena.api.routes_spend import router as spend_router
from athena.api.routes_studio import router as studio_router
from athena.api.routes_suggestions import router as suggestions_router
from athena.api.routes_team import router as team_router
from athena.api.routes_video import router as video_router
from athena.api.routes_video_hooks import router as video_hooks_router
from athena.observability import configure_logging, request_ids
from athena.schemas.api import Health
from athena.tracing import configure_tracing


def create_app() -> FastAPI:
    app = FastAPI(
        title="Athena API",
        version="0.1.0",
        docs_url="/api/docs",
        openapi_url="/api/openapi.json",
        redoc_url=None,
    )
    configure_logging()
    configure_tracing("athena-backend")
    app.middleware("http")(track_actions)  # ADR-0067: live steps for a request a person waits on
    app.middleware("http")(request_ids)  # ADR-0021: X-Request-Id on every answer and log line
    app.add_exception_handler(ActionCancelled, cancelled_handler)

    @app.get("/api/health", response_model=Health, tags=["health"])
    def health(db: DbSession) -> Health:  # pyright: ignore[reportUnusedFunction]
        db.execute(text("select 1"))
        # ADR-0019: the connection carries the organisation, so row-level security lets its rows through.
        tenant = db.execute(text("select current_setting('app.tenant_id', true)")).scalar()
        return Health(status="ok", database="ok", tenant="ok" if tenant else "missing")

    app.include_router(auth_router)
    app.include_router(actions_router)
    app.include_router(clients_router)
    app.include_router(competitors_router)
    app.include_router(suggestions_router)
    app.include_router(campaigns_router)
    app.include_router(plan_router)
    app.include_router(gates_router)
    app.include_router(spend_router)
    app.include_router(publish_router)
    app.include_router(team_router)
    app.include_router(assets_router)
    app.include_router(impact_router)
    app.include_router(kits_router)
    app.include_router(higgsfield_router)
    app.include_router(media_router)
    app.include_router(auto_router)
    app.include_router(ops_router)
    app.include_router(video_router)
    app.include_router(video_hooks_router)
    app.include_router(reels_router)
    app.include_router(presets_router)
    app.include_router(funding_router)
    app.include_router(schedule_router)
    app.include_router(brand_router)
    app.include_router(posts_router)
    app.include_router(assistant_router)
    app.include_router(studio_router)
    app.include_router(settings_router)
    app.include_router(models_router)
    app.include_router(integrations_router)
    app.include_router(public_router)
    app.include_router(review_router)
    return app


app = create_app()
