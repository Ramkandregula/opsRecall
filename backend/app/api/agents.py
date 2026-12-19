"""Band agent status and registration endpoints."""

from __future__ import annotations

from fastapi import APIRouter, Depends, HTTPException, status

from app.db.models import User
from app.services.auth_service import get_current_user
from app.services.band_service import BAND_AGENT_SPECS, BandUnavailableError, get_band_service

router = APIRouter(prefix="/agents", tags=["agents"])


@router.get("/status")
async def agents_status(current_user: User = Depends(get_current_user)):
    band = get_band_service()
    health = await band.check_health()
    agents = []
    for role, spec in BAND_AGENT_SPECS.items():
        cred = band.credentials.get(role)
        ag = band.agents.get(role)
        agents.append(
            {
                "role": role,
                "display_name": spec.display_name,
                "description": spec.description,
                "accent_color": spec.accent_color,
                "registered": cred is not None,
                "agent_id": cred.agent_id if cred else None,
                "online": bool(ag and ag.is_running),
            }
        )
    return {"band": health, "agents": agents}


@router.post("/register")
async def register_band_agents(current_user: User = Depends(get_current_user)):
    band = get_band_service()
    try:
        creds = await band.register_missing_agents()
        await band.start_agents()
    except BandUnavailableError as exc:
        raise HTTPException(status_code=status.HTTP_503_SERVICE_UNAVAILABLE, detail=str(exc)) from exc
    return {
        "status": "registered",
        "agents": [
            {
                "role": c.role,
                "display_name": c.display_name,
                "agent_id": c.agent_id,
                "online": bool(band.agents.get(c.role) and band.agents[c.role].is_running),
            }
            for c in creds.values()
        ],
    }
