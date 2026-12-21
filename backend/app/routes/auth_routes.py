import hashlib

from datetime import datetime, timedelta, timezone

from fastapi import APIRouter, Depends, HTTPException
from google.auth.transport import requests
from google.oauth2 import id_token
from pydantic import BaseModel, EmailStr, Field
from typing import Literal
from sqlalchemy.orm import Session

from app.database import get_db
from app.dependencies import (
    get_current_user,
)
from app.models.role_profiles import Citizen, DepartmentAdmin, Officer
from app.models.user import User
from app.models.user_security import StaffInvitation
from app.security.passwords import hash_password, verify_password
from app.security.tokens import create_token


router = APIRouter(prefix="/api/auth", tags=["Authentication"])

STAFF_ROLES = {"department_admin", "officer", "system_admin"}
ACCESS_TOKEN_HOURS = 8


class GoogleAuthRequest(BaseModel):
    credential: str = Field(min_length=20)


class StaffActivationRequest(BaseModel):
    invitation_token: str = Field(min_length=20, max_length=512)
    password: str = Field(min_length=12, max_length=1024)
    confirm_password: str = Field(min_length=12, max_length=1024)


class StaffLoginRequest(BaseModel):
    email: EmailStr
    password: str = Field(min_length=1, max_length=1024)
    expected_role: Literal["system_admin", "department_admin", "officer"]


def _user_response(user: User, db: Session) -> dict:
    department_id = user.department_id

    if user.role == "department_admin":
        profile = db.query(DepartmentAdmin).filter(DepartmentAdmin.user_id == user.id).first()
        department_id = profile.department_id if profile else department_id
    elif user.role == "officer":
        profile = db.query(Officer).filter(Officer.user_id == user.id).first()
        department_id = profile.department_id if profile else department_id

    return {
        "id": user.id,
        "full_name": user.full_name,
        "email": user.email,
        "role": user.role,
        "department_id": department_id,
    }


def _issue_access_token(user: User) -> str:
    return create_token(
        user_id=user.id,
        email=user.email,
        role=user.role,
        purpose="access",
        expires_in=timedelta(hours=ACCESS_TOKEN_HOURS),
    )


def _activation_token_hash(token: str) -> str:
    return hashlib.sha256(token.encode("utf-8")).hexdigest()


def _access_response(user: User, db: Session) -> dict:
    result = {
        "access_token": _issue_access_token(user),
        "token_type": "bearer",
        "user": _user_response(user, db),
    }
    return result


@router.get("/me")
def get_my_profile(
    current_user: User = Depends(get_current_user),
    db: Session = Depends(get_db),
):
    return _user_response(current_user, db)


@router.post("/google")
def google_login(payload: GoogleAuthRequest, db: Session = Depends(get_db)):
    """Google sign-in is exclusively for citizen accounts."""
    import os

    client_id = os.getenv("GOOGLE_CLIENT_ID")
    if not client_id:
        raise HTTPException(
            status_code=500,
            detail="Google authentication is not configured.",
        )

    try:
        google_user = id_token.verify_oauth2_token(
            payload.credential,
            requests.Request(),
            client_id,
        )
    except ValueError:
        raise HTTPException(
            status_code=401,
            detail="Invalid or expired Google credential.",
        )

    if not google_user.get("email_verified"):
        raise HTTPException(
            status_code=401,
            detail="Google email is not verified.",
        )

    google_sub = google_user.get("sub")
    email = str(google_user.get("email", "")).lower().strip()
    full_name = google_user.get("name") or email

    if not google_sub or not email:
        raise HTTPException(status_code=401, detail="Invalid Google account.")

    user = db.query(User).filter(User.email == email).first()

    if user and user.role != "citizen":
        raise HTTPException(
            status_code=403,
            detail="Staff accounts must use the official staff login.",
        )

    if user:
        if user.google_sub and user.google_sub != google_sub:
            raise HTTPException(
                status_code=403,
                detail="This email is linked to another Google account.",
            )
        if not user.is_active:
            raise HTTPException(status_code=403, detail="Account is disabled.")
        user.google_sub = google_sub
    else:
        user = User(
            full_name=full_name,
            email=email,
            google_sub=google_sub,
            role="citizen",
            is_active=True,
        )
        db.add(user)
        db.flush()

    citizen_profile = db.query(Citizen).filter(
        Citizen.user_id == user.id
    ).first()
    if not citizen_profile:
        db.add(Citizen(user_id=user.id))

    try:
        db.commit()
        db.refresh(user)
    except Exception:
        db.rollback()
        raise HTTPException(
            status_code=500,
            detail="Unable to create the citizen account.",
        )

    return _access_response(user, db)


@router.post("/staff/activate")
def activate_staff_account(
    payload: StaffActivationRequest,
    db: Session = Depends(get_db),
):
    """Accept a one-time invitation and activate the staff account."""
    if payload.password != payload.confirm_password:
        raise HTTPException(status_code=400, detail="Passwords do not match.")

    invitation = db.query(StaffInvitation).filter(
        StaffInvitation.token_hash == _activation_token_hash(payload.invitation_token)
    ).with_for_update().first()

    now = datetime.now(timezone.utc)
    if (
        not invitation
        or invitation.accepted_at is not None
        or invitation.revoked_at is not None
        or invitation.expires_at <= now
    ):
        raise HTTPException(
            status_code=400,
            detail="Invitation is invalid, expired or already used.",
        )

    user = db.query(User).filter(User.id == invitation.user_id).first()
    if not user or user.role not in STAFF_ROLES:
        raise HTTPException(status_code=400, detail="Staff account is unavailable.")

    try:
        user.hashed_password = hash_password(payload.password)
        user.is_active = True
        invitation.accepted_at = now

        db.commit()
    except ValueError as exc:
        db.rollback()
        raise HTTPException(status_code=400, detail=str(exc))
    except Exception:
        db.rollback()
        raise HTTPException(status_code=500, detail="Unable to activate staff account.")

    return _access_response(user, db)


@router.post("/staff/login")
def staff_login(payload: StaffLoginRequest, db: Session = Depends(get_db)):
    """Authenticate staff accounts using email and password."""
    email = str(payload.email).lower().strip()
    user = db.query(User).filter(User.email == email).first()

    if (
        not user
        or user.role != payload.expected_role
        or not user.is_active
        or not verify_password(payload.password, user.hashed_password)
    ):
        raise HTTPException(
            status_code=401,
            detail="Invalid email or password.",
        )

    return _access_response(user, db)
