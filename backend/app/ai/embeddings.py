"""LangChain-backed Gemini embeddings for GrievSathi semantic retrieval."""
import logging
import os
import time
from functools import lru_cache
from typing import Iterable

from dotenv import load_dotenv
from langchain_google_genai import GoogleGenerativeAIEmbeddings

logger = logging.getLogger(__name__)

EMBEDDING_MODEL = os.getenv("GRIEVSATHI_EMBEDDING_MODEL", "gemini-embedding-001")
EMBEDDING_DIMENSIONS = int(os.getenv("GRIEVSATHI_EMBEDDING_DIMENSIONS", "768"))
EMBEDDING_MAX_RETRIES = max(0, int(os.getenv("GRIEVSATHI_EMBEDDING_MAX_RETRIES", "2")))
EMBEDDING_RETRY_BASE_SECONDS = max(
    0.1, float(os.getenv("GRIEVSATHI_EMBEDDING_RETRY_BASE_SECONDS", "1"))
)


class EmbeddingServiceError(RuntimeError):
    """Raised when the configured embedding provider cannot create a vector."""


def _is_retryable_embedding_error(exc: Exception) -> bool:
    """Retry only transient provider/network failures, never auth or bad requests."""
    status = getattr(exc, "status_code", None)
    if status is None:
        status = getattr(getattr(exc, "response", None), "status_code", None)
    if status is None:
        status = getattr(exc, "code", None)

    try:
        status = int(status)
    except (TypeError, ValueError):
        status = None

    if status in {429, 500, 502, 503, 504}:
        return True

    name = type(exc).__name__.lower()
    return any(token in name for token in (
        "timeout", "connectionerror", "connecterror", "temporarilyunavailable"
    ))


def _with_transient_retries(operation, *, operation_name: str):
    """Bounded exponential backoff for transient Gemini outages and rate limits."""
    for attempt in range(EMBEDDING_MAX_RETRIES + 1):
        try:
            return operation()
        except Exception as exc:
            if attempt >= EMBEDDING_MAX_RETRIES or not _is_retryable_embedding_error(exc):
                raise
            delay = EMBEDDING_RETRY_BASE_SECONDS * (2 ** attempt)
            logger.warning(
                "Transient embedding provider failure; retrying operation=%s "
                "attempt=%s error_type=%s delay_seconds=%s",
                operation_name,
                attempt + 1,
                type(exc).__name__,
                delay,
            )
            time.sleep(delay)


@lru_cache(maxsize=2)
def _embedding_model(api_key: str):
    """Create a reusable LangChain Gemini embedding client for the configured key."""
    return GoogleGenerativeAIEmbeddings(
        model=EMBEDDING_MODEL,
        google_api_key=api_key,
        output_dimensionality=EMBEDDING_DIMENSIONS,
    )


def _client():
    load_dotenv()
    api_key = os.getenv("GEMINI_API_KEY")
    if not api_key:
        raise EmbeddingServiceError(
            "GEMINI_API_KEY is not configured for semantic retrieval."
        )
    return _embedding_model(api_key)


def _validate_vector(values) -> list[float]:
    vector = [float(value) for value in values]
    if len(vector) != EMBEDDING_DIMENSIONS:
        raise ValueError(
            f"Embedding dimension mismatch: expected {EMBEDDING_DIMENSIONS}, got {len(vector)}."
        )
    return vector


def embed_text(text: str, task_type: str = "RETRIEVAL_QUERY") -> list[float]:
    """Embed one query or document using LangChain and the shared vector dimensions."""
    cleaned = " ".join(str(text or "").split())
    if not cleaned:
        raise ValueError("Cannot embed empty grievance text.")
    try:
        values = _with_transient_retries(
            lambda: _client().embed_query(
                cleaned,
                task_type=task_type,
                output_dimensionality=EMBEDDING_DIMENSIONS,
            ),
            operation_name="embed_query",
        )
        return _validate_vector(values)
    except Exception as exc:
        logger.warning("GrievSathi embedding request failed: %s", type(exc).__name__)
        raise EmbeddingServiceError("Semantic embedding generation failed.") from exc


def embed_texts(
    texts: Iterable[str], task_type: str = "RETRIEVAL_DOCUMENT"
) -> list[list[float]]:
    """Embed a batch of documents; response order matches input order."""
    cleaned = [" ".join(str(item or "").split()) for item in texts]
    if not cleaned:
        return []
    if any(not item for item in cleaned):
        raise ValueError("Embedding batches cannot contain empty text.")
    try:
        vectors = _with_transient_retries(
            lambda: _client().embed_documents(
                cleaned,
                task_type=task_type,
                output_dimensionality=EMBEDDING_DIMENSIONS,
            ),
            operation_name="embed_documents",
        )
        if len(vectors) != len(cleaned):
            raise ValueError("Embedding provider returned an unexpected batch size.")
        return [_validate_vector(vector) for vector in vectors]
    except Exception as exc:
        logger.warning(
            "GrievSathi batch embedding request failed: %s", type(exc).__name__
        )
        raise EmbeddingServiceError("Historical embedding batch failed.") from exc
