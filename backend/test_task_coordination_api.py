"""Database-backed API tests for departmental task coordination.

These tests use a fresh in-memory SQLite database and the production FastAPI
router. They never connect to the configured development or production DB.
"""

import unittest
from datetime import datetime, timedelta, timezone
from types import SimpleNamespace

from fastapi import FastAPI
from fastapi.testclient import TestClient
from pgvector.sqlalchemy import Vector
from sqlalchemy import create_engine, event
from sqlalchemy.ext.compiler import compiles
from sqlalchemy.orm import sessionmaker
from sqlalchemy.pool import StaticPool

from app.database import Base, get_db
from app.dependencies import get_current_user
from app.models.audit_log import AuditLog
from app.models.department import Department
from app.models.grievance import Grievance
from app.models.role_profiles import DepartmentAdmin, Officer
from app.models.task_coordination import (
    GrievanceTask,
    TaskDependency,
    TaskEscalation,
    TaskTransferHistory,
)
from app.models.user import User
from app.models.workflow import Notification, Resolution
from app.models.policy_version import PolicyVersion, PolicyVersionCategory, PolicyFormField
from app.routes.task_coordination_routes import router as task_coordination_router


# Grievance.incident_embedding is PostgreSQL pgvector data. The coordination
# routes do not read or write embeddings, so BLOB is an adequate SQLite test
# representation while keeping the rest of the model schema real.
@compiles(Vector, "sqlite")
def _compile_vector_for_sqlite(_type, _compiler, **_kw):
    return "BLOB"


TEST_TABLES = [
    Department.__table__,
    User.__table__,
    Grievance.__table__,
    DepartmentAdmin.__table__,
    Officer.__table__,
    GrievanceTask.__table__,
    TaskDependency.__table__,
    TaskTransferHistory.__table__,
    TaskEscalation.__table__,
    Notification.__table__,
    AuditLog.__table__,
    Resolution.__table__,
    PolicyVersion.__table__,
    PolicyVersionCategory.__table__,
    PolicyFormField.__table__,
]


class DepartmentTaskApiIntegrationTests(unittest.TestCase):
    def setUp(self):
        self.engine = create_engine(
            "sqlite://",
            connect_args={"check_same_thread": False},
            poolclass=StaticPool,
        )

        @event.listens_for(self.engine, "connect")
        def _enable_sqlite_foreign_keys(connection, _record):
            cursor = connection.cursor()
            cursor.execute("PRAGMA foreign_keys=ON")
            cursor.close()

        Base.metadata.create_all(bind=self.engine, tables=TEST_TABLES)
        self.SessionLocal = sessionmaker(
            bind=self.engine,
            autoflush=False,
            autocommit=False,
            expire_on_commit=False,
        )

        self._seed_database()

        self.current_user = self.actors["system_admin"]
        self.api = FastAPI()
        self.api.include_router(task_coordination_router)

        def override_get_db():
            db = self.SessionLocal()
            try:
                yield db
            finally:
                db.close()

        def override_get_current_user():
            return self.current_user

        self.api.dependency_overrides[get_db] = override_get_db
        self.api.dependency_overrides[get_current_user] = override_get_current_user
        self.client = TestClient(self.api)

    def tearDown(self):
        self.client.close()
        self.api.dependency_overrides.clear()
        Base.metadata.drop_all(bind=self.engine, tables=TEST_TABLES)
        self.engine.dispose()

    def _seed_database(self):
        db = self.SessionLocal()

        water = Department(
            department_code="WATER_TEST",
            name="Water Supply Test Department",
            is_active=True,
        )
        roads = Department(
            department_code="ROADS_TEST",
            name="Roads Test Department",
            is_active=True,
        )
        db.add_all([water, roads])
        db.flush()

        citizen = User(
            full_name="Test Citizen",
            email="citizen-coordination@example.test",
            role="citizen",
            is_active=True,
        )
        system_admin = User(
            full_name="Test System Admin",
            email="system-admin-coordination@example.test",
            role="system_admin",
            is_active=True,
        )
        water_admin = User(
            full_name="Water Department Admin",
            email="water-admin-coordination@example.test",
            role="department_admin",
            is_active=True,
        )
        roads_admin = User(
            full_name="Roads Department Admin",
            email="roads-admin-coordination@example.test",
            role="department_admin",
            is_active=True,
        )
        water_officer = User(
            full_name="Water Officer",
            email="water-officer-coordination@example.test",
            role="officer",
            is_active=True,
        )
        roads_officer = User(
            full_name="Roads Officer",
            email="roads-officer-coordination@example.test",
            role="officer",
            is_active=True,
        )
        db.add_all([
            citizen,
            system_admin,
            water_admin,
            roads_admin,
            water_officer,
            roads_officer,
        ])
        db.flush()

        db.add_all([
            DepartmentAdmin(user_id=water_admin.id, department_id=water.id),
            DepartmentAdmin(user_id=roads_admin.id, department_id=roads.id),
            Officer(
                user_id=water_officer.id,
                department_id=water.id,
                availability_status="available",
                activation_pending=False,
            ),
            Officer(
                user_id=roads_officer.id,
                department_id=roads.id,
                availability_status="available",
                activation_pending=False,
            ),
        ])

        grievance = Grievance(
            citizen_id=citizen.id,
            title="Water leak affecting the road",
            description="A leaking water pipe is damaging the nearby road.",
            status="submitted",
            priority="high",
            department_id=water.id,
            requires_human_review=False,
            identity_hiding=False,
            ai_review_data={
                "multi_department_detection_status": "completed",
                "multi_department_impacts": [
                    {
                        "department_code": "WATER_TEST",
                        "department_name": "Water Supply Test Department",
                        "service": "Water supply",
                        "evidence": "leaking water pipe",
                        "work_summary": "Inspect and repair the water pipe.",
                        "confidence": 0.94,
                        "source": "ai_evidence_review",
                    },
                    {
                        "department_code": "ROADS_TEST",
                        "department_name": "Roads Test Department",
                        "service": "Road infrastructure",
                        "evidence": "damaging the nearby road",
                        "work_summary": "Inspect and restore the damaged road.",
                        "confidence": 0.89,
                        "source": "ai_evidence_review",
                    },
                ],
                "multi_department_suggested_dependencies": [
                    {
                        "task_department_code": "ROADS_TEST",
                        "depends_on_department_code": "WATER_TEST",
                        "reason": "Road restoration should begin after the leak is repaired.",
                        "confidence": 0.82,
                    },
                ],
            },
        )
        db.add(grievance)
        db.commit()

        self.water_department_id = water.id
        self.roads_department_id = roads.id
        self.grievance_id = grievance.id
        self.water_officer_id = water_officer.id
        self.roads_officer_id = roads_officer.id

        self.actors = {
            "system_admin": SimpleNamespace(
                id=system_admin.id,
                role="system_admin",
                full_name=system_admin.full_name,
            ),
            "water_admin": SimpleNamespace(
                id=water_admin.id,
                role="department_admin",
                full_name=water_admin.full_name,
            ),
            "roads_admin": SimpleNamespace(
                id=roads_admin.id,
                role="department_admin",
                full_name=roads_admin.full_name,
            ),
            "water_officer": SimpleNamespace(
                id=water_officer.id,
                role="officer",
                full_name=water_officer.full_name,
            ),
            "roads_officer": SimpleNamespace(
                id=roads_officer.id,
                role="officer",
                full_name=roads_officer.full_name,
            ),
            "citizen": SimpleNamespace(
                id=citizen.id,
                role="citizen",
                full_name=citizen.full_name,
            ),
        }
        db.close()

    def _act_as(self, actor_name):
        self.current_user = self.actors[actor_name]

    def _create_task(
        self,
        *,
        department_id,
        title,
        officer_id=None,
        dependency_task_ids=None,
    ):
        deadline = datetime.now(timezone.utc) + timedelta(days=2)
        response = self.client.post(
            f"/api/coordination/grievances/{self.grievance_id}/tasks",
            json={
                "title": title,
                "description": "Complete the assigned public-service work.",
                "department_id": department_id,
                "deadline": deadline.isoformat(),
                "priority": "high",
                "required_for_closure": True,
                "assigned_officer_id": officer_id,
                "dependency_task_ids": dependency_task_ids or [],
            },
        )
        self.assertEqual(response.status_code, 201, response.text)
        return response.json()

    def test_system_admin_can_review_only_evidence_backed_multi_department_recommendations(self):
        response = self.client.get("/api/coordination/recommendations")
        self.assertEqual(response.status_code, 200, response.text)
        rows = response.json()
        self.assertEqual(len(rows), 1)

        recommendation = rows[0]
        self.assertEqual(recommendation["grievance_id"], self.grievance_id)
        self.assertTrue(recommendation["can_create_tasks"])
        self.assertEqual(
            {impact["department_code"] for impact in recommendation["impacts"]},
            {"WATER_TEST", "ROADS_TEST"},
        )
        self.assertEqual(
            recommendation["suggested_dependencies"][0]["task_department_code"],
            "ROADS_TEST",
        )
        self.assertTrue(
            recommendation["suggested_dependencies"][0]["requires_human_confirmation"]
        )

    def test_only_system_admin_can_view_cross_department_recommendations(self):
        self._act_as("water_admin")
        department_response = self.client.get("/api/coordination/recommendations")
        self.assertEqual(department_response.status_code, 403)

        self._act_as("citizen")
        citizen_response = self.client.get("/api/coordination/recommendations")
        self.assertEqual(citizen_response.status_code, 403)

    def test_global_task_list_is_scoped_to_each_staff_role(self):
        water_task = self._create_task(
            department_id=self.water_department_id,
            title="Inspect the water connection",
            officer_id=self.water_officer_id,
        )
        self._create_task(
            department_id=self.roads_department_id,
            title="Inspect the damaged road",
            officer_id=self.roads_officer_id,
        )

        self._act_as("water_admin")
        department_rows = self.client.get("/api/coordination/tasks")
        self.assertEqual(department_rows.status_code, 200, department_rows.text)
        self.assertEqual(
            [row["id"] for row in department_rows.json()],
            [water_task["id"]],
        )

        self._act_as("water_officer")
        officer_rows = self.client.get("/api/coordination/tasks")
        self.assertEqual(officer_rows.status_code, 200, officer_rows.text)
        self.assertEqual(
            [row["id"] for row in officer_rows.json()],
            [water_task["id"]],
        )

        self._act_as("citizen")
        citizen_rows = self.client.get("/api/coordination/tasks")
        self.assertEqual(citizen_rows.status_code, 403)

    def test_task_creation_persists_task_audit_and_notification(self):
        task = self._create_task(
            department_id=self.water_department_id,
            title="Repair the leaking water pipe",
        )

        self.assertEqual(task["status"], "ready")
        self.assertEqual(task["grievance_id"], self.grievance_id)

        db = self.SessionLocal()
        try:
            stored = db.query(GrievanceTask).filter(
                GrievanceTask.id == task["id"]
            ).one()
            audit = db.query(AuditLog).filter(
                AuditLog.task_id == task["id"],
                AuditLog.action == "task_created",
            ).one()
            notification = db.query(Notification).filter(
                Notification.task_id == task["id"]
            ).one()
            self.assertEqual(stored.department_id, self.water_department_id)
            self.assertEqual(audit.grievance_id, self.grievance_id)
            self.assertEqual(notification.user_id, self.actors["water_admin"].id)
        finally:
            db.close()

        listed = self.client.get(
            f"/api/coordination/grievances/{self.grievance_id}/tasks"
        )
        self.assertEqual(listed.status_code, 200, listed.text)
        self.assertEqual([item["id"] for item in listed.json()], [task["id"]])

    def test_dependency_blocks_task_until_prerequisite_is_completed(self):
        pipe_task = self._create_task(
            department_id=self.water_department_id,
            title="Repair the burst water pipe",
            officer_id=self.water_officer_id,
        )
        road_task = self._create_task(
            department_id=self.roads_department_id,
            title="Restore the damaged road",
            officer_id=self.roads_officer_id,
            dependency_task_ids=[pipe_task["id"]],
        )
        self.assertEqual(road_task["status"], "blocked")
        self.assertEqual(road_task["dependencies"][0]["task_id"], pipe_task["id"])

        self._act_as("water_officer")
        progress = self.client.post(
            f"/api/coordination/tasks/{pipe_task['id']}/progress",
            json={"note": "Pipe section isolated and repair started."},
        )
        self.assertEqual(progress.status_code, 200, progress.text)
        self.assertEqual(progress.json()["status"], "in_progress")

        completion = self.client.post(
            f"/api/coordination/tasks/{pipe_task['id']}/complete",
            json={"completion_note": "The damaged pipe has been repaired and tested."},
        )
        self.assertEqual(completion.status_code, 200, completion.text)
        self.assertEqual(completion.json()["status"], "awaiting_department")
        self.assertEqual(completion.json()["released_dependent_task_ids"], [])

        # System admin can inspect tasks across departments; the water officer
        # must not be able to read a Roads-owned task.
        self._act_as("system_admin")
        still_blocked = self.client.get(f"/api/coordination/tasks/{road_task['id']}")
        self.assertEqual(still_blocked.json()["status"], "blocked")

        self._act_as("water_admin")
        approval = self.client.post(
            f"/api/coordination/tasks/{pipe_task['id']}/approve",
            json={"review_note": "Repair and pressure test verified."},
        )
        self.assertEqual(approval.status_code, 200, approval.text)
        self.assertEqual(approval.json()["status"], "completed")
        self.assertEqual(
            approval.json()["released_dependent_task_ids"],
            [road_task["id"]],
        )

        db = self.SessionLocal()
        try:
            stored_road_task = db.query(GrievanceTask).filter(
                GrievanceTask.id == road_task["id"]
            ).one()
            self.assertEqual(stored_road_task.status, "ready")
            # Departmental tasks must not create extra parent Resolution rows.
            self.assertEqual(db.query(Resolution).count(), 0)
        finally:
            db.close()

    def test_department_admin_can_request_rework_and_approve_resubmission(self):
        task = self._create_task(
            department_id=self.water_department_id,
            title="Repair the damaged water connection",
            officer_id=self.water_officer_id,
        )

        self._act_as("water_officer")
        progress = self.client.post(
            f"/api/coordination/tasks/{task['id']}/progress",
            json={"note": "Isolated the damaged connection and began repairs."},
        )
        self.assertEqual(progress.status_code, 200, progress.text)
        submitted = self.client.post(
            f"/api/coordination/tasks/{task['id']}/complete",
            json={"completion_note": "The connection was repaired and pressure tested."},
        )
        self.assertEqual(submitted.status_code, 200, submitted.text)
        self.assertEqual(submitted.json()["status"], "awaiting_department")

        self._act_as("system_admin")
        forbidden_approval = self.client.post(
            f"/api/coordination/tasks/{task['id']}/approve",
            json={"review_note": "Not the owning department."},
        )
        self.assertEqual(forbidden_approval.status_code, 403)

        self._act_as("roads_admin")
        wrong_department = self.client.post(
            f"/api/coordination/tasks/{task['id']}/approve",
            json={"review_note": "Not owned by Roads."},
        )
        self.assertEqual(wrong_department.status_code, 404)

        self._act_as("water_admin")
        rework = self.client.post(
            f"/api/coordination/tasks/{task['id']}/request-rework",
            json={"review_note": "Attach a clear post-repair inspection record."},
        )
        self.assertEqual(rework.status_code, 200, rework.text)
        self.assertEqual(rework.json()["status"], "rework_required")
        self.assertEqual(
            rework.json()["department_review_note"],
            "Attach a clear post-repair inspection record.",
        )

        self._act_as("water_officer")
        revised_progress = self.client.post(
            f"/api/coordination/tasks/{task['id']}/progress",
            json={"note": "Added the requested inspection and photo evidence."},
        )
        self.assertEqual(revised_progress.status_code, 200, revised_progress.text)
        self.assertEqual(revised_progress.json()["status"], "in_progress")
        resubmitted = self.client.post(
            f"/api/coordination/tasks/{task['id']}/complete",
            json={"completion_note": "Inspection record attached and repair retested."},
        )
        self.assertEqual(resubmitted.status_code, 200, resubmitted.text)
        self.assertEqual(resubmitted.json()["status"], "awaiting_department")

        self._act_as("water_admin")
        approved = self.client.post(
            f"/api/coordination/tasks/{task['id']}/approve",
            json={"review_note": "Revised inspection evidence verified."},
        )
        self.assertEqual(approved.status_code, 200, approved.text)
        self.assertEqual(approved.json()["status"], "completed")
        self.assertEqual(approved.json()["completed_by_user_id"], self.water_officer_id)
        self.assertEqual(
            approved.json()["department_reviewed_by_user_id"],
            self.actors["water_admin"].id,
        )

        db = self.SessionLocal()
        try:
            events = db.query(AuditLog.action).filter(
                AuditLog.task_id == task["id"]
            ).order_by(AuditLog.id).all()
            actions = [action for (action,) in events]
            self.assertIn("task_completion_submitted", actions)
            self.assertIn("task_rework_requested", actions)
            self.assertIn("task_department_approved", actions)
        finally:
            db.close()

    def test_api_rejects_dependency_that_would_create_a_cycle(self):
        first = self._create_task(
            department_id=self.water_department_id,
            title="Repair the water pipeline",
        )
        second = self._create_task(
            department_id=self.roads_department_id,
            title="Repair the road after the pipe work",
            dependency_task_ids=[first["id"]],
        )

        response = self.client.post(
            f"/api/coordination/tasks/{first['id']}/dependencies",
            json={"depends_on_task_id": second["id"]},
        )
        self.assertEqual(response.status_code, 422, response.text)
        self.assertIn("cycle", response.json()["detail"].lower())

        db = self.SessionLocal()
        try:
            self.assertEqual(db.query(TaskDependency).count(), 1)
        finally:
            db.close()

    def test_return_handoff_creates_escalation_and_senior_decision_unlocks_task(self):
        task = self._create_task(
            department_id=self.water_department_id,
            title="Inspect the damaged public pipeline",
        )

        first_transfer = self.client.post(
            f"/api/coordination/tasks/{task['id']}/transfer",
            json={
                "to_department_id": self.roads_department_id,
                "reason": "Road excavation responsibility needs assessment.",
            },
        )
        self.assertEqual(first_transfer.status_code, 200, first_transfer.text)
        self.assertFalse(first_transfer.json()["handoff_loop_detected"])

        return_transfer = self.client.post(
            f"/api/coordination/tasks/{task['id']}/transfer",
            json={
                "to_department_id": self.water_department_id,
                "reason": "The road team determined the pipe owner must act.",
            },
        )
        self.assertEqual(return_transfer.status_code, 200, return_transfer.text)
        self.assertTrue(return_transfer.json()["handoff_loop_detected"])
        self.assertTrue(return_transfer.json()["is_transfer_locked"])
        escalation_id = return_transfer.json()["escalation_id"]
        self.assertIsNotNone(escalation_id)

        escalations = self.client.get("/api/coordination/escalations")
        self.assertEqual(escalations.status_code, 200, escalations.text)
        self.assertIn(escalation_id, [row["id"] for row in escalations.json()])

        decision = self.client.post(
            f"/api/coordination/escalations/{escalation_id}/decision",
            json={
                "final_department_id": self.roads_department_id,
                "decision_reason": "Roads will own the remaining surface restoration work.",
            },
        )
        self.assertEqual(decision.status_code, 200, decision.text)
        self.assertEqual(decision.json()["status"], "resolved")
        self.assertEqual(
            decision.json()["final_department_id"],
            self.roads_department_id,
        )
        self.assertFalse(decision.json()["task"]["is_transfer_locked"])

        history = self.client.get(
            f"/api/coordination/tasks/{task['id']}/history"
        )
        self.assertEqual(history.status_code, 200, history.text)
        self.assertEqual(len(history.json()["transfers"]), 2)

    def test_department_and_citizen_access_boundaries_are_enforced(self):
        self._act_as("water_admin")
        forbidden_create = self.client.post(
            f"/api/coordination/grievances/{self.grievance_id}/tasks",
            json={
                "title": "Work owned by another department",
                "department_id": self.roads_department_id,
                "deadline": (
                    datetime.now(timezone.utc) + timedelta(days=2)
                ).isoformat(),
                "priority": "medium",
                "required_for_closure": True,
                "dependency_task_ids": [],
            },
        )
        self.assertEqual(forbidden_create.status_code, 403, forbidden_create.text)

        task = self._create_task(
            department_id=self.water_department_id,
            title="Repair the local water connection",
        )
        self._act_as("citizen")
        forbidden_list = self.client.get(
            f"/api/coordination/grievances/{self.grievance_id}/tasks"
        )
        forbidden_detail = self.client.get(
            f"/api/coordination/tasks/{task['id']}"
        )
        self.assertEqual(forbidden_list.status_code, 403, forbidden_list.text)
        self.assertEqual(forbidden_detail.status_code, 403, forbidden_detail.text)


if __name__ == "__main__":
    unittest.main()
