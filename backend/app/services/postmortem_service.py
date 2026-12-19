"""Automatic Postmortem & Learning Report generation + Hindsight re-retention."""

from __future__ import annotations

from typing import Any

from sqlalchemy.orm import Session

from app.db.models import Incident, Investigation, Organization, Postmortem
from app.services.hindsight_service import HindsightService, HindsightUnavailableError
from app.services.llm_service import LLMService


async def generate_postmortem(db: Session, org: Organization, inc: Incident) -> dict[str, Any]:
    """Generate blameless postmortem markdown + lessons learned and retain in Hindsight."""
    latest_inv = (
        db.query(Investigation)
        .filter(Investigation.incident_id == inc.id, Investigation.org_id == org.id)
        .order_by(Investigation.started_at.desc())
        .first()
    )

    lessons = []
    if inc.failed_fixes:
        for ff in inc.failed_fixes:
            lessons.append(f"Avoid ineffective mitigation: {ff}")
    if inc.engineer_feedback:
        lessons.append(inc.engineer_feedback)
    if inc.root_cause:
        lessons.append(f"Confirmed root cause pattern: {inc.root_cause}")
    if not lessons:
        lessons.append("Preserve diagnostic timeline and telemetry signals for future recall.")

    preventive_actions = [
        f"Add automated pre-deploy validation covering {inc.service} failure triggers.",
        f"Configure targeted alert thresholds for {', '.join(inc.error_messages[:2]) or inc.title}.",
    ]
    if inc.successful_resolution:
        preventive_actions.insert(0, f"Document verified runbook procedure: {inc.successful_resolution}")

    markdown = (
        f"# Postmortem Report: {inc.incident_code} — {inc.title}\n\n"
        f"- **Service:** {inc.service}\n"
        f"- **Severity:** {inc.severity.upper()}\n"
        f"- **Status:** {inc.status} | **Outcome:** {inc.outcome}\n"
        f"- **Data Origin:** `{inc.data_origin}` (`{inc.verification_status}`)\n\n"
        f"## 1. Incident Summary\n{inc.description}\n\n"
        f"## 2. Root Cause\n{inc.root_cause or (latest_inv.final_diagnosis.get('likely_cause') if latest_inv and latest_inv.final_diagnosis else 'Under active investigation')}\n\n"
        f"## 3. Resolution & What Did NOT Work\n"
        f"- **Successful Resolution:** {inc.successful_resolution or 'Pending engineer confirmation'}\n"
        f"- **Failed Attempts:** {'; '.join(inc.failed_fixes or ['None recorded'])}\n\n"
        f"## 4. Lessons Learned\n" + "\n".join(f"- {l}" for l in lessons) + "\n\n"
        f"## 5. Preventive Actions\n" + "\n".join(f"- [ ] {p}" for p in preventive_actions) + "\n"
    )

    llm = LLMService()
    if llm.is_configured:
        try:
            enriched = await llm.complete_json(
                "You are an SRE postmortem author. Stick strictly to provided facts; never invent causes.",
                f"Refine this postmortem and return JSON with keys content_markdown (str), lessons_learned (list[str]), preventive_actions (list[str]):\n{markdown}",
            )
            if enriched.get("content_markdown"):
                markdown = str(enriched["content_markdown"])
            if isinstance(enriched.get("lessons_learned"), list) and enriched["lessons_learned"]:
                lessons = [str(x) for x in enriched["lessons_learned"]]
            if isinstance(enriched.get("preventive_actions"), list) and enriched["preventive_actions"]:
                preventive_actions = [str(x) for x in enriched["preventive_actions"]]
        except Exception:
            pass

    pm = Postmortem(
        org_id=org.id,
        incident_id=inc.id,
        content_markdown=markdown,
        lessons_learned=lessons,
        preventive_actions=preventive_actions,
    )
    db.add(pm)

    retained = False
    hindsight_error = None
    try:
        ref = await HindsightService().retain_incident(
            bank_id=org.hindsight_bank_id,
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
                "engineer_feedback": f"{inc.engineer_feedback or ''} | Postmortem lessons: {'; '.join(lessons)}".strip(" |"),
                "outcome": inc.outcome,
                "pattern_tags": inc.pattern_tags,
                "data_origin": inc.data_origin,
                "verification_status": inc.verification_status,
            },
            db=db,
            org_id=org.id,
            update_mode="replace",
        )
        inc.retained_in_hindsight = True
        inc.hindsight_ref = ref
        retained = True
    except HindsightUnavailableError as exc:
        hindsight_error = str(exc)

    db.commit()
    db.refresh(pm)

    return {
        "id": pm.id,
        "incident_id": inc.id,
        "incident_code": inc.incident_code,
        "content_markdown": pm.content_markdown,
        "lessons_learned": pm.lessons_learned,
        "preventive_actions": pm.preventive_actions,
        "retained_in_hindsight": retained,
        "hindsight_error": hindsight_error,
        "created_at": pm.created_at,
    }
