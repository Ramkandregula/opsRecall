"""Overview and Learning Analytics endpoints computed strictly from real DB records."""

from __future__ import annotations

from collections import Counter, defaultdict

from fastapi import APIRouter, Depends
from sqlalchemy import asc
from sqlalchemy.orm import Session

from app.db.models import Feedback, Incident, Investigation, MemoryLog, Organization, Pattern
from app.db.session import get_db
from app.services.auth_service import get_current_org
from app.services.band_service import get_band_service
from app.services.hindsight_service import HindsightService

router = APIRouter(prefix="/analytics", tags=["analytics"])


@router.get("/overview")
async def get_overview_analytics(
    db: Session = Depends(get_db),
    current_org: Organization = Depends(get_current_org),
):
    incidents = db.query(Incident).filter(Incident.org_id == current_org.id).all()
    patterns = db.query(Pattern).filter(Pattern.org_id == current_org.id).all()
    hindsight_status = await HindsightService().check_health()
    band_status = await get_band_service().check_health()

    active_count = sum(1 for i in incidents if i.status in {"active", "open", "investigating"})
    resolved_count = sum(1 for i in incidents if i.status == "resolved")
    retained_count = sum(1 for i in incidents if i.retained_in_hindsight)

    by_service: Counter[str] = Counter(i.service for i in incidents)
    by_severity: Counter[str] = Counter(i.severity for i in incidents)
    by_origin: Counter[str] = Counter(i.data_origin for i in incidents)

    # Monthly trend from real occurred_at timestamps
    monthly_counts: dict[str, dict[str, int]] = defaultdict(lambda: {"total": 0, "resolved": 0, "active": 0})
    for inc in sorted(incidents, key=lambda x: x.occurred_at):
        month_key = inc.occurred_at.strftime("%Y-%m")
        monthly_counts[month_key]["total"] += 1
        if inc.status == "resolved":
            monthly_counts[month_key]["resolved"] += 1
        else:
            monthly_counts[month_key]["active"] += 1

    trend = [{"period": k, **v} for k, v in monthly_counts.items()]

    return {
        "org_name": current_org.name,
        "hindsight_bank_id": current_org.hindsight_bank_id,
        "stats": {
            "total_incidents": len(incidents),
            "active_incidents": active_count,
            "resolved_incidents": resolved_count,
            "historical_remembered": retained_count,
            "recurring_patterns": len(patterns),
            "ai_agents_count": 5,
        },
        "hindsight": hindsight_status,
        "band": band_status,
        "incident_trends": trend,
        "by_service": [{"service": k, "count": v} for k, v in by_service.most_common(10)],
        "by_severity": [{"severity": k, "count": v} for k, v in by_severity.items()],
        "by_origin": [{"origin": k, "count": v} for k, v in by_origin.items()],
    }


@router.get("/learning")
def get_learning_analytics(
    db: Session = Depends(get_db),
    current_org: Organization = Depends(get_current_org),
):
    incidents = db.query(Incident).filter(Incident.org_id == current_org.id).order_by(asc(Incident.created_at)).all()
    logs = db.query(MemoryLog).filter(MemoryLog.org_id == current_org.id).order_by(asc(MemoryLog.created_at)).all()
    feedback_rows = db.query(Feedback).filter(Feedback.org_id == current_org.id).all()
    patterns = db.query(Pattern).filter(Pattern.org_id == current_org.id).all()
    investigations = db.query(Investigation).filter(Investigation.org_id == current_org.id).all()

    action_counts = Counter(l.action for l in logs)

    # Cumulative memory growth over real memory_log dates
    growth_by_day: dict[str, dict[str, int]] = defaultdict(lambda: {"retains": 0, "recalls": 0, "reflects": 0})
    for l in logs:
        day = l.created_at.strftime("%Y-%m-%d")
        if l.action == "retain":
            growth_by_day[day]["retains"] += 1
        elif l.action == "recall":
            growth_by_day[day]["recalls"] += 1
        elif l.action == "reflect":
            growth_by_day[day]["reflects"] += 1

    cumulative = 0
    memory_growth = []
    for day, counts in sorted(growth_by_day.items()):
        cumulative += counts["retains"]
        memory_growth.append({"date": day, "cumulative_retained": cumulative, **counts})

    outcomes = Counter(i.outcome for i in incidents)
    fb_outcomes = Counter(f.outcome for f in feedback_rows)
    known_total = sum(v for k, v in outcomes.items() if k != "unknown")
    fix_rate = round((outcomes.get("fixed", 0) / known_total) * 100, 1) if known_total else 0.0

    match_outcomes = Counter(inv.match_outcome for inv in investigations if inv.match_outcome)

    repeat_by_tag: Counter[str] = Counter()
    for inc in incidents:
        for tag in inc.pattern_tags or []:
            if tag not in {"log_only", "http_errors", "opensre", "public_postmortem"}:
                repeat_by_tag[tag] += 1

    return {
        "memory_operations": {
            "retain": action_counts.get("retain", 0),
            "recall": action_counts.get("recall", 0),
            "reflect": action_counts.get("reflect", 0),
            "total": len(logs),
        },
        "fix_success_rate_pct": fix_rate,
        "outcome_breakdown": dict(outcomes),
        "feedback_breakdown": dict(fb_outcomes),
        "investigation_match_breakdown": dict(match_outcomes),
        "patterns_discovered": len(patterns),
        "memory_growth_series": memory_growth,
        "repeat_pattern_series": [
            {"pattern": tag.replace("_", " ").title(), "incidents": count}
            for tag, count in repeat_by_tag.most_common(8)
        ],
        "recent_memory_logs": [
            {
                "id": l.id,
                "action": l.action,
                "summary": l.query_or_summary,
                "result_count": l.result_count,
                "created_at": l.created_at,
            }
            for l in reversed(logs[-20:])
        ],
    }
