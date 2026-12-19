"""Authentication endpoints with organization isolation."""

from __future__ import annotations

import re

from fastapi import APIRouter, Depends, HTTPException, status
from sqlalchemy.orm import Session

from app.config import get_settings
from app.db.models import Organization, User
from app.db.session import get_db
from app.schemas.auth import AuthResponse, LoginRequest, RegisterRequest, UserProfile
from app.services.auth_service import (
    create_access_token,
    get_current_org,
    get_current_user,
    hash_password,
    verify_password,
)
from app.services.hindsight_service import HindsightService

router = APIRouter(prefix="/auth", tags=["auth"])

DEMO_ORG_NAME = "AcmeCloud Technologies"
DEMO_EMAIL = "engineer@acmecloud.dev"


def _slugify(value: str) -> str:
    slug = re.sub(r"[^a-z0-9]+", "-", value.lower()).strip("-")
    return slug[:60] or "org-memory"


def _build_auth_response(user: User, org: Organization) -> AuthResponse:
    token = create_access_token(user.id, org.id, user.email, user.role)
    return AuthResponse(
        access_token=token,
        user=UserProfile(
            id=user.id,
            org_id=org.id,
            org_name=org.name,
            hindsight_bank_id=org.hindsight_bank_id,
            name=user.name,
            email=user.email,
            role=user.role,
        ),
    )


@router.post("/register", response_model=AuthResponse, status_code=status.HTTP_201_CREATED)
async def register(payload: RegisterRequest, db: Session = Depends(get_db)):
    existing = db.query(User).filter(User.email == payload.email).first()
    if existing is not None:
        raise HTTPException(
            status_code=status.HTTP_409_CONFLICT,
            detail="An account with that email already exists",
        )

    base_slug = _slugify(payload.org_name)
    bank_id = base_slug
    counter = 1
    while db.query(Organization).filter(Organization.hindsight_bank_id == bank_id).first() is not None:
        counter += 1
        bank_id = f"{base_slug}-{counter}"

    org = Organization(name=payload.org_name, hindsight_bank_id=bank_id)
    db.add(org)
    db.flush()

    user = User(
        org_id=org.id,
        name=payload.name,
        email=payload.email,
        role="admin",
        password_hash=hash_password(payload.password),
    )
    db.add(user)
    db.commit()
    db.refresh(org)
    db.refresh(user)

    # Best-effort initialize isolated Hindsight bank for the new organization
    try:
        await HindsightService().ensure_bank(bank_id=org.hindsight_bank_id, name=f"{org.name} Memory")
    except Exception:
        pass

    return _build_auth_response(user, org)


@router.post("/login", response_model=AuthResponse)
def login(payload: LoginRequest, db: Session = Depends(get_db)):
    user = db.query(User).filter(User.email == payload.email).first()
    if user is None or not verify_password(payload.password, user.password_hash):
        raise HTTPException(
            status_code=status.HTTP_401_UNAUTHORIZED,
            detail="Invalid email or password",
        )
    org = db.query(Organization).filter(Organization.id == user.org_id).first()
    if org is None:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Organization not found")
    return _build_auth_response(user, org)


@router.post("/demo-login", response_model=AuthResponse)
def demo_login(db: Session = Depends(get_db)):
    """Authenticate as the preloaded AcmeCloud Technologies demo engineer."""
    settings = get_settings()
    org = db.query(Organization).filter(Organization.hindsight_bank_id == settings.hindsight_default_bank_id).first()
    if org is None:
        org = Organization(
            name=DEMO_ORG_NAME,
            hindsight_bank_id=settings.hindsight_default_bank_id,
        )
        db.add(org)
        db.flush()

    user = db.query(User).filter(User.org_id == org.id, User.email == DEMO_EMAIL).first()
    if user is None:
        user = User(
            org_id=org.id,
            name="Maya Lin (Incident Commander)",
            email=DEMO_EMAIL,
            role="engineer",
            password_hash=hash_password("opsrecall-demo"),
        )
        db.add(user)
        db.commit()
        db.refresh(org)
        db.refresh(user)
    else:
        db.commit()

    return _build_auth_response(user, org)


@router.get("/me", response_model=UserProfile)
def me(
    current_user: User = Depends(get_current_user),
    current_org: Organization = Depends(get_current_org),
):
    return UserProfile(
        id=current_user.id,
        org_id=current_org.id,
        org_name=current_org.name,
        hindsight_bank_id=current_org.hindsight_bank_id,
        name=current_user.name,
        email=current_user.email,
        role=current_user.role,
    )
