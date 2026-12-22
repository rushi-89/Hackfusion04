import unittest
from types import SimpleNamespace
from unittest.mock import patch

from fastapi import HTTPException

from app.models.grievance import Grievance
from app.models.grievance_category import GrievanceCategory
from app.models.role_profiles import DepartmentAdmin, SystemAdmin
from app.models.workflow import Notification
from app.routes import grievance_routes


class FakeQuery:
    def __init__(self, model, category=None, admins=None):
        self.model = model
        self.category = category
        self.admins = admins or []

    def filter(self, *_args, **_kwargs):
        return self

    def first(self):
        if self.model is GrievanceCategory:
            return self.category
        return None

    def all(self):
        if self.model is SystemAdmin.user_id:
            return [(user_id,) for user_id in self.admins.get("system", [])]
        if self.model is DepartmentAdmin.user_id:
            return [(user_id,) for user_id in self.admins.get("department", [])]
        return []


class FakeDB:
    def __init__(self, category, admins=None):
        self.category = category
        self.admins = admins or {"system": [900], "department": [200, 201]}
        self.added = []
        self.committed = False
        self.rolled_back = False
        self.next_id = 123

    def query(self, model):
        return FakeQuery(model, self.category, self.admins)

    def add(self, item):
        self.added.append(item)

    def flush(self):
        for item in self.added:
            if isinstance(item, Grievance) and item.id is None:
                item.id = self.next_id

    def commit(self):
        self.committed = True

    def refresh(self, _item):
        pass

    def rollback(self):
        self.rolled_back = True


class GrievanceSubmissionRouteTests(unittest.TestCase):
    def setUp(self):
        self.category = SimpleNamespace(
            category_code="C003",
            category="Water Supply",
            subcategory="Pipeline leakage",
            responsible_department_id=2,
            default_priority="medium",
            sensitive=False,
            identity_hiding=False,
            auto_resolution_allowed=True,
            sla_days=3,
        )
        self.citizen = SimpleNamespace(id=10, role="citizen")
        self.data = SimpleNamespace(
            title="Water pipeline leakage",
            description="A public water pipe is leaking near our street.",
            location="Shivaji Nagar",
            category_code=None,
            urgency=None,
        )

    def submit(self, state, *, manual=False, retrieval_status="completed"):
        db = FakeDB(self.category)
        data = SimpleNamespace(**vars(self.data))
        if manual:
            data.category_code = "C003"

        def pipeline(_state):
            return dict(state)

        def retrieve(current_state, db=None):
            current_state["historical_retrieval_status"] = retrieval_status
            current_state["similar_grievances"] = []
            current_state["historical_evidence_summary"] = "Evidence only."
            return current_state

        with (
            patch.object(grievance_routes, "grievance_pipeline", side_effect=pipeline),
            patch.object(grievance_routes, "historical_retriever", side_effect=retrieve),
            patch.object(grievance_routes, "policy_agent", side_effect=lambda current: dict(state)),
        ):
            result = grievance_routes.create_grievance(data, db, self.citizen)
        return result, db

    def test_normal_ai_grievance_routes_to_department_admin(self):
        state = {
            "category_code": "C003",
            "category_match_status": "matched",
            "confidence": 0.91,
            "is_sensitive": False,
            "identity_hiding": False,
            "auto_resolution_allowed": True,
            "requires_human_review": False,
            "policy_decision": "ELIGIBLE_FOR_AUTOMATED_PROCESSING",
        }
        result, db = self.submit(state)

        self.assertEqual(result.status, "submitted")
        self.assertEqual(result.department_id, 2)
        self.assertFalse(result.requires_human_review)
        notices = [item for item in db.added if isinstance(item, Notification)]
        self.assertEqual([item.user_id for item in notices], [200, 201])
        self.assertTrue(db.committed)

    def test_sensitive_ai_grievance_goes_to_system_admin_without_department(self):
        state = {
            "category_code": "C003",
            "category_match_status": "matched",
            "confidence": 0.99,
            "is_sensitive": True,
            "identity_hiding": True,
            "auto_resolution_allowed": False,
            "requires_human_review": True,
            "policy_decision": "HUMAN_REVIEW",
        }
        result, db = self.submit(state)

        self.assertEqual(result.status, "pending_review")
        self.assertIsNone(result.department_id)
        self.assertTrue(result.requires_human_review)
        notices = [item for item in db.added if isinstance(item, Notification)]
        self.assertEqual([item.user_id for item in notices], [900])
        self.assertEqual(notices[0].type, "review")

    def test_low_confidence_ai_result_goes_to_system_admin(self):
        state = {
            "category_code": "C003",
            "category_match_status": "matched",
            "confidence": 0.42,
            "is_sensitive": False,
            "identity_hiding": False,
            "auto_resolution_allowed": False,
            "requires_human_review": True,
            "policy_decision": "HUMAN_REVIEW",
        }
        result, db = self.submit(state)

        self.assertEqual(result.status, "pending_review")
        self.assertIsNone(result.department_id)
        notices = [item for item in db.added if isinstance(item, Notification)]
        self.assertEqual([item.user_id for item in notices], [900])

    def test_historical_retrieval_unavailable_does_not_block_normal_submission(self):
        state = {
            "category_code": "C003",
            "category_match_status": "matched",
            "confidence": 0.91,
            "is_sensitive": False,
            "identity_hiding": False,
            "auto_resolution_allowed": True,
            "requires_human_review": False,
            "policy_decision": "ELIGIBLE_FOR_AUTOMATED_PROCESSING",
            "historical_retrieval_status": "unavailable",
        }
        result, _db = self.submit(state, retrieval_status="unavailable")

        self.assertEqual(result.status, "submitted")
        self.assertEqual(result.department_id, 2)
        self.assertFalse(result.requires_human_review)

    def test_manual_category_is_validated_and_policy_checked_before_routing(self):
        state = {
            "category_code": "C003",
            "category_match_status": "matched",
            "confidence": 1.0,
            "is_sensitive": False,
            "identity_hiding": False,
            "auto_resolution_allowed": True,
            "requires_human_review": False,
            "policy_decision": "ELIGIBLE_FOR_AUTOMATED_PROCESSING",
        }
        db = FakeDB(self.category)
        data = SimpleNamespace(**vars(self.data))
        data.category_code = "C003"

        with (
            patch.object(grievance_routes, "historical_retriever") as retrieval,
            patch.object(grievance_routes, "policy_agent", side_effect=lambda current: dict(state)) as policy,
            patch.object(grievance_routes, "grievance_pipeline") as pipeline,
        ):
            result = grievance_routes.create_grievance(data, db, self.citizen)

        retrieval.assert_called_once()
        policy.assert_called_once()
        pipeline.assert_not_called()
        self.assertEqual(result.status, "submitted")
        self.assertEqual(result.department_id, 2)

    def test_invalid_manual_category_is_rejected(self):
        db = FakeDB(category=None)
        data = SimpleNamespace(**vars(self.data))
        data.category_code = "INVALID"

        with self.assertRaises(HTTPException) as raised:
            grievance_routes.create_grievance(data, db, self.citizen)

        self.assertEqual(raised.exception.status_code, 422)
        self.assertFalse(db.committed)


if __name__ == "__main__":
    unittest.main()
