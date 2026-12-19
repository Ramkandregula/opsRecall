"""Database maintenance CLI: backup/export incidents, import JSON, inspect counts."""

from __future__ import annotations

import argparse
import asyncio
import json
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from app.config import get_settings
from app.db.models import Incident, Investigation, Organization, Pattern
from app.db.session import get_session_factory
from scripts.import_public_data import validate_incident_record
from scripts.seed_incidents import seed_demo_organization


def export_incidents(output_path: Path, bank_id: str | None = None) -> None:
    settings = get_settings()
    target_bank = bank_id or settings.hindsight_default_bank_id
    with get_session_factory()() as db:
        org = db.query(Organization).filter(Organization.hindsight_bank_id == target_bank).first()
        if org is None:
            raise SystemExit(f"Organization with bank_id '{target_bank}' not found.")
        rows = db.query(Incident).filter(Incident.org_id == org.id).order_by(Incident.incident_code).all()
        payload = [
            {
                "incident_code": r.incident_code,
                "title": r.title,
                "description": r.description,
                "severity": r.severity,
                "status": r.status,
                "service": r.service,
                "occurred_at": r.occurred_at.isoformat() if r.occurred_at else None,
                "resolved_at": r.resolved_at.isoformat() if r.resolved_at else None,
                "error_messages": r.error_messages,
                "log_evidence": r.log_evidence,
                "deployment_changes": r.deployment_changes,
                "root_cause": r.root_cause,
                "investigation_steps": r.investigation_steps,
                "failed_fixes": r.failed_fixes,
                "successful_resolution": r.successful_resolution,
                "engineer_feedback": r.engineer_feedback,
                "outcome": r.outcome,
                "related_incident_ids": r.related_incident_ids,
                "pattern_tags": r.pattern_tags,
                "aliases": r.aliases,
                "data_origin": r.data_origin,
                "verification_status": r.verification_status,
                "source_url": r.source_url,
            }
            for r in rows
        ]
    output_path.parent.mkdir(parents=True, exist_ok=True)
    output_path.write_text(json.dumps(payload, indent=2), encoding="utf-8")
    print(f"Exported {len(payload)} incidents to {output_path}")


def import_incidents(input_path: Path, skip_hindsight: bool = False) -> None:
    raw = json.loads(input_path.read_text(encoding="utf-8"))
    validated = [validate_incident_record(item) for item in raw]
    temp_path = input_path.parent / f".validated_{input_path.name}"
    temp_path.write_text(json.dumps(validated, indent=2), encoding="utf-8")
    try:
        with get_session_factory()() as db:
            res = asyncio.run(
                seed_demo_organization(
                    db,
                    seed_file=temp_path,
                    retain_in_hindsight=not skip_hindsight,
                )
            )
        print(json.dumps(res, indent=2))
    finally:
        temp_path.unlink(missing_ok=True)


def show_stats() -> None:
    with get_session_factory()() as db:
        orgs = db.query(Organization).count()
        incs = db.query(Incident).count()
        invs = db.query(Investigation).count()
        pats = db.query(Pattern).count()
        print(json.dumps({"organizations": orgs, "incidents": incs, "investigations": invs, "patterns": pats}, indent=2))


def main() -> None:
    parser = argparse.ArgumentParser(description="OpsRecall DB maintenance utilities.")
    sub = parser.add_subparsers(dest="cmd", required=True)

    exp = sub.add_parser("export", help="Backup organization incidents to JSON")
    exp.add_argument("--output", type=Path, required=True)
    exp.add_argument("--bank-id", type=str, default=None)

    imp = sub.add_parser("import", help="Import validated incidents JSON")
    imp.add_argument("--input", type=Path, required=True)
    imp.add_argument("--skip-hindsight", action="store_true")

    sub.add_parser("stats", help="Show database row counts")

    args = parser.parse_args()
    if args.cmd == "export":
        export_incidents(args.output, args.bank_id)
    elif args.cmd == "import":
        import_incidents(args.input, args.skip_hindsight)
    elif args.cmd == "stats":
        show_stats()


if __name__ == "__main__":
    main()
