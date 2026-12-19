"""Advisory-only Deployment Risk Advisor grounded in Hindsight memory and historical incidents."""

from __future__ import annotations

import re
from typing import Any

from sqlalchemy.orm import Session

from app.db.models import Deployment, Incident, Organization
from app.services.hindsight_service import HindsightService, HindsightUnavailableError
from app.services.incident_parser import resolve_service_aliases

INC_CODE_RE = re.compile(r"\bINC-\d{3,5}\b", re.IGNORECASE)


async def assess_deployment_risk(
    db: Session,
    org: Organization,
    *,
    service: str,
    change_description: str,
    version: str,
) -> dict[str, Any]:
    """Produce a historical risk advisory (never auto-blocks deployments)."""
    aliases = resolve_service_aliases(service)
    queries = [
        f"Deployment incidents for {service} involving {change_description}",
        f"Configuration or release failures on {service} ({', '.join(aliases[:3])})" if aliases else f"Configuration failures on {service}",
    ]

    recalled_codes: list[str] = []
    recalled_snippets: list[str] = []
    hindsight_error: str | None = None
    try:
        memories = await HindsightService().recall_queries(
            bank_id=org.hindsight_bank_id,
            queries=queries,
            db=db,
            org_id=org.id,
            budget="mid",
            max_tokens=2048,
        )
        for m in memories:
            code = m.source_incident_code
            if not code:
                match = INC_CODE_RE.search(m.text)
                if match:
                    code = match.group(0).upper()
            if code and code not in recalled_codes:
                recalled_codes.append(code)
            recalled_snippets.append(m.text[:260])
    except HindsightUnavailableError as exc:
        hindsight_error = str(exc)

    # Also inspect org incidents matching service/aliases or change keywords
    svc_terms = {service.lower(), *(a.lower() for a in aliases)}
    change_tokens = {w for w in re.findall(r"[a-z0-9_]+", change_description.lower()) if len(w) > 3}
    all_incidents = db.query(Incident).filter(Incident.org_id == org.id).all()

    matched_incidents: list[Incident] = []
    for inc in all_incidents:
        inc_svc = inc.service.lower()
        inc_aliases = [str(a).lower() for a in (inc.aliases or [])]
        svc_hit = inc_svc in svc_terms or any(t in inc_svc for t in svc_terms) or any(a in svc_terms for a in inc_aliases)
        text_blob = f"{inc.title} {inc.description} {inc.root_cause or ''} {' '.join(inc.deployment_changes or [])}".lower()
        kw_hits = sum(1 for tok in change_tokens if tok in text_blob)
        if inc.incident_code in recalled_codes or (svc_hit and kw_hits >= 1) or kw_hits >= 2:
            matched_incidents.append(inc)

    # Deduplicate prioritizing recalled order + severity
    seen_codes = set()
    ordered_matches: list[Incident] = []
    by_code = {i.incident_code: i for i in matched_incidents}
    for c in recalled_codes:
        if c in by_code and c not in seen_codes:
            seen_codes.add(c)
            ordered_matches.append(by_code[c])
    for inc in matched_incidents:
        if inc.incident_code not in seen_codes:
            seen_codes.add(inc.incident_code)
            ordered_matches.append(inc)

    critical_hits = sum(1 for i in ordered_matches if i.severity in {"critical", "high"})
    if len(ordered_matches) >= 2 or critical_hits >= 2:
        risk_level = "Elevated risk — Review recommended"
    elif len(ordered_matches) == 1:
        risk_level = "Moderate risk — Verification advised"
    else:
        risk_level = "Low historical risk — Standard checks"

    historical_reasons = [
        f"{inc.incident_code} ({inc.service}, {inc.severity}): {inc.root_cause or inc.title}"
        for inc in ordered_matches[:5]
    ]
    if not historical_reasons:
        historical_reasons = ["No closely matching prior deployment failure found in organizational memory."]

    recommended_checks: list[str] = []
    lower_chg = change_description.lower()
    if any(k in lower_chg for k in ("pool", "connection", "pgbouncer", "hikari", "db", "database")):
        recommended_checks.extend(
            [
                "Validate PostgreSQL max_connections headroom against proposed pool_size * max_replicas",
                "Load-test connection pool behavior under peak concurrency in staging",
            ]
        )
    if any(k in lower_chg for k in ("config", "env", "secret", "helm", "route", "waf", "bgp", "dns")):
        recommended_checks.extend(
            [
                "Run configuration schema & syntax dry-run validation before rollout",
                "Canary release on 5% traffic slice and verify error rate stability",
            ]
        )
    if not recommended_checks:
        recommended_checks.append(f"Run canary health verification for {service} {version} before full rollout")

    recommended_checks.extend(
        [
            f"Verify instant rollback configuration for {service} prior to {version}",
            "Require explicit engineer approval before promoting change to 100% production traffic",
        ]
    )

    deployment = Deployment(
        org_id=org.id,
        service=service,
        change_description=change_description,
        version=version,
        risk_level=risk_level,
        historical_reasons=historical_reasons,
        recommended_checks=recommended_checks,
    )
    db.add(deployment)
    db.commit()
    db.refresh(deployment)

    return {
        "id": deployment.id,
        "service": deployment.service,
        "change_description": deployment.change_description,
        "version": deployment.version,
        "risk_level": deployment.risk_level,
        "advisory_only": True,
        "auto_block": False,
        "disclaimer": "Historical risk advisory only — OpsRecall never auto-blocks deployments or predicts outages with certainty.",
        "historical_reasons": historical_reasons,
        "matched_incident_codes": [i.incident_code for i in ordered_matches[:5]],
        "recommended_checks": recommended_checks,
        "hindsight_error": hindsight_error,
        "created_at": deployment.created_at,
    }
