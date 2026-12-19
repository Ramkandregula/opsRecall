"""Reset the AcmeCloud Technologies demo organization to a known clean seeded state."""

from __future__ import annotations

import argparse
import asyncio
import json
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from sqlalchemy.orm import Session

from app.config import get_settings
from app.db.models import (
    AgentEvent,
    CopilotMessage,
    Deployment,
    Feedback,
    Incident,
    Investigation,
    MemoryLog,
    Organization,
    Pattern,
    Postmortem,
    Recommendation,
    RetrievedMemory,
)
from app.db.session import get_session_factory
from scripts.seed_incidents import seed_demo_organization


async def reset_demo_organization(
    db: Session,
    *,
    retain_in_hindsight: bool = True,
) -> dict:
    settings = get_settings()
    org = (
        db.query(Organization)
        .filter(Organization.hindsight_bank_id == settings.hindsight_default_bank_id)
        .first()
    )
    if org is not None:
        # Clear all operational records scoped to demo org while keeping org + demo user intact
        for model in (
            AgentEvent,
            RetrievedMemory,
            Recommendation,
            Feedback,
            CopilotMessage,
            Postmortem,
            Investigation,
            Deployment,
            Pattern,
            MemoryLog,
            Incident,
        ):
            db.query(model).filter(model.org_id == org.id).delete(synchronize_session=False)
        db.commit()

    return await seed_demo_organization(db, retain_in_hindsight=retain_in_hindsight)


def main() -> None:
    parser = argparse.ArgumentParser(description="Reset AcmeCloud demo workspace to clean seeded state.")
    parser.add_argument("--skip-hindsight", action="store_true")
    args = parser.parse_args()

    session_factory = get_session_factory()
    with session_factory() as db:
        result = asyncio.run(reset_demo_organization(db, retain_in_hindsight=not args.skip_hindsight))
    print(json.dumps(result, indent=2))


if __name__ == "__main__":
    main()
