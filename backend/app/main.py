"""OpsRecall FastAPI application entry point."""

from __future__ import annotations

import logging
from contextlib import asynccontextmanager

from fastapi import FastAPI, Request
from fastapi.middleware.cors import CORSMiddleware
from fastapi.responses import JSONResponse
from sqlalchemy.exc import OperationalError

from app.api import (
    admin,
    agents,
    analytics,
    auth,
    copilot,
    demo,
    deployments,
    health,
    incidents,
    investigations,
    memory,
    patterns,
    postmortems,
)
from app.config import get_settings
from app.services.band_service import get_band_service

logger = logging.getLogger(__name__)


@asynccontextmanager
async def lifespan(app: FastAPI):
    band = get_band_service()
    try:
        from app.agents import build_agent_adapters

        band.attach_adapters(build_agent_adapters(band))
        await band.start_agents()
    except Exception as exc:
        logger.info("Band agents not started on boot: %s", exc)
    yield
    await band.stop_agents()


def create_app() -> FastAPI:
    settings = get_settings()
    app = FastAPI(
        title="OpsRecall API",
        description="Self-Learning AI Incident Commander powered by Hindsight + Band AI",
        version="0.1.0",
        lifespan=lifespan,
    )

    app.add_middleware(
        CORSMiddleware,
        allow_origins=settings.cors_origin_list or ["*"],
        allow_credentials=True,
        allow_methods=["*"],
        allow_headers=["*"],
    )

    @app.exception_handler(OperationalError)
    async def db_operational_error_handler(request: Request, exc: OperationalError):
        return JSONResponse(
            status_code=503,
            content={
                "detail": (
                    "PostgreSQL database is unavailable. Start Postgres (e.g., `docker compose up -d postgres hindsight`) "
                    "and run `alembic upgrade head`."
                )
            },
        )

    app.include_router(health.router)
    app.include_router(auth.router)
    app.include_router(agents.router)
    app.include_router(incidents.router)
    app.include_router(investigations.router)
    app.include_router(memory.router)
    app.include_router(patterns.router)
    app.include_router(deployments.router)
    app.include_router(postmortems.router)
    app.include_router(analytics.router)
    app.include_router(demo.router)
    app.include_router(copilot.router)
    app.include_router(admin.router)

    return app


app = create_app()
