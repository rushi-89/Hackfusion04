import unittest
from types import SimpleNamespace
from unittest.mock import patch

from app.ai.nodes.policy import policy_agent
from app.models.policy_version import PolicyVersion, PolicyVersionCategory
from app.routes.workflow_routes import _matches_image_signature


class FakeQuery:
    def __init__(self, row):
        self.row = row

    def filter(self, *_args, **_kwargs):
        return self

    def first(self):
        return self.row


class FakeSession:
    def __init__(self, category):
        self.category = category
        self.active_policy = SimpleNamespace(id=1, version_code="POLICY-V1", status="active")
        self.closed = False

    def query(self, model):
        if model is PolicyVersion:
            return FakeQuery(self.active_policy)
        if model is PolicyVersionCategory:
            return FakeQuery(self.category)
        return FakeQuery(None)

    def close(self):
        self.closed = True


class ManualWorkflowPolicyTests(unittest.TestCase):
    def make_category(self, **overrides):
        values = {
            "category_code": "C003",
            "category": "Water Supply",
            "subcategory": "Pipeline leakage",
            "responsible_department_id": 2,
            "sensitive": False,
            "identity_hiding": False,
            "auto_resolution_allowed": True,
            "sla_days": 3,
            "policy_note": "Standard civic grievance handling.",
        }
        values.update(overrides)
        return SimpleNamespace(**values)

    def test_normal_civic_grievance_does_not_require_sensitive_review(self):
        session = FakeSession(self.make_category())
        state = {
            "category_code": "C003",
            "title": "Water pipeline leakage",
            "description": "A public water pipe is leaking onto the street.",
        }
        with patch("app.ai.nodes.policy.SessionLocal", return_value=session):
            result = policy_agent(state)

        self.assertFalse(result["requires_human_review"])
        self.assertFalse(result["is_sensitive"])
        self.assertTrue(result["auto_resolution_allowed"])
        self.assertEqual(result["recommended_department_id"], 2)
        self.assertTrue(session.closed)

    def test_suspected_water_contamination_requires_human_review(self):
        session = FakeSession(self.make_category(
            category_code="C005",
            category="Water Supply",
            subcategory="Water quality concern",
        ))
        state = {
            "category_code": "C005",
            "title": "Suspected drinking water contamination",
            "description": (
                "The water is yellowish and has an unusual smell. "
                "Residents suspect sewage mixing near a damaged pipeline."
            ),
        }
        with patch("app.ai.nodes.policy.SessionLocal", return_value=session):
            result = policy_agent(state)

        self.assertTrue(result["requires_human_review"])
        self.assertFalse(result["auto_resolution_allowed"])
        self.assertIn("PUBLIC_SAFETY_RISK", result["policy_flags"])
        self.assertTrue(session.closed)

    def test_multi_department_complaint_requires_human_review(self):
        session = FakeSession(self.make_category())
        state = {
            "category_code": "C003",
            "title": "Water pipeline leak and road collapse",
            "description": (
                "A water pipeline is leaking beside a drainage line. "
                "Road excavation has caused the road to collapse."
            ),
            "is_multi_department": True,
            "multi_department_detection_status": "completed",
        }
        with patch("app.ai.nodes.policy.SessionLocal", return_value=session):
            result = policy_agent(state)

        self.assertTrue(result["requires_human_review"])
        self.assertFalse(result["auto_resolution_allowed"])
        self.assertIn("MULTI_DEPARTMENT_ISSUE", result["policy_flags"])
        self.assertTrue(session.closed)


    def test_identity_hiding_category_requires_human_review(self):
        session = FakeSession(self.make_category(
            identity_hiding=True,
            auto_resolution_allowed=True,
        ))
        state = {
            "category_code": "C003",
            "title": "Confidential civic complaint",
            "description": "Please protect my identity.",
            "confidence": 0.99,
        }
        with patch("app.ai.nodes.policy.SessionLocal", return_value=session):
            result = policy_agent(state)

        self.assertTrue(result["identity_hiding"])
        self.assertTrue(result["requires_human_review"])
        self.assertFalse(result["auto_resolution_allowed"])
        self.assertEqual(result["policy_decision"], "HUMAN_REVIEW")
        self.assertTrue(session.closed)

    def test_low_confidence_never_allows_automatic_processing(self):
        session = FakeSession(self.make_category())
        state = {
            "category_code": "C003",
            "title": "Water issue",
            "description": "Unclear water complaint.",
            "confidence": 0.54,
        }
        with patch("app.ai.nodes.policy.SessionLocal", return_value=session):
            result = policy_agent(state)

        self.assertTrue(result["requires_human_review"])
        self.assertFalse(result["auto_resolution_allowed"])
        self.assertIn("LOW_OR_INVALID_CONFIDENCE", result["policy_flags"])
        self.assertEqual(result["policy_decision"], "HUMAN_REVIEW")
        self.assertTrue(session.closed)

    def test_sensitive_flag_overrides_high_confidence_and_upstream_allow(self):
        session = FakeSession(self.make_category(
            sensitive=True,
            identity_hiding=False,
            auto_resolution_allowed=True,
        ))
        state = {
            "category_code": "C003",
            "title": "Sensitive complaint",
            "description": "Private complaint details.",
            "confidence": 0.99,
            "auto_resolution_allowed": True,
        }
        with patch("app.ai.nodes.policy.SessionLocal", return_value=session):
            result = policy_agent(state)

        self.assertTrue(result["is_sensitive"])
        self.assertTrue(result["requires_human_review"])
        self.assertFalse(result["auto_resolution_allowed"])
        self.assertEqual(result["policy_decision"], "HUMAN_REVIEW")
        self.assertTrue(session.closed)

    def test_valid_proof_photo_signatures_are_accepted(self):
        self.assertTrue(_matches_image_signature("image/jpeg", b"\xff\xd8\xffpayload"))
        self.assertTrue(_matches_image_signature("image/png", b"\x89PNG\r\n\x1a\npayload"))
        self.assertTrue(_matches_image_signature("image/webp", b"RIFF1234WEBPpayload"))

    def test_mismatched_photo_content_is_rejected(self):
        self.assertFalse(_matches_image_signature("image/jpeg", b"not really a jpeg"))
        self.assertFalse(_matches_image_signature("image/png", b"\xff\xd8\xfffake png"))

    def test_sensitive_category_still_requires_human_review(self):
        session = FakeSession(self.make_category(
            category_code="C010",
            sensitive=True,
            identity_hiding=True,
            auto_resolution_allowed=False,
        ))
        state = {
            "category_code": "C010",
            "title": "Exposed electrical wire",
            "description": "A live wire is exposed in a public area.",
        }
        with patch("app.ai.nodes.policy.SessionLocal", return_value=session):
            result = policy_agent(state)

        self.assertTrue(result["requires_human_review"])
        self.assertTrue(result["is_sensitive"])
        self.assertTrue(result["identity_hiding"])
        self.assertFalse(result["auto_resolution_allowed"])
        self.assertIn("SENSITIVE_CATEGORY", result["policy_flags"])
        self.assertTrue(session.closed)


if __name__ == "__main__":
    unittest.main()
