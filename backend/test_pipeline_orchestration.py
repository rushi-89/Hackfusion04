import unittest
from unittest.mock import call, patch

from app.ai.pipeline import grievance_pipeline


class GrievancePipelineOrchestrationTests(unittest.TestCase):
    def test_agents_run_in_expected_order_and_preserve_historical_evidence(self):
        events = []

        def retrieve(state):
            events.append("historical_retriever")
            state["similar_grievances"] = [{"grievance_code": "GRV-00042"}]
            state["historical_retrieval_status"] = "completed"
            return state

        def intake(state):
            events.append("intake_agent")
            self.assertEqual(state["historical_retrieval_status"], "completed")
            self.assertEqual(len(state["similar_grievances"]), 1)
            state["category_code"] = "C003"
            state["confidence"] = 0.91
            return state

        def match(state):
            events.append("category_matcher")
            self.assertEqual(state["category_code"], "C003")
            state["category_match_status"] = "matched"
            return state

        def policy(state):
            events.append("policy_agent")
            self.assertEqual(state["category_match_status"], "matched")
            state["policy_decision"] = "ELIGIBLE_FOR_AUTOMATED_PROCESSING"
            return state

        with (
            patch("app.ai.pipeline.historical_retriever", side_effect=retrieve),
            patch("app.ai.pipeline.intake_agent", side_effect=intake),
            patch("app.ai.pipeline.category_matcher", side_effect=match),
            patch("app.ai.pipeline.policy_agent", side_effect=policy),
        ):
            result = grievance_pipeline({
                "title": "Water supply interruption",
                "description": "No water supply in the locality.",
            })

        self.assertEqual(
            events,
            ["historical_retriever", "intake_agent", "category_matcher", "policy_agent"],
        )
        self.assertEqual(result["category_code"], "C003")
        self.assertEqual(result["policy_decision"], "ELIGIBLE_FOR_AUTOMATED_PROCESSING")
        self.assertEqual(result["similar_grievances"], [{"grievance_code": "GRV-00042"}])

    def test_pipeline_returns_the_state_produced_by_the_policy_agent(self):
        final_state = {"policy_decision": "HUMAN_REVIEW", "requires_human_review": True}

        with (
            patch("app.ai.pipeline.historical_retriever", side_effect=lambda state: state),
            patch("app.ai.pipeline.intake_agent", side_effect=lambda state: state),
            patch("app.ai.pipeline.category_matcher", side_effect=lambda state: state),
            patch("app.ai.pipeline.policy_agent", return_value=final_state),
        ):
            result = grievance_pipeline({"title": "Sensitive complaint"})

        self.assertIs(result, final_state)
        self.assertTrue(result["requires_human_review"])
        self.assertEqual(result["policy_decision"], "HUMAN_REVIEW")


if __name__ == "__main__":
    unittest.main()
