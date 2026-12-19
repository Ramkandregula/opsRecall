"""Root-cause pattern endpoints."""

from __future__ import annotations

from fastapi import APIRouter, Depends
from sqlalchemy import desc
from sqlalchemy.orm import Session

from app.db.models import Organization, Pattern
from app.db.session import get_db
from app.services.auth_service import get_current_org
from app.services.pattern_service import detect_patterns

router = APIRouter(prefix="/patterns", tags=["patterns"])


@router.get("")
def list_patterns(
    db: Session = Depends(get_db),
    current_org: Organization = Depends(get_current_org),
):
    rows = (
        db.query(Pattern)
        .filter(Pattern.org_id == current_org.id)
        .order_by(desc(Pattern.occurrence_count))
        .all()
    )
    return [
        {
            "id": p.id,
            "name": p.name,
            "description": p.description,
            "contributing_factors": p.contributing_factors,
            "incident_ids": p.incident_ids,
            "occurrence_count": p.occurrence_count,
            "last_seen_at": p.last_seen_at,
            "preventive_action": p.preventive_action,
        }
        for p in rows
    ]


@router.post("/detect")
async def run_pattern_detection(
    db: Session = Depends(get_db),
    current_org: Organization = Depends(get_current_org),
):
    return await detect_patterns(db, current_org)
