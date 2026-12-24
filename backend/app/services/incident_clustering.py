"""Semantic, geographic and temporal incident clustering.

A grievance is always persisted as its own record. This service only links that
record to a shared incident; it never merges or deletes citizen grievances.
Provider failures are returned to the caller so the grievance workflow can
persist the complaint and expose the skipped clustering result.
"""
from __future__ import annotations

import json
import logging
import math
import re
import unicodedata
import uuid
from datetime import datetime, timedelta, timezone

from rapidfuzz import fuzz
from sqlalchemy import text as sql_text

from app.ai.embeddings import EMBEDDING_MODEL, embed_text, embed_texts
from app.models.grievance import Grievance
from app.models.incident import Incident, IncidentEvent, IncidentGrievance
from sqlalchemy.orm import Session

logger = logging.getLogger(__name__)

ACTIVE_INCIDENT_STATUSES = ("open", "investigating", "in_progress")
TIME_WINDOW_HOURS = 72
MAX_DISTANCE_METERS = 1_000.0
MIN_SEMANTIC_SIMILARITY = 0.72
MIN_ADDRESS_SIMILARITY = 82.0
MIN_ADDRESS_TOKENS = 3
MIN_CITY_SEMANTIC_SIMILARITY = 0.90
MIN_CITY_LEXICAL_SIMILARITY = 92.0
MIN_LEXICAL_SIMILARITY = 72.0
MIN_SHARED_CONTENT_TOKENS = 3
MIN_SHARED_TOKEN_RATIO = 0.35
MAX_CANDIDATES = 50
VECTOR_DIMENSIONS = 768

_ISSUE_TEXT_STOP_WORDS = {
    "a", "an", "and", "are", "as", "at", "be", "been", "being", "by",
    "day", "days", "families", "family", "for", "from", "had", "has",
    "have", "in", "impact", "is", "it", "kindly", "lot", "me", "my",
    "near", "of", "on", "or", "our", "please", "problem", "reported",
    "since", "that", "the", "there", "this", "to", "was", "were",
    "when", "where", "who", "whole", "with", "you", "your", "affected",
    "area",
}

# These words add little location specificity on their own. Locality names such
# as "Nagar" are deliberately retained because they often identify the area.
_ADDRESS_STOP_WORDS = {
    "near", "opposite", "beside", "behind", "in", "at", "the", "area",
    "locality", "main", "road", "rd", "street", "st", "lane", "india",
    "maharashtra", "state", "district", "taluka", "tehsil", "city",
    "municipal", "municipality", "corporation", "ward",
}


def _safe_coordinates(latitude: float | None, longitude: float | None) -> bool:
    return (
        latitude is not None and longitude is not None
        and math.isfinite(latitude) and math.isfinite(longitude)
        and -90 <= latitude <= 90 and -180 <= longitude <= 180
    )


def _normalize_address(value: str | None) -> str:
    """Normalize a citizen-entered address without discarding locality names."""
    if not value:
        return ""
    normalized = unicodedata.normalize("NFKC", str(value)).casefold()
    normalized = re.sub(r"[^\w\s]", " ", normalized, flags=re.UNICODE)
    tokens = []
    seen = set()
    for token in normalized.split():
        if token in _ADDRESS_STOP_WORDS or token in seen:
            continue
        seen.add(token)
        tokens.append(token)
    return " ".join(tokens)


def _address_similarity(left: str | None, right: str | None) -> float:
    """Return a conservative address score; city-only matches are not enough."""
    left_tokens = _normalize_address(left).split()
    right_tokens = _normalize_address(right).split()
    if len(left_tokens) < MIN_ADDRESS_TOKENS or len(right_tokens) < MIN_ADDRESS_TOKENS:
        return 0.0
    # Require at least three shared, distinct address tokens so a locality-only,
    # common city name, or generic road label cannot merge unrelated locations.
    if len(set(left_tokens) & set(right_tokens)) < MIN_ADDRESS_TOKENS:
        return 0.0
    return float(fuzz.token_set_ratio(" ".join(left_tokens), " ".join(right_tokens)))


def _haversine_meters(lat1: float, lon1: float, lat2: float, lon2: float) -> float:
    radius = 6_371_000.0
    p1, p2 = math.radians(lat1), math.radians(lat2)
    dlat, dlon = math.radians(lat2 - lat1), math.radians(lon2 - lon1)
    value = math.sin(dlat / 2) ** 2 + math.cos(p1) * math.cos(p2) * math.sin(dlon / 2) ** 2
    return 2 * radius * math.asin(min(1.0, math.sqrt(value)))


def _cosine_similarity(left: list[float], right: list[float]) -> float:
    if not left or len(left) != len(right):
        return 0.0
    dot = sum(a * b for a, b in zip(left, right))
    left_norm = math.sqrt(sum(value * value for value in left))
    right_norm = math.sqrt(sum(value * value for value in right))
    if left_norm == 0 or right_norm == 0:
        return 0.0
    return max(-1.0, min(1.0, dot / (left_norm * right_norm)))


def _grievance_text(title: str | None, description: str | None) -> str:
    return "\n".join(part.strip() for part in (title or "", description or "") if part and part.strip())


"""Canonicalise common civic-incident wording before lexical comparison."""
_ISSUE_SYNONYMS = {
    "flooded": "flood", "flooding": "flood", "waterlogging": "flood",
    "waterlogged": "flood", "inundation": "flood", "inundated": "flood",
    "rainwater": "flood", "submerged": "flood", "submergence": "flood",
    "overflow": "flood", "overflowing": "flood", "logged": "flood",
    "logging": "flood", "stagnant": "flood", "stagnation": "flood",
    "accumulation": "flood", "accumulated": "flood", "ponding": "flood",
    "potholes": "pothole", "damaged": "damage", "broken": "damage",
    "leaking": "leak", "leakage": "leak", "bursting": "burst",
    "blocked": "blockage", "clogged": "blockage", "choked": "blockage",
}


def _normalize_issue_text(value: str | None) -> str:
    """Normalize issue text while removing common filler and form labels."""
    normalized = unicodedata.normalize("NFKC", str(value or "")).casefold()
    tokens = re.findall(r"[\w]+", normalized, flags=re.UNICODE)
    return " ".join(
        _ISSUE_SYNONYMS.get(token, token)
        for token in tokens
        if len(token) >= 3
        and not token.isdigit()
        and token not in _ISSUE_TEXT_STOP_WORDS
    )


def _lexical_similarity(
    left_title: str | None,
    left_description: str | None,
    right_title: str | None,
    right_description: str | None,
) -> float:
    """Conservative text fallback used only when an embedding is unavailable."""
    left_text = _normalize_issue_text(_grievance_text(left_title, left_description))
    right_text = _normalize_issue_text(_grievance_text(right_title, right_description))
    if not left_text or not right_text:
        return 0.0

    left_tokens = set(left_text.split())
    right_tokens = set(right_text.split())
    shared_tokens = left_tokens & right_tokens
    if len(shared_tokens) < MIN_SHARED_CONTENT_TOKENS:
        return 0.0

    overlap_ratio = len(shared_tokens) / max(len(left_tokens), len(right_tokens))
    if overlap_ratio < MIN_SHARED_TOKEN_RATIO:
        return 0.0

    # Citizen descriptions often use different wording for the same public
    # event (for example "road flooded" and "waterlogging after rain").
    # Canonical civic synonyms plus a token-set-heavy score make these reports
    # match even when optional narrative details differ. Category, department,
    # time and location gates still protect against unrelated grouping.
    return round(
        0.35 * fuzz.ratio(left_text, right_text)
        + 0.65 * fuzz.token_set_ratio(left_text, right_text),
        4,
    )


def _city_lexical_similarity(
    left_title: str | None,
    left_description: str | None,
    right_title: str | None,
    right_description: str | None,
) -> float:
    """Strict short-text comparison used only for exact same-city/category matches."""
    left_text = _normalize_issue_text(_grievance_text(left_title, left_description))
    right_text = _normalize_issue_text(_grievance_text(right_title, right_description))
    if not left_text or not right_text:
        return 0.0
    return round(
        0.35 * fuzz.ratio(left_text, right_text)
        + 0.65 * fuzz.token_set_ratio(left_text, right_text),
        4,
    )


def _aware_utc(value: datetime) -> datetime:
    return value.replace(tzinfo=timezone.utc) if value.tzinfo is None else value.astimezone(timezone.utc)


def _valid_vector(value) -> list[float] | None:
    if value is None:
        return None
    try:
        vector = [float(item) for item in value]
    except (TypeError, ValueError):
        return None
    if len(vector) != VECTOR_DIMENSIONS or not all(math.isfinite(item) for item in vector):
        return None
    return vector


def _skip(reason: str, *, retryable: bool = False) -> dict:
    return {"status": "skipped", "reason": reason, "retryable": retryable}




def _find_standalone_matches(
    db: Session,
    grievance: Grievance,
    grievance_vector: list[float] | None,
    now: datetime,
) -> list[dict]:
    """Find eligible recent grievances that do not yet belong to an incident.

    These records are important during provider outages and for older reports
    that were submitted before incident clustering became reliable. A matched
    standalone record is promoted into a shared incident by the caller.
    """
    cutoff = now - timedelta(hours=TIME_WINDOW_HOURS)
    reference_time = _aware_utc(getattr(grievance, "created_at", None) or now)
    candidates = (
        db.query(Grievance)
        .outerjoin(
            IncidentGrievance,
            IncidentGrievance.grievance_id == Grievance.id,
        )
        .filter(
            IncidentGrievance.id.is_(None),
            Grievance.id != grievance.id,
            Grievance.department_id == grievance.department_id,
            Grievance.created_at >= cutoff,
            Grievance.created_at <= now,
            Grievance.status.notin_(
                ["pending_review", "resolved", "closed", "awaiting_citizen"]
            ),
            Grievance.is_sensitive.is_not(True),
            Grievance.requires_human_review.is_(False),
            Grievance.identity_hiding.is_(False),
        )
        .order_by(Grievance.created_at.desc())
        .limit(200)
        .all()
    )

    has_gps = _safe_coordinates(grievance.latitude, grievance.longitude)
    matches = []
    for candidate in candidates:
        candidate_time = _aware_utc(candidate.created_at) if candidate.created_at else now
        delta_seconds = abs(int((reference_time - candidate_time).total_seconds()))
        if delta_seconds > TIME_WINDOW_HOURS * 3600:
            continue

        candidate_has_gps = _safe_coordinates(candidate.latitude, candidate.longitude)
        if has_gps and candidate_has_gps:
            distance = _haversine_meters(
                grievance.latitude,
                grievance.longitude,
                candidate.latitude,
                candidate.longitude,
            )
            if distance > MAX_DISTANCE_METERS:
                continue
            address_similarity = None
            base_method = "geo_time"
        else:
            city_level = len(_normalize_address(grievance.location).split()) < MIN_ADDRESS_TOKENS
            if city_level:
                same_city = (
                    bool(_normalize_address(grievance.location))
                    and _normalize_address(grievance.location) == _normalize_address(candidate.location)
                    and grievance.category_code == candidate.category_code
                )
                if not same_city:
                    continue
                address_similarity = 100.0
                base_method = "city_time"
            else:
                address_similarity = _address_similarity(
                    grievance.location, candidate.location
                )
                if address_similarity < MIN_ADDRESS_SIMILARITY:
                    continue
                base_method = "address_time"
            distance = None

        candidate_vector = (
            _valid_vector(candidate.incident_embedding)
            if candidate.incident_embedding_model == EMBEDDING_MODEL else None
        )
        semantic_score = None
        lexical_score = None
        if grievance_vector is not None and candidate_vector is not None:
            semantic_score = _cosine_similarity(grievance_vector, candidate_vector)
            required_semantic_score = (
                MIN_CITY_SEMANTIC_SIMILARITY if base_method == "city_time"
                else MIN_SEMANTIC_SIMILARITY
            )
            if semantic_score < required_semantic_score:
                continue
            similarity_component = semantic_score
            match_method = "semantic_" + base_method
        else:
            lexical_score = (
                _city_lexical_similarity(
                    grievance.title,
                    grievance.description,
                    candidate.title,
                    candidate.description,
                )
                if base_method == "city_time" else
                _lexical_similarity(
                    grievance.title,
                    grievance.description,
                    candidate.title,
                    candidate.description,
                )
            )
            required_lexical_score = (
                MIN_CITY_LEXICAL_SIMILARITY if base_method == "city_time"
                else MIN_LEXICAL_SIMILARITY
            )
            if lexical_score < required_lexical_score:
                continue
            similarity_component = lexical_score / 100.0
            match_method = "lexical_" + base_method

        location_score = (
            max(0.0, 1.0 - distance / MAX_DISTANCE_METERS)
            if distance is not None
            else max(0.0, min(1.0, (address_similarity or 0.0) / 100.0))
        )
        time_score = max(
            0.0, 1.0 - delta_seconds / (TIME_WINDOW_HOURS * 3600)
        )
        combined_score = (
            0.80 * similarity_component
            + 0.12 * location_score
            + 0.08 * time_score
        )
        matches.append({
            "grievance": candidate,
            "semantic_score": semantic_score,
            "lexical_score": lexical_score,
            "distance": distance,
            "address_similarity": address_similarity,
            "delta_seconds": delta_seconds,
            "match_method": match_method,
            "score": combined_score,
        })

    matches.sort(key=lambda item: item["score"], reverse=True)
    return matches[:MAX_CANDIDATES]


def _persist_standalone_link(
    db: Session,
    incident: Incident,
    match: dict,
    *,
    promoted: bool = False,
) -> None:
    """Attach a previously standalone report to an incident with an audit event."""
    candidate = match["grievance"]
    semantic_score = None if promoted else match["semantic_score"]
    distance = 0.0 if promoted else match["distance"]
    delta_seconds = 0 if promoted else match["delta_seconds"]
    match_score = 1.0 if promoted else match["score"]
    match_method = "standalone_promoted" if promoted else match["match_method"]

    db.add(IncidentGrievance(
        incident_id=incident.id,
        grievance_id=candidate.id,
        semantic_score=(
            round(semantic_score, 6) if semantic_score is not None else None
        ),
        distance_meters=round(distance, 2) if distance is not None else None,
        time_delta_seconds=delta_seconds,
        match_score=round(match_score, 6),
        match_method=match_method,
        link_status="confirmed",
    ))
    db.add(IncidentEvent(
        incident_id=incident.id,
        event_type="incident_created" if promoted else "grievance_linked",
        title=(
            "Incident created from an existing report"
            if promoted else "Existing standalone report grouped"
        ),
        message=(
            f"Incident {incident.incident_code} was created from grievance "
            f"#{candidate.id}; its individual reference and status remain independent."
            if promoted else
            f"Previously standalone grievance #{candidate.id} was linked to this "
            "shared incident. Its individual reference and status remain independent."
        ),
        metadata_json=json.dumps({
            "grievance_id": candidate.id,
            "semantic_score": (
                round(semantic_score, 6) if semantic_score is not None else None
            ),
            "lexical_score": None if promoted else match["lexical_score"],
            "distance_meters": round(distance, 2) if distance is not None else None,
            "address_similarity": None if promoted else match["address_similarity"],
            "time_delta_seconds": delta_seconds,
            "match_score": round(match_score, 6),
            "match_method": match_method,
            "standalone_promotion": promoted,
        }),
    ))


def cluster_grievance(
    db: Session,
    grievance: Grievance,
    *,
    allow_reviewed_sensitive: bool = False,
) -> dict:
    """Create a root incident or link this individual grievance to one.

    Requires the same responsible department, an active incident within 72 hours,
    and semantic cosine similarity >= 0.72. When both records have valid GPS,
    they must be within 1 km. If either record lacks GPS, a specific matching
    written address is required instead. Existing legacy incidents are lazily
    embedded before they are compared.
    The caller owns the transaction and should isolate this function with a
    savepoint so a clustering error never rolls back grievance submission.
    """
    if (
        grievance.requires_human_review
        or (grievance.is_sensitive and not (
            allow_reviewed_sensitive
            and grievance.reviewed_by_user_id is not None
            and grievance.reviewed_at is not None
            and grievance.status == "submitted"
        ))
        or grievance.identity_hiding or not grievance.category_code
    ):
        return _skip("protected_or_missing_category")

    has_gps = _safe_coordinates(grievance.latitude, grievance.longitude)
    normalized_address = _normalize_address(grievance.location)
    if not has_gps and not normalized_address:
        return _skip("missing_or_insufficient_address")

    complaint_text = _grievance_text(grievance.title, grievance.description)
    if len(complaint_text) < 10:
        return _skip("missing_grievance_text")

    # Serialize submissions for one department/category on PostgreSQL. Without
    # this transaction-scoped lock, two near-simultaneous reports could both
    # observe no candidate root and create duplicate incidents.
    try:
        if db.get_bind().dialect.name == "postgresql":
            lock_key = (
                f"grievsathi-incident:{grievance.department_id}:"
                f"{grievance.category_code}"
            )
            db.execute(
                sql_text("SELECT pg_advisory_xact_lock(hashtext(:lock_key))"),
                {"lock_key": lock_key},
            )
    except AttributeError:
        # Lightweight mock sessions and non-PostgreSQL test adapters have no
        # PostgreSQL transaction lock. Production PostgreSQL sessions do.
        pass

    # Recheck after acquiring the category lock so concurrent retries cannot
    # pass the first check and then attempt a duplicate unique grievance link.
    existing_link = db.query(IncidentGrievance).filter(
        IncidentGrievance.grievance_id == grievance.id
    ).first()
    if existing_link:
        return {
            "status": "already_linked",
            "incident_id": existing_link.incident_id,
            "link_status": existing_link.link_status,
        }

    # Embeddings remain the preferred comparison. A provider outage must not
    # disable grouping entirely: tightly bounded lexical matching is used only
    # when the incoming or candidate embedding is unavailable.
    try:
        grievance_vector = embed_text(complaint_text, task_type="RETRIEVAL_DOCUMENT")
        if len(grievance_vector) != VECTOR_DIMENSIONS:
            raise ValueError("Unexpected incident embedding dimensions.")
    except Exception as exc:
        logger.exception(
            "Incident embedding unavailable for grievance_id=%s error_type=%s",
            grievance.id,
            type(exc).__name__,
        )
        grievance_vector = None
        logger.warning(
            "Using conservative lexical incident matching for grievance_id=%s",
            grievance.id,
        )

    now = datetime.now(timezone.utc)
    cutoff = now - timedelta(hours=TIME_WINDOW_HOURS)
    candidates = (
        db.query(Incident)
        .filter(
            Incident.status.in_(ACTIVE_INCIDENT_STATUSES),
            Incident.last_reported_at >= cutoff,
            # Department is a hard isolation boundary: semantic similarity
            # must never link unrelated public issues handled by different
            # departments (for example, earthquakes to water-pipeline incidents).
            Incident.department_id == grievance.department_id,
        )
        .order_by(Incident.last_reported_at.desc())
        .limit(200)
        .all()
    )

    nearby = []
    for incident in candidates:
        last_reported = _aware_utc(incident.last_reported_at)
        delta_seconds = max(0, int((now - last_reported).total_seconds()))
        if delta_seconds > TIME_WINDOW_HOURS * 3600:
            continue

        incident_has_gps = _safe_coordinates(incident.latitude, incident.longitude)
        if has_gps and incident_has_gps:
            # When both records contain GPS, coordinates remain authoritative.
            # A far-away GPS match must never be overridden by similar address text.
            distance = _haversine_meters(
                grievance.latitude, grievance.longitude,
                incident.latitude, incident.longitude,
            )
            if distance > MAX_DISTANCE_METERS:
                continue
            address_similarity = None
            match_method = "semantic_geo_time"
        else:
            # City-only locations are allowed only for exact same-city,
            # same-category candidates and a much stricter text threshold.
            city_level = len(normalized_address.split()) < MIN_ADDRESS_TOKENS
            if city_level:
                same_city = (
                    normalized_address == _normalize_address(incident.location_label)
                    and grievance.category_code == incident.category_code
                )
                if not same_city:
                    continue
                address_similarity = 100.0
                match_method = "semantic_city_time"
            else:
                address_similarity = _address_similarity(
                    grievance.location, incident.location_label
                )
                if address_similarity < MIN_ADDRESS_SIMILARITY:
                    continue
                match_method = "semantic_address_time"
            distance = None

        nearby.append((
            incident, distance, address_similarity, delta_seconds, match_method
        ))

    # Keep the most recently active nearby candidates to cap embedding API
    # usage and latency. A failed legacy backfill is visible, never a false
    # "no duplicate found" result.
    nearby = nearby[:MAX_CANDIDATES]
    missing_embeddings = [
        incident for incident, _, _, _, _ in nearby
        if _valid_vector(incident.embedding) is None
        or incident.embedding_model != EMBEDDING_MODEL
    ]
    if missing_embeddings and grievance_vector is not None:
        try:
            vectors = embed_texts(
                [_grievance_text(item.title, item.summary) for item in missing_embeddings],
                task_type="RETRIEVAL_DOCUMENT",
            )
            if len(vectors) != len(missing_embeddings):
                raise ValueError("Unexpected legacy incident embedding count.")
            for incident, vector in zip(missing_embeddings, vectors):
                if len(vector) != VECTOR_DIMENSIONS:
                    raise ValueError("Unexpected legacy incident embedding dimensions.")
                incident.embedding = vector
                incident.embedding_model = EMBEDDING_MODEL
        except Exception as exc:
            logger.exception(
                "Legacy incident embedding backfill failed for grievance_id=%s error_type=%s",
                grievance.id,
                type(exc).__name__,
            )
            # Continue with the conservative lexical fallback for candidates
            # whose vectors could not be generated.

    best = None
    for incident, distance, address_similarity, delta_seconds, match_method in nearby:
        incident_vector = (
            _valid_vector(incident.embedding)
            if incident.embedding_model == EMBEDDING_MODEL else None
        )
        semantic_score = None
        lexical_score = None
        selected_match_method = match_method

        if grievance_vector is not None and incident_vector is not None:
            semantic_score = _cosine_similarity(grievance_vector, incident_vector)
            required_semantic_score = (
                MIN_CITY_SEMANTIC_SIMILARITY if match_method == "semantic_city_time"
                else MIN_SEMANTIC_SIMILARITY
            )
            if semantic_score < required_semantic_score:
                continue
            similarity_component = semantic_score
        else:
            lexical_score = (
                _city_lexical_similarity(
                    grievance.title,
                    grievance.description,
                    incident.title,
                    incident.summary,
                )
                if match_method == "semantic_city_time" else
                _lexical_similarity(
                    grievance.title,
                    grievance.description,
                    incident.title,
                    incident.summary,
                )
            )
            required_lexical_score = (
                MIN_CITY_LEXICAL_SIMILARITY if match_method == "semantic_city_time"
                else MIN_LEXICAL_SIMILARITY
            )
            if lexical_score < required_lexical_score:
                continue
            selected_match_method = "lexical_" + match_method.replace("semantic_", "", 1)
            similarity_component = lexical_score / 100.0

        location_score = (
            max(0.0, 1.0 - distance / MAX_DISTANCE_METERS)
            if distance is not None
            else max(0.0, min(1.0, (address_similarity or 0.0) / 100.0))
        )
        time_score = max(0.0, 1.0 - delta_seconds / (TIME_WINDOW_HOURS * 3600))
        combined_score = 0.80 * similarity_component + 0.12 * location_score + 0.08 * time_score
        if best is None or combined_score > best["score"]:
            best = {
                "incident": incident,
                "semantic_score": semantic_score,
                "lexical_score": lexical_score,
                "distance": distance,
                "address_similarity": address_similarity,
                "delta_seconds": delta_seconds,
                "match_method": selected_match_method,
                "score": combined_score,
            }

    # Search standalone reports as well as incident roots. This repairs older
    # ungrouped records and prevents a valid duplicate from becoming a new root.
    standalone_matches = _find_standalone_matches(
        db, grievance, grievance_vector, now
    )

    grievance.incident_embedding = grievance_vector
    grievance.incident_embedding_model = EMBEDDING_MODEL if grievance_vector is not None else None

    if best:
        incident = best["incident"]
        # Fold every individually-qualified standalone report into the selected
        # active root. The candidates have no existing incident link, so this
        # cannot move a grievance away from an assigned or managed incident.
        for standalone_match in standalone_matches:
            _persist_standalone_link(db, incident, standalone_match)
        db.add(IncidentGrievance(
            incident_id=incident.id,
            grievance_id=grievance.id,
            semantic_score=(
                round(best["semantic_score"], 6)
                if best["semantic_score"] is not None else None
            ),
            distance_meters=(
                round(best["distance"], 2) if best["distance"] is not None else None
            ),
            time_delta_seconds=best["delta_seconds"],
            match_score=round(best["score"], 6),
            match_method=best["match_method"],
            link_status="confirmed",
        ))
        incident.last_reported_at = now
        db.add(IncidentEvent(
            incident_id=incident.id,
            event_type="grievance_linked",
            title="New related grievance reported",
            message=(
                f"Grievance #{grievance.id} was linked to this incident. "
                "Its individual reference and status remain independent."
            ),
            metadata_json=json.dumps({
                "grievance_id": grievance.id,
                "semantic_score": (
                    round(best["semantic_score"], 6)
                    if best["semantic_score"] is not None else None
                ),
                "lexical_score": best["lexical_score"],
                "distance_meters": (
                    round(best["distance"], 2) if best["distance"] is not None else None
                ),
                "address_similarity": best["address_similarity"],
                "time_delta_seconds": best["delta_seconds"],
                "match_score": round(best["score"], 6),
                "match_method": best["match_method"],
            }),
        ))
        return {
            "status": "linked",
            "incident_id": incident.id,
            "incident_code": incident.incident_code,
            "semantic_score": (
                round(best["semantic_score"], 6)
                if best["semantic_score"] is not None else None
            ),
            "lexical_score": best["lexical_score"],
            "distance_meters": (
                round(best["distance"], 2) if best["distance"] is not None else None
            ),
            "address_similarity": best["address_similarity"],
            "time_delta_seconds": best["delta_seconds"],
            "match_score": round(best["score"], 6),
            "match_method": best["match_method"],
        }

    if standalone_matches:
        # No existing incident root matched, but one or more ungrouped reports
        # did. Promote the strongest existing report to the root instead of
        # opening a second incident and leaving the earlier reports invisible.
        seed_match = standalone_matches[0]
        seed = seed_match["grievance"]
        seed_created_at = (
            _aware_utc(seed.created_at) if seed.created_at else now
        )
        seed_has_gps = _safe_coordinates(seed.latitude, seed.longitude)
        seed_vector = (
            _valid_vector(seed.incident_embedding)
            if seed.incident_embedding_model == EMBEDDING_MODEL else None
        )
        incident = Incident(
            incident_code=f"INC-{uuid.uuid4().hex[:10].upper()}",
            title=(seed.title or "").strip()[:200],
            summary=(seed.description or "").strip()[:1000],
            category_code=seed.category_code,
            department_id=seed.department_id,
            status="open",
            latitude=seed.latitude if seed_has_gps else None,
            longitude=seed.longitude if seed_has_gps else None,
            location_label=seed.location,
            embedding=seed_vector,
            embedding_model=EMBEDDING_MODEL if seed_vector is not None else None,
            first_reported_at=seed_created_at,
            last_reported_at=now,
        )
        db.add(incident)
        db.flush()

        _persist_standalone_link(db, incident, seed_match, promoted=True)
        for standalone_match in standalone_matches[1:]:
            _persist_standalone_link(db, incident, standalone_match)

        db.add(IncidentGrievance(
            incident_id=incident.id,
            grievance_id=grievance.id,
            semantic_score=(
                round(seed_match["semantic_score"], 6)
                if seed_match["semantic_score"] is not None else None
            ),
            distance_meters=(
                round(seed_match["distance"], 2)
                if seed_match["distance"] is not None else None
            ),
            time_delta_seconds=seed_match["delta_seconds"],
            match_score=round(seed_match["score"], 6),
            match_method=seed_match["match_method"],
            link_status="confirmed",
        ))
        db.add(IncidentEvent(
            incident_id=incident.id,
            event_type="grievance_linked",
            title="New related grievance reported",
            message=(
                f"Grievance #{grievance.id} was linked to this incident. "
                "Its individual reference and status remain independent."
            ),
            metadata_json=json.dumps({
                "grievance_id": grievance.id,
                "semantic_score": (
                    round(seed_match["semantic_score"], 6)
                    if seed_match["semantic_score"] is not None else None
                ),
                "lexical_score": seed_match["lexical_score"],
                "distance_meters": (
                    round(seed_match["distance"], 2)
                    if seed_match["distance"] is not None else None
                ),
                "address_similarity": seed_match["address_similarity"],
                "time_delta_seconds": seed_match["delta_seconds"],
                "match_score": round(seed_match["score"], 6),
                "match_method": seed_match["match_method"],
                "matched_standalone_grievance_id": seed.id,
            }),
        ))
        return {
            "status": "linked",
            "incident_id": incident.id,
            "incident_code": incident.incident_code,
            "semantic_score": (
                round(seed_match["semantic_score"], 6)
                if seed_match["semantic_score"] is not None else None
            ),
            "lexical_score": seed_match["lexical_score"],
            "distance_meters": (
                round(seed_match["distance"], 2)
                if seed_match["distance"] is not None else None
            ),
            "address_similarity": seed_match["address_similarity"],
            "time_delta_seconds": seed_match["delta_seconds"],
            "match_score": round(seed_match["score"], 6),
            "match_method": seed_match["match_method"],
            "promoted_standalone_count": len(standalone_matches),
        }

    incident = Incident(
        incident_code=f"INC-{uuid.uuid4().hex[:10].upper()}",
        title=(grievance.title or "").strip()[:200],
        summary=(grievance.description or "").strip()[:1000],
        category_code=grievance.category_code,
        department_id=grievance.department_id,
        status="open",
        latitude=grievance.latitude if has_gps else None,
        longitude=grievance.longitude if has_gps else None,
        location_label=grievance.location,
        embedding=grievance_vector,
        embedding_model=EMBEDDING_MODEL if grievance_vector is not None else None,
        first_reported_at=now,
        last_reported_at=now,
    )
    db.add(incident)
    db.flush()
    db.add(IncidentGrievance(
        incident_id=incident.id,
        grievance_id=grievance.id,
        semantic_score=1.0 if grievance_vector is not None else None,
        distance_meters=0.0,
        time_delta_seconds=0,
        match_score=1.0,
        match_method="new_incident",
        link_status="confirmed",
    ))
    db.add(IncidentEvent(
        incident_id=incident.id,
        event_type="incident_created",
        title="Incident created",
        message=f"Incident {incident.incident_code} was created from grievance #{grievance.id}.",
        metadata_json=json.dumps({
            "grievance_id": grievance.id,
            "embedding_available": grievance_vector is not None,
        }),
    ))
    return {
        "status": "created",
        "incident_id": incident.id,
        "incident_code": incident.incident_code,
        "semantic_score": 1.0 if grievance_vector is not None else None,
        "lexical_score": None,
        "embedding_available": grievance_vector is not None,
        "match_score": 1.0,
        "match_method": "new_incident",
    }
