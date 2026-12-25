"""The baselines must be fair: sensible, policy-compliant and correctly counted."""

import unittest

from retail_agent.evaluation import compare
from retail_agent.evaluation.scenarios import load_scenarios, prepare, seed_records
from retail_agent.graph.build import build_graph
from retail_agent.memory.build import add_episodes
from retail_agent.policy import load_rules, validate_recommendation
from tests.test_agent import FakeModel


class CompareTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.rules = load_rules()
        cls.seed = add_episodes(build_graph(), seed_records())
        cls.scenarios = {s["id"]: s for s in load_scenarios()["scenarios"]}

    def test_rule_table_never_breaks_policy(self):
        for scenario in self.scenarios.values():
            with self.subTest(scenario=scenario["id"]):
                context, retrieval = prepare(self.seed, scenario)
                result = compare.rules_answer(context, retrieval, self.rules)
                if result["action"] == compare.NO_ANSWER:
                    continue
                proposal = {
                    "product_id": scenario["product_id"],
                    "action": result["action"],
                    "parameters": result["parameters"],
                    "supporting_episode_ids": ["E00"],
                    "explanation": "check",
                }
                evidence = {
                    "status": "matched",
                    "matches": [{"episode_id": "E00", "action": ""}],
                }
                checked = validate_recommendation(
                    proposal, context, evidence, self.rules, manager_decision=True
                )
                self.assertEqual(checked["errors"], [])

    def test_copy_repeats_the_top_match_exactly(self):
        context, retrieval = prepare(self.seed, self.scenarios["S11"])
        result = compare.copy_answer(context, retrieval, self.rules)
        self.assertEqual(result["action"], "discount")
        self.assertEqual(result["parameters"], {"discount_pct": 8, "duration_days": 7})

    def test_agent_runs_the_real_workflow_on_scenario_facts(self):
        scenario = self.scenarios["S11"]
        graph = compare.scenario_graph(self.seed, scenario)
        # The fake model proposes 8%, which breaks the margin at this scenario's cost.
        result = compare.agent_answer(FakeModel(), scenario, graph, self.rules)
        self.assertEqual(result["action"], "failed")
        self.assertIn("gross margin", result["error"])

    def test_summary_counts_by_split_and_group(self):
        rows = [
            {"split": "dev", "group": "g", "answers": {"copy": {"correct": True}}},
            {"split": "dev", "group": "g", "answers": {"copy": {"correct": False}}},
            {"split": "test", "group": "g", "answers": {"copy": {"correct": True}}},
        ]
        summary = compare.summarise(rows)
        self.assertEqual(summary["dev"]["copy"], [1, 2])
        self.assertEqual(summary["test/g"]["copy"], [1, 1])


if __name__ == "__main__":
    unittest.main()
