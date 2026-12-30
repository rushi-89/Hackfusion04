from app.ai.state import GrievanceState
from app.database import SessionLocal
from app.models.policy_version import PolicyVersion, PolicyVersionCategory
from app.security.untrusted_input import apply_security_policy


# These terms identify complaints that need additional human scrutiny.
SENSITIVE_KEYWORDS = [
    "harassment",
    "sexual abuse",
    "child abuse",
    "child kidnapping",
    "kidnapping",
    "child abduction",
    "abduction",
    "ransom",
    "ransom demand",
    "missing child",
    "missing minor",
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

def policy_agent(state: GrievanceState) -> GrievanceState:
    """Validate official category policy and flag reported safety/coordination risks."""
    db = SessionLocal()

    try:
        category_code = state.get("category_code")
        description = str(state.get("description", "")).lower()
        title = str(state.get("title", "")).lower()
        grievance_text = title + " " + description

        policy_flags = []
        requires_human_review = False
        human_review_reasons = []

        active_policy = db.query(PolicyVersion).filter(
            PolicyVersion.status == "active"
        ).first()
        category = None
        intake_policy_version_id = state.get("policy_version_id")
        policy_changed_during_intake = (
            active_policy is not None
            and intake_policy_version_id is not None
            and intake_policy_version_id != active_policy.id
        )
        if active_policy and category_code and not policy_changed_during_intake:
            category = db.query(PolicyVersionCategory).filter(
                PolicyVersionCategory.policy_version_id == active_policy.id,
                PolicyVersionCategory.category_code == category_code,
            ).first()

        if policy_changed_during_intake:
            policy_flags.append("POLICY_CHANGED_DURING_INTAKE")
            requires_human_review = True
            human_review_reasons.append(
                "The active policy changed after intake classification; the grievance must be "
                "reclassified against the current policy before submission."
            )
            state["auto_resolution_allowed"] = False
        elif not active_policy:
            policy_flags.append("ACTIVE_POLICY_UNAVAILABLE")
            requires_human_review = True
            human_review_reasons.append(
                "No active policy version is available; policy verification failed closed."
            )
            state["is_sensitive"] = True
            state["identity_hiding"] = True
            state["auto_resolution_allowed"] = False
        elif not category:
            policy_flags.append("CATEGORY_NOT_VERIFIED")
            requires_human_review = True
            human_review_reasons.append(
                "Category is missing or not found in the official category master."
            )
            state["is_sensitive"] = True
            state["identity_hiding"] = True
            state["auto_resolution_allowed"] = False
        else:
            state["policy_version_id"] = active_policy.id
            state["policy_version"] = active_policy.version_code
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
                requires_human_review = True
                human_review_reasons.append(
                    "The official category requires identity protection and human review."
                )

            if not category.auto_resolution_allowed:
                policy_flags.append("AUTO_RESOLUTION_DISABLED")
                requires_human_review = True
                human_review_reasons.append(
                    "The official category master does not permit automatic resolution."
                )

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

        if state.get("multi_department_detection_status") == "unavailable":
            policy_flags.append("MULTI_DEPARTMENT_DETECTION_UNAVAILABLE")
            requires_human_review = True
            state["auto_resolution_allowed"] = False
            human_review_reasons.append(
                "The multi-department impact detector could not verify all affected services; "
                "human review is required before routing."
            )
        elif state.get("is_multi_department") is True:
            policy_flags.append("MULTI_DEPARTMENT_ISSUE")
            requires_human_review = True
            state["auto_resolution_allowed"] = False
            human_review_reasons.append(
                "Evidence-backed analysis identified multiple affected civic departments; "
                "human coordination is required."
            )

        confidence = state.get("confidence")
        if confidence is not None:
            try:
                confidence = float(confidence)
            except (TypeError, ValueError):
                confidence = -1.0
            if not 0.0 <= confidence <= 1.0 or confidence < 0.55:
                policy_flags.append("LOW_OR_INVALID_CONFIDENCE")
                requires_human_review = True
                state["auto_resolution_allowed"] = False
                human_review_reasons.append(
                    "Classification confidence is below the 0.55 automatic decision threshold."
                )

        # Final fail-closed invariant: no sensitive or identity-protected case
        # can enter an automatic resolution path, regardless of upstream output.
        if state.get("is_sensitive") or state.get("identity_hiding"):
            state["auto_resolution_allowed"] = False
            requires_human_review = True

        if requires_human_review:
            state["auto_resolution_allowed"] = False

        state["policy_flags"] = sorted(set(policy_flags))
        state["requires_human_review"] = requires_human_review
        state["human_review_reason"] = " ".join(human_review_reasons)
        state["policy_decision"] = (
            "HUMAN_REVIEW" if requires_human_review
            else "ELIGIBLE_FOR_AUTOMATED_PROCESSING"
        )
        if active_policy and not policy_changed_during_intake:
            state["policy_version_id"] = active_policy.id
            state["policy_version"] = active_policy.version_code
        state["audit_actions"] = state.get("audit_actions", [])
        state["audit_actions"].append({
            "agent": "Policy Guard",
            "action": "Final policy decision enforced",
            "decision": state["policy_decision"],
            "confidence": confidence,
            "sensitive": bool(state.get("is_sensitive")),
            "identity_hiding": bool(state.get("identity_hiding")),
            "auto_resolution_allowed": bool(state.get("auto_resolution_allowed")),
            "policy_version": state.get("policy_version"),
            "historical_evidence_count": len(state.get("similar_grievances", [])),
            "historical_evidence_summary": state.get("historical_evidence_summary", ""),
            "historical_evidence_authority": "supporting_evidence_only",
        })

    except Exception as e:
        state.setdefault("errors", []).append(f"Policy Agent error: {str(e)}")
        state["requires_human_review"] = True
        state["is_sensitive"] = True
        state["identity_hiding"] = True
        state["auto_resolution_allowed"] = False

    finally:
        db.close()

    # Security holds are applied after policy evaluation so no policy branch,
    # including an exception path, can clear a current-input security decision.
    apply_security_policy(state)

    return state
