"""Idempotent seeding of AcmeCloud Technologies demo organization, incidents, patterns, and Hindsight memory."""

from __future__ import annotations

import argparse
import asyncio
import json
import logging
import sys
from datetime import datetime, timezone
from pathlib import Path
from typing import Any

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from sqlalchemy.orm import Session

from app.config import get_settings
from app.db.models import Incident, Organization, Pattern, User
from app.db.session import get_session_factory
from app.services.auth_service import hash_password
from app.services.hindsight_service import HindsightService, HindsightUnavailableError

logger = logging.getLogger(__name__)

DEFAULT_SEED_PATH = Path(__file__).resolve().parents[2] / "data" / "incidents_seed.json"
DEMO_ORG_NAME = "AcmeCloud Technologies"
DEMO_USER_EMAIL = "engineer@acmecloud.dev"


def _parse_dt(val: str | datetime | None) -> datetime | None:
    if val is None:
        return None
    if isinstance(val, datetime):
        return val
    return datetime.fromisoformat(str(val).replace("Z", "+00:00"))


def ensure_demo_org_and_user(db: Session) -> tuple[Organization, User]:
    settings = get_settings()
    org = (
        db.query(Organization)
        .filter(Organization.hindsight_bank_id == settings.hindsight_default_bank_id)
        .first()
    )
    if org is None:
        org = Organization(
            name=DEMO_ORG_NAME,
            hindsight_bank_id=settings.hindsight_default_bank_id,
        )
        db.add(org)
        db.flush()

    user = db.query(User).filter(User.org_id == org.id, User.email == DEMO_USER_EMAIL).first()
    if user is None:
        user = User(
            org_id=org.id,
            name="Maya Lin (Incident Commander)",
            email=DEMO_USER_EMAIL,
            role="admin",
            password_hash=hash_password("opsrecall-demo"),
        )
        db.add(user)
        db.flush()

    return org, user


def seed_initial_patterns(db: Session, org_id: str) -> int:
    """Derive deterministic baseline recurring patterns from seeded incidents."""
    incidents = db.query(Incident).filter(Incident.org_id == org_id).all()
    if not incidents:
        return 0

    tag_groups: dict[str, list[Incident]] = {}
    for inc in incidents:
        for tag in inc.pattern_tags or []:
            tag_groups.setdefault(tag, []).append(inc)

    created_or_updated = 0
    pattern_defs = {
        "connection_pool": (
            "DB Connection Pool Exhaustion After Config Change",
            "Configuration or worker changes shrink or leak database pool capacity, triggering cascading HTTP 503 errors. Restarting pods alone repeatedly failed.",
            "Validate pgbouncer pool_size and DB max_connections headroom in CI and before rollout; check idle-in-transaction timeouts.",
        ),
        "config_regression": (
            "Configuration Rollout Regressions",
            "Global or un-staged configuration pushes (WAF rules, BGP policies, Envoy routes, pool settings) trigger immediate production outages.",
            "Enforce staged canary rollouts, syntax/schema validation gates, and automatic commit-confirm rollback.",
        ),
        "network_connectivity": (
            "DNS & Network Routing Failures Masking as Service 503s",
            "VPC routing changes, DNS automation races, or transit bottlenecks trigger upstream 503/522 outages that mimic application saturation.",
            "Verify DNS resolution and TCP reachability before resizing DB pools or restarting application pods.",
        ),
        "deployment_failure": (
            "Dependency & Release Rollout Failures",
            "Unpinned transitive dependencies, missing secret keys, or unsupervised OS updates break startup or pod networking.",
            "Run container startup/import smoke tests and secret schema checks prior to progressive deployment.",
        ),
    }

    for tag, (name, desc, preventive) in pattern_defs.items():
        matched = tag_groups.get(tag, [])
        if len(matched) < 2:
            continue
        existing = db.query(Pattern).filter(Pattern.org_id == org_id, Pattern.name == name).first()
        inc_codes = [i.incident_code for i in matched]
        last_seen = max(
            (i.occurred_at.replace(tzinfo=timezone.utc) if i.occurred_at.tzinfo is None else i.occurred_at for i in matched),
            default=datetime.now(timezone.utc),
        )
        factors = list(dict.fromkeys(c for i in matched for c in (i.deployment_changes or [])))[:5]
        if existing is None:
            db.add(
                Pattern(
                    org_id=org_id,
                    name=name,
                    description=desc,
                    contributing_factors=factors,
                    incident_ids=inc_codes,
                    occurrence_count=len(matched),
                    last_seen_at=last_seen,
                    preventive_action=preventive,
                )
            )
        else:
            existing.incident_ids = inc_codes
            existing.occurrence_count = len(matched)
            existing.last_seen_at = last_seen
            existing.contributing_factors = factors
        created_or_updated += 1
    return created_or_updated


async def seed_demo_organization(
    db: Session,
    *,
    seed_file: Path = DEFAULT_SEED_PATH,
    retain_in_hindsight: bool = True,
) -> dict[str, Any]:
    """Idempotently seed AcmeCloud Technologies incidents into Postgres and Hindsight."""
    org, _ = ensure_demo_org_and_user(db)
    raw_items = json.loads(seed_file.read_text(encoding="utf-8"))

    inserted = 0
    updated = 0
    retained = 0
    hindsight_error: str | None = None

    hindsight = HindsightService(timeout=120.0)
    if retain_in_hindsight:
        try:
            await hindsight.ensure_bank(bank_id=org.hindsight_bank_id, name=f"{org.name} Memory")
        except HindsightUnavailableError as exc:
            hindsight_error = str(exc)
            retain_in_hindsight = False

    seeded_incidents: list[Incident] = []
    for item in raw_items:
        code = item["incident_code"]
        existing = (
            db.query(Incident)
            .filter(Incident.org_id == org.id, Incident.incident_code == code)
            .first()
        )
        if existing is None:
            inc = Incident(
                org_id=org.id,
                incident_code=code,
                title=item["title"],
                description=item["description"],
                severity=item.get("severity", "high"),
                status=item.get("status", "resolved"),
                service=item["service"],
                occurred_at=_parse_dt(item.get("occurred_at")) or datetime.now(timezone.utc),
                resolved_at=_parse_dt(item.get("resolved_at")),
                error_messages=item.get("error_messages", []),
                log_evidence=item.get("log_evidence"),
                deployment_changes=item.get("deployment_changes", []),
                root_cause=item.get("root_cause"),
                investigation_steps=item.get("investigation_steps", []),
                failed_fixes=item.get("failed_fixes", []),
                successful_resolution=item.get("successful_resolution"),
                engineer_feedback=item.get("engineer_feedback"),
                outcome=item.get("outcome", "unknown"),
                related_incident_ids=item.get("related_incident_ids", []),
                pattern_tags=item.get("pattern_tags", []),
                aliases=item.get("aliases", []),
                data_origin=item.get("data_origin", "synthetic_demo"),
                verification_status=item.get("verification_status", "seeded_demo"),
                source_url=item.get("source_url"),
                retained_in_hindsight=False,
                match_status="pending",
                no_prior_match=False,
            )
            db.add(inc)
            db.flush()
            inserted += 1
        else:
            inc = existing
            updated += 1
        seeded_incidents.append(inc)

    patterns_count = seed_initial_patterns(db, org.id)
    db.commit()

    if retain_in_hindsight:
        for inc in seeded_incidents:
            if inc.retained_in_hindsight:
                continue
            for attempt in range(4):
                try:
                    ref = await hindsight.retain_incident(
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
                            "engineer_feedback": inc.engineer_feedback,
                            "outcome": inc.outcome,
                            "pattern_tags": inc.pattern_tags,
                            "data_origin": inc.data_origin,
                            "verification_status": inc.verification_status,
                        },
                        db=db,
                        org_id=org.id,
                    )
                    inc.retained_in_hindsight = True
                    inc.hindsight_ref = ref
                    retained += 1
                    hindsight_error = None
                    break
                except HindsightUnavailableError as exc:
                    msg = str(exc)
                    if attempt < 3 and any(
                        code in msg
                        for code in ("503", "429", "UNAVAILABLE", "RESOURCE_EXHAUSTED", "Timeout", "timeout", "cancelled")
                    ):
                        await asyncio.sleep(3 * (attempt + 1))
                        continue
                    hindsight_error = msg
                    break
            if hindsight_error:
                break
            db.commit()
        db.commit()

    return {
        "org_id": org.id,
        "hindsight_bank_id": org.hindsight_bank_id,
        "inserted": inserted,
        "existing_skipped": updated,
        "retained_in_hindsight": retained,
        "patterns_seeded": patterns_count,
        "hindsight_error": hindsight_error,
    }


def main() -> None:
    parser = argparse.ArgumentParser(description="Seed AcmeCloud demo incidents into PostgreSQL and Hindsight.")
    parser.add_argument("--seed-file", type=Path, default=DEFAULT_SEED_PATH)
    parser.add_argument("--skip-hindsight", action="store_true", help="Seed PostgreSQL only without calling Hindsight")
    args = parser.parse_args()

    session_factory = get_session_factory()
    with session_factory() as db:
        result = asyncio.run(
            seed_demo_organization(
                db,
                seed_file=args.seed_file,
                retain_in_hindsight=not args.skip_hindsight,
            )
        )
    print(json.dumps(result, indent=2))


if __name__ == "__main__":
    main()
