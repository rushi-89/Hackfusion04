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
