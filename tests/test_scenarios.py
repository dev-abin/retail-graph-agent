"""The decision scenarios must be answerable and their review page up to date."""

import unittest

from retail_agent.evaluation import scenarios
from retail_agent.graph.build import build_graph
from retail_agent.memory.build import add_episodes
from retail_agent.policy import load_rules


class ScenarioTests(unittest.TestCase):
    def test_answers_are_possible_and_review_page_is_current(self):
        document, rules = scenarios.load_scenarios(), load_rules()
        seed = add_episodes(build_graph(), scenarios.seed_records())
        prepared = {}
        for scenario in document["scenarios"]:
            with self.subTest(scenario=scenario["id"]):
                context, retrieval = scenarios.prepare(seed, scenario)
                prepared[scenario["id"]] = context, retrieval
                problems = scenarios.check(scenario, context, retrieval, rules)
                self.assertEqual(problems, [])
        self.assertEqual(
            scenarios.review_page(document, prepared),
            scenarios.REVIEW_PAGE.read_text(encoding="utf-8"),
        )

    def test_scoring_checks_action_and_every_amount(self):
        scenario = {
            "acceptable": [
                {
                    "action": "discount",
                    "discount_pct": [2, 6],
                    "duration_days": [1, 4],
                }
            ]
        }
        right = {"discount_pct": 5, "duration_days": 3}
        self.assertTrue(scenarios.is_acceptable(scenario, "discount", right))
        for action, change in [
            ("discount", {"discount_pct": 8}),
            ("discount", {"duration_days": 7}),
            ("discount", {"duration_days": None}),
            ("keep_unchanged", {}),
        ]:
            with self.subTest(action=action, change=change):
                self.assertFalse(
                    scenarios.is_acceptable(scenario, action, {**right, **change})
                )


if __name__ == "__main__":
    unittest.main()
