"""Incident CRUD and investigation launch endpoints (tenant-isolated by org_id)."""

from __future__ import annotations

import asyncio
import logging
import re
from datetime import datetime, timezone
from typing import Any, Literal

from fastapi import APIRouter, Body, Depends, HTTPException, Query, status
from sqlalchemy import desc
from sqlalchemy.orm import Session

from app.db.models import Incident, Investigation, Organization, Postmortem, User
from app.db.session import get_db
from app.schemas.incident import (
    AlertWebhookResponse,
    IncidentCreate,
    IncidentDetailResponse,
    IncidentResponse,
)
from app.services.auth_service import get_current_org, get_current_user
from app.services.band_service import (
    BandUnavailableError,
    InvestigationRunContext,
    get_band_service,
)
from app.services.incident_parser import parse_incident
from app.services.webhook_parser import normalize_alert_webhook

logger = logging.getLogger(__name__)
router = APIRouter(prefix="/incidents", tags=["incidents"])


def _next_incident_code(db: Session, org_id: str) -> str:
    codes = [r[0] for r in db.query(Incident.incident_code).filter(Incident.org_id == org_id).all()]
    max_num = 0
    for code in codes:
        m = re.match(r"^INC-(\d+)$", str(code).upper())
        if m:
            max_num = max(max_num, int(m.group(1)))
    return f"INC-{max_num + 1:03d}"


def _serialize_incident(db: Session, inc: Incident) -> IncidentResponse:
    latest_inv = (
        db.query(Investigation)
        .filter(Investigation.incident_id == inc.id, Investigation.org_id == inc.org_id)
        .order_by(desc(Investigation.started_at))
        .first()
    )
    data = IncidentResponse.model_validate(inc)
    data.latest_investigation_id = latest_inv.id if latest_inv else None
    return data


def _create_incident_record(
    db: Session,
    org: Organization,
    payload: IncidentCreate,
) -> Incident:
    code = payload.incident_code or _next_incident_code(db, org.id)
    dup = (
        db.query(Incident)
        .filter(Incident.org_id == org.id, Incident.incident_code == code)
        .first()
    )
    if dup is not None:
        raise HTTPException(
            status_code=status.HTTP_409_CONFLICT,
            detail=f"Incident code '{code}' already exists in this organization",
        )

    parsed = parse_incident(
        title=payload.title,
        description=payload.description,
        service=payload.service,
        log_evidence=payload.log_evidence,
        error_messages=payload.error_messages,
        deployment_changes=payload.deployment_changes,
        aliases=payload.aliases,
    )

    inc = Incident(
        org_id=org.id,
        incident_code=code,
        title=payload.title,
        description=payload.description,
        severity=payload.severity,
        status="active",
        service=payload.service,
        occurred_at=payload.occurred_at or datetime.now(timezone.utc),
        error_messages=payload.error_messages,
        log_evidence=payload.log_evidence,
        deployment_changes=payload.deployment_changes,
        aliases=parsed.service_aliases,
        pattern_tags=payload.pattern_tags or parsed.log_analysis.detected_signals,
        data_origin=payload.data_origin,
        verification_status=payload.verification_status,
        source_url=payload.source_url,
        match_status="pending",
    )
    db.add(inc)
    db.commit()
    db.refresh(inc)
    return inc


async def _launch_band_investigation(
    db: Session,
    org: Organization,
    inc: Incident,
    *,
    wait: bool = False,
    timeout_seconds: float = 45.0,
) -> tuple[Investigation, str]:
    previous_status = inc.status
    inc.status = "investigating"
    inv = Investigation(
        org_id=org.id,
        incident_id=inc.id,
        status="pending",
    )
    db.add(inv)
    db.commit()
    db.refresh(inv)

    parsed = parse_incident(
        title=inc.title,
        description=inc.description,
        service=inc.service,
        log_evidence=inc.log_evidence,
        error_messages=inc.error_messages or [],
        deployment_changes=inc.deployment_changes or [],
        aliases=inc.aliases or [],
    )
    inc_data: dict[str, Any] = {
        "id": inc.id,
        "incident_code": inc.incident_code,
        "title": inc.title,
        "description": inc.description,
        "severity": inc.severity,
        "service": inc.service,
        "aliases": inc.aliases or [],
        "error_messages": inc.error_messages or [],
        "log_evidence": inc.log_evidence,
        "deployment_changes": inc.deployment_changes or [],
        "pattern_tags": inc.pattern_tags or [],
        "occurred_at": inc.occurred_at,
        "data_origin": inc.data_origin,
        "verification_status": inc.verification_status,
    }

    ctx = InvestigationRunContext(
        investigation_id=inv.id,
        incident_id=inc.id,
        incident_code=inc.incident_code,
        org_id=org.id,
        bank_id=org.hindsight_bank_id,
        band_room_id="",
        incident_data=inc_data,
        parsed_incident=parsed,
        previous_status=previous_status,
    )

    band = get_band_service()
    try:
        room_id = await band.create_room_and_launch(ctx=ctx, db=db)
    except BandUnavailableError as exc:
        inc.status = previous_status
        inv.status = "failed"
        inv.confidence_notes = str(exc)
        db.commit()
        raise

    if wait:
        try:
            await asyncio.wait_for(ctx.completed_event.wait(), timeout=timeout_seconds)
        except asyncio.TimeoutError as exc:
            raise HTTPException(
                status_code=status.HTTP_504_GATEWAY_TIMEOUT,
                detail="Investigation did not complete within timeout; check /investigations/{id}",
            ) from exc

    db.refresh(inv)
    return inv, room_id


@router.post("", response_model=IncidentResponse, status_code=status.HTTP_201_CREATED)
def create_incident(
    payload: IncidentCreate,
    db: Session = Depends(get_db),
    current_user: User = Depends(get_current_user),
    current_org: Organization = Depends(get_current_org),
):
    inc = _create_incident_record(db, current_org, payload)
    return _serialize_incident(db, inc)


@router.post("/webhooks/alert", response_model=AlertWebhookResponse, status_code=status.HTTP_201_CREATED)
async def ingest_alert_webhook(
    payload: dict[str, Any] = Body(...),
    source: Literal["auto", "alertmanager", "pagerduty", "datadog", "generic"] = Query(default="auto"),
    auto_investigate: bool = Query(default=True),
    wait: bool = Query(default=False),
    timeout_seconds: float = Query(default=45.0, ge=5.0, le=120.0),
    db: Session = Depends(get_db),
    current_org: Organization = Depends(get_current_org),
):
    try:
        detected_source, incident_payload = normalize_alert_webhook(payload, source=source)
    except ValueError as exc:
        raise HTTPException(
            status_code=status.HTTP_422_UNPROCESSABLE_ENTITY,
            detail=str(exc),
        ) from exc

    inc = _create_incident_record(db, current_org, incident_payload)

    if not auto_investigate:
        return AlertWebhookResponse(
            accepted=True,
            detected_source=detected_source,
            incident=_serialize_incident(db, inc),
            investigation_started=False,
            investigation_status="not_started",
        )

    try:
        inv, room_id = await _launch_band_investigation(
            db,
            current_org,
            inc,
            wait=wait,
            timeout_seconds=timeout_seconds,
        )
    except BandUnavailableError as exc:
        logger.warning(
            "Webhook ingested %s (%s) cleanly, but Band auto-investigation unavailable: %s",
            inc.incident_code,
            detected_source,
            exc,
        )
        db.refresh(inc)
        return AlertWebhookResponse(
            accepted=True,
            detected_source=detected_source,
            incident=_serialize_incident(db, inc),
            investigation_started=False,
            investigation_status="band_unavailable",
            band_error=str(exc),
        )

    db.refresh(inc)
    return AlertWebhookResponse(
        accepted=True,
        detected_source=detected_source,
        incident=_serialize_incident(db, inc),
        investigation_started=True,
        investigation_status=inv.status,
        investigation_id=inv.id,
        band_room_id=room_id,
    )


@router.get("", response_model=list[IncidentResponse])
def list_incidents(
    status_filter: str | None = Query(default=None, alias="status"),
    service: str | None = None,
    data_origin: str | None = None,
    search: str | None = None,
    limit: int = Query(default=100, ge=1, le=200),
    db: Session = Depends(get_db),
    current_org: Organization = Depends(get_current_org),
):
    q = db.query(Incident).filter(Incident.org_id == current_org.id)
    if status_filter:
        q = q.filter(Incident.status == status_filter)
    if service:
        q = q.filter(Incident.service.ilike(f"%{service}%"))
    if data_origin:
        q = q.filter(Incident.data_origin == data_origin)
    if search:
        like = f"%{search}%"
        q = q.filter(
            (Incident.incident_code.ilike(like))
            | (Incident.title.ilike(like))
            | (Incident.description.ilike(like))
            | (Incident.service.ilike(like))
        )
    rows = q.order_by(desc(Incident.created_at), desc(Incident.occurred_at)).limit(limit).all()
    return [_serialize_incident(db, row) for row in rows]


@router.get("/{incident_id}", response_model=IncidentDetailResponse)
def get_incident(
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

    invs = (
        db.query(Investigation)
        .filter(Investigation.incident_id == inc.id, Investigation.org_id == current_org.id)
        .order_by(desc(Investigation.started_at))
        .all()
    )
    pm = (
        db.query(Postmortem)
        .filter(Postmortem.incident_id == inc.id, Postmortem.org_id == current_org.id)
        .order_by(desc(Postmortem.created_at))
        .first()
    )

    base = _serialize_incident(db, inc).model_dump()
    base["investigations"] = [
        {
            "id": inv.id,
            "band_room_id": inv.band_room_id,
            "status": inv.status,
            "started_at": inv.started_at,
            "completed_at": inv.completed_at,
            "match_outcome": inv.match_outcome,
            "confidence_score": inv.confidence_score,
            "confidence_label": inv.confidence_label,
            "final_diagnosis": inv.final_diagnosis,
        }
        for inv in invs
    ]
    base["postmortem"] = (
        {
            "id": pm.id,
            "content_markdown": pm.content_markdown,
            "lessons_learned": pm.lessons_learned,
            "preventive_actions": pm.preventive_actions,
            "created_at": pm.created_at,
        }
        if pm
        else None
    )
    return IncidentDetailResponse(**base)


@router.post("/{incident_id}/investigate")
async def investigate_incident(
    incident_id: str,
    wait: bool = Query(default=False, description="Await investigation completion before returning"),
    timeout_seconds: float = Query(default=45.0, ge=5.0, le=120.0),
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

    try:
        inv, room_id = await _launch_band_investigation(
            db,
            current_org,
            inc,
            wait=wait,
            timeout_seconds=timeout_seconds,
        )
    except BandUnavailableError as exc:
        raise HTTPException(
            status_code=status.HTTP_503_SERVICE_UNAVAILABLE,
            detail=str(exc),
        ) from exc

    return {
        "investigation_id": inv.id,
        "incident_id": inc.id,
        "incident_code": inc.incident_code,
        "band_room_id": room_id,
        "status": inv.status,
        "match_outcome": inv.match_outcome,
        "confidence_score": inv.confidence_score,
        "confidence_label": inv.confidence_label,
        "final_diagnosis": inv.final_diagnosis,
    }
