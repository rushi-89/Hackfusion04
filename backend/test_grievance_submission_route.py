import unittest
from contextlib import nullcontext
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

    def outerjoin(self, *_args, **_kwargs):
        # The incident-clustering service uses an outer join to find recent
        # grievances that have not yet been linked to an incident.
        return self

    def order_by(self, *_args, **_kwargs):
        return self

    def with_for_update(self, *_args, **_kwargs):
        return self

    def limit(self, *_args, **_kwargs):
        return self

    def first(self):
        if self.model is GrievanceCategory:
            return self.category
        if self.model is grievance_routes.PolicyVersion:
            return SimpleNamespace(id=77, version_code="POLICY-TEST", status="active")
        if self.model is grievance_routes.PolicyVersionCategory:
            if self.category is None:
                return None
            return SimpleNamespace(
                category_code=self.category.category_code,
                category=self.category.category,
                subcategory=self.category.subcategory,
                sla_days=self.category.sla_days,
                default_priority=self.category.default_priority,
                responsible_department_id=self.category.responsible_department_id,
                sensitive=self.category.sensitive,
                identity_hiding=self.category.identity_hiding,
                auto_resolution_allowed=self.category.auto_resolution_allowed,
            )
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

    def begin_nested(self):
        return nullcontext()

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
            latitude=None,
            longitude=None,
            category_code=None,
            urgency=None,
            custom_form_data={},
        )

    def submit(self, state, *, manual=False, retrieval_status="completed"):
        db = FakeDB(self.category)
        data = SimpleNamespace(**vars(self.data))
        if manual:
            data.category_code = "C003"

        def pipeline(_state):
            result = dict(state)
            # The production AI pipeline returns the active policy snapshot
            # alongside its category decision.
            result.setdefault("policy_version_id", 77)
            result.setdefault("policy_version", "POLICY-TEST")
            return result

        def retrieve(current_state, db=None):
            current_state["historical_retrieval_status"] = retrieval_status
            current_state["similar_grievances"] = []
            current_state["historical_evidence_summary"] = "Evidence only."
            return current_state

        def relevance(current_state, db=None):
            current_state.update({
                "is_civic_grievance": True,
                "civic_relevance_status": "in_scope",
                "civic_relevance_reason": "A public service is affected.",
                "civic_matched_domain": "Water Supply — Pipeline leakage",
                "civic_relevance_provider": "gemini",
            })
            return current_state

        with (
            patch.object(grievance_routes, "civic_relevance_gate", side_effect=relevance),
            patch.object(grievance_routes, "grievance_pipeline", side_effect=pipeline),
            patch.object(grievance_routes, "historical_retriever", side_effect=retrieve),
            patch.object(grievance_routes, "policy_agent", side_effect=lambda current: {**current, **state}),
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
        self.assertEqual([item.user_id for item in notices], [200, 201, 10])
        self.assertEqual(notices[-1].type, "status")
        self.assertIn("grievance #123 has been recorded", notices[-1].message.lower())
        self.assertEqual(result.incident_clustering["status"], "created")
        self.assertTrue(db.committed)
        self.assertIn('incident_clustering', result.ai_review_data)
        self.assertEqual(result.ai_review_data['incident_clustering']['status'], 'created')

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
        self.assertEqual([item.user_id for item in notices], [900, 10])
        self.assertEqual(notices[0].type, "review")
        self.assertEqual(notices[1].type, "status")
        self.assertIn("waiting for system admin review", notices[1].message.lower())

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
        self.assertEqual([item.user_id for item in notices], [900, 10])
        self.assertEqual(notices[1].type, "status")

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

        def relevance(current_state, db=None):
            current_state.update({
                "is_civic_grievance": True,
                "civic_relevance_status": "in_scope",
                "civic_relevance_reason": "A public service is affected.",
                "civic_matched_domain": "Water Supply — Pipeline leakage",
            })
            return current_state

        with (
            patch.object(grievance_routes, "civic_relevance_gate", side_effect=relevance),
            patch.object(grievance_routes, "historical_retriever") as retrieval,
            patch.object(grievance_routes, "policy_agent", side_effect=lambda current: {**current, **state, "policy_version_id": 77, "policy_version": "POLICY-TEST"}) as policy,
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

        with (
            patch.object(
                grievance_routes,
                "civic_relevance_gate",
                side_effect=lambda current, db=None: {
                    **current,
                    "is_civic_grievance": True,
                    "civic_relevance_status": "in_scope",
                    "civic_relevance_reason": "A public service is affected.",
                    "civic_matched_domain": "Water Supply — Pipeline leakage",
                },
            ),
            self.assertRaises(HTTPException) as raised,
        ):
            grievance_routes.create_grievance(data, db, self.citizen)

        self.assertEqual(raised.exception.status_code, 422)
        self.assertFalse(db.committed)

    def test_out_of_scope_is_rejected_even_with_a_manual_category(self):
        db = FakeDB(self.category)
        data = SimpleNamespace(**vars(self.data))
        data.title = "My mobile is not charging"
        data.description = "My personal mobile phone is not charging."
        data.category_code = "C003"

        def out_of_scope(current_state, db=None):
            current_state.update({
                "is_civic_grievance": False,
                "civic_relevance_status": "out_of_scope",
                "civic_relevance_reason": "This is a personal device problem.",
                "civic_matched_domain": "none",
            })
            return current_state

        with patch.object(grievance_routes, "civic_relevance_gate", side_effect=out_of_scope):
            with self.assertRaises(HTTPException) as raised:
                grievance_routes.create_grievance(data, db, self.citizen)

        self.assertEqual(raised.exception.status_code, 422)
        self.assertIn("not a public-service grievance", raised.exception.detail)
        self.assertEqual(db.added, [])
        self.assertFalse(db.committed)

    def test_uncertain_relevance_is_not_saved_to_human_review(self):
        db = FakeDB(self.category)

        def uncertain(current_state, db=None):
            current_state.update({
                "is_civic_grievance": False,
                "civic_relevance_status": "uncertain",
                "civic_relevance_reason": "The affected service is not identified.",
                "civic_matched_domain": "none",
            })
            return current_state

        with patch.object(grievance_routes, "civic_relevance_gate", side_effect=uncertain):
            with self.assertRaises(HTTPException) as raised:
                grievance_routes.create_grievance(self.data, db, self.citizen)

        self.assertEqual(raised.exception.status_code, 422)
        self.assertIn("which public service", raised.exception.detail)
        self.assertEqual(db.added, [])

    def test_natural_draft_stops_before_extraction_for_out_of_scope_issue(self):
        db = FakeDB(self.category)

        def out_of_scope(current_state, db=None):
            current_state.update({
                "is_civic_grievance": False,
                "civic_relevance_status": "out_of_scope",
                "civic_relevance_reason": "This is a personal phone problem.",
                "civic_matched_domain": "none",
            })
            return current_state

        data = SimpleNamespace(complaint="My mobile phone is not charging.")
        with (
            patch.object(grievance_routes, "civic_relevance_gate", side_effect=out_of_scope),
            patch.object(grievance_routes, "historical_retriever") as retrieval,
            patch.object(grievance_routes, "intake_agent") as intake,
        ):
            result = grievance_routes.create_natural_intake_draft(data, db, self.citizen)

        self.assertEqual(result["relevance_status"], "out_of_scope")
        self.assertFalse(result["can_submit"])
        self.assertIsNone(result["category_code"])
        retrieval.assert_not_called()
        intake.assert_not_called()


if __name__ == "__main__":
    unittest.main()
