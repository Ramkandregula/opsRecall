"""Deployment Risk Advisor endpoints (advisory only)."""

from __future__ import annotations

from fastapi import APIRouter, Depends
from sqlalchemy import desc
from sqlalchemy.orm import Session

from app.db.models import Deployment, Organization
from app.db.session import get_db
from app.schemas.investigation import DeploymentAssessRequest
from app.services.auth_service import get_current_org
from app.services.deployment_risk_service import assess_deployment_risk

router = APIRouter(prefix="/deployments", tags=["deployments"])


@router.get("")
def list_deployment_assessments(
    db: Session = Depends(get_db),
    current_org: Organization = Depends(get_current_org),
):
    rows = (
        db.query(Deployment)
        .filter(Deployment.org_id == current_org.id)
        .order_by(desc(Deployment.created_at))
        .limit(30)
        .all()
    )
    return [
        {
            "id": d.id,
            "service": d.service,
            "change_description": d.change_description,
            "version": d.version,
            "risk_level": d.risk_level,
            "advisory_only": True,
            "auto_block": False,
            "historical_reasons": d.historical_reasons,
            "recommended_checks": d.recommended_checks,
            "created_at": d.created_at,
        }
        for d in rows
    ]


@router.post("/assess")
async def assess_deployment(
    payload: DeploymentAssessRequest,
    db: Session = Depends(get_db),
    current_org: Organization = Depends(get_current_org),
):
    return await assess_deployment_risk(
        db,
        current_org,
        service=payload.service,
        change_description=payload.change_description,
        version=payload.version,
    )
