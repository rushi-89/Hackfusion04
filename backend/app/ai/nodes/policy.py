
from app.ai.state import GrievanceState
from app.database import SessionLocal
from app.models.grievance_category import GrievanceCategory


# Additional sensitive terms for precautionary review.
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


def policy_agent(state: GrievanceState) -> GrievanceState:
    """
    Validate grievance against the official category policy.
    """

    db = SessionLocal()

    try:
        category_code = state.get("category_code")

        description = state.get("description", "").lower()
        title = state.get("title", "").lower()
        grievance_text = title + " " + description

        # Preserve review signals raised by earlier pipeline agents.
        # The policy agent adds its own flags; it must not erase category
        # matcher warnings or an existing human-review decision.
        policy_flags = list(state.get("policy_flags", []))
        requires_human_review = bool(state.get("requires_human_review", False))
        existing_reason = str(state.get("human_review_reason", "")).strip()
        human_review_reasons = [existing_reason] if existing_reason else []

        # Fetch official category policy.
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
            state["recommended_department_id"] = (
                category.responsible_department_id
            )

            state["is_sensitive"] = bool(category.sensitive)
            state["identity_hiding"] = bool(category.identity_hiding)
            state["auto_resolution_allowed"] = bool(
                category.auto_resolution_allowed
            )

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
                # This controls whether an AI may resolve the grievance itself.
                # It does not prevent safe classification or routing to a human
                # department officer, so it must not trigger intake review.
                policy_flags.append("AUTO_RESOLUTION_DISABLED")

        # Additional precautionary content check.
        matched_keywords = [
            keyword for keyword in SENSITIVE_KEYWORDS
            if keyword in grievance_text
        ]

        if matched_keywords:
            state["is_sensitive"] = True
            state["identity_hiding"] = True
            state["auto_resolution_allowed"] = False

            policy_flags.append("SENSITIVE_CONTENT_DETECTED")
            requires_human_review = True

            human_review_reasons.append(
                "Potentially sensitive content detected. Human verification required."
            )

        # Final policy results.
        state["policy_flags"] = list(dict.fromkeys(policy_flags))
        state["requires_human_review"] = requires_human_review
        state["human_review_reason"] = " ".join(
            human_review_reasons
        )

        state["audit_actions"] = state.get("audit_actions", [])

        state["audit_actions"].append({
            "agent": "Policy Agent",
            "action": "Policy validation completed",
            "category_code": category_code,
            "policy_flags": state["policy_flags"],
            "human_review_required": requires_human_review
        })

    except Exception as e:
        state.setdefault("errors", []).append(
            f"Policy Agent error: {str(e)}"
        )

        # Fail safely if policy validation fails.
        state["requires_human_review"] = True
        state["is_sensitive"] = True
        state["identity_hiding"] = True
        state["auto_resolution_allowed"] = False

    finally:
        db.close()

    return state
