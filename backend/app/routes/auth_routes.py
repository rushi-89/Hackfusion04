import base64
import hashlib
import hmac
import os
import secrets
import smtplib
from email.message import EmailMessage
from io import BytesIO

import qrcode
from qrcode.image.svg import SvgPathImage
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
    get_mfa_pending_user,
    get_mfa_setup_user,
)
from app.models.role_profiles import Citizen, DepartmentAdmin, Officer
from app.models.user import User
from app.models.user_security import CitizenEmailOTP, StaffInvitation, UserMFA
from app.security.mfa import (
    build_provisioning_uri,
    decrypt_totp_secret,
    encrypt_totp_secret,
    generate_totp_secret,
    verify_totp_code,
)
from app.security.passwords import hash_password, verify_password
from app.security.tokens import create_token


router = APIRouter(prefix="/api/auth", tags=["Authentication"])

STAFF_ROLES = {"department_admin", "officer", "system_admin"}
ACCESS_TOKEN_HOURS = 8
MFA_TOKEN_MINUTES = 5
MFA_SETUP_TOKEN_MINUTES = 15


class GoogleAuthRequest(BaseModel):
    credential: str = Field(min_length=20)


class CitizenEmailCodeRequest(BaseModel):
    email: EmailStr


class CitizenEmailVerifyRequest(BaseModel):
    email: EmailStr
    code: str = Field(min_length=6, max_length=6)
    password: str = Field(min_length=12, max_length=1024)
    full_name: str | None = Field(default=None, max_length=100)


class CitizenEmailLoginRequest(BaseModel):
    email: EmailStr
    password: str = Field(min_length=1, max_length=1024)


class StaffActivationRequest(BaseModel):
    invitation_token: str = Field(min_length=20, max_length=512)
    password: str = Field(min_length=12, max_length=1024)
    confirm_password: str = Field(min_length=12, max_length=1024)


class StaffLoginRequest(BaseModel):
    email: EmailStr
    password: str = Field(min_length=1, max_length=1024)
    expected_role: Literal["system_admin", "department_admin", "officer"]


class MFACodeRequest(BaseModel):
    code: str = Field(min_length=6, max_length=32)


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


def _issue_temporary_token(user: User, purpose: str) -> str:
    minutes = MFA_SETUP_TOKEN_MINUTES if purpose == "mfa_setup" else MFA_TOKEN_MINUTES
    return create_token(
        user_id=user.id,
        email=user.email,
        role=user.role,
        purpose=purpose,
        expires_in=timedelta(minutes=minutes),
    )


def _activation_token_hash(token: str) -> str:
    return hashlib.sha256(token.encode("utf-8")).hexdigest()


def _mfa_setup_required(user: User) -> dict:
    return {
        "mfa_setup_required": True,
        "mfa_setup_token": _issue_temporary_token(user, "mfa_setup"),
        "role": user.role,
        "token_type": "bearer",
    }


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



def _send_citizen_otp(email: str, code: str) -> None:
    """Send a short-lived citizen verification code using configured SMTP."""
    host = os.getenv("SMTP_HOST")
    username = os.getenv("SMTP_USERNAME")
    password = os.getenv("SMTP_PASSWORD")
    sender = os.getenv("SMTP_FROM_EMAIL") or username
    port = int(os.getenv("SMTP_PORT", "587"))
    if not all([host, username, password, sender]):
        raise HTTPException(
            status_code=503,
            detail="Email verification is not configured yet. Please use Google sign-in or contact support.",
        )

    message = EmailMessage()
    message["Subject"] = "Your GrievSathi verification code"
    message["From"] = sender
    message["To"] = email
    message.set_content(
        f"Your GrievSathi verification code is {code}. "
        "It expires in 10 minutes. Do not share this code with anyone."
    )
    try:
        with smtplib.SMTP(host, port, timeout=15) as server:
            server.starttls()
            server.login(username, password)
            server.send_message(message)
    except Exception:
        raise HTTPException(
            status_code=503,
            detail="We could not send the verification email. Please try again later.",
        )


@router.post("/citizen/email/request-code")
def request_citizen_email_code(
    payload: CitizenEmailCodeRequest,
    db: Session = Depends(get_db),
):
    email = str(payload.email).lower().strip()
    user = db.query(User).filter(User.email == email).first()
    if user and user.role != "citizen":
        return {"message": "If this address can be used for citizen access, a verification code will be sent."}

    now = datetime.now(timezone.utc)
    recent_count = db.query(CitizenEmailOTP).filter(
        CitizenEmailOTP.email == email,
        CitizenEmailOTP.created_at >= now - timedelta(minutes=15),
    ).count()
    if recent_count >= 3:
        raise HTTPException(status_code=429, detail="Too many code requests. Please wait 15 minutes.")

    code = f"{secrets.randbelow(1_000_000):06d}"
    record = CitizenEmailOTP(
        email=email,
        code_hash=hmac.new(os.getenv("JWT_SECRET_KEY", "").encode(), code.encode(), hashlib.sha256).hexdigest(),
        purpose="password_setup",
        expires_at=now + timedelta(minutes=10),
    )
    db.add(record)
    db.commit()
    try:
        _send_citizen_otp(email, code)
    except HTTPException:
        db.delete(record)
        db.commit()
        raise
    return {"message": "If this address can be used for citizen access, a verification code has been sent."}


@router.post("/citizen/email/verify")
def verify_citizen_email_code(
    payload: CitizenEmailVerifyRequest,
    db: Session = Depends(get_db),
):
    email = str(payload.email).lower().strip()
    now = datetime.now(timezone.utc)
    record = db.query(CitizenEmailOTP).filter(
        CitizenEmailOTP.email == email,
        CitizenEmailOTP.purpose == "password_setup",
        CitizenEmailOTP.consumed_at.is_(None),
        CitizenEmailOTP.expires_at > now,
    ).order_by(CitizenEmailOTP.created_at.desc()).first()
    if not record or record.attempts >= 5:
        raise HTTPException(status_code=400, detail="Verification code is invalid or expired.")

    record.attempts += 1
    expected_hash = hmac.new(os.getenv("JWT_SECRET_KEY", "").encode(), payload.code.encode(), hashlib.sha256).hexdigest()
    if not hmac.compare_digest(expected_hash, record.code_hash):
        db.commit()
        raise HTTPException(status_code=400, detail="Verification code is invalid or expired.")

    user = db.query(User).filter(User.email == email).first()
    if user and (user.role != "citizen" or not user.is_active):
        db.commit()
        raise HTTPException(status_code=403, detail="This account cannot use citizen login.")

    if not user:
        user = User(
            full_name=(payload.full_name or email.split("@")[0]).strip()[:100],
            email=email,
            role="citizen",
            is_active=True,
        )
        db.add(user)
        db.flush()

    user.hashed_password = hash_password(payload.password)
    citizen_profile = db.query(Citizen).filter(Citizen.user_id == user.id).first()
    if not citizen_profile:
        db.add(Citizen(user_id=user.id))
    record.consumed_at = now
    db.commit()
    db.refresh(user)
    return _access_response(user, db)


@router.post("/citizen/email/login")
def citizen_email_login(
    payload: CitizenEmailLoginRequest,
    db: Session = Depends(get_db),
):
    email = str(payload.email).lower().strip()
    user = db.query(User).filter(User.email == email).first()
    if (
        not user
        or user.role != "citizen"
        or not user.is_active
        or not verify_password(payload.password, user.hashed_password)
    ):
        raise HTTPException(status_code=401, detail="Invalid email or password.")
    return _access_response(user, db)


@router.post("/staff/activate")
def activate_staff_account(
    payload: StaffActivationRequest,
    db: Session = Depends(get_db),
):
    """Accept a one-time invitation, set a password and begin MFA enrollment."""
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

    mfa_record = db.query(UserMFA).filter(
        UserMFA.user_id == user.id
    ).first()
    if mfa_record and mfa_record.is_enabled:
        raise HTTPException(
            status_code=409,
            detail="MFA is already configured for this account.",
        )

    try:
        user.hashed_password = hash_password(payload.password)
        user.is_active = True
        invitation.accepted_at = now

        if not mfa_record:
            db.add(UserMFA(user_id=user.id))

        db.commit()
    except ValueError as exc:
        db.rollback()
        raise HTTPException(status_code=400, detail=str(exc))
    except Exception:
        db.rollback()
        raise HTTPException(status_code=500, detail="Unable to activate staff account.")

    return _mfa_setup_required(user)


@router.post("/staff/login")
def staff_login(payload: StaffLoginRequest, db: Session = Depends(get_db)):
    """Password step for department admins, officers and system admins."""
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

    # System Admin accounts use password-only login. Department Admins and
    # Officers continue to require MFA.
    if user.role == "system_admin":
        return _access_response(user, db)

    mfa_record = db.query(UserMFA).filter(
        UserMFA.user_id == user.id
    ).first()

    if not mfa_record or not mfa_record.is_enabled:
        return _mfa_setup_required(user)

    return {
        "mfa_required": True,
        "mfa_token": _issue_temporary_token(user, "mfa_pending"),
        "token_type": "bearer",
    }


@router.post("/staff/mfa/setup")
def setup_staff_mfa(
    current_user: User = Depends(get_mfa_setup_user),
    db: Session = Depends(get_db),
):
    """Generate an encrypted TOTP secret and return its authenticator URI."""
    mfa_record = db.query(UserMFA).filter(
        UserMFA.user_id == current_user.id
    ).first()

    if not mfa_record:
        mfa_record = UserMFA(user_id=current_user.id)
        db.add(mfa_record)

    if mfa_record.is_enabled:
        raise HTTPException(
            status_code=409,
            detail="MFA is already enabled. Contact the system administrator to reset it.",
        )

    secret = generate_totp_secret()
    try:
        mfa_record.secret_ciphertext = encrypt_totp_secret(secret)
        mfa_record.confirmed_at = None
        db.commit()
    except RuntimeError:
        db.rollback()
        raise HTTPException(
            status_code=500,
            detail="MFA encryption is not configured on the server.",
        )

    provisioning_uri = build_provisioning_uri(secret, current_user.email)
    qr_buffer = BytesIO()
    qr_image = qrcode.make(provisioning_uri, image_factory=SvgPathImage)
    qr_image.save(qr_buffer)
    qr_code_data_url = "data:image/svg+xml;base64," + base64.b64encode(
        qr_buffer.getvalue()
    ).decode("ascii")

    return {
        "provisioning_uri": provisioning_uri,
        "qr_code_data_url": qr_code_data_url,
        "message": "Scan this QR code with an authenticator app, then verify a six-digit code.",
    }


@router.post("/staff/mfa/confirm")
def confirm_staff_mfa(
    payload: MFACodeRequest,
    current_user: User = Depends(get_mfa_setup_user),
    db: Session = Depends(get_db),
):
    """Confirm authenticator enrollment and activate the session."""
    mfa_record = db.query(UserMFA).filter(
        UserMFA.user_id == current_user.id
    ).first()

    if not mfa_record or not mfa_record.secret_ciphertext:
        raise HTTPException(status_code=400, detail="Start MFA enrollment first.")

    if mfa_record.is_enabled:
        raise HTTPException(status_code=409, detail="MFA is already enabled.")

    try:
        secret = decrypt_totp_secret(mfa_record.secret_ciphertext)
    except RuntimeError:
        raise HTTPException(
            status_code=500,
            detail="MFA encryption configuration is invalid.",
        )

    if not verify_totp_code(secret, payload.code):
        raise HTTPException(status_code=400, detail="Invalid authenticator code.")

    now = datetime.now(timezone.utc)

    try:
        mfa_record.is_enabled = True
        mfa_record.confirmed_at = now
        mfa_record.last_verified_at = now
        db.commit()
        db.refresh(current_user)
    except Exception:
        db.rollback()
        raise HTTPException(
            status_code=500,
            detail="Unable to complete MFA enrollment.",
        )

    return _access_response(current_user, db)


@router.post("/staff/mfa/verify")
def verify_staff_mfa(
    payload: MFACodeRequest,
    current_user: User = Depends(get_mfa_pending_user),
    db: Session = Depends(get_db),
):
    """Verify the authenticator TOTP code after password login."""
    mfa_record = db.query(UserMFA).filter(
        UserMFA.user_id == current_user.id
    ).first()

    if (
        not mfa_record
        or not mfa_record.is_enabled
        or not mfa_record.secret_ciphertext
    ):
        raise HTTPException(status_code=403, detail="MFA is not enabled.")

    try:
        secret = decrypt_totp_secret(mfa_record.secret_ciphertext)
    except RuntimeError:
        raise HTTPException(
            status_code=500,
            detail="MFA encryption configuration is invalid.",
        )

    if not verify_totp_code(secret, payload.code):
        raise HTTPException(status_code=401, detail="Invalid authenticator code.")

    mfa_record.last_verified_at = datetime.now(timezone.utc)
    db.commit()

    return _access_response(current_user, db)
