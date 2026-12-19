"""Recurring root-cause pattern discovery using DB history and Hindsight reflect."""

from __future__ import annotations

import asyncio
from collections import defaultdict
from datetime import datetime, timezone
from typing import Any

from sqlalchemy.orm import Session

from app.db.models import Incident, Organization, Pattern
from app.services.hindsight_service import HindsightService, HindsightUnavailableError


async def detect_patterns(db: Session, org: Organization) -> dict[str, Any]:
    """Detect recurring failure patterns across organizational incidents + Hindsight reflect."""
    incidents = db.query(Incident).filter(Incident.org_id == org.id).all()
    groups: dict[str, list[Incident]] = defaultdict(list)

    for inc in incidents:
        tags = list(inc.pattern_tags or [])
        if not tags:
            tags = [inc.service.lower().replace(" ", "_")]
        for tag in tags:
            if tag in {"log_only", "http_errors", "opensre", "public_postmortem"}:
                continue
            groups[tag].append(inc)

    hindsight_reflection: str | None = None
    hindsight_error: str | None = None
    try:
        reflect_res = await HindsightService(timeout=20.0).reflect_query(
            bank_id=org.hindsight_bank_id,
            query=(
                "Analyze recurring production incidents across services. Identify repeated root causes, "
                "common configuration/deployment contributing factors, failed fixes to avoid, and preventive actions."
            ),
            db=db,
            org_id=org.id,
            budget="low",
        )
        hindsight_reflection = reflect_res.text
    except (HindsightUnavailableError, asyncio.TimeoutError) as exc:
        hindsight_error = str(exc) or "Hindsight cross-incident reflect timed out."

    detected_patterns: list[Pattern] = []
    for tag, matched in sorted(groups.items(), key=lambda kv: -len(kv[1])):
        if len(matched) < 2:
            continue
        pretty_name = f"Recurring {tag.replace('_', ' ').title()}"
        inc_codes = sorted({m.incident_code for m in matched})
        factors = list(
            dict.fromkeys(
                chg
                for m in matched
                for chg in (m.deployment_changes or [])
                if chg
            )
        )[:6]
        failed_all = list(
            dict.fromkeys(
                ff
                for m in matched
                for ff in (m.failed_fixes or [])
                if ff
            )
        )[:4]
        resolutions = list(
            dict.fromkeys(
                m.successful_resolution
                for m in matched
                if m.successful_resolution
            )
        )[:3]
        last_seen = max(
            (m.occurred_at.replace(tzinfo=timezone.utc) if m.occurred_at.tzinfo is None else m.occurred_at for m in matched),
            default=datetime.now(timezone.utc),
        )

        desc = (
            f"Detected across {len(inc_codes)} incidents ({', '.join(inc_codes)}) affecting "
            f"{', '.join(sorted({m.service for m in matched}))}."
        )
        if failed_all:
            desc += f" Previously ineffective approaches: {'; '.join(failed_all[:2])}."

        preventive = (
            resolutions[0]
            if resolutions
            else f"Add automated pre-deploy validation and monitoring alerts for {tag.replace('_', ' ')}."
        )

        existing = db.query(Pattern).filter(Pattern.org_id == org.id, Pattern.name == pretty_name).first()
        if existing is None:
            existing = Pattern(
                org_id=org.id,
                name=pretty_name,
                description=desc,
                contributing_factors=factors,
                incident_ids=inc_codes,
                occurrence_count=len(inc_codes),
                last_seen_at=last_seen,
                preventive_action=preventive,
            )
            db.add(existing)
        else:
            existing.description = desc
            existing.contributing_factors = factors
            existing.incident_ids = inc_codes
            existing.occurrence_count = len(inc_codes)
            existing.last_seen_at = last_seen
            existing.preventive_action = preventive
        detected_patterns.append(existing)

    db.commit()
    for p in detected_patterns:
        db.refresh(p)

    return {
        "patterns_count": len(detected_patterns),
        "hindsight_reflection": hindsight_reflection,
        "hindsight_error": hindsight_error,
        "patterns": [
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
            for p in detected_patterns
        ],
    }
