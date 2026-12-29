"""The decision scenarios must be answerable, and scoring must check every amount."""

import unittest

from retail_agent.evaluation import scenarios
from retail_agent.graph.build import build_graph
from retail_agent.memory.build import add_episodes
from retail_agent.policy import load_rules


class ScenarioTests(unittest.TestCase):
    def test_answers_are_possible(self):
        document, rules = scenarios.load_scenarios(), load_rules()
        seed = add_episodes(build_graph(), scenarios.seed_records())
        for scenario in document["scenarios"]:
            with self.subTest(scenario=scenario["id"]):
                context, retrieval = scenarios.prepare(seed, scenario)
                problems = scenarios.check(scenario, context, retrieval, rules)
                self.assertEqual(problems, [])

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
