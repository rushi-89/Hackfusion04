"""Rules-based predictive SLA intelligence; scores are not calibrated probabilities."""
from __future__ import annotations

import hashlib
from collections import defaultdict
from datetime import date, datetime, timedelta, timezone
from math import ceil
from statistics import median

from sqlalchemy.exc import IntegrityError

from app.models.department import Department
from app.models.grievance import Grievance
from app.models.grievance_category import GrievanceCategory
from app.models.policy_version import PolicyVersionCategory
from app.models.grievance_history import GrievanceHistory
from app.models.role_profiles import DepartmentAdmin, Officer
from app.models.sla_risk_alert import SlaRiskAlert
from app.models.user import User
from app.models.workflow import Notification, Resolution
from app.services.history_provenance import (
    is_verified_real_history_origin as _is_verified_real_history_origin,
    verified_real_history_filter,
)

ACTIVE_STATUSES = ("submitted", "pending_review", "assigned", "in_progress", "awaiting_department", "awaiting_citizen")
TERMINAL_HISTORY_STATUSES = {"resolved", "closed"}
MIN_RELIABLE_SAMPLE = 8
RECURRENCE_WINDOW_DAYS = 90


def _utc(value):
    if value is None:
        return None
    return value.replace(tzinfo=timezone.utc) if value.tzinfo is None else value.astimezone(timezone.utc)


def _percentile(values, percentile):
    ordered = sorted(values)
    if not ordered:
        return 0.0
    index = max(0, min(len(ordered) - 1, ceil(percentile * len(ordered)) - 1))
    return float(ordered[index])


def _privacy_eligible(row):
    return not bool(getattr(row, "sensitive", False)) and not bool(getattr(row, "identity_hiding", False))


def build_historical_benchmarks(history_rows):
    """Aggregate completed privacy-eligible history at multiple cohort levels."""
    groups = defaultdict(list)
    for row in history_rows:
        if not _privacy_eligible(row) or not _is_verified_real_history_origin(getattr(row, "data_origin", None)):
            continue
        if (getattr(row, "status", "") or "").strip().lower() not in TERMINAL_HISTORY_STATUSES:
            continue
        submitted, resolved, sla = (
            getattr(row, "submission_date", None),
            getattr(row, "resolution_date", None),
            getattr(row, "sla_days", None),
        )
        if not submitted or not resolved or not sla or int(sla) <= 0:
            continue
        duration = (resolved - submitted).days
        if duration < 0:
            continue
        dept, category = getattr(row, "department_code", None), getattr(row, "category_code", None)
        record = {
            "duration": float(duration),
            "sla": float(sla),
            "breached": duration > int(sla),
        }
        groups[("all",)].append(record)
        if category:
            groups[("category", category)].append(record)
        if dept:
            groups[("department", dept)].append(record)
        if dept and category:
            groups[("department_category", dept, category)].append(record)

    result = {}
    for key, rows in groups.items():
        durations = [r["duration"] for r in rows]
        slas = [r["sla"] for r in rows]
        result[key] = {
            "sample_size": len(rows),
            "median_resolution_days": round(float(median(durations)), 2),
            "p75_resolution_days": round(_percentile(durations, 0.75), 2),
            "median_sla_days": round(float(median(slas)), 2),
            "breach_rate": round(sum(r["breached"] for r in rows) / len(rows), 4),
        }
    return result


def select_benchmark(benchmarks, department_code, category_code):
    keys = []
    if department_code and category_code:
        keys.append(("department_category", department_code, category_code))
    if category_code:
        keys.append(("category", category_code))
    if department_code:
        keys.append(("department", department_code))
    keys.append(("all",))
    return next((benchmarks[key] for key in keys if key in benchmarks), None)


def score_grievance_risk(grievance, benchmark=None, now=None, sla_days=None, sla_due_at=None):
    """Calculate a transparent time-pressure index; only use history at n >= 8."""
    now = _utc(now or datetime.now(timezone.utc))
    created = _utc(getattr(grievance, "created_at", None))
    if not created:
        return None
    due = _utc(sla_due_at or getattr(grievance, "sla_due_at", None))
    effective_sla = sla_days or getattr(grievance, "sla_days_snapshot", None)
    if due is None and effective_sla:
        due = created + timedelta(days=int(effective_sla))
    if due is None:
        return None
    effective_sla = max(1, int(effective_sla or (due - created).days or 1))
    elapsed_hours = max(0.0, (now - created).total_seconds() / 3600)
    remaining_hours = (due - now).total_seconds() / 3600
    elapsed_days = elapsed_hours / 24
    sample = int((benchmark or {}).get("sample_size", 0))
    history_rate = float(benchmark["breach_rate"]) if sample >= MIN_RELIABLE_SAMPLE and benchmark else None
    reasons = []

    if remaining_hours < 0:
        level, score = "breached", 100
        reasons.append("The recorded SLA deadline has passed.")
    else:
        score = min(80.0, max(0.0, (elapsed_days / effective_sla) * 80.0))
        if history_rate is not None:
            score += history_rate * 20.0
            if history_rate >= 0.5:
                reasons.append(f"Comparable history breached {history_rate:.0%} of the time ({sample} completed cases).")
        if remaining_hours <= 6:
            score = max(score, 95.0)
            reasons.append("Critical V4 escalation: 6 hours or less remain before the recorded SLA deadline.")
        elif remaining_hours <= 12:
            score = max(score, 90.0)
            reasons.append("V4 urgent escalation: 12 hours or less remain before the recorded SLA deadline.")
        elif remaining_hours <= 24:
            score = max(score, 85.0)
            reasons.append("Less than 24 hours remain before the SLA deadline.")
        elif remaining_hours <= 72:
            score = max(score, 70.0)
            reasons.append("Less than 72 hours remain before the SLA deadline.")
        if elapsed_days / effective_sla >= 0.75:
            reasons.append("At least 75% of the allowed SLA duration has elapsed.")
        score = round(min(100.0, score))
        level = "high" if score >= 75 else "medium" if score >= 45 else "low"
        if level in {"medium", "high"} and not reasons:
            reasons.append("Combined time-pressure indicators reached the risk threshold.")
    if not reasons:
        reasons.append("The case is within its SLA window; continue normal monitoring.")

    return {
        "grievance_id": getattr(grievance, "id", None),
        "title": getattr(grievance, "title", None) or "Grievance",
        "status": getattr(grievance, "status", None),
        "category_code": getattr(grievance, "category_code", None),
        "department_id": getattr(grievance, "department_id", None),
        "sla_days": effective_sla,
        "sla_due_at": due.isoformat(),
        "elapsed_days": round(elapsed_days, 2),
        "remaining_hours": round(remaining_hours, 1),
        "v4_escalation_stage": (
            "breached" if remaining_hours < 0
            else "within_6_hours" if remaining_hours <= 6
            else "within_12_hours" if remaining_hours <= 12
            else "standard"
        ),
        "risk_level": level,
        "risk_score": int(score),
        "risk_reasons": reasons,
        "historical_sample_size": sample,
        "historical_breach_rate": history_rate,
        "historical_p75_days": (benchmark or {}).get("p75_resolution_days") if sample >= MIN_RELIABLE_SAMPLE else None,
        "evidence_quality": "sufficient_history" if sample >= MIN_RELIABLE_SAMPLE else "limited_history",
    }


def detect_recurring_patterns(history_rows, today=None):
    """Find repeated category/locality reports over 30/90 days, including resolved cases."""
    today = today or date.today()
    groups = defaultdict(list)
    for row in history_rows:
        if not _privacy_eligible(row) or not _is_verified_real_history_origin(getattr(row, "data_origin", None)):
            continue
        submitted, category = getattr(row, "submission_date", None), getattr(row, "category_code", None)
        if not submitted or not category:
            continue
        age = (today - submitted).days
        if age < 0 or age >= RECURRENCE_WINDOW_DAYS:
            continue
        locality = (getattr(row, "broad_location_locality", None) or "").strip()
        taluka = (getattr(row, "broad_location_taluka", None) or "").strip()
        if not locality and not taluka:
            continue
        key = (category, " ".join(locality.casefold().split()), " ".join(taluka.casefold().split()), getattr(row, "department_code", None))
        groups[key].append(row)

    patterns = []
    for (category_code, _, _, department_code), rows in groups.items():
        n30 = sum(1 for row in rows if 0 <= (today - row.submission_date).days < 30)
        n90 = len(rows)
        if n30 < 3 and n90 < 5:
            continue
        patterns.append({
            "category_code": category_code,
            "category": next((getattr(r, "category", None) for r in rows if getattr(r, "category", None)), category_code),
            "department_code": department_code,
            "locality": next((getattr(r, "broad_location_locality", None) for r in rows if getattr(r, "broad_location_locality", None)), None),
            "taluka": next((getattr(r, "broad_location_taluka", None) for r in rows if getattr(r, "broad_location_taluka", None)), None),
            "reports_30_days": n30,
            "reports_90_days": n90,
            "first_report_date": min(r.submission_date for r in rows).isoformat(),
            "latest_report_date": max(r.submission_date for r in rows).isoformat(),
            "risk_level": "high" if n30 >= 5 or n90 >= 10 else "moderate",
            "data_quality": "verified_historical",
        })
    patterns.sort(key=lambda x: (x["reports_30_days"], x["reports_90_days"]), reverse=True)
    return patterns[:20]


def build_bottleneck_insights(benchmarks, departments_by_code=None):
    departments_by_code = departments_by_code or {}
    results = []
    for key, stats in benchmarks.items():
        if not key or key[0] != "department_category" or stats["sample_size"] < 3:
            continue
        department = departments_by_code.get(key[1])
        n = stats["sample_size"]
        results.append({
            "department_code": key[1],
            "department_name": department.name if department else key[1],
            "category_code": key[2],
            "sample_size": n,
            "median_resolution_days": stats["median_resolution_days"],
            "p75_resolution_days": stats["p75_resolution_days"],
            "median_sla_days": stats["median_sla_days"],
            "breach_rate": stats["breach_rate"] if n >= MIN_RELIABLE_SAMPLE else None,
            "evidence_quality": "sufficient_history" if n >= MIN_RELIABLE_SAMPLE else "limited_sample",
            "data_quality": "verified_historical",
        })
    results.sort(key=lambda x: (
        x["breach_rate"] if x["breach_rate"] is not None else -1,
        x["p75_resolution_days"] / max(x["median_sla_days"], 1),
    ), reverse=True)
    return results[:10]


def _load_history(db):
    """Load only privacy-eligible history with explicit real-data provenance."""
    return db.query(GrievanceHistory).filter(
        GrievanceHistory.submission_date.isnot(None),
        GrievanceHistory.sensitive.is_(False),
        GrievanceHistory.identity_hiding.is_(False),
        verified_real_history_filter(GrievanceHistory.data_origin),
    ).all()


def _collect_live_predictions(db, benchmarks, now, department_id=None, persist_snapshots=False):
    query = db.query(Grievance).filter(Grievance.status.in_(ACTIVE_STATUSES))
    if department_id is not None:
        query = query.filter(Grievance.department_id == department_id)
    grievances = query.order_by(Grievance.created_at.asc()).all()
    legacy_categories = {x.category_code: x for x in db.query(GrievanceCategory).all()}
    policy_categories = {
        (x.policy_version_id, x.category_code): x
        for x in db.query(PolicyVersionCategory).all()
    }
    departments = {x.id: x for x in db.query(Department).all()}
    results = []

    for grievance in grievances:
        if grievance.is_sensitive or grievance.identity_hiding:
            continue
        category = (
            policy_categories.get((grievance.policy_version_id, grievance.category_code))
            if grievance.policy_version_id is not None
            else legacy_categories.get(grievance.category_code)
        )
        days = grievance.sla_days_snapshot or (category.sla_days if category else None)
        if not days or not grievance.created_at:
            continue
        due = grievance.sla_due_at or (_utc(grievance.created_at) + timedelta(days=int(days)))
        if persist_snapshots and (grievance.sla_days_snapshot is None or grievance.sla_due_at is None):
            grievance.sla_days_snapshot = int(days)
            grievance.sla_due_at = due

        effective_department_id = grievance.department_id
        if effective_department_id is None and category and grievance.status == "pending_review":
            effective_department_id = category.responsible_department_id
        department = departments.get(effective_department_id)
        benchmark = select_benchmark(
            benchmarks, department.department_code if department else None, grievance.category_code
        )
        item = score_grievance_risk(grievance, benchmark, now=now, sla_days=int(days), sla_due_at=due)
        if not item:
            continue
        item["department_id"] = effective_department_id
        item["department_name"] = department.name if department else "Awaiting review"
        item["category"] = f"{category.category} / {category.subcategory}" if category else grievance.category_code or "Unclassified"
        item["is_pending_review"] = grievance.status == "pending_review"
        item.update(predict_priority_and_escalation(grievance, item, category))
        results.append(item)
    results.sort(key=lambda x: (x["risk_score"], -x["remaining_hours"]), reverse=True)
    return results



PRIORITY_ORDER = ("low", "medium", "high", "critical")
PRIORITY_RANK = {value: index for index, value in enumerate(PRIORITY_ORDER)}


def _normalize_priority(value, fallback="medium"):
    normalized = str(value or "").strip().lower()
    return normalized if normalized in PRIORITY_RANK else fallback


def predict_priority_and_escalation(grievance, risk_item, category=None):
    """Recommend priority and escalation without mutating the stored grievance."""
    current_priority = _normalize_priority(getattr(grievance, "priority", None))
    category_default = (
        _normalize_priority(getattr(category, "default_priority", None), current_priority)
        if category else None
    )
    baseline = current_priority
    if category_default and PRIORITY_RANK[category_default] > PRIORITY_RANK[baseline]:
        baseline = category_default

    predicted_priority = baseline
    priority_reasons = []
    if category_default and category_default != current_priority:
        priority_reasons.append(
            f"The official category baseline is {category_default}; the recorded intake priority is {current_priority}."
        )
    else:
        priority_reasons.append(f"The recorded intake priority is {current_priority}.")

    review_data = getattr(grievance, "ai_review_data", None)
    review_data = review_data if isinstance(review_data, dict) else {}
    raw_flags = review_data.get("policy_flags", [])
    policy_flags = {
        str(flag).strip().upper()
        for flag in raw_flags
        if isinstance(flag, str)
    } if isinstance(raw_flags, list) else set()

    urgent_policy = False
    if "PUBLIC_SAFETY_RISK" in policy_flags:
        urgent_policy = True
        if PRIORITY_RANK[predicted_priority] < PRIORITY_RANK["high"]:
            predicted_priority = "high"
        priority_reasons.append(
            "The policy review identified a possible public-safety hazard; keep the case at least high priority."
        )
    if "MULTI_DEPARTMENT_ISSUE" in policy_flags:
        urgent_policy = True
        if PRIORITY_RANK[predicted_priority] < PRIORITY_RANK["high"]:
            predicted_priority = "high"
        priority_reasons.append(
            "The issue may require coordination across departments; keep it at least high priority."
        )

    risk_level = str(risk_item.get("risk_level") or "low").strip().lower()
    if risk_level == "breached":
        next_rank = min(
            len(PRIORITY_ORDER) - 1,
            max(PRIORITY_RANK[predicted_priority] + 1, PRIORITY_RANK["high"]),
        )
        predicted_priority = PRIORITY_ORDER[next_rank]
        priority_reasons.append("The recorded SLA deadline has passed; raise the priority for recovery action.")
    elif risk_level == "high":
        predicted_priority = PRIORITY_ORDER[
            min(len(PRIORITY_ORDER) - 1, PRIORITY_RANK[predicted_priority] + 1)
        ]
        priority_reasons.append("The current SLA pressure is high; raise the priority by one level.")
    elif risk_level == "medium" and predicted_priority == "low":
        predicted_priority = "medium"
        priority_reasons.append("The case has medium SLA pressure; do not leave it at low priority.")

    sample_size = int(risk_item.get("historical_sample_size") or 0)
    breach_rate = risk_item.get("historical_breach_rate")
    if sample_size >= MIN_RELIABLE_SAMPLE and breach_rate is not None and float(breach_rate) >= 0.5:
        priority_reasons.append(
            f"Comparable completed cases breached their SLA {float(breach_rate):.0%} of the time ({sample_size} cases)."
        )

    status = str(getattr(grievance, "status", "") or "").strip().lower()
    assigned_officer_id = getattr(grievance, "assigned_officer_id", None)
    v4_stage = str(risk_item.get("v4_escalation_stage") or "standard")
    if status == "pending_review" or bool(getattr(grievance, "requires_human_review", False)):
        escalation_level = "system_admin_review"
        escalation_target = "System Admin"
        escalation_action = (
            "Validate the reported severity and category, complete the required human review, "
            "and route the grievance to the responsible department. Do not bypass review."
        )
        escalation_reasons = ["The grievance is awaiting mandatory human review."]
    elif v4_stage == "breached" or risk_level == "breached":
        escalation_level = "immediate"
        escalation_target = (
            "Department Admin and assigned Officer"
            if assigned_officer_id else "Department Admin"
        )
        escalation_action = (
            "Escalate immediately to the Department Admin and assigned Officer, confirm the owner, "
            "record the blocker, and create a recovery plan. The original SLA deadline remains unchanged."
        )
        escalation_reasons = ["The recorded SLA deadline has already passed."]
    elif v4_stage == "within_6_hours":
        escalation_level = "critical_6h"
        escalation_target = (
            "Department Admin and assigned Officer"
            if assigned_officer_id else "Department Admin"
        )
        escalation_action = (
            "Critical V4 escalation: contact the Department Admin and assigned Officer immediately, "
            "confirm active work and blockers, and record the recovery action before the original deadline."
        )
        escalation_reasons = ["Six hours or less remain before the original SLA deadline."]
        predicted_priority = "critical"
    elif v4_stage == "within_12_hours":
        escalation_level = "urgent_12h"
        escalation_target = (
            "Department Admin and assigned Officer"
            if assigned_officer_id else "Department Admin"
        )
        escalation_action = (
            "Urgent V4 escalation: notify the Department Admin and assigned Officer, verify progress, "
            "and record a time-bound action plan before the original deadline."
        )
        escalation_reasons = ["Twelve hours or less remain before the original SLA deadline."]
        if PRIORITY_RANK[predicted_priority] < PRIORITY_RANK["high"]:
            predicted_priority = "high"
    elif risk_level == "high" or predicted_priority == "critical" or urgent_policy:
        escalation_level = "same_day"
        escalation_target = (
            "Department Admin and assigned Officer"
            if assigned_officer_id else "Department Admin"
        )
        escalation_action = (
            "Review the grievance today, confirm ownership and progress, and record a recovery "
            "plan before the SLA deadline."
        )
        escalation_reasons = ["High SLA pressure, critical priority, or a policy safety flag needs same-day review."]
    elif risk_level == "medium":
        escalation_level = "watch"
        escalation_target = (
            "Assigned Officer and Department Admin"
            if assigned_officer_id else "Department Admin"
        )
        escalation_action = (
            "Check progress at the next scheduled review and address any blocker before the "
            "case enters the high-risk window."
        )
        escalation_reasons = ["The case has reached the medium SLA-risk threshold."]
    else:
        escalation_level = "routine"
        escalation_target = "Assigned Officer" if assigned_officer_id else "Department queue"
        escalation_action = "Continue normal status monitoring and update the case at the next workflow milestone."
        escalation_reasons = ["No immediate escalation threshold is currently met."]

    return {
        "current_priority": current_priority,
        "category_default_priority": category_default,
        "predicted_priority": predicted_priority,
        "priority_change_recommended": (
            PRIORITY_RANK[predicted_priority] > PRIORITY_RANK[current_priority]
        ),
        "priority_reasons": priority_reasons,
        "escalation_level": escalation_level,
        "escalation_target": escalation_target,
        "escalation_action": escalation_action,
        "escalation_reasons": escalation_reasons,
    }


def build_priority_escalation_dashboard(risk_cases):
    """Summarize transparent priority and escalation recommendations for active cases."""
    ordered_cases = sorted(
        risk_cases,
        key=lambda item: (
            PRIORITY_RANK.get(item.get("predicted_priority"), 0),
            {
                "system_admin_review": 6,
                "immediate": 5,
                "critical_6h": 4,
                "urgent_12h": 3,
                "same_day": 2,
                "watch": 1,
                "routine": 0,
            }.get(item.get("escalation_level"), 0),
            int(item.get("risk_score") or 0),
        ),
        reverse=True,
    )
    levels = [item.get("escalation_level") for item in risk_cases]
    return {
        "method": (
            "Explainable rules combine the recorded intake priority, official category baseline, "
            "policy safety flags, SLA time pressure and sufficiently sampled historical breach rates. "
            "Recommendations are not probabilities and do not change stored priorities."
        ),
        "summary": {
            "cases_analyzed": len(risk_cases),
            "priority_increases_recommended": sum(
                1 for item in risk_cases if item.get("priority_change_recommended")
            ),
            "high_or_critical_recommended": sum(
                1 for item in risk_cases
                if item.get("predicted_priority") in {"high", "critical"}
            ),
            "immediate_escalations": levels.count("immediate"),
            "critical_6h_escalations": levels.count("critical_6h"),
            "urgent_12h_escalations": levels.count("urgent_12h"),
            "system_admin_reviews": levels.count("system_admin_review"),
            "same_day_reviews": levels.count("same_day"),
            "watch_list_cases": levels.count("watch"),
        },
        "cases": ordered_cases[:20],
    }


WORKLOAD_FORECAST_LOOKBACK_DAYS = 365
MIN_WORKLOAD_FORECAST_SAMPLE = 8
STALE_WORKLOAD_HISTORY_DAYS = 45


def build_department_workload_forecast(
    departments,
    history_rows,
    active_grievances,
    officers,
    now=None,
    department_id=None,
):
    """Build an explainable 7/30-day workload baseline for each department.

    Incoming demand uses the department's trailing-365-day submission rate.
    Historical completions use the trailing-365-day resolution-date rate.
    Live active cases and current officer registrations are measured separately.
    This is a planning baseline, not a calibrated ML probability or a capacity
    guarantee. Only rows with explicit verified real-data provenance are eligible.
    """
    now = _utc(now or datetime.now(timezone.utc))
    today = now.date()
    cutoff = today - timedelta(days=WORKLOAD_FORECAST_LOOKBACK_DAYS)

    selected_departments = [
        item for item in departments
        if department_id is None or item.id == department_id
    ]
    selected_codes = {item.department_code for item in selected_departments}
    warnings = set()

    history_by_department = defaultdict(list)
    for row in history_rows:
        if not _privacy_eligible(row) or not _is_verified_real_history_origin(getattr(row, "data_origin", None)):
            continue
        department_code = getattr(row, "department_code", None)
        submitted = getattr(row, "submission_date", None)
        if (
            not department_code or department_code not in selected_codes or not submitted
            or submitted < cutoff or submitted > today
        ):
            continue
        history_by_department[department_code].append(row)

    latest_history_submission = max(
        (
            row.submission_date
            for rows in history_by_department.values()
            for row in rows
            if row.submission_date
        ),
        default=None,
    )
    if latest_history_submission is not None:
        history_age = max(0, (today - latest_history_submission).days)
        if history_age > STALE_WORKLOAD_HISTORY_DAYS:
            warnings.add(
                f"The newest historical workload record is {history_age} days old; demand after that date is not represented in the baseline."
            )

    active_by_department = defaultdict(list)
    for grievance in active_grievances:
        if (
            getattr(grievance, "is_sensitive", False)
            or getattr(grievance, "identity_hiding", False)
            or (getattr(grievance, "status", "") or "").lower() not in ACTIVE_STATUSES
        ):
            continue
        if getattr(grievance, "department_id", None) is not None:
            active_by_department[grievance.department_id].append(grievance)

    officers_by_department = defaultdict(list)
    for officer in officers:
        if getattr(officer, "department_id", None) is not None:
            officers_by_department[officer.department_id].append(officer)

    forecasts = []
    for department in selected_departments:
        rows = history_by_department.get(department.department_code, [])
        active_cases = active_by_department.get(department.id, [])
        registered_officers = officers_by_department.get(department.id, [])
        active_officer_count = sum(
            1 for officer in registered_officers
            if getattr(officer, "availability_status", "available") in {"available", "busy"}
            and not bool(getattr(officer, "activation_pending", False))
        )

        sample_size = len(rows)
        latest_submission = max(
            (row.submission_date for row in rows if row.submission_date),
            default=None,
        )
        first_submission = min(
            (row.submission_date for row in rows if row.submission_date),
            default=None,
        )
        history_age_days = (
            max(0, (today - latest_submission).days)
            if latest_submission else None
        )
        history_coverage_days = (
            min(
                WORKLOAD_FORECAST_LOOKBACK_DAYS,
                max(1, (latest_submission - first_submission).days + 1),
            )
            if latest_submission and first_submission else 0
        )
        # Require a meaningful observed span as well as enough records. This
        # avoids extrapolating a short, clustered batch into a full-month rate.
        has_usable_demand_baseline = (
            sample_size >= MIN_WORKLOAD_FORECAST_SAMPLE
            and history_coverage_days >= 90
        )

        completed_rows = [
            row for row in rows
            if (getattr(row, "status", "") or "").strip().lower() in TERMINAL_HISTORY_STATUSES
            and getattr(row, "resolution_date", None) is not None
            and cutoff <= row.resolution_date <= today
        ]
        completion_sample_size = len(completed_rows)

        if has_usable_demand_baseline:
            incoming_7d = round(sample_size * 7 / history_coverage_days, 1)
            incoming_30d = round(sample_size * 30 / history_coverage_days, 1)
        else:
            incoming_7d = None
            incoming_30d = None

        if completion_sample_size >= MIN_WORKLOAD_FORECAST_SAMPLE and history_coverage_days >= 90:
            expected_completions_30d = round(
                completion_sample_size * 30 / history_coverage_days, 1
            )
        else:
            expected_completions_30d = None

        current_active = len(active_cases)
        projected_active_30d = (
            round(max(0.0, current_active + incoming_30d - expected_completions_30d), 1)
            if incoming_30d is not None
            and expected_completions_30d is not None
            and active_officer_count > 0
            else None
        )
        active_per_officer = (
            round(current_active / active_officer_count, 1)
            if active_officer_count else None
        )

        if not sample_size:
            data_quality = "insufficient_history"
        elif history_age_days is not None and history_age_days > STALE_WORKLOAD_HISTORY_DAYS:
            data_quality = "stale_history"
            warnings.add(
                f"{department.name}: latest historical submission is {history_age_days} days old; refresh the history before operational use."
            )
        elif not has_usable_demand_baseline:
            data_quality = "limited_sample"
            warnings.add(
                f"{department.name}: historical sample or date coverage is too limited for a demand forecast."
            )
        else:
            data_quality = "historical_baseline"

        if sample_size and not has_usable_demand_baseline:
            warnings.add(
                f"{department.name}: historical sample or observed date coverage is too limited for a demand forecast."
            )

        staffing_gap = active_officer_count == 0 and (
            current_active > 0 or (incoming_30d is not None and incoming_30d > 0)
        )
        if staffing_gap:
            warnings.add(
                f"{department.name}: no active officers are registered; projected net backlog is withheld."
            )

        forecasts.append({
            "department_id": department.id,
            "department_code": department.department_code,
            "department_name": department.name,
            "current_active_cases": current_active,
            "registered_officers": len(registered_officers),
            "active_officers": active_officer_count,
            "active_cases_per_officer": active_per_officer,
            "expected_incoming_7d": incoming_7d,
            "expected_incoming_30d": incoming_30d,
            "historical_completions_365d": completion_sample_size,
            "expected_completions_30d": expected_completions_30d,
            "projected_active_cases_30d": projected_active_30d,
            "staffing_gap": staffing_gap,
            "historical_submission_sample_size": sample_size,
            "history_coverage_days": history_coverage_days,
            "latest_history_submission": latest_submission.isoformat() if latest_submission else None,
            "history_age_days": history_age_days,
            "data_quality": data_quality,
            "forecast_basis": "trailing_365_day_window_observed_span_average",
        })

    available_incoming_7d = [
        item["expected_incoming_7d"] for item in forecasts
        if item["expected_incoming_7d"] is not None
    ]
    available_incoming_30d = [
        item["expected_incoming_30d"] for item in forecasts
        if item["expected_incoming_30d"] is not None
    ]
    available_completions_30d = [
        item["expected_completions_30d"] for item in forecasts
        if item["expected_completions_30d"] is not None
    ]
    available_projected_active = [
        item["projected_active_cases_30d"] for item in forecasts
        if item["projected_active_cases_30d"] is not None
    ]

    if not any(history_by_department.values()):
        warnings.add(
            "No verified real historical records are available. Historical forecasts are unavailable; live workload counts remain available."
        )
    elif any(not history_by_department.get(item.department_code) for item in selected_departments):
        warnings.add(
            "Some departments do not yet have verified real historical submissions for a forecast."
        )

    return {
        "generated_at": now.isoformat(),
        "lookback_days": WORKLOAD_FORECAST_LOOKBACK_DAYS,
        "method": "Trailing 365-day history window, normalized over each department's observed submission-date span, alongside live workload and active officer counts.",
        "summary": {
            "departments_analyzed": len(forecasts),
            "current_active_cases": sum(item["current_active_cases"] for item in forecasts),
            "active_officers": sum(item["active_officers"] for item in forecasts),
            "expected_incoming_7d": round(sum(available_incoming_7d), 1) if available_incoming_7d else None,
            "expected_incoming_30d": round(sum(available_incoming_30d), 1) if available_incoming_30d else None,
            "expected_completions_30d": round(sum(available_completions_30d), 1) if available_completions_30d else None,
            "projected_active_cases_30d": (
                round(sum(available_projected_active), 1)
                if forecasts and len(available_projected_active) == len(forecasts)
                else None
            ),
            "departments_with_forecast_baseline": len(available_incoming_30d),
            "departments_with_completion_baseline": len(available_completions_30d),
            "departments_without_active_officers": sum(1 for item in forecasts if item["staffing_gap"]),
            "departments_without_forecast": sum(1 for item in forecasts if item["expected_incoming_30d"] is None),
        },
        "departments": forecasts,
        "warnings": sorted(warnings),
    }


def _load_workload_inputs(db, department_id=None):
    departments_query = db.query(Department)
    if department_id is not None:
        departments_query = departments_query.filter(Department.id == department_id)
    departments = departments_query.order_by(Department.name.asc()).all()

    active_query = db.query(Grievance).filter(Grievance.status.in_(ACTIVE_STATUSES))
    if department_id is not None:
        active_query = active_query.filter(Grievance.department_id == department_id)
    active_grievances = active_query.all()

    officers_query = db.query(Officer)
    if department_id is not None:
        officers_query = officers_query.filter(Officer.department_id == department_id)
    officers = officers_query.all()
    return departments, active_grievances, officers




MIN_OFFICER_SCORE_COMPLETED_CASES = 5
MIN_OFFICER_SCORE_SLA_CASES = 3
OFFICER_SCORE_WEIGHTS = {
    "sla_adherence": 0.40,
    "resolution_efficiency": 0.35,
    "resolution_quality": 0.25,
}
OFFICER_SCORE_COMPLETION_STATUSES = {"awaiting_department", "awaiting_citizen", "resolved"}


def score_officer_performance(officer, resolution_rows):
    """Calculate a fair, explainable score from completed officer-owned work.

    SLA cases are excluded from the SLA denominator when less than 25% of the
    original SLA window remained at assignment, so inherited department delays
    are not attributed to the officer. Protected grievances never enter the
    calculation. Citizen ratings are reported separately and are not weighted
    into the score.
    """
    officer_id = officer["user_id"]
    completed = []
    sla_comparable = []
    active_work_days = []
    excluded_late_assignment_cases = 0
    citizen_ratings = []

    for resolution, grievance in resolution_rows:
        if getattr(resolution, "assigned_officer_id", None) != officer_id:
            continue
        if (
            getattr(grievance, "is_sensitive", False)
            or getattr(grievance, "identity_hiding", False)
            or not _privacy_eligible(grievance)
        ):
            continue
        if getattr(resolution, "completed_at", None) is None:
            continue
        status = str(getattr(resolution, "status", "") or "").strip().lower()
        if status not in OFFICER_SCORE_COMPLETION_STATUSES:
            continue
        if getattr(resolution, "completed_by_user_id", None) != officer_id:
            continue

        assigned_at = _utc(
            getattr(resolution, "assigned_at", None)
            or getattr(resolution, "created_at", None)
        )
        completed_at = _utc(getattr(resolution, "completed_at", None))
        if not assigned_at or not completed_at or completed_at < assigned_at:
            continue

        assignment_seconds = (completed_at - assigned_at).total_seconds()
        if assignment_seconds < 0:
            continue
        completed.append({
            "resolution": resolution,
            "grievance": grievance,
            "assigned_at": assigned_at,
            "completed_at": completed_at,
            "assignment_days": assignment_seconds / 86400,
        })

        started_at = _utc(getattr(resolution, "start_at", None))
        if started_at and assigned_at <= started_at <= completed_at:
            active_work_days.append((completed_at - started_at).total_seconds() / 86400)

        due_at = _utc(getattr(grievance, "sla_due_at", None))
        submitted_at = _utc(getattr(grievance, "created_at", None))
        if due_at and submitted_at:
            original_sla_seconds = (due_at - submitted_at).total_seconds()
            remaining_at_assignment = (due_at - assigned_at).total_seconds()
            if (
                original_sla_seconds > 0
                and remaining_at_assignment > 0
                and remaining_at_assignment >= original_sla_seconds * 0.25
            ):
                sla_comparable.append({
                    "on_time": completed_at <= due_at,
                    "assignment_days": assignment_seconds / 86400,
                    "remaining_sla_days": remaining_at_assignment / 86400,
                })
            else:
                excluded_late_assignment_cases += 1

        rating = getattr(resolution, "citizen_rating", None)
        if rating is not None and 1 <= int(rating) <= 5:
            citizen_ratings.append(int(rating))

    completed_count = len(completed)
    sla_sample = len(sla_comparable)
    on_time_count = sum(1 for item in sla_comparable if item["on_time"])
    sla_adherence = (
        round(100 * on_time_count / sla_sample, 1)
        if sla_sample else None
    )
    avg_resolution_days = (
        round(sum(item["assignment_days"] for item in completed) / completed_count, 2)
        if completed_count else None
    )
    median_resolution_days = (
        round(float(median(item["assignment_days"] for item in completed)), 2)
        if completed_count else None
    )
    avg_active_work_days = (
        round(sum(active_work_days) / len(active_work_days), 2)
        if active_work_days else None
    )

    sla_utilization_values = [
        100 * item["assignment_days"] / item["remaining_sla_days"]
        for item in sla_comparable
        if item["remaining_sla_days"] > 0
    ]
    avg_sla_utilization = (
        round(sum(sla_utilization_values) / len(sla_utilization_values), 1)
        if sla_utilization_values else None
    )
    # At 50% of the remaining SLA allowance, efficiency is 75; at 100%, it is 50.
    speed_score = (
        round(max(0.0, min(100.0, 100.0 - avg_sla_utilization * 0.5)), 1)
        if avg_sla_utilization is not None else None
    )

    rework_counts = [
        max(0, int(getattr(item["resolution"], "citizen_rework_count", 0) or 0))
        for item in completed
    ]
    rework_cases = sum(1 for count in rework_counts if count > 0)
    rework_events = sum(rework_counts)
    rework_rate = round(100 * rework_cases / completed_count, 1) if completed_count else None
    additional_rework_events = max(0, rework_events - rework_cases)
    quality_score = (
        round(max(
            0.0,
            100.0
            - 50.0 * (rework_cases / completed_count)
            - 10.0 * (additional_rework_events / completed_count),
        ), 1)
        if completed_count else None
    )

    score_ready = (
        completed_count >= MIN_OFFICER_SCORE_COMPLETED_CASES
        and sla_sample >= MIN_OFFICER_SCORE_SLA_CASES
        and sla_adherence is not None
        and speed_score is not None
        and quality_score is not None
    )
    overall_score = None
    score_band = "insufficient_data"
    support_actions = [
        "Continue the standard workflow and collect more completed cases before tailoring performance guidance."
    ]
    if score_ready:
        overall_score = round(
            sla_adherence * OFFICER_SCORE_WEIGHTS["sla_adherence"]
            + speed_score * OFFICER_SCORE_WEIGHTS["resolution_efficiency"]
            + quality_score * OFFICER_SCORE_WEIGHTS["resolution_quality"],
            1,
        )
        if overall_score >= 85:
            score_band = "strong"
        elif overall_score >= 70:
            score_band = "on_track"
        elif overall_score >= 55:
            score_band = "coaching_recommended"
        else:
            score_band = "support_recommended"

        support_actions = []
        if sla_adherence < 85:
            support_actions.append(
                "Add a daily review of due dates and flag cases with less than 48 hours remaining."
            )
        if speed_score < 70:
            support_actions.append(
                "Break each resolution into dated milestones, record blockers early, and request help before the remaining SLA window becomes critical."
            )
        if quality_score < 90:
            support_actions.append(
                "Use a pre-submission checklist and verify the requested work and proof photos before submitting completion."
            )
        if not support_actions:
            support_actions.append(
                "Maintain the current resolution cadence and continue recording clear completion evidence."
            )
    else:
        missing = []
        if completed_count < MIN_OFFICER_SCORE_COMPLETED_CASES:
            missing.append(
                f"{MIN_OFFICER_SCORE_COMPLETED_CASES - completed_count} more completed case(s)"
            )
        if sla_sample < MIN_OFFICER_SCORE_SLA_CASES:
            missing.append(
                f"{MIN_OFFICER_SCORE_SLA_CASES - sla_sample} more SLA-comparable case(s)"
            )
        status_reason = "A score will be shown after " + " and ".join(missing) + "."
    if score_ready:
        status_reason = "Score is based on eligible completed work and current assignment-cycle timestamps."

    return {
        "user_id": officer_id,
        "full_name": officer.get("full_name") or f"Officer #{officer_id}",
        "designation": officer.get("designation"),
        "department_id": officer.get("department_id"),
        "availability_status": officer.get("availability_status"),
        "account_status": officer.get("account_status"),
        "overall_score": overall_score,
        "score_band": score_band,
        "score_status": "scored" if score_ready else "insufficient_data",
        "status_reason": status_reason,
        "completed_cases": completed_count,
        "sla_eligible_cases": sla_sample,
        "on_time_cases": on_time_count,
        "sla_adherence_pct": sla_adherence,
        "avg_resolution_days": avg_resolution_days,
        "median_resolution_days": median_resolution_days,
        "avg_active_work_days": avg_active_work_days,
        "avg_sla_utilization_pct": avg_sla_utilization,
        "resolution_efficiency_score": speed_score,
        "resolution_quality_score": quality_score,
        "rework_cases": rework_cases,
        "total_rework_events": rework_events,
        "rework_rate_pct": rework_rate,
        "assignment_delay_excluded_cases": excluded_late_assignment_cases,
        "citizen_rating_average": (
            round(sum(citizen_ratings) / len(citizen_ratings), 2)
            if citizen_ratings else None
        ),
        "citizen_rating_count": len(citizen_ratings),
        "support_actions": support_actions,
    }


def build_officer_performance_dashboard(officers, resolution_rows):
    """Build department-scoped or system-wide officer performance summaries."""
    results = [
        score_officer_performance(officer, resolution_rows)
        for officer in officers
    ]
    results.sort(key=lambda item: (
        item["overall_score"] is None,
        -(item["overall_score"] or 0),
        item["full_name"].casefold(),
    ))
    scored = [item for item in results if item["overall_score"] is not None]
    total_completed = sum(item["completed_cases"] for item in results)
    total_sla_cases = sum(item["sla_eligible_cases"] for item in results)
    total_on_time = sum(item["on_time_cases"] for item in results)
    return {
        "minimum_completed_cases": MIN_OFFICER_SCORE_COMPLETED_CASES,
        "minimum_sla_cases": MIN_OFFICER_SCORE_SLA_CASES,
        "method": (
            "SLA adherence (40%), assignment-to-completion efficiency normalized by SLA time remaining at assignment (35%), "
            "and rework-based quality (25%). Citizen ratings are displayed separately and are not part of the composite score."
        ),
        "summary": {
            "officers_analyzed": len(results),
            "officers_with_reliable_score": len(scored),
            "completed_cases": total_completed,
            "sla_eligible_cases": total_sla_cases,
            "sla_adherence_pct": round(100 * total_on_time / total_sla_cases, 1) if total_sla_cases else None,
        },
        "officers": results,
        "warnings": [
            "Scores are supportive operational indicators, not disciplinary or employment decisions.",
            "Cases assigned after more than 75% of their original SLA window has elapsed are excluded from the officer's SLA denominator.",
            "Sensitive and identity-protected grievances are excluded. Citizen ratings are shown separately because response samples may be sparse.",
        ],
    }


def get_officer_performance_dashboard(db, department_id=None, officer_id=None):
    """Load role-filtered officer profiles and privacy-eligible completed resolution records."""
    officer_query = db.query(Officer, User).join(User, User.id == Officer.user_id).filter(
        User.role == "officer"
    )
    records_query = db.query(Resolution, Grievance).join(
        Grievance, Grievance.id == Resolution.grievance_id
    ).join(
        Officer, Officer.user_id == Resolution.assigned_officer_id
    ).filter(
        Resolution.completed_at.isnot(None),
        Resolution.status.in_(tuple(OFFICER_SCORE_COMPLETION_STATUSES)),
        Resolution.completed_by_user_id == Resolution.assigned_officer_id,
        Grievance.is_sensitive.isnot(True),
        Grievance.identity_hiding.isnot(True),
    )
    if department_id is not None:
        officer_query = officer_query.filter(Officer.department_id == department_id)
        records_query = records_query.filter(Officer.department_id == department_id)
    if officer_id is not None:
        officer_query = officer_query.filter(Officer.user_id == officer_id)
        records_query = records_query.filter(Resolution.assigned_officer_id == officer_id)

    profile_rows = officer_query.order_by(User.full_name.asc()).all()
    officers = []
    for profile, user in profile_rows:
        officers.append({
            "user_id": profile.user_id,
            "full_name": user.full_name,
            "designation": profile.designation,
            "department_id": profile.department_id,
            "availability_status": profile.availability_status,
            "account_status": (
                "active" if user.is_active
                else "pending_activation" if profile.activation_pending
                else "inactive"
            ),
        })
    resolution_rows = records_query.order_by(Resolution.completed_at.desc()).all()
    dashboard = build_officer_performance_dashboard(officers, resolution_rows)
    dashboard["generated_at"] = datetime.now(timezone.utc).isoformat()
    return dashboard


def get_predictive_dashboard(db, department_id=None, now=None):
    now = _utc(now or datetime.now(timezone.utc))
    history = _load_history(db)
    benchmarks = build_historical_benchmarks(history)
    risks = _collect_live_predictions(db, benchmarks, now, department_id)
    all_departments, workload_grievances, workload_officers = _load_workload_inputs(db, department_id)
    workload_forecast = build_department_workload_forecast(
        all_departments,
        history,
        workload_grievances,
        workload_officers,
        now=now,
        department_id=department_id,
    )
    departments = db.query(Department).all()
    by_code = {x.department_code: x for x in departments}
    code = next((x.department_code for x in departments if x.id == department_id), None) if department_id is not None else None
    bottlenecks = build_bottleneck_insights(benchmarks, by_code)
    recurring = detect_recurring_patterns(history, today=now.date())
    if code:
        bottlenecks = [x for x in bottlenecks if x["department_code"] == code]
        recurring = [x for x in recurring if x["department_code"] == code]

    completed_count = (benchmarks.get(("all",)) or {}).get("sample_size", 0)
    warnings = ["Risk scores are rules-based prioritisation indicators, not calibrated probabilities."]
    if not history:
        warnings.append(
            "No verified real historical records are available. Historical trends and forecasts are hidden; live grievance and SLA signals remain active."
        )
    elif completed_count < MIN_RELIABLE_SAMPLE:
        warnings.append(
            "The verified historical sample is too small for reliable cohort statistics; risk scores rely mainly on live SLA timing."
        )

    return {
        "generated_at": now.isoformat(),
        "historical_data": {
            "available": bool(history),
            "verified_record_count": len(history),
            "completed_record_count": completed_count,
        },
        "summary": {
            "active_cases_analyzed": len(risks),
            "high_risk_count": sum(x["risk_level"] == "high" for x in risks),
            "medium_risk_count": sum(x["risk_level"] == "medium" for x in risks),
            "breached_count": sum(x["risk_level"] == "breached" for x in risks),
            "recurring_pattern_count": len(recurring),
            "historical_completed_sample_size": completed_count,
        },
        "risk_cases": risks[:20],
        "priority_escalation": build_priority_escalation_dashboard(risks),
        "officer_performance": get_officer_performance_dashboard(db, department_id=department_id),
        "workload_forecast": workload_forecast,
        "bottlenecks": bottlenecks,
        "recurring_patterns": recurring,
        "warnings": warnings,
    }


def _persist_alert(db, alert):
    try:
        with db.begin_nested():
            db.add(alert)
            db.flush()
        return True
    except IntegrityError:
        return False


def run_predictive_analysis(db, now=None):
    """Scheduled idempotent analysis. Unique keys prevent repeat notifications."""
    now = _utc(now or datetime.now(timezone.utc))
    history = _load_history(db)
    benchmarks = build_historical_benchmarks(history)
    risks = _collect_live_predictions(db, benchmarks, now, persist_snapshots=True)
    risk_alerts_created = 0

    for item in risks:
        if item["risk_level"] == "low":
            continue
        due_day = item["sla_due_at"][:10]
        alert = SlaRiskAlert(
            insight_type="sla_risk",
            grievance_id=item["grievance_id"],
            department_id=item["department_id"],
            risk_level=item["risk_level"],
            risk_score=item["risk_score"],
            risk_factors={
                "reasons": item["risk_reasons"],
                "remaining_hours": item["remaining_hours"],
                "elapsed_days": item["elapsed_days"],
                "sla_days": item["sla_days"],
                "evidence_quality": item["evidence_quality"],
                "predicted_priority": item.get("predicted_priority"),
                "priority_reasons": item.get("priority_reasons", []),
                "escalation_level": item.get("escalation_level"),
                "escalation_target": item.get("escalation_target"),
                "escalation_action": item.get("escalation_action"),
            },
            historical_sample_size=item["historical_sample_size"],
            historical_breach_rate=item["historical_breach_rate"],
            dedupe_key=(
                f"sla:{item['grievance_id']}:{item.get('v4_escalation_stage', item['risk_level'])}:{due_day}"
            ),
            observed_at=now,
        )
        if not _persist_alert(db, alert):
            continue
        if item["is_pending_review"]:
            recipients = {uid for (uid,) in db.query(User.id).filter(User.role == "system_admin").all()}
        else:
            recipients = {uid for (uid,) in db.query(DepartmentAdmin.user_id).filter(
                DepartmentAdmin.department_id == item["department_id"]
            ).all()}
            officer_id = db.query(Grievance.assigned_officer_id).filter(Grievance.id == item["grievance_id"]).scalar()
            if officer_id:
                recipients.add(officer_id)
        title = (
            "Grievance SLA breached" if item["risk_level"] == "breached"
            else "Critical: 6 hours left for grievance SLA" if item.get("v4_escalation_stage") == "within_6_hours"
            else "Urgent: 12 hours left for grievance SLA" if item.get("v4_escalation_stage") == "within_12_hours"
            else "Grievance approaching SLA breach"
        )
        message = (
            f"Grievance #{item['grievance_id']} is {item['risk_level']} risk "
            f"(rule-based score {item['risk_score']}/100). Remaining SLA time: "
            f"{item['remaining_hours']} hours. "
            f"Priority recommendation: {str(item.get('predicted_priority') or 'medium').upper()}. "
            f"Escalation target: {item.get('escalation_target') or 'Department Admin'}. "
            f"Recommended action: {item.get('escalation_action') or 'Review the case'}"
        )
        for uid in recipients:
            db.add(Notification(user_id=uid, grievance_id=item["grievance_id"], type="sla_risk", title=title, message=message[:1000]))
        risk_alerts_created += 1

    departments = {x.department_code: x for x in db.query(Department).all()}
    recurrence_alerts_created = 0
    patterns = detect_recurring_patterns(history, today=now.date())
    for item in patterns:
        department = departments.get(item["department_code"])
        digest_source = "|".join((item["category_code"] or "", item["locality"] or "", item["taluka"] or "", item["department_code"] or "")).casefold()
        digest = hashlib.sha256(digest_source.encode("utf-8")).hexdigest()[:32]
        alert = SlaRiskAlert(
            insight_type="recurrence",
            grievance_id=None,
            department_id=department.id if department else None,
            risk_level=item["risk_level"],
            risk_score=float(min(100, 50 + item["reports_30_days"] * 5 + item["reports_90_days"] * 2)),
            risk_factors={
                "category_code": item["category_code"],
                "category": item["category"],
                "locality": item["locality"],
                "taluka": item["taluka"],
                "reports_30_days": item["reports_30_days"],
                "reports_90_days": item["reports_90_days"],
                "latest_report_date": item["latest_report_date"],
                "data_quality": item["data_quality"],
            },
            historical_sample_size=item["reports_90_days"],
            historical_breach_rate=None,
            dedupe_key=f"recurrence:{digest}:{now.strftime('%Y-%m')}",
            observed_at=now,
        )
        if not _persist_alert(db, alert):
            continue
        if department:
            recipients = {uid for (uid,) in db.query(DepartmentAdmin.user_id).filter(DepartmentAdmin.department_id == department.id).all()}
        else:
            recipients = {uid for (uid,) in db.query(User.id).filter(User.role == "system_admin").all()}
        location = ", ".join(part for part in (item["locality"], item["taluka"]) if part) or "an unclassified locality"
        message = (
            f"Recurring {item['category']} complaints detected in {location}: "
            f"{item['reports_30_days']} report(s) in 30 days and {item['reports_90_days']} in 90 days. "
            "Review the underlying area issue."
        )
        for uid in recipients:
            db.add(Notification(user_id=uid, grievance_id=None, type="recurrence", title="Recurring grievance pattern detected", message=message[:1000]))
        recurrence_alerts_created += 1

    db.commit()
    return {
        "status": "completed",
        "analyzed_at": now.isoformat(),
        "active_cases_analyzed": len(risks),
        "high_risk_count": sum(x["risk_level"] == "high" for x in risks),
        "medium_risk_count": sum(x["risk_level"] == "medium" for x in risks),
        "breached_count": sum(x["risk_level"] == "breached" for x in risks),
        "risk_alerts_created": risk_alerts_created,
        "recurring_patterns_detected": len(patterns),
        "recurrence_alerts_created": recurrence_alerts_created,
        "historical_completed_sample_size": (benchmarks.get(("all",)) or {}).get("sample_size", 0),
        "risk_scores_are_probabilities": False,
    }
