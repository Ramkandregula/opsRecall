"""Admin seed, demo-reset, and JSON import endpoints."""

from __future__ import annotations

import json
import tempfile
from pathlib import Path
from typing import Any

from fastapi import APIRouter, Depends, HTTPException, Query, status
from pydantic import BaseModel
from sqlalchemy.orm import Session

from app.db.models import User
from app.db.session import get_db
from app.services.auth_service import get_current_user
from scripts.import_public_data import validate_incident_record
from scripts.reset_demo import reset_demo_organization
from scripts.seed_incidents import seed_demo_organization

router = APIRouter(prefix="/admin", tags=["admin"])


class ImportPayload(BaseModel):
    incidents: list[dict[str, Any]]
    retain_in_hindsight: bool = True


@router.post("/seed")
async def admin_seed(
    skip_hindsight: bool = Query(default=False),
    db: Session = Depends(get_db),
    current_user: User = Depends(get_current_user),
):
    return await seed_demo_organization(db, retain_in_hindsight=not skip_hindsight)


@router.post("/reset-demo")
async def admin_reset_demo(
    skip_hindsight: bool = Query(default=False),
    db: Session = Depends(get_db),
    current_user: User = Depends(get_current_user),
):
    return await reset_demo_organization(db, retain_in_hindsight=not skip_hindsight)


@router.post("/import")
async def admin_import(
    payload: ImportPayload,
    db: Session = Depends(get_db),
    current_user: User = Depends(get_current_user),
):
    try:
        validated = [validate_incident_record(item) for item in payload.incidents]
    except ValueError as exc:
        raise HTTPException(status_code=status.HTTP_422_UNPROCESSABLE_ENTITY, detail=str(exc)) from exc

    with tempfile.NamedTemporaryFile("w", suffix=".json", delete=False, encoding="utf-8") as tmp:
        tmp.write(json.dumps(validated, indent=2))
        tmp_path = Path(tmp.name)

    try:
        return await seed_demo_organization(
            db,
            seed_file=tmp_path,
            retain_in_hindsight=payload.retain_in_hindsight,
        )
    finally:
        tmp_path.unlink(missing_ok=True)
