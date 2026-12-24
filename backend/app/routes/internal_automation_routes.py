"""Protected internal endpoints for automation delivery receipts and retries."""

import hmac
import os
from datetime import datetime, timezone
from typing import Literal

from fastapi import APIRouter, BackgroundTasks, Depends, Header, HTTPException
from pydantic import BaseModel, Field
from sqlalchemy import or_
from sqlalchemy.orm import Session

from app.database import get_db
from app.dependencies import get_current_user
from app.models.user import User
from app.models.workflow import AutomationOutbox
from app.services.observability import flush_observability, observe_step, safe_update
from app.services.automation_outbox import (
    apply_delivery_receipt,
    dispatch_automation_event,
    reconcile_stale_automation_events,
    get_automation_event_trace_context,
)


router = APIRouter(
    prefix="/api/internal/automation-events",
    tags=["Internal automation"],
)


class AutomationDeliveryReceipt(BaseModel):
    event_id: str = Field(min_length=36, max_length=36)
    delivery_attempt_id: str = Field(min_length=36, max_length=36)
    outcome: Literal["sent", "failed"]
    error: str | None = Field(default=None, max_length=1000)


def _verify_n8n_secret(provided_secret: str | None) -> None:
    expected_secret = os.getenv("N8N_WEBHOOK_SECRET", "")
    if not expected_secret:
        raise HTTPException(
            status_code=503,
            detail="Automation callback authentication is not configured.",
        )
    if not provided_secret or not hmac.compare_digest(provided_secret, expected_secret):
        raise HTTPException(status_code=401, detail="Invalid automation callback credential.")


@router.post("/receipt")
def record_automation_delivery_receipt(
    payload: AutomationDeliveryReceipt,
    provided_secret: str | None = Header(default=None, alias="X-GrievSathi-Secret"),
    db: Session = Depends(get_db),
):
    """Record whether the n8n email node actually sent or failed the message."""
    _verify_n8n_secret(provided_secret)
    event = (
        db.query(AutomationOutbox)
        .filter(AutomationOutbox.event_id == payload.event_id)
        .with_for_update()
        .first()
    )
    if not event:
        raise HTTPException(status_code=404, detail="Automation event not found.")

    trace_context = get_automation_event_trace_context(event)
    with observe_step(
        "email-delivery-receipt",
        input_data={"event_type": event.event_type, "outcome": payload.outcome},
        metadata={
            "workflow": "grievance_email_automation",
            "event_id": event.event_id,
            "delivery_attempt_id": payload.delivery_attempt_id,
            "source": "n8n_brevo_callback",
        },
        trace_context=trace_context,
    ) as receipt_observation:
        matched = apply_delivery_receipt(
            event,
            payload.outcome,
            delivery_attempt_id=payload.delivery_attempt_id,
            error=payload.error,
            now=datetime.now(timezone.utc),
        )
        db.commit()
        safe_update(
            receipt_observation,
            output={
                "receipt_applied": matched,
                "delivery_status": event.status,
                "retry_scheduled": event.status == "pending",
            },
        )
    flush_observability()
    return {
        "event_id": event.event_id,
        "status": event.status,
        "receipt_applied": matched,
        "delivery_confirmed": event.status == "delivered",
        "retry_scheduled": event.status == "pending",
    }


@router.post("/retry-due")
def retry_due_automation_events(
    background_tasks: BackgroundTasks,
    provided_secret: str | None = Header(default=None, alias="X-GrievSathi-Secret"),
    db: Session = Depends(get_db),
):
    """Dispatch due, explicitly retryable events and reconcile missing receipts."""
    _verify_n8n_secret(provided_secret)
    now = datetime.now(timezone.utc)
    unknown_count = reconcile_stale_automation_events(db, now=now)
    due_events = (
        db.query(AutomationOutbox)
        .filter(
            AutomationOutbox.status == "pending",
            or_(
                AutomationOutbox.next_attempt_at.is_(None),
                AutomationOutbox.next_attempt_at <= now,
            ),
        )
        .order_by(AutomationOutbox.created_at.asc())
        .limit(50)
        .all()
    )
    event_ids = [event.event_id for event in due_events]
    db.commit()
    for event_id in event_ids:
        background_tasks.add_task(dispatch_automation_event, event_id)
    return {"queued_count": len(event_ids), "delivery_unknown_count": unknown_count}


@router.get("/attention")
def list_automation_events_requiring_attention(
    db: Session = Depends(get_db),
    current_user: User = Depends(get_current_user),
):
    """Expose safe delivery metadata to System Admins, never encrypted payloads."""
    if current_user.role != "system_admin":
        raise HTTPException(status_code=403, detail="Only the System Admin can view automation events.")
    events = (
        db.query(AutomationOutbox)
        .filter(AutomationOutbox.status.in_(["failed", "delivery_unknown"]))
        .order_by(AutomationOutbox.created_at.desc())
        .limit(100)
        .all()
    )
    return [
        {
            "event_id": event.event_id,
            "event_type": event.event_type,
            "status": event.status,
            "attempt_count": event.attempt_count,
            "created_at": event.created_at,
            "dispatched_at": event.dispatched_at,
            "last_error": event.last_error,
        }
        for event in events
    ]


@router.post("/{event_id}/retry")
def manually_retry_automation_event(
    event_id: str,
    background_tasks: BackgroundTasks,
    db: Session = Depends(get_db),
    current_user: User = Depends(get_current_user),
):
    """Allow a System Admin to retry a failed or ambiguous event after checking n8n."""
    if current_user.role != "system_admin":
        raise HTTPException(status_code=403, detail="Only the System Admin can retry an automation event.")
    event = (
        db.query(AutomationOutbox)
        .filter(AutomationOutbox.event_id == event_id)
        .with_for_update()
        .first()
    )
    if not event:
        raise HTTPException(status_code=404, detail="Automation event not found.")
    if event.status not in {"failed", "delivery_unknown"}:
        raise HTTPException(
            status_code=409,
            detail="Only failed or delivery-unknown events can be manually retried.",
        )
    event.status = "pending"
    event.attempt_count = 0
    event.delivery_attempt_id = None
    event.next_attempt_at = None
    event.last_error = "Manual retry requested by System Admin."
    db.commit()
    background_tasks.add_task(dispatch_automation_event, event.event_id)
    return {"event_id": event.event_id, "status": "pending", "queued": True}
