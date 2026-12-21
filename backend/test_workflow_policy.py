import unittest
from types import SimpleNamespace
from unittest.mock import patch

from app.ai.nodes.policy import policy_agent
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
        self.closed = False

    def query(self, _model):
        return FakeQuery(self.category)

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
