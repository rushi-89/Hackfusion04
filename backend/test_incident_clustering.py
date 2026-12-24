import unittest
from datetime import datetime, timezone
from types import SimpleNamespace
from unittest.mock import MagicMock, patch

from app.models.grievance import Grievance
from app.models.incident import Incident, IncidentGrievance
from app.services.incident_clustering import (
    MAX_DISTANCE_METERS,
    MIN_SEMANTIC_SIMILARITY,
    TIME_WINDOW_HOURS,
    _address_similarity,
    _cosine_similarity,
    _haversine_meters,
    _normalize_address,
    _safe_coordinates,
    cluster_grievance,
)

EMBEDDING_MODEL = "gemini-embedding-001"
VECTOR = [1.0] + [0.0] * 767


def make_grievance(**overrides):
    values = {
        "id": 101,
        "requires_human_review": False,
        "is_sensitive": False,
        "identity_hiding": False,
        "category_code": "C001",
        "latitude": 18.5204,
        "longitude": 73.8567,
        "title": "Water pipeline leakage",
        "description": "A major water pipeline is leaking near the residential road.",
        "department_id": 4,
        "location": "Main road",
        "incident_embedding": None,
        "incident_embedding_model": None,
    }
    values.update(overrides)
    return SimpleNamespace(**values)


def make_incident(**overrides):
    values = {
        "id": 501,
        "incident_code": "INC-TEST501",
        "category_code": "C001",
        "status": "open",
        "last_reported_at": datetime.now(timezone.utc),
        "latitude": 18.5205,
        "longitude": 73.8568,
        "title": "Water pipeline leakage",
        "summary": "A pipeline is leaking water beside the residential road.",
        "embedding": VECTOR,
        "embedding_model": EMBEDDING_MODEL,
    }
    values.update(overrides)
    return SimpleNamespace(**values)


def db_with_candidates(candidates, standalone=None, existing_link=None):
    db = MagicMock()

    def query_for(model):
        query = MagicMock()
        if model is Incident:
            db.incident_query = query
            query.filter.return_value.order_by.return_value.limit.return_value.all.return_value = candidates
        elif model is Grievance:
            query.outerjoin.return_value.filter.return_value.order_by.return_value.limit.return_value.all.return_value = standalone or []
        elif model is IncidentGrievance:
            query.filter.return_value.first.return_value = existing_link
        return query

    db.query.side_effect = query_for
    return db


def make_standalone_grievance(**overrides):
    values = {
        "id": 29,
        "created_at": datetime.now(timezone.utc),
        "category_code": "C003",
        "department_id": 2,
        "title": "water pipeline leakage",
        "description": (
            "there is water pipeline leakage in the residential area in vishnupuri nanded. "
            "Who is affected: My whole area (25 families); Where: vishnupuri, nanded, "
            "khamgaon, nanded; Since when: since 2 days; Impact: lot of the water shortage in area."
        ),
        "location": "vishnupuri, nanded, khamgaon, nanded",
        "latitude": 19.11263279036449,
        "longitude": 77.2957849338241,
        "status": "submitted",
        "is_sensitive": False,
        "requires_human_review": False,
        "identity_hiding": False,
        "incident_embedding": None,
        "incident_embedding_model": None,
    }
    values.update(overrides)
    return SimpleNamespace(**values)


class IncidentClusteringUnitTests(unittest.TestCase):
    def test_haversine_distance_is_zero_for_same_point(self):
        self.assertAlmostEqual(_haversine_meters(18.52, 73.85, 18.52, 73.85), 0.0)

    def test_coordinates_are_range_checked(self):
        self.assertTrue(_safe_coordinates(18.52, 73.85))
        self.assertFalse(_safe_coordinates(91, 73.85))
        self.assertFalse(_safe_coordinates(None, 73.85))

    def test_cosine_similarity_handles_identical_and_orthogonal_vectors(self):
        self.assertAlmostEqual(_cosine_similarity([1.0, 0.0], [1.0, 0.0]), 1.0)
        self.assertAlmostEqual(_cosine_similarity([1.0, 0.0], [0.0, 1.0]), 0.0)
        self.assertEqual(_cosine_similarity([1.0], [1.0, 2.0]), 0.0)


    def test_incident_candidates_are_scoped_to_responsible_department(self):
        db = db_with_candidates([])
        grievance = make_grievance(department_id=19)

        with patch(
            "app.services.incident_clustering.embed_text",
            return_value=VECTOR,
        ):
            result = cluster_grievance(db, grievance)

        self.assertEqual(result["status"], "created")
        filter_args = db.incident_query.filter.call_args.args
        department_filters = [
            expression for expression in filter_args
            if getattr(getattr(expression, "left", None), "key", None) == "department_id"
        ]
        self.assertTrue(department_filters)
        self.assertEqual(department_filters[0].right.value, 19)

    def test_clustering_retry_does_not_create_a_second_link(self):
        existing = SimpleNamespace(
            incident_id=501,
            link_status="confirmed",
        )
        db = db_with_candidates([], existing_link=existing)
        grievance = make_grievance()

        with patch("app.services.incident_clustering.embed_text") as embed:
            result = cluster_grievance(db, grievance)

        embed.assert_not_called()
        self.assertEqual(result["status"], "already_linked")
        self.assertEqual(result["incident_id"], 501)
        db.add.assert_not_called()

    def test_protected_grievance_is_skipped_before_embedding(self):
        db = MagicMock()
        grievance = make_grievance(requires_human_review=True)
        with patch("app.services.incident_clustering.embed_text") as embed:
            result = cluster_grievance(db, grievance)
        embed.assert_not_called()
        self.assertEqual(result["status"], "skipped")
        db.query.assert_not_called()

    def test_reviewed_sensitive_grievance_can_be_clustered_when_explicitly_allowed(self):
        db = db_with_candidates([])
        grievance = make_grievance(
            is_sensitive=True,
            reviewed_by_user_id=7,
            reviewed_at=datetime.now(timezone.utc),
            status="submitted",
        )
        with patch(
            "app.services.incident_clustering.embed_text",
            return_value=VECTOR,
        ):
            result = cluster_grievance(
                db, grievance, allow_reviewed_sensitive=True
            )
        self.assertEqual(result["status"], "created")

    def test_sensitive_grievance_stays_blocked_without_review_permission(self):
        db = MagicMock()
        grievance = make_grievance(
            is_sensitive=True,
            reviewed_by_user_id=7,
            reviewed_at=datetime.now(timezone.utc),
            status="submitted",
        )
        with patch("app.services.incident_clustering.embed_text") as embed:
            result = cluster_grievance(db, grievance)
        embed.assert_not_called()
        self.assertEqual(result["status"], "skipped")

    def test_address_normalization_handles_case_punctuation_and_repeated_city(self):
        left = _normalize_address("Shivaji Nagar, Nanded, Nanded, Nanded")
        right = _normalize_address("  shivaji nagar nanded ")
        self.assertEqual(left, right)
        self.assertEqual(
            _address_similarity("Shivaji Nagar, Nanded", "Shivaji Nagar, Nanded, Maharashtra"),
            100.0,
        )

    def test_city_only_report_can_create_an_individual_incident_root(self):
        for address in ("Nagpur", "Nanded"):
            with self.subTest(address=address):
                db = db_with_candidates([])
                grievance = make_grievance(
                    latitude=None, longitude=None, location=address
                )
                with patch(
                    "app.services.incident_clustering.embed_text",
                    return_value=VECTOR,
                ):
                    result = cluster_grievance(db, grievance)
                self.assertEqual(result["status"], "created")
                root = next(
                    call.args[0] for call in db.add.call_args_list
                    if isinstance(call.args[0], Incident)
                )
                self.assertEqual(root.location_label, address)
                self.assertIsNone(root.latitude)

    def test_city_only_reports_link_only_for_same_city_category_and_strong_match(self):
        incident = make_incident(
            latitude=None,
            longitude=None,
            location_label="Nagpur",
            category_code="C001",
            embedding=VECTOR,
        )
        db = db_with_candidates([incident])
        grievance = make_grievance(
            latitude=None,
            longitude=None,
            location="Nagpur",
            category_code="C001",
        )
        with patch(
            "app.services.incident_clustering.embed_text",
            return_value=VECTOR,
        ):
            result = cluster_grievance(db, grievance)
        self.assertEqual(result["status"], "linked")
        self.assertEqual(result["match_method"], "semantic_city_time")
        self.assertEqual(result["incident_id"], incident.id)

    def test_city_only_short_flood_reports_link_during_embedding_outage(self):
        incident = make_incident(
            latitude=None,
            longitude=None,
            location_label="Nagpur",
            category_code="C001",
            title="heavy flood",
            summary="heavy flood occur suddenly",
            embedding=None,
            embedding_model=None,
        )
        db = db_with_candidates([incident])
        grievance = make_grievance(
            latitude=None,
            longitude=None,
            location="Nagpur",
            category_code="C001",
            title="heavy flood occur suddenly",
            description="heavy flood occur suddenly",
        )
        with patch(
            "app.services.incident_clustering.embed_text",
            side_effect=RuntimeError("embedding provider offline"),
        ):
            result = cluster_grievance(db, grievance)
        self.assertEqual(result["status"], "linked")
        self.assertEqual(result["match_method"], "lexical_city_time")
        self.assertEqual(result["incident_id"], incident.id)

    def test_city_only_reports_do_not_link_across_categories(self):
        incident = make_incident(
            latitude=None,
            longitude=None,
            location_label="Nagpur",
            category_code="C003",
            embedding=VECTOR,
        )
        db = db_with_candidates([incident])
        grievance = make_grievance(
            latitude=None,
            longitude=None,
            location="Nagpur",
            category_code="C001",
        )
        with patch(
            "app.services.incident_clustering.embed_text",
            return_value=VECTOR,
        ):
            result = cluster_grievance(db, grievance)
        self.assertEqual(result["status"], "created")
        self.assertNotEqual(result.get("incident_id"), incident.id)

    def test_address_without_gps_creates_incident_with_null_coordinates(self):
        db = db_with_candidates([])
        grievance = make_grievance(
            latitude=None,
            longitude=None,
            location="Shivaji Nagar, Nanded",
        )

        def assign_id():
            for call in db.add.call_args_list:
                value = call.args[0]
                if isinstance(value, Incident):
                    value.id = 702

        db.flush.side_effect = assign_id
        with patch("app.services.incident_clustering.embed_text", return_value=VECTOR):
            result = cluster_grievance(db, grievance)

        self.assertEqual(result["status"], "created")
        added = [call.args[0] for call in db.add.call_args_list]
        root = next(item for item in added if isinstance(item, Incident))
        link = next(item for item in added if isinstance(item, IncidentGrievance))
        self.assertIsNone(root.latitude)
        self.assertIsNone(root.longitude)
        self.assertEqual(root.location_label, "Shivaji Nagar, Nanded")
        self.assertEqual(link.match_method, "new_incident")

    def test_address_only_matching_links_a_semantic_recent_incident(self):
        incident = make_incident(
            latitude=None,
            longitude=None,
            location_label="Shivaji Nagar, Nanded, Maharashtra",
        )
        db = db_with_candidates([incident])
        grievance = make_grievance(
            latitude=None,
            longitude=None,
            location="Shivaji Nagar, Nanded",
        )
        with patch("app.services.incident_clustering.embed_text", return_value=VECTOR):
            result = cluster_grievance(db, grievance)

        self.assertEqual(result["status"], "linked")
        self.assertEqual(result["match_method"], "semantic_address_time")
        self.assertEqual(result["distance_meters"], None)
        self.assertEqual(result["address_similarity"], 100.0)
        added = [call.args[0] for call in db.add.call_args_list]
        link = next(item for item in added if isinstance(item, IncidentGrievance))
        self.assertEqual(link.match_method, "semantic_address_time")
        self.assertIsNone(link.distance_meters)

    def test_embedding_provider_failure_creates_root_without_vector(self):
        db = db_with_candidates([])
        grievance = make_grievance()
        with patch(
            "app.services.incident_clustering.embed_text",
            side_effect=RuntimeError("embedding provider offline"),
        ):
            result = cluster_grievance(db, grievance)

        self.assertEqual(result["status"], "created")
        self.assertIsNone(grievance.incident_embedding)
        self.assertFalse(result["embedding_available"])
        added = [call.args[0] for call in db.add.call_args_list]
        root = next(item for item in added if isinstance(item, Incident))
        link = next(item for item in added if isinstance(item, IncidentGrievance))
        self.assertIsNone(root.embedding)
        self.assertIsNone(root.embedding_model)
        self.assertIsNone(link.semantic_score)

    def test_embedding_outage_lexically_links_the_water_reports_29_and_30(self):
        incident = make_incident(
            id=29,
            category_code="C003",
            title="water pipeline leakage",
            summary=(
                "there is water pipeline leakage in the residential area in vishnupuri nanded. "
                "Who is affected: My whole area (25 families); Where: vishnupuri, nanded, "
                "khamgaon, nanded; Since when: since 2 days; Impact: lot of the water shortage in area."
            ),
            latitude=19.11263279036449,
            longitude=77.2957849338241,
        )
        db = db_with_candidates([incident])
        grievance = make_grievance(
            id=30,
            category_code="C003",
            title="Water pipeline leakage",
            description=(
                "water pipeline leakage and water wastage. Who is affected: My whole area "
                "(25 families); Where: vishnupuri nanded, nanded, nanded; Since when: since "
                "2 days; Impact: water shortage in area."
            ),
            location="vishnupuri nanded, nanded, nanded",
            latitude=19.112712703155843,
            longitude=77.295861665907,
        )

        with patch(
            "app.services.incident_clustering.embed_text",
            side_effect=RuntimeError("embedding provider offline"),
        ):
            result = cluster_grievance(db, grievance)

        self.assertEqual(result["status"], "linked")
        self.assertEqual(result["incident_id"], 29)
        self.assertEqual(result["match_method"], "lexical_geo_time")
        self.assertIsNone(result["semantic_score"])
        self.assertGreaterEqual(result["lexical_score"], 86.0)
        link = next(
            call.args[0] for call in db.add.call_args_list
            if isinstance(call.args[0], IncidentGrievance)
        )
        self.assertIsNone(link.semantic_score)
        self.assertEqual(link.match_method, "lexical_geo_time")

    def test_embedding_outage_does_not_lexically_merge_unrelated_reports(self):
        incident = make_incident(
            category_code="C003",
            title="Water tanker delivery delay",
            summary="The public water tanker has not arrived for the scheduled supply.",
        )
        db = db_with_candidates([incident])
        grievance = make_grievance(
            category_code="C003",
            title="Water pipeline leakage",
            description="A damaged pipe is leaking continuously and flooding the apartment lane.",
        )

        with patch(
            "app.services.incident_clustering.embed_text",
            side_effect=RuntimeError("embedding provider offline"),
        ):
            result = cluster_grievance(db, grievance)

        self.assertEqual(result["status"], "created")
        self.assertNotEqual(result.get("incident_id"), incident.id)


    def test_standalone_similar_reports_are_promoted_into_one_shared_incident(self):
        standalone = make_standalone_grievance()
        second = make_standalone_grievance(
            id=30,
            title="Water pipeline leakage",
            description=(
                "water pipeline leakage and water wastage. Who is affected: My whole area "
                "(25 families); Where: vishnupuri nanded, nanded, nanded; Since when: since "
                "2 days; Impact: water shortage in area."
            ),
            location="vishnupuri nanded, nanded, nanded",
            latitude=19.112712703155843,
            longitude=77.295861665907,
        )
        grievance = make_grievance(
            id=31,
            category_code="C003",
            department_id=2,
            title="water pipeline leakage",
            description=(
                "water pipeline leakage in the residential area. Who is affected: My whole "
                "area (25 families); Where: vishnupuri, nanded, nanded; Since when: since "
                "2 days; Impact: there is water shortage in area."
            ),
            location="vishnupuri, nanded, nanded",
            latitude=19.112657213455684,
            longitude=77.29585697733482,
            created_at=datetime.now(timezone.utc),
        )
        db = db_with_candidates([], [standalone, second])

        def assign_id():
            for call in db.add.call_args_list:
                value = call.args[0]
                if isinstance(value, Incident):
                    value.id = 901

        db.flush.side_effect = assign_id
        with patch(
            "app.services.incident_clustering.embed_text",
            side_effect=RuntimeError("embedding provider offline"),
        ):
            result = cluster_grievance(db, grievance)

        self.assertEqual(result["status"], "linked")
        self.assertEqual(result["incident_id"], 901)
        self.assertEqual(result["promoted_standalone_count"], 2)
        added = [call.args[0] for call in db.add.call_args_list]
        root = next(item for item in added if isinstance(item, Incident))
        links = [item for item in added if isinstance(item, IncidentGrievance)]
        self.assertEqual(root.title, standalone.title)
        self.assertEqual(root.first_reported_at, standalone.created_at)
        self.assertEqual(
            {item.grievance_id for item in links},
            {29, 30, 31},
        )
        self.assertEqual(
            sum(1 for item in links if item.match_method == "standalone_promoted"),
            1,
        )

    def test_matching_incident_root_absorbs_eligible_standalone_reports(self):
        root = make_incident(
            id=303,
            category_code="C003",
            title="water pipeline leakage",
            summary=(
                "water pipeline leakage in the residential area. Who is affected: My whole "
                "area (25 families); Where: vishnupuri, nanded, nanded; Since when: since "
                "2 days; Impact: there is water shortage in area."
            ),
            latitude=19.112657213455684,
            longitude=77.29585697733482,
        )
        first = make_standalone_grievance()
        second = make_standalone_grievance(
            id=30,
            title="Water pipeline leakage",
            description=(
                "water pipeline leakage and water wastage. Who is affected: My whole area "
                "(25 families); Where: vishnupuri nanded, nanded, nanded; Since when: since "
                "2 days; Impact: water shortage in area."
            ),
            location="vishnupuri nanded, nanded, nanded",
            latitude=19.112712703155843,
            longitude=77.295861665907,
        )
        grievance = make_grievance(
            id=32,
            category_code="C003",
            department_id=2,
            title="water pipeline leakage",
            description=(
                "water pipeline leakage in the residential area. Who is affected: My whole "
                "area (25 families); Where: vishnupuri, nanded, nanded; Since when: since "
                "2 days; Impact: there is water shortage in area."
            ),
            location="vishnupuri, nanded, nanded",
            latitude=19.112657213455684,
            longitude=77.29585697733482,
            created_at=datetime.now(timezone.utc),
        )
        db = db_with_candidates([root], [first, second])

        with patch(
            "app.services.incident_clustering.embed_text",
            side_effect=RuntimeError("embedding provider offline"),
        ):
            result = cluster_grievance(db, grievance)

        self.assertEqual(result["status"], "linked")
        self.assertEqual(result["incident_id"], 303)
        links = [
            call.args[0] for call in db.add.call_args_list
            if isinstance(call.args[0], IncidentGrievance)
        ]
        self.assertEqual(
            {item.grievance_id for item in links},
            {29, 30, 32},
        )
        self.assertTrue(all(item.incident_id == 303 for item in links))

    def test_unrelated_standalone_report_does_not_match(self):
        standalone = make_standalone_grievance(
            title="Streetlight not working",
            description="The streetlight is broken and the road is dark at night.",
        )
        db = db_with_candidates([], [standalone])
        grievance = make_grievance(
            id=33,
            category_code="C003",
            department_id=2,
            title="water pipeline leakage",
            description="A water pipe has broken and clean water is leaking continuously.",
            latitude=standalone.latitude,
            longitude=standalone.longitude,
            created_at=datetime.now(timezone.utc),
        )

        def assign_id():
            for call in db.add.call_args_list:
                value = call.args[0]
                if isinstance(value, Incident):
                    value.id = 903

        db.flush.side_effect = assign_id
        with patch(
            "app.services.incident_clustering.embed_text",
            side_effect=RuntimeError("embedding provider offline"),
        ):
            result = cluster_grievance(db, grievance)

        self.assertEqual(result["status"], "created")
        links = [
            call.args[0] for call in db.add.call_args_list
            if isinstance(call.args[0], IncidentGrievance)
        ]
        self.assertEqual([item.grievance_id for item in links], [33])

    def test_creates_root_incident_with_semantic_embedding(self):
        db = db_with_candidates([])
        grievance = make_grievance()

        def assign_id():
            for call in db.add.call_args_list:
                value = call.args[0]
                if isinstance(value, Incident):
                    value.id = 701

        db.flush.side_effect = assign_id
        with patch("app.services.incident_clustering.embed_text", return_value=VECTOR):
            result = cluster_grievance(db, grievance)

        self.assertEqual(result["status"], "created")
        self.assertEqual(result["incident_id"], 701)
        self.assertTrue(result["incident_code"].startswith("INC-"))
        self.assertEqual(grievance.incident_embedding, VECTOR)
        added = [call.args[0] for call in db.add.call_args_list]
        root = next(item for item in added if isinstance(item, Incident))
        link = next(item for item in added if isinstance(item, IncidentGrievance))
        self.assertEqual(root.embedding_model, EMBEDDING_MODEL)
        self.assertEqual(root.embedding, VECTOR)
        self.assertEqual(link.grievance_id, grievance.id)
        self.assertEqual(link.link_status, "confirmed")

    def test_semantically_similar_nearby_recent_incident_is_linked(self):
        incident = make_incident()
        db = db_with_candidates([incident])
        grievance = make_grievance()
        with patch("app.services.incident_clustering.embed_text", return_value=VECTOR):
            result = cluster_grievance(db, grievance)

        self.assertEqual(result["status"], "linked")
        self.assertEqual(result["incident_id"], incident.id)
        self.assertEqual(result["incident_code"], incident.incident_code)
        self.assertGreaterEqual(result["semantic_score"], MIN_SEMANTIC_SIMILARITY)
        added = [call.args[0] for call in db.add.call_args_list]
        link = next(item for item in added if isinstance(item, IncidentGrievance))
        self.assertEqual(link.match_method, "semantic_geo_time")
        self.assertAlmostEqual(link.semantic_score, 1.0, places=5)

    def test_legacy_incident_embedding_is_backfilled_before_comparison(self):
        incident = make_incident(embedding=None, embedding_model=None)
        db = db_with_candidates([incident])
        grievance = make_grievance()
        with (
            patch("app.services.incident_clustering.embed_text", return_value=VECTOR),
            patch("app.services.incident_clustering.embed_texts", return_value=[VECTOR]) as backfill,
        ):
            result = cluster_grievance(db, grievance)
        backfill.assert_called_once()
        self.assertEqual(incident.embedding, VECTOR)
        self.assertEqual(incident.embedding_model, EMBEDDING_MODEL)
        self.assertEqual(result["status"], "linked")

    def test_legacy_embedding_backfill_failure_uses_lexical_fallback(self):
        incident = make_incident(embedding=None, embedding_model=None)
        db = db_with_candidates([incident])
        with (
            patch("app.services.incident_clustering.embed_text", return_value=VECTOR),
            patch("app.services.incident_clustering.embed_texts", side_effect=RuntimeError("offline")),
        ):
            result = cluster_grievance(db, make_grievance())

        self.assertEqual(result["status"], "linked")
        self.assertEqual(result["match_method"], "lexical_geo_time")
        self.assertIsNone(result["semantic_score"])
        self.assertGreaterEqual(result["lexical_score"], 86.0)

    def test_different_semantics_do_not_merge_even_when_location_and_time_match(self):
        incident = make_incident(embedding=[0.0, 1.0] + [0.0] * 766)
        db = db_with_candidates([incident])
        with patch("app.services.incident_clustering.embed_text", return_value=VECTOR):
            result = cluster_grievance(db, make_grievance())
        self.assertEqual(result["status"], "created")
        self.assertEqual(result["match_method"], "new_incident")

    def test_distance_and_time_constants_are_bounded(self):
        self.assertEqual(MAX_DISTANCE_METERS, 1000.0)
        self.assertEqual(TIME_WINDOW_HOURS, 72)


class PostgresLockTests(unittest.TestCase):
    def test_postgres_advisory_lock_reaches_embedding(self):
        db = MagicMock()
        db.get_bind.return_value.dialect.name = "postgresql"
        db.query.return_value.filter.return_value.first.return_value = None
        with patch("app.services.incident_clustering.embed_text", return_value=VECTOR) as embed:
            cluster_grievance(db, make_grievance())

        embed.assert_called_once()
        self.assertIn("pg_advisory_xact_lock", str(db.execute.call_args.args[0]))


if __name__ == "__main__":
    unittest.main()
