"""Short-lived email verification challenges for citizen password setup."""

from sqlalchemy import Column, Integer, String, DateTime, ForeignKey
from sqlalchemy.sql import func

from app.database import Base


class CitizenEmailOTP(Base):
    __tablename__ = "citizen_email_otps"

    id = Column(Integer, primary_key=True)
    email = Column(String(150), nullable=False, unique=True, index=True)
    otp_hash = Column(String(64), nullable=False)
    expires_at = Column(DateTime(timezone=True), nullable=False)
    attempts = Column(Integer, nullable=False, default=0)
    created_at = Column(DateTime(timezone=True), server_default=func.now(), nullable=False)
