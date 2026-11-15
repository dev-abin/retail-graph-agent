"""Offline unit tests use explicitly labeled fixtures; live extraction is verified separately."""

import copy
import json
import unittest

from pydantic import ValidationError

from retail_agent.common import ROOT
from retail_agent.graph.build import build_graph
from retail_agent.memory.build import add_episodes
from retail_agent.memory.schema import Episode, validate_source
from retail_agent.memory.retrieval import retrieve
from retail_agent.evaluation.memory import check_extraction, check_retrieval
from tests.fixtures import episode_records


class ManagerMemoryTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.business = build_graph()
        cls.records = episode_records()
        cls.gold = {
            record["episode"]["episode_id"]: record["episode"] for record in cls.records
        }
        cls.memory = add_episodes(cls.business, cls.records)

    def test_coverage_and_relationships(self):
        self.assertEqual(self.memory.graph["episode_count"], 15)
        self.assertEqual(self.memory.number_of_nodes(), 439)
        self.assertEqual(self.memory.number_of_edges(), 452)
        self.assertFalse(self.memory.has_node("Outcome:E13"))
        self.assertEqual(
            self.memory["ManagerDecision:E03"]["Product:B01"]["type"], "CONCERNS"
        )

    def test_historical_snapshot_does_not_overwrite_current_facts(self):
        self.assertEqual(self.memory.nodes["Product:B01"]["properties"]["price"], 200)
        self.assertEqual(
            self.memory.nodes["HistoricalSituation:E03"]["properties"]["unit_price"],
            210,
        )
        self.assertEqual(self.business.number_of_nodes(), 395)

    def test_expected_situations_and_cross_product_retrieval(self):
        cases = json.loads(
            (ROOT / "evaluation/expected_retrieval.json").read_text(encoding="utf-8")
        )["cases"]
        self.assertEqual(check_retrieval(self.memory, cases)["status"], "passed")
        self.assertEqual(
            [m["episode_id"] for m in retrieve(self.memory, "B03")["matches"]], ["E05"]
        )

    def test_action_and_outcome_are_not_similarity_inputs(self):
        graph = copy.deepcopy(self.memory)
        graph.nodes["ManagerDecision:E03"]["properties"]["action"] = "advertise"
        graph.nodes["Outcome:E03"]["properties"]["units_sold"] = 9999
        before = [
            (m["episode_id"], m["score"])
            for m in retrieve(self.memory, "B01")["matches"]
        ]
        after = [
            (m["episode_id"], m["score"]) for m in retrieve(graph, "B01")["matches"]
        ]
        self.assertEqual(before, after)

    def test_invalid_fields_quotes_and_unknown_products_are_rejected(self):
        data = copy.deepcopy(self.gold["E01"])
        data["parameters"]["discount_pct"] = None
        with self.assertRaises(ValidationError):
            Episode.model_validate(data)
        data = copy.deepcopy(self.gold["E01"])
        data["product_id"] = "B99"
        with self.assertRaisesRegex(ValueError, "unknown product"):
            validate_source(
                Episode.model_validate(data),
                "E01",
                self.records[0]["source"]["text"],
                self.business,
            )
        data["product_id"] = "B02"
        data["recorded_reasoning"] = "Invented explanation."
        with self.assertRaisesRegex(ValueError, "exact substring"):
            validate_source(
                Episode.model_validate(data),
                "E01",
                self.records[0]["source"]["text"],
                self.business,
            )

    def test_future_outcome_and_changed_source_are_rejected(self):
        data = copy.deepcopy(self.gold["E01"])
        data["outcome"]["recorded_date"] = "2027-01-01"
        with self.assertRaisesRegex(ValueError, "not available"):
            validate_source(
                Episode.model_validate(data),
                "E01",
                self.records[0]["source"]["text"],
                self.business,
            )
        records = copy.deepcopy(self.records)
        records[0]["source"]["sha256"] = "incorrect"
        with self.assertRaisesRegex(ValueError, "source changed"):
            add_episodes(self.business, records)

    def test_recorded_follow_up_cannot_silently_become_unknown(self):
        data = copy.deepcopy(self.gold["E01"])
        data["outcome"] = None
        with self.assertRaisesRegex(ValueError, "dated follow-up is present"):
            validate_source(
                Episode.model_validate(data),
                "E01",
                self.records[0]["source"]["text"],
                self.business,
            )

    def test_gold_comparison_detects_wrong_extraction(self):
        self.assertEqual(
            check_extraction(self.records, self.gold, self.business)["status"], "passed"
        )
        records = copy.deepcopy(self.records)
        records[0]["episode"]["snapshot"]["unit_price"] = 190
        with self.assertRaisesRegex(ValueError, "E01.snapshot"):
            check_extraction(records, self.gold, self.business)


if __name__ == "__main__":
    unittest.main()
