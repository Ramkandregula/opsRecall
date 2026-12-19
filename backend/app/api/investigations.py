"""Investigation details, real-time Band SSE/WebSocket streaming, and engineer feedback loop."""

from __future__ import annotations

import asyncio
import json
import logging
from datetime import datetime, timezone

from fastapi import APIRouter, Depends, HTTPException, Query, WebSocket, WebSocketDisconnect, status
from sqlalchemy import asc
from sqlalchemy.orm import Session
from sse_starlette.sse import EventSourceResponse

from app.db.models import (
    AgentEvent,
    Feedback,
    Incident,
    Investigation,
    Organization,
    Recommendation,
    RetrievedMemory,
    User,
)
from app.db.session import get_db, get_session_factory
from app.schemas.investigation import FeedbackRequest, InvestigationResponse
from app.services.auth_service import decode_access_token, get_current_org, get_current_user
from app.services.band_service import get_band_service, serialize_agent_event
from app.services.hindsight_service import HindsightService, HindsightUnavailableError

logger = logging.getLogger(__name__)
router = APIRouter(tags=["investigations"])


@router.get("/investigations/{investigation_id}", response_model=InvestigationResponse)
def get_investigation(
    investigation_id: str,
    db: Session = Depends(get_db),
    current_org: Organization = Depends(get_current_org),
):
    inv = (
        db.query(Investigation)
        .filter(Investigation.id == investigation_id, Investigation.org_id == current_org.id)
        .first()
    )
    if inv is None:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Investigation not found")

    events = (
        db.query(AgentEvent)
        .filter(AgentEvent.investigation_id == inv.id, AgentEvent.org_id == current_org.id)
        .order_by(asc(AgentEvent.created_at))
        .all()
    )
    memories = (
        db.query(RetrievedMemory)
        .filter(RetrievedMemory.investigation_id == inv.id, RetrievedMemory.org_id == current_org.id)
        .order_by(asc(RetrievedMemory.rank))
        .all()
    )
    recs = (
        db.query(Recommendation)
        .filter(Recommendation.investigation_id == inv.id, Recommendation.org_id == current_org.id)
        .all()
    )

    resp = InvestigationResponse.model_validate(inv)
    resp.agent_events = events
    resp.retrieved_memories = memories
    resp.recommendations = recs
    return resp


@router.get("/investigations/{investigation_id}/events")
async def stream_investigation_events(
    investigation_id: str,
    token: str | None = Query(default=None),
    db: Session = Depends(get_db),
):
    """SSE stream of real Band AgentEvents for the Orchestra AI Agent Room."""
    # Allow either Authorization header (via standard dependency or query token for EventSource)
    if not token:
        raise HTTPException(status_code=status.HTTP_401_UNAUTHORIZED, detail="Query token required for SSE stream")
    claims = decode_access_token(token)
    org_id = claims.get("org_id")

    inv = (
        db.query(Investigation)
        .filter(Investigation.id == investigation_id, Investigation.org_id == org_id)
        .first()
    )
    if inv is None:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Investigation not found")

    existing = (
        db.query(AgentEvent)
        .filter(AgentEvent.investigation_id == investigation_id, AgentEvent.org_id == org_id)
        .order_by(asc(AgentEvent.created_at))
        .all()
    )
    initial_payloads = [serialize_agent_event(e) for e in existing]
    already_done = inv.status in {"completed", "failed"}

    band = get_band_service()
    queue = band.event_bus.subscribe(investigation_id)

    async def event_generator():
        seen_ids = set()
        try:
            for item in initial_payloads:
                seen_ids.add(item["id"])
                yield {"event": "agent_event", "data": json.dumps(item)}

            if already_done:
                yield {"event": "done", "data": json.dumps({"status": inv.status})}
                return

            while True:
                try:
                    evt = await asyncio.wait_for(queue.get(), timeout=20.0)
                except asyncio.TimeoutError:
                    yield {"event": "ping", "data": "{}"}
                    continue

                if evt["id"] not in seen_ids:
                    seen_ids.add(evt["id"])
                    yield {"event": "agent_event", "data": json.dumps(evt)}

                if evt.get("event_type") in {"task_complete", "error"} and evt.get("from_agent") == "incident_commander":
                    yield {"event": "done", "data": json.dumps({"status": "completed"})}
                    break
        finally:
            band.event_bus.unsubscribe(investigation_id, queue)

    return EventSourceResponse(event_generator())


@router.websocket("/ws/investigations/{investigation_id}/events")
async def websocket_investigation_events(
    websocket: WebSocket,
    investigation_id: str,
    token: str | None = Query(default=None),
):
    if not token:
        await websocket.close(code=4401)
        return
    try:
        claims = decode_access_token(token)
    except HTTPException:
        await websocket.close(code=4401)
        return

    org_id = claims.get("org_id")
    with get_session_factory()() as db:
        inv = (
            db.query(Investigation)
            .filter(Investigation.id == investigation_id, Investigation.org_id == org_id)
            .first()
        )
        if inv is None:
            await websocket.close(code=4404)
            return
        existing = (
            db.query(AgentEvent)
            .filter(AgentEvent.investigation_id == investigation_id, AgentEvent.org_id == org_id)
            .order_by(asc(AgentEvent.created_at))
            .all()
        )
        initial_payloads = [serialize_agent_event(e) for e in existing]

    await websocket.accept()
    band = get_band_service()
    queue = band.event_bus.subscribe(investigation_id)
    seen_ids = set()
    try:
        for item in initial_payloads:
            seen_ids.add(item["id"])
            await websocket.send_json(item)

        while True:
            evt = await queue.get()
            if evt["id"] not in seen_ids:
                seen_ids.add(evt["id"])
                await websocket.send_json(evt)
            if evt.get("event_type") in {"task_complete", "error"} and evt.get("from_agent") == "incident_commander":
                break
    except WebSocketDisconnect:
        pass
    finally:
        band.event_bus.unsubscribe(investigation_id, queue)


@router.post("/investigations/{investigation_id}/feedback")
async def submit_investigation_feedback(
    investigation_id: str,
    payload: FeedbackRequest,
    db: Session = Depends(get_db),
    current_user: User = Depends(get_current_user),
    current_org: Organization = Depends(get_current_org),
):
    """Record real engineer outcome, update DB, and re-retain experience in Hindsight."""
    inv = (
        db.query(Investigation)
        .filter(Investigation.id == investigation_id, Investigation.org_id == current_org.id)
        .first()
    )
    if inv is None:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Investigation not found")

    inc = db.query(Incident).filter(Incident.id == inv.incident_id, Incident.org_id == current_org.id).first()
    if inc is None:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Incident not found")

    fb = Feedback(
        org_id=current_org.id,
        incident_id=inc.id,
        investigation_id=inv.id,
        engineer_id=current_user.id,
        outcome=payload.outcome,
        notes=payload.notes,
        failed_attempts=payload.failed_attempts,
    )
    db.add(fb)

    # Apply recommendation decisions if supplied
    if payload.recommendation_decisions:
        recs = db.query(Recommendation).filter(Recommendation.investigation_id == inv.id).all()
        for rec in recs:
            if rec.id in payload.recommendation_decisions:
                rec.engineer_decision = payload.recommendation_decisions[rec.id]

    # Update incident fields honestly based on engineer confirmation
    inc.outcome = payload.outcome
    inc.engineer_feedback = payload.notes
    if payload.outcome == "fixed":
        inc.status = "resolved"
        inc.resolved_at = datetime.now(timezone.utc)
        if payload.root_cause_confirmed:
            inc.root_cause = payload.root_cause_confirmed
        elif inv.final_diagnosis and not inc.root_cause:
            inc.root_cause = inv.final_diagnosis.get("likely_cause")
        if payload.successful_resolution:
            inc.successful_resolution = payload.successful_resolution
        elif payload.notes and not inc.successful_resolution:
            inc.successful_resolution = payload.notes
        inc.verification_status = "engineer_confirmed"
    elif payload.outcome == "partially_fixed":
        inc.status = "investigating"
        if payload.notes:
            inc.successful_resolution = payload.notes
    else:
        inc.status = "active"

    if payload.failed_attempts:
        existing_failed = list(inc.failed_fixes or [])
        for fa in payload.failed_attempts:
            if fa and fa not in existing_failed:
                existing_failed.append(fa)
        inc.failed_fixes = existing_failed

    hindsight_retained = False
    hindsight_ref = inc.hindsight_ref
    hindsight_error = None
    try:
        hindsight_ref = await HindsightService().retain_incident(
            bank_id=current_org.hindsight_bank_id,
            incident={
                "incident_code": inc.incident_code,
                "title": inc.title,
                "description": inc.description,
                "severity": inc.severity,
                "status": inc.status,
                "service": inc.service,
                "aliases": inc.aliases,
                "occurred_at": inc.occurred_at,
                "error_messages": inc.error_messages,
                "log_evidence": inc.log_evidence,
                "deployment_changes": inc.deployment_changes,
                "root_cause": inc.root_cause,
                "investigation_steps": inc.investigation_steps,
                "failed_fixes": inc.failed_fixes,
                "successful_resolution": inc.successful_resolution,
                "engineer_feedback": inc.engineer_feedback,
                "outcome": inc.outcome,
                "pattern_tags": inc.pattern_tags,
                "data_origin": inc.data_origin,
                "verification_status": inc.verification_status,
                "no_prior_match": inc.no_prior_match,
            },
            db=db,
            org_id=current_org.id,
            update_mode="replace",
        )
        inc.retained_in_hindsight = True
        inc.hindsight_ref = hindsight_ref
        hindsight_retained = True
    except HindsightUnavailableError as exc:
        hindsight_error = str(exc)

    db.commit()
    return {
        "status": "recorded",
        "incident_code": inc.incident_code,
        "outcome": inc.outcome,
        "incident_status": inc.status,
        "retained_in_hindsight": hindsight_retained,
        "hindsight_ref": hindsight_ref,
        "hindsight_error": hindsight_error,
        "learning_notification": (
            f"New experience retained. Learning cycle completed: Incident {inc.incident_code}, "
            f"Resolution confirmed by engineer ({payload.outcome}), Memory bank {current_org.hindsight_bank_id}, "
            f"Status: {'Available for future recall' if hindsight_retained else 'Saved in DB; Hindsight unavailable'}"
        ),
    }
