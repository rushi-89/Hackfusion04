"""Durable, encrypted automation-event delivery with confirmed email receipts."""

import json
import logging
import os
from datetime import datetime, timedelta, timezone
from uuid import uuid4

import httpx
from cryptography.fernet import Fernet, InvalidToken

from app.database import SessionLocal
from app.models.workflow import AutomationOutbox
from app.services.observability import current_trace_context, flush_observability, observe_step, safe_update

logger = logging.getLogger(__name__)

MAX_DISPATCH_ATTEMPTS = 6
RETRY_DELAYS_SECONDS = (60, 300, 900, 1800, 3600)
RECEIPT_TIMEOUT = timedelta(minutes=15)
DISPATCH_TIMEOUT = timedelta(minutes=20)


def _fernet() -> Fernet:
    # Prefer a dedicated automation key. Fall back to the existing Fernet
    # MFA key for backward-compatible first deployment if no dedicated key is set.
    key = (
        os.getenv("AUTOMATION_EVENT_ENCRYPTION_KEY", "").strip()
        or os.getenv("MFA_ENCRYPTION_KEY", "").strip()
    )
    if not key:
        raise RuntimeError(
            "Set AUTOMATION_EVENT_ENCRYPTION_KEY (recommended) or MFA_ENCRYPTION_KEY."
        )
    try:
        return Fernet(key.encode("utf-8"))
    except Exception as exc:
        raise RuntimeError("The automation encryption key must be a valid Fernet key.") from exc


def retry_delay_for_attempt(attempt_count: int) -> timedelta:
    """Return bounded exponential backoff for the next dispatch attempt."""
    index = max(0, min(max(1, attempt_count) - 1, len(RETRY_DELAYS_SECONDS) - 1))
    return timedelta(seconds=RETRY_DELAYS_SECONDS[index])


def apply_delivery_receipt(
    event,
    outcome: str,
    delivery_attempt_id: str,
    error: str | None = None,
    now=None,
) -> bool:
    """Apply an idempotent receipt only for the active delivery attempt."""
    now = now or datetime.now(timezone.utc)
    if not delivery_attempt_id or delivery_attempt_id != event.delivery_attempt_id:
        return False

    if outcome == "sent":
        event.status = "delivered"
        event.delivered_at = now
        event.next_attempt_at = None
        event.last_error = None
        return True

    # A late failure callback must never undo a confirmed successful delivery.
    if event.status == "delivered":
        return False

    event.last_error = (error or "The email provider reported a send failure.")[:1000]
    if event.attempt_count >= MAX_DISPATCH_ATTEMPTS:
        event.status = "failed"
        event.next_attempt_at = None
    else:
        event.status = "pending"
        event.next_attempt_at = now + retry_delay_for_attempt(event.attempt_count)
    return True


def queue_automation_event(db, event_type: str, data: dict) -> AutomationOutbox:
    """Encrypt and store the event in the same DB transaction as its business change."""
    event_id = str(uuid4())
    payload = {
        "event_id": event_id,
        "event": event_type,
        "occurred_at": datetime.now(timezone.utc).isoformat(),
        "data": data,
        # Preserve only Langfuse correlation IDs inside the encrypted outbox payload.
        "_observability": current_trace_context(),
    }
    encrypted = _fernet().encrypt(
        json.dumps(payload, ensure_ascii=False, separators=(",", ":")).encode("utf-8")
    ).decode("ascii")
    event = AutomationOutbox(
        event_id=event_id,
        event_type=event_type,
        payload_encrypted=encrypted,
        status="pending",
    )
    db.add(event)
    db.flush()
    return event


def get_automation_event_trace_context(event) -> dict:
    """Read the encrypted Langfuse correlation context for a receipt callback."""
    try:
        payload = json.loads(
            _fernet().decrypt(event.payload_encrypted.encode("ascii")).decode("utf-8")
        )
        context = payload.get("_observability") or {}
        return {
            key: context[key]
            for key in ("trace_id", "parent_span_id")
            if isinstance(context.get(key), str) and context[key]
        }
    except (InvalidToken, ValueError, RuntimeError, TypeError):
        logger.warning("Could not read Langfuse context for automation event %s.", event.event_id)
        return {}


def _schedule_dispatch_retry(event, error: str, now) -> None:
    event.last_error = error[:1000]
    if event.attempt_count >= MAX_DISPATCH_ATTEMPTS:
        event.status = "failed"
        event.next_attempt_at = None
    else:
        event.status = "pending"
        event.next_attempt_at = now + retry_delay_for_attempt(event.attempt_count)


def dispatch_automation_event(event_id: str) -> None:
    """Send an event to n8n; n8n later reports the actual email result."""
    webhook_url = os.getenv("N8N_WEBHOOK_URL", "").strip()
    webhook_secret = os.getenv("N8N_WEBHOOK_SECRET", "")

    with SessionLocal() as db:
        event = (
            db.query(AutomationOutbox)
            .filter(AutomationOutbox.event_id == event_id)
            .with_for_update()
            .first()
        )
        if not event or event.status in {"delivered", "failed", "legacy_acknowledged"}:
            return
        if event.status != "pending":
            return

        now = datetime.now(timezone.utc)
        if event.next_attempt_at and event.next_attempt_at > now:
            return
        if not webhook_url or not webhook_secret:
            event.last_error = "N8N_WEBHOOK_URL or N8N_WEBHOOK_SECRET is not configured."
            event.next_attempt_at = now + timedelta(minutes=5)
            db.commit()
            return

        event.status = "dispatching"
        event.attempt_count += 1
        event.delivery_attempt_id = str(uuid4())
        event.next_attempt_at = now + DISPATCH_TIMEOUT
        try:
            payload = json.loads(
                _fernet().decrypt(event.payload_encrypted.encode("ascii")).decode("utf-8")
            )
            payload["delivery_attempt_id"] = event.delivery_attempt_id
        except (InvalidToken, ValueError, RuntimeError) as exc:
            event.status = "failed"
            event.next_attempt_at = None
            event.last_error = (
                f"Unable to decrypt or serialize automation event: {type(exc).__name__}"
            )[:1000]
            db.commit()
            logger.exception("Automation event %s could not be decrypted.", event_id)
            return
        event_type = event.event_type
        attempt_count = event.attempt_count
        trace_context = payload.pop("_observability", {})
        event_identifier = event.event_id
        attempt_identifier = event.delivery_attempt_id
        db.commit()

    with observe_step(
        "n8n-email-webhook-dispatch",
        input_data={"event_type": event_type, "attempt": attempt_count},
        metadata={
            "workflow": "grievance_email_automation",
            "event_id": event_identifier,
            "delivery_attempt_id": attempt_identifier,
            "destination": "n8n",
        },
        trace_context=trace_context,
    ) as dispatch_observation:
        try:
            response = httpx.post(
                webhook_url,
                json=payload,
                headers={"X-GrievSathi-Secret": webhook_secret},
                timeout=httpx.Timeout(20.0, connect=10.0),
            )
            response.raise_for_status()
            safe_update(
                dispatch_observation,
                output={"status": "accepted_by_n8n", "http_status": response.status_code},
            )
        except (httpx.ConnectError, httpx.ConnectTimeout) as exc:
            safe_update(
                dispatch_observation,
                output={"status": "connection_failed", "error_type": type(exc).__name__},
            )
            # A connection failure means n8n could not be reached, so retry is safe.
            with SessionLocal() as db:
                event = (
                    db.query(AutomationOutbox)
                    .filter(AutomationOutbox.event_id == event_id)
                    .with_for_update()
                    .first()
                )
                if event and event.status == "dispatching":
                    _schedule_dispatch_retry(
                        event,
                        f"{type(exc).__name__}: {str(exc)}",
                        datetime.now(timezone.utc),
                    )
                    db.commit()
            logger.warning("Automation event %s could not connect to n8n: %s", event_id, exc)
            flush_observability()
            return
        except Exception as exc:
            safe_update(
                dispatch_observation,
                output={"status": "delivery_unknown", "error_type": type(exc).__name__},
            )
            # After request transmission, an acknowledgement failure is ambiguous:
            # n8n may have accepted the event. Require manual review to avoid duplicates.
            with SessionLocal() as db:
                event = (
                    db.query(AutomationOutbox)
                    .filter(AutomationOutbox.event_id == event_id)
                    .with_for_update()
                    .first()
                )
                if event and event.status == "dispatching":
                    event.status = "delivery_unknown"
                    event.next_attempt_at = None
                    event.last_error = (
                        f"n8n acknowledgement was ambiguous: {type(exc).__name__}: {str(exc)}"
                    )[:1000]
                    db.commit()
            logger.warning("Automation event %s has ambiguous n8n delivery: %s", event_id, exc)
            flush_observability()
            return

    flush_observability()
    with SessionLocal() as db:
        event = (
            db.query(AutomationOutbox)
            .filter(AutomationOutbox.event_id == event_id)
            .with_for_update()
            .first()
        )
        # A fast receipt may already have marked the event delivered or pending.
        if event and event.status == "dispatching":
            now = datetime.now(timezone.utc)
            event.status = "dispatched"
            event.dispatched_at = now
            event.next_attempt_at = now + RECEIPT_TIMEOUT
            event.last_error = "Awaiting n8n confirmation that the email was sent."
            db.commit()


def reconcile_stale_automation_events(db, now=None) -> int:
    """Flag missing receipts for review instead of blindly resending an ambiguous email."""
    now = now or datetime.now(timezone.utc)
    stale_events = (
        db.query(AutomationOutbox)
        .filter(
            AutomationOutbox.status.in_(["dispatching", "dispatched"]),
            AutomationOutbox.next_attempt_at.is_not(None),
            AutomationOutbox.next_attempt_at <= now,
        )
        .limit(100)
        .all()
    )
    for event in stale_events:
        event.status = "delivery_unknown"
        event.next_attempt_at = None
        event.last_error = (
            "No n8n email-delivery receipt was received before the confirmation deadline. "
            "Check the n8n execution before requesting a manual retry."
        )
    return len(stale_events)
