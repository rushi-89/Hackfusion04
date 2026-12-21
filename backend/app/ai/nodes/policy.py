from app.ai.state import GrievanceState
from app.database import SessionLocal
from app.models.grievance_category import GrievanceCategory


# These terms identify complaints that need additional human scrutiny.
SENSITIVE_KEYWORDS = [
    "harassment",
    "sexual abuse",
    "child abuse",
    "threat",
    "violence",
    "corruption",
    "bribery",
    "assault",
    "molestation",
    "personal safety",
]

# Public-health and infrastructure hazards should not be auto-routed as routine
# complaints until a human has checked the reported risk.
PUBLIC_SAFETY_KEYWORDS = [
    "water contamination",
    "contaminated water",
    "drinking water contamination",
    "unsafe drinking water",
    "yellowish water",
    "unusual smell",
    "sewage mixing",
    "sewage water",
    "sewage leak",
    "chemical contamination",
    "waterborne disease",
    "food poisoning",
    "gas leak",
    "live wire",
    "exposed electrical wire",
    "open manhole",
    "road collapse",
    "building collapse",
    "structural collapse",
    "fire hazard",
]

# A complaint involving multiple civic services needs coordination rather than
# being silently treated as a single-department routine case.
DEPARTMENT_ISSUE_KEYWORDS = {
    "water": ["water supply", "drinking water", "water pipeline", "water contamination"],
    "drainage": ["drainage", "sewage", "sewer", "manhole"],
    "roads": ["road", "road excavation", "road collapse", "pothole"],
    "electricity": ["electricity", "electric wire", "power supply", "transformer"],
}


def policy_agent(state: GrievanceState) -> GrievanceState:
    """Validate official category policy and flag reported safety/coordination risks."""
    db = SessionLocal()

    try:
        category_code = state.get("category_code")
        description = str(state.get("description", "")).lower()
        title = str(state.get("title", "")).lower()
        grievance_text = title + " " + description

        # Preserve review signals raised by earlier pipeline agents.
        # The policy agent adds its own flags; it must not erase category
        # matcher warnings or an existing human-review decision.
        policy_flags = list(state.get("policy_flags", []))
        requires_human_review = bool(state.get("requires_human_review", False))
        existing_reason = str(state.get("human_review_reason", "")).strip()
        human_review_reasons = [existing_reason] if existing_reason else []

        category = None
        if category_code:
            category = db.query(GrievanceCategory).filter(
                GrievanceCategory.category_code == category_code
            ).first()

        if not category:
            policy_flags.append("CATEGORY_NOT_VERIFIED")
            requires_human_review = True
            human_review_reasons.append(
                "Category is missing or not found in the official category master."
            )
            state["is_sensitive"] = True
            state["identity_hiding"] = True
            state["auto_resolution_allowed"] = False
        else:
            state["sla_days"] = category.sla_days
            state["recommended_department_id"] = category.responsible_department_id
            state["is_sensitive"] = bool(category.sensitive)
            state["identity_hiding"] = bool(category.identity_hiding)
            state["auto_resolution_allowed"] = bool(category.auto_resolution_allowed)
            state["policy_category"] = category.category
            state["policy_note"] = category.policy_note

            if category.sensitive:
                policy_flags.append("SENSITIVE_CATEGORY")
                requires_human_review = True
                human_review_reasons.append(
                    "Category is marked sensitive in the official policy."
                )

            if category.identity_hiding:
                policy_flags.append("IDENTITY_PROTECTION_REQUIRED")

            if not category.auto_resolution_allowed:
                # This controls AI resolution, not safe classification/routing.
                policy_flags.append("AUTO_RESOLUTION_DISABLED")

        matched_sensitive = [
            keyword for keyword in SENSITIVE_KEYWORDS if keyword in grievance_text
        ]
        if matched_sensitive:
            state["is_sensitive"] = True
            state["identity_hiding"] = True
            state["auto_resolution_allowed"] = False
            policy_flags.append("SENSITIVE_CONTENT_DETECTED")
            requires_human_review = True
            human_review_reasons.append(
                "Potentially sensitive content detected. Human verification required."
            )

        matched_safety = [
            keyword for keyword in PUBLIC_SAFETY_KEYWORDS if keyword in grievance_text
        ]
        if matched_safety:
            # A reported hazard is not automatically a personally sensitive case.
            # Preserve privacy flags from the category/personal-sensitivity checks.
            state["auto_resolution_allowed"] = False
            policy_flags.append("PUBLIC_SAFETY_RISK")
            requires_human_review = True
            human_review_reasons.append(
                "A possible public-health or infrastructure safety risk was reported; "
                "human verification is required before routine department routing."
            )

        involved_departments = [
            department
            for department, keywords in DEPARTMENT_ISSUE_KEYWORDS.items()
            if any(keyword in grievance_text for keyword in keywords)
        ]
        if len(involved_departments) > 1:
            state["auto_resolution_allowed"] = False
            policy_flags.append("MULTI_DEPARTMENT_ISSUE")
            requires_human_review = True
            human_review_reasons.append(
                "The complaint appears to involve multiple civic departments and "
                "requires human coordination."
            )

        state["policy_flags"] = list(dict.fromkeys(policy_flags))
        state["requires_human_review"] = requires_human_review
        state["human_review_reason"] = " ".join(human_review_reasons)
        state["audit_actions"] = state.get("audit_actions", [])
        state["audit_actions"].append({
            "agent": "Policy Agent",
            "action": "Policy validation completed",
            "category_code": category_code,
            "policy_flags": state["policy_flags"],
            "human_review_required": requires_human_review,
        })

    except Exception as e:
        state.setdefault("errors", []).append(f"Policy Agent error: {str(e)}")
        state["requires_human_review"] = True
        state["is_sensitive"] = True
        state["identity_hiding"] = True
        state["auto_resolution_allowed"] = False

    finally:
        db.close()

    return state
