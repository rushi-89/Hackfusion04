"""Privacy-conscious, fail-open Langfuse tracing for GrievSathi.

Tracing is optional: when credentials are absent or Langfuse is unavailable,
business workflows continue unchanged. Citizen complaint text and identifiers
are deliberately excluded from trace payloads.
"""
from __future__ import annotations

import logging
import os
from contextlib import contextmanager
from functools import wraps
from typing import Any, Iterator

logger = logging.getLogger(__name__)

_client = None
_client_attempted = False


def _enabled() -> bool:
    return (
        os.getenv("LANGFUSE_ENABLED", "true").strip().lower() not in {"0", "false", "no"}
        and bool(os.getenv("LANGFUSE_PUBLIC_KEY", "").strip())
        and bool(os.getenv("LANGFUSE_SECRET_KEY", "").strip())
    )


def _get_client():
    global _client, _client_attempted
    if not _enabled():
        return None
    if _client_attempted:
        return _client
    _client_attempted = True
    try:
        from langfuse import get_client

        _client = get_client()
    except Exception:
        logger.warning("Langfuse initialization failed; tracing is disabled.", exc_info=True)
        _client = None
    return _client


def safe_update(observation: Any, **kwargs: Any) -> None:
    """Never let telemetry update failures affect grievance processing."""
    if observation is None:
        return
    try:
        observation.update(**kwargs)
    except Exception:
        logger.warning("Langfuse observation update failed.", exc_info=True)


@contextmanager
def observe_step(
    name: str,
    *,
    input_data: dict | None = None,
    metadata: dict | None = None,
    as_type: str = "span",
    trace_context: dict | None = None,
) -> Iterator[Any]:
    """Create a nested observation when configured, otherwise act as a no-op."""
    client = _get_client()
    if client is None:
        yield None
        return

    manager = None
    observation = None
    try:
        manager = client.start_as_current_observation(
            as_type=as_type,
            name=name,
            input=input_data or {},
            metadata=metadata or {},
            trace_context=trace_context or None,
        )
        observation = manager.__enter__()
    except Exception:
        logger.warning("Could not start Langfuse observation '%s'.", name, exc_info=True)
        yield None
        return

    try:
        yield observation
    except BaseException as exc:
        # Do not forward exception messages or stack locals: third-party errors
        # can accidentally include prompt fragments or other request content.
        safe_update(observation, output={"status": "error", "error_type": type(exc).__name__})
        try:
            manager.__exit__(None, None, None)
        except Exception:
            logger.warning("Could not close failed Langfuse observation '%s'.", name, exc_info=True)
        raise
    else:
        try:
            manager.__exit__(None, None, None)
        except Exception:
            logger.warning("Could not close Langfuse observation '%s'.", name, exc_info=True)


def current_trace_context() -> dict:
    """Return a trace reference suitable for internal audit metadata."""
    client = _get_client()
    if client is None:
        return {}
    try:
        trace_id = client.get_current_trace_id()
        if not trace_id:
            return {}
        context = {"trace_id": trace_id}
        parent_span_id = client.get_current_observation_id()
        if parent_span_id:
            context["parent_span_id"] = parent_span_id
        project_id = os.getenv("LANGFUSE_PROJECT_ID", "").strip()
        if project_id:
            base_url = os.getenv("LANGFUSE_BASE_URL", "https://cloud.langfuse.com").rstrip("/")
            context["trace_url"] = f"{base_url}/project/{project_id}/traces/{trace_id}"
        return context
    except Exception:
        logger.debug("Langfuse trace context is unavailable.", exc_info=True)
        return {}


def flush_observability() -> None:
    """Flush buffered Langfuse observations after background/callback work."""
    client = _get_client()
    if client is None:
        return
    try:
        client.flush()
    except Exception:
        logger.warning("Langfuse flush failed; application processing continues.", exc_info=True)


def _safe_submission_input(data: Any) -> dict:
    """Only lengths and non-sensitive routing choices; never complaint text/location."""
    if data is None:
        return {}
    title = getattr(data, "title", "") or ""
    description = getattr(data, "description", "") or ""
    return {
        "title_length": len(title),
        "description_length": len(description),
        "has_location": bool(getattr(data, "location", None)),
        "citizen_selected_category": bool(getattr(data, "category_code", None)),
        "category_code": getattr(data, "category_code", None),
        "urgency": getattr(data, "urgency", None),
    }


def trace_grievance_submission(function):
    """Trace the complete submission request without collecting citizen PII."""
    @wraps(function)
    def wrapped(*args, **kwargs):
        data = kwargs.get("grievance_data")
        with observe_step(
            "grievance-submission",
            input_data=_safe_submission_input(data),
            metadata={"workflow": "citizen_grievance_submission", "privacy_mode": "redacted"},
        ) as root:
            try:
                result = function(*args, **kwargs)
            except Exception as exc:
                safe_update(root, output={"status": "failed", "error_type": type(exc).__name__})
                raise

            output = {
                "status": getattr(result, "status", "completed"),
                "grievance_id": getattr(result, "id", None),
                "category_code": getattr(result, "category_code", None),
                "department_id": getattr(result, "department_id", None),
                "requires_human_review": bool(getattr(result, "requires_human_review", False)),
            }
            safe_update(root, output=output)
            return result

    return wrapped



def fetch_observability_dashboard(days: int = 7, limit: int = 500) -> dict:
    """Fetch bounded, privacy-minimized Langfuse observations for the admin dashboard."""
    import base64
    from datetime import datetime, timedelta, timezone

    import httpx

    public_key = os.getenv("LANGFUSE_PUBLIC_KEY", "").strip()
    secret_key = os.getenv("LANGFUSE_SECRET_KEY", "").strip()
    if not _enabled() or not public_key or not secret_key:
        return {"available": False, "reason": "Langfuse is not configured.", "metrics": {}, "traces": []}

    base_url = os.getenv("LANGFUSE_BASE_URL", "https://cloud.langfuse.com").rstrip("/")
    project_id = os.getenv("LANGFUSE_PROJECT_ID", "").strip()
    now = datetime.now(timezone.utc)
    start = now - timedelta(days=max(1, min(int(days), 30)))
    params = {
        "fromStartTime": start.isoformat(),
        "toStartTime": now.isoformat(),
        "limit": max(1, min(int(limit), 1000)),
        "fields": "core,basic,io,metadata,trace_context",
    }
    headers = {}
    if project_id:
        headers["langfuse-project-id"] = project_id

    try:
        response = httpx.get(
            f"{base_url}/api/public/v2/observations",
            params=params,
            auth=(public_key, secret_key),
            headers=headers,
            timeout=httpx.Timeout(15.0, connect=5.0),
        )
        response.raise_for_status()
        payload = response.json()
        rows = payload.get("data", []) if isinstance(payload, dict) else []
        if not isinstance(rows, list):
            rows = []
    except Exception as exc:
        logger.warning("Langfuse dashboard read failed: %s", type(exc).__name__)
        return {"available": False, "reason": "Unable to retrieve Langfuse observations.", "metrics": {}, "traces": []}

    grouped = {}
    for row in rows:
        if not isinstance(row, dict):
            continue
        trace_id = row.get("traceId")
        if not trace_id:
            continue
        item = grouped.setdefault(trace_id, {"trace_id": trace_id, "observations": [], "root": None})
        # Keep only operational metadata and non-sensitive fields in the dashboard response.
        observation = {
            "id": row.get("id"),
            "name": row.get("name") or "Unnamed observation",
            "type": row.get("type"),
            "start_time": row.get("startTime"),
            "end_time": row.get("endTime"),
            "level": row.get("level"),
            "status_message": None,
            "metadata": row.get("metadata") if isinstance(row.get("metadata"), dict) else {},
        }
        output = row.get("output")
        if isinstance(output, dict):
            observation["status"] = output.get("status") or output.get("delivery_status")
            observation["delivery_status"] = output.get("delivery_status")
        elif isinstance(output, str):
            # Avoid returning raw model or user content from observation output.
            observation["status"] = "error" if row.get("level") == "ERROR" else None
        item["observations"].append(observation)
        if row.get("parentObservationId") is None:
            item["root"] = row

    traces = []
    failed = 0
    durations = []
    email_delivered = 0
    email_failed = 0
    for trace_id, item in grouped.items():
        root = item.get("root")
        if root is None:
            continue
        start_time = root.get("startTime")
        end_time = root.get("endTime")
        duration_ms = None
        try:
            if start_time and end_time:
                duration_ms = max(0, (datetime.fromisoformat(end_time.replace("Z", "+00:00")) - datetime.fromisoformat(start_time.replace("Z", "+00:00"))).total_seconds() * 1000)
                durations.append(duration_ms)
        except (TypeError, ValueError):
            pass
        level = root.get("level") or "DEFAULT"
        is_failed = level == "ERROR"
        failed += int(is_failed)
        children = item["observations"]
        for child in children:
            if child["name"] == "email-delivery-receipt":
                if child.get("delivery_status") == "delivered" or child.get("status") == "delivered":
                    email_delivered += 1
                elif child.get("level") == "ERROR" or child.get("status") in {"failed", "bounced", "rejected"}:
                    email_failed += 1
        trace_url = f"{base_url}/project/{project_id}/traces/{trace_id}" if project_id else None
        traces.append({
            "trace_id": trace_id,
            "name": root.get("name") or "Unnamed trace",
            "start_time": start_time,
            "duration_ms": round(duration_ms, 1) if duration_ms is not None else None,
            "status": "failed" if is_failed else "completed",
            "observation_count": len(children),
            "observations": sorted(children, key=lambda value: value.get("start_time") or ""),
            "trace_url": trace_url,
        })

    traces.sort(key=lambda value: value.get("start_time") or "", reverse=True)
    total = len(traces)
    return {
        "available": True,
        "range_days": max(1, min(int(days), 30)),
        "metrics": {
            "total_traces": total,
            "successful_traces": total - failed,
            "failed_traces": failed,
            "average_duration_ms": round(sum(durations) / len(durations), 1) if durations else None,
            "emails_delivered": email_delivered,
            "emails_failed": email_failed,
        },
        "traces": traces[:100],
        "truncated": len(rows) >= params["limit"],
        "updated_at": now.isoformat(),
    }
