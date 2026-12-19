"""Automatic postmortem generation endpoints."""

from __future__ import annotations

from fastapi import APIRouter, Depends, HTTPException, status
from sqlalchemy import desc
from sqlalchemy.orm import Session

from app.db.models import Incident, Organization, Postmortem
from app.db.session import get_db
from app.services.auth_service import get_current_org
from app.services.postmortem_service import generate_postmortem

router = APIRouter(tags=["postmortems"])


@router.post("/incidents/{incident_id}/postmortem")
async def create_incident_postmortem(
    incident_id: str,
    db: Session = Depends(get_db),
    current_org: Organization = Depends(get_current_org),
):
    inc = (
        db.query(Incident)
        .filter(
            Incident.org_id == current_org.id,
            (Incident.id == incident_id) | (Incident.incident_code == incident_id),
        )
        .first()
    )
    if inc is None:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Incident not found")
    return await generate_postmortem(db, current_org, inc)


@router.get("/incidents/{incident_id}/postmortem")
def get_incident_postmortem(
    incident_id: str,
    db: Session = Depends(get_db),
    current_org: Organization = Depends(get_current_org),
):
    inc = (
        db.query(Incident)
        .filter(
            Incident.org_id == current_org.id,
            (Incident.id == incident_id) | (Incident.incident_code == incident_id),
        )
        .first()
    )
    if inc is None:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Incident not found")
    pm = (
        db.query(Postmortem)
        .filter(Postmortem.incident_id == inc.id, Postmortem.org_id == current_org.id)
        .order_by(desc(Postmortem.created_at))
        .first()
    )
    if pm is None:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Postmortem not generated yet")
    return {
        "id": pm.id,
        "incident_id": inc.id,
        "incident_code": inc.incident_code,
        "content_markdown": pm.content_markdown,
        "lessons_learned": pm.lessons_learned,
        "preventive_actions": pm.preventive_actions,
        "created_at": pm.created_at,
    }
