"""Live Memory Impact (Before vs After) demo endpoint."""

from __future__ import annotations

import asyncio

from fastapi import APIRouter, Depends, HTTPException, status
from sqlalchemy.orm import Session

from app.db.models import Incident, Organization
from app.db.session import get_db
from app.schemas.investigation import BeforeAfterRequest
from app.services.auth_service import get_current_org
from app.services.hindsight_service import HindsightService, HindsightUnavailableError
from app.services.incident_parser import parse_incident
from app.services.llm_service import LLMNotConfiguredError, LLMService

router = APIRouter(prefix="/demo", tags=["demo"])


@router.post("/before-after")
async def run_before_after_comparison(
    payload: BeforeAfterRequest,
    db: Session = Depends(get_db),
    current_org: Organization = Depends(get_current_org),
):
    """Run the EXACT same underlying LLM without Hindsight memory (Before) vs with live Hindsight recall (After)."""
    title = payload.title or "Payment API returning HTTP 503 after config change"
    service = payload.service or "Payment Gateway"
    description = payload.description or (
        "Payment Gateway checkout endpoints are failing with HTTP 503 Service Unavailable immediately after a configuration push."
    )
    log_evidence = payload.log_evidence or (
        "ERROR: Connection pool exhausted - timeout waiting for connection from pool\n"
        "ERROR: Database connection timeout after 3000ms\n"
        "HTTP 503 Service Unavailable"
    )
    changes = payload.deployment_changes or ["Configuration update deployed to production"]

    if payload.incident_id:
        inc = (
            db.query(Incident)
            .filter(
                Incident.org_id == current_org.id,
                (Incident.id == payload.incident_id) | (Incident.incident_code == payload.incident_id),
            )
            .first()
        )
        if inc is None:
            raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Incident not found")
        title = inc.title
        service = inc.service
        description = inc.description
        log_evidence = inc.log_evidence or log_evidence
        changes = inc.deployment_changes or changes

    llm = LLMService()
    if not llm.is_configured:
        raise HTTPException(
            status_code=status.HTTP_503_SERVICE_UNAVAILABLE,
            detail="LLM_API_KEY is not configured. Both 'Before' and 'After' runs must execute live against the configured LLM.",
        )

    parsed = parse_incident(
        title=title,
        description=description,
        service=service,
        log_evidence=log_evidence,
        deployment_changes=changes,
    )

    hindsight = HindsightService()
    try:
        recalled_items = await hindsight.recall_queries(
            bank_id=current_org.hindsight_bank_id,
            queries=parsed.expanded_queries,
            db=db,
            org_id=current_org.id,
            budget="mid",
            max_tokens=2500,
        )
        db.commit()
    except HindsightUnavailableError as exc:
        raise HTTPException(status_code=status.HTTP_503_SERVICE_UNAVAILABLE, detail=str(exc)) from exc

    incident_prompt = (
        f"Incident Title: {title}\n"
        f"Affected Service: {service}\n"
        f"Description: {description}\n"
        f"Recent Changes: {', '.join(changes)}\n"
        f"Log Evidence:\n{log_evidence}\n"
    )

    memory_context = "\n---\n".join(
        f"[{m.source_incident_code or 'MEMORY'} | rank #{m.rank}] {m.text}"
        for m in recalled_items[:5]
    ) or "No matching historical memories found."

    before_system = (
        "You are a generic DevOps AI assistant with NO access to this company's incident history or past postmortems. "
        "Diagnose the current incident and suggest standard troubleshooting steps."
    )
    after_system = (
        "You are OpsRecall, an incident intelligence teammate grounded in the organization's real Hindsight memory. "
        "Cite exact historical incident IDs, highlight FAILED past fixes to avoid, compare current logs against history, "
        "and recommend evidence-backed next actions (requiring engineer approval for disruptive steps)."
    )

    try:
        before_output, after_output = await asyncio.gather(
            llm.complete(before_system, incident_prompt, max_tokens=700),
            llm.complete(
                after_system,
                f"{incident_prompt}\n\nRECALLED ORGANIZATIONAL MEMORY (Hindsight bank '{current_org.hindsight_bank_id}'):\n{memory_context}",
                max_tokens=700,
            ),
        )
    except LLMNotConfiguredError as exc:
        raise HTTPException(status_code=status.HTTP_503_SERVICE_UNAVAILABLE, detail=str(exc)) from exc

    return {
        "model": llm.model,
        "provider": llm.provider,
        "bank_id": current_org.hindsight_bank_id,
        "caption": "Same underlying LLM model; the improvement comes from accumulated organizational experience retrieved from Hindsight, not a different model.",
        "incident": {
            "title": title,
            "service": service,
            "description": description,
            "log_evidence": log_evidence,
        },
        "before_memory": {
            "label": "Before Memory / Generic AI (No Hindsight)",
            "response": before_output,
            "memories_used": 0,
        },
        "after_memory": {
            "label": "After Memory / OpsRecall (With Hindsight)",
            "response": after_output,
            "memories_used": len(recalled_items),
            "recalled_memories": [
                {
                    "rank": m.rank,
                    "source_incident_code": m.source_incident_code,
                    "score": m.score,
                    "text": m.text[:400],
                }
                for m in recalled_items[:5]
            ],
        },
    }
