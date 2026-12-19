"""Hindsight Memory Explorer endpoints (records, recall, reflect)."""

from __future__ import annotations

from fastapi import APIRouter, Depends, HTTPException, Query, status
from sqlalchemy import desc
from sqlalchemy.orm import Session

from app.db.models import Incident, Organization, Pattern
from app.db.session import get_db
from app.schemas.investigation import MemoryRecallRequest, MemoryReflectRequest
from app.services.auth_service import get_current_org
from app.services.hindsight_service import HindsightService, HindsightUnavailableError

router = APIRouter(prefix="/memory", tags=["memory"])


@router.get("/records")
def list_memory_records(
    service: str | None = None,
    data_origin: str | None = None,
    retained_only: bool = Query(default=False),
    db: Session = Depends(get_db),
    current_org: Organization = Depends(get_current_org),
):
    q = db.query(Incident).filter(Incident.org_id == current_org.id)
    if service:
        q = q.filter(Incident.service.ilike(f"%{service}%"))
    if data_origin:
        q = q.filter(Incident.data_origin == data_origin)
    if retained_only:
        q = q.filter(Incident.retained_in_hindsight.is_(True))
    rows = q.order_by(desc(Incident.occurred_at)).all()
    patterns = db.query(Pattern).filter(Pattern.org_id == current_org.id).all()

    return {
        "bank_id": current_org.hindsight_bank_id,
        "records": [
            {
                "id": r.id,
                "incident_code": r.incident_code,
                "title": r.title,
                "service": r.service,
                "severity": r.severity,
                "status": r.status,
                "root_cause": r.root_cause,
                "deployment_changes": r.deployment_changes,
                "failed_fixes": r.failed_fixes,
                "successful_resolution": r.successful_resolution,
                "engineer_feedback": r.engineer_feedback,
                "outcome": r.outcome,
                "pattern_tags": r.pattern_tags,
                "data_origin": r.data_origin,
                "verification_status": r.verification_status,
                "source_url": r.source_url,
                "retained_in_hindsight": r.retained_in_hindsight,
                "hindsight_ref": r.hindsight_ref,
                "no_prior_match": r.no_prior_match,
                "occurred_at": r.occurred_at,
            }
            for r in rows
        ],
        "organizational_learning": [
            {
                "id": p.id,
                "name": p.name,
                "description": p.description,
                "contributing_factors": p.contributing_factors,
                "incident_ids": p.incident_ids,
                "occurrence_count": p.occurrence_count,
                "preventive_action": p.preventive_action,
            }
            for p in patterns
        ],
    }


@router.post("/recall")
async def recall_memory(
    payload: MemoryRecallRequest,
    db: Session = Depends(get_db),
    current_org: Organization = Depends(get_current_org),
):
    hindsight = HindsightService(timeout=25.0)
    try:
        results = await hindsight.recall_queries(
            bank_id=current_org.hindsight_bank_id,
            queries=[payload.query],
            db=db,
            org_id=current_org.id,
            budget=payload.budget,
            max_tokens=payload.max_tokens,
        )
        db.commit()
    except HindsightUnavailableError as exc:
        raise HTTPException(status_code=status.HTTP_503_SERVICE_UNAVAILABLE, detail=str(exc)) from exc

    return {
        "bank_id": current_org.hindsight_bank_id,
        "query": payload.query,
        "count": len(results),
        "results": [
            {
                "id": r.id,
                "text": r.text,
                "source_incident_code": r.source_incident_code,
                "rank": r.rank,
                "score": r.score,
                "scores_detail": r.scores_detail,
                "entities": r.entities,
                "tags": r.tags,
                "metadata": r.metadata,
            }
            for r in results
        ],
    }


@router.post("/reflect")
async def reflect_memory(
    payload: MemoryReflectRequest,
    db: Session = Depends(get_db),
    current_org: Organization = Depends(get_current_org),
):
    hindsight = HindsightService(timeout=20.0)
    try:
        res = await hindsight.reflect_query(
            bank_id=current_org.hindsight_bank_id,
            query=payload.query,
            db=db,
            org_id=current_org.id,
            budget=payload.budget,
        )
        db.commit()
    except HindsightUnavailableError as exc:
        raise HTTPException(status_code=status.HTTP_503_SERVICE_UNAVAILABLE, detail=str(exc)) from exc

    return {
        "bank_id": current_org.hindsight_bank_id,
        "query": payload.query,
        "text": res.text,
        "based_on": res.based_on_memories,
    }
