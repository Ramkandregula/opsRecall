"""Health check endpoint reporting real Postgres, Hindsight, Band, and LLM status."""

from __future__ import annotations

from fastapi import APIRouter, Depends
from sqlalchemy import text
from sqlalchemy.orm import Session

from app.db.session import get_db
from app.services.band_service import get_band_service
from app.services.hindsight_service import HindsightService
from app.services.llm_service import LLMService

router = APIRouter(tags=["health"])


@router.get("/health")
async def health_check(db: Session = Depends(get_db)):
    db_ok = False
    db_error = None
    try:
        db.execute(text("SELECT 1"))
        db_ok = True
    except Exception as exc:
        db_error = str(exc)

    hindsight_status = await HindsightService().check_health()
    band_status = await get_band_service().check_health()
    llm = LLMService()

    return {
        "status": "ok" if db_ok else "degraded",
        "database": {"connected": db_ok, "error": db_error},
        "hindsight": hindsight_status,
        "band": band_status,
        "llm": {
            "configured": llm.is_configured,
            "provider": llm.provider,
            "model": llm.model,
        },
    }
