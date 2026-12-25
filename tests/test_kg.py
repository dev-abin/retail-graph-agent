"""Regression checks for ingestion failures, temporal boundaries and aggregation."""

import copy
import csv
import json
import shutil
import tempfile
import unittest
from datetime import timedelta
from pathlib import Path

import networkx as nx

from retail_agent.common import ROOT
from retail_agent.fixtures.generate import build_data, expected_results
from retail_agent.graph.build import build_graph
from retail_agent.graph.storage import load_graph, save_graph
from retail_agent.graph.query import GraphQueries, verify_results


class KnowledgeGraphTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.graph = build_graph()
        cls.expected = json.loads(
            (ROOT / "evaluation/expected_results.json").read_text(encoding="utf-8")
        )

    def test_saved_graph_answers_match_independent_reference(self):
        with tempfile.TemporaryDirectory() as folder:
            path = Path(folder) / "graph.json"
            save_graph(path, self.graph)
            loaded = load_graph(path)
            self.assertIsInstance(loaded, nx.DiGraph)
            self.assertTrue(nx.utils.graphs_equal(loaded, self.graph))
        result = GraphQueries(loaded).run()
        self.assertEqual(verify_results(result, self.expected)["status"], "passed")
        # Multiple batches must not be multiplied by the 30 performance records.
        self.assertEqual(result["metrics_by_product"]["B01"]["available_quantity"], 220)

    def test_counts_relationships_and_provenance(self):
        self.assertIsInstance(self.graph, nx.DiGraph)
        self.assertEqual(self.graph.number_of_nodes(), 395)
        self.assertEqual(self.graph.number_of_edges(), 408)
        batch = self.graph.nodes["InventoryBatch:IB01"]
        self.assertEqual(batch["provenance"]["source_file"], "inventory_batches.csv")
        self.assertEqual(batch["provenance"]["source_row"], 2)
        self.assertEqual(batch["properties"]["snapshot_date"], "2026-11-09")
        for source, target, edge in self.graph.edges(data=True):
            self.assertIn(target, self.graph)
            self.assertEqual(edge["provenance"], self.graph.nodes[source]["provenance"])

    def test_generator_reproduces_the_committed_data(self):
        data = build_data()
        for table, rows in data.items():
            with (ROOT / "data" / f"{table}.csv").open(
                encoding="utf-8", newline=""
            ) as handle:
                committed = list(csv.DictReader(handle))
            generated = [
                {k: "" if v is None else str(v) for k, v in row.items()} for row in rows
            ]
            self.assertEqual(generated, committed, table)
        self.assertEqual(expected_results(data), self.expected)

    def test_rebuild_is_idempotent(self):
        self.assertTrue(nx.utils.graphs_equal(build_graph(), self.graph))

    def test_missing_traffic_remains_unknown(self):
        result = GraphQueries(self.graph).run()
        metrics = result["metrics_by_product"]["A04"]
        self.assertIsNone(metrics["last_7d_page_visits"])
        self.assertIsNone(metrics["conversion_pct"])
        self.assertEqual(metrics["last_7d_units_sold"], 0)
        self.assertNotIn(
            "A04", result["query_answers"]["low_traffic_and_healthy_conversion"]
        )

    def test_expiry_boundaries_are_inclusive_and_exclude_expired(self):
        graph = copy.deepcopy(self.graph)
        query = GraphQueries(graph)
        for batch, offset in [("IB01", 0), ("IB02", 14), ("IB03", 15), ("IB04", -1)]:
            graph.nodes[f"InventoryBatch:{batch}"]["properties"]["expiry_date"] = str(
                query.as_of + timedelta(days=offset)
            )
        self.assertEqual(query.expiring_batches(), ["IB01", "IB02", "IB05"])

    def test_weighted_conversion_and_zero_visits(self):
        graph = copy.deepcopy(self.graph)
        cutoff = "2026-11-02"
        for node in graph.nodes.values():
            p = node["properties"]
            if node["type"] != "DailyPerformance" or p["date"] < cutoff:
                continue
            if p["product_id"] == "A03":
                p.update(
                    page_visits=100 if p["date"] == cutoff else 10,
                    purchases=1,
                    units_sold=1,
                )
            if p["product_id"] == "A02":
                p.update(page_visits=0, purchases=0, units_sold=0)
        result = GraphQueries(graph).run()
        self.assertEqual(result["metrics_by_product"]["A03"]["conversion_pct"], 4.375)
        self.assertNotIn(
            "A03", result["query_answers"]["low_traffic_and_healthy_conversion"]
        )
        self.assertIsNone(result["metrics_by_product"]["A02"]["conversion_pct"])

    def test_queries_follow_relationships_and_reject_missing_days(self):
        graph = copy.deepcopy(self.graph)
        graph.remove_edge("DailyPerformance:DP_B01_20261108", "Product:B01")
        with self.assertRaisesRegex(ValueError, "incomplete 7-day sales window"):
            GraphQueries(graph).run()

    def test_verification_detects_wrong_answer(self):
        result = GraphQueries(self.graph).run()
        result["query_answers"]["top_three_by_units_sold_last_7_days"][0][
            "units_sold"
        ] += 1
        with self.assertRaisesRegex(ValueError, "top_three_by_units_sold_last_7_days"):
            verify_results(result, self.expected)

    def test_loading_rejects_dangling_or_parallel_relationships(self):
        original = nx.node_link_data(self.graph, edges="edges")
        for problem in ("dangling", "parallel"):
            with self.subTest(problem=problem), tempfile.TemporaryDirectory() as folder:
                data = copy.deepcopy(original)
                if problem == "dangling":
                    data["edges"][0]["target"] = "Product:UNKNOWN"
                else:
                    data["edges"].append(copy.deepcopy(data["edges"][0]))
                path = Path(folder) / "graph.json"
                path.write_text(json.dumps(data), encoding="utf-8")
                with self.assertRaisesRegex(ValueError, problem):
                    load_graph(path)

    def test_invalid_sources_are_rejected(self):
        cases = [
            ("inventory_batches.csv", "product_id", "UNKNOWN", "unknown reference"),
            ("products.csv", "product_id", "B02", "duplicate ID"),
            ("inventory_batches.csv", "expiry_date", "2026-02-30", "expiry_date"),
            ("inventory_batches.csv", "expiry_date", "", "expiry_date is required"),
            ("products.csv", "price", "", "required value is missing"),
            ("products.csv", "cost", "nan", "number must be finite"),
            (
                "inventory_batches.csv",
                "available_quantity",
                "-1",
                "must be nonnegative",
            ),
            ("daily_performance.csv", "page_visits", "", "missing traffic requires"),
            ("products.csv", "is_synthetic", "maybe", "expected True or False"),
            ("products.csv", "snapshot_date", "2026-11-10", "snapshot_date must agree"),
            ("daily_performance.csv", "date", "2026-11-09", "performance must precede"),
            ("daily_performance.csv", "date", "2026-10-11", "duplicate product/date"),
            ("daily_performance.csv", "purchases", "999", "purchases exceed"),
        ]
        for filename, field, value, message in cases:
            with self.subTest(filename=filename, field=field, value=value):
                with tempfile.TemporaryDirectory() as folder:
                    target = Path(folder)
                    for source in (ROOT / "data").glob("*.csv"):
                        shutil.copyfile(source, target / source.name)
                    path = target / filename
                    with path.open(encoding="utf-8", newline="") as handle:
                        reader = csv.DictReader(handle)
                        headers, rows = reader.fieldnames, list(reader)
                    rows[0][field] = value
                    with path.open("w", encoding="utf-8", newline="") as handle:
                        writer = csv.DictWriter(handle, fieldnames=headers)
                        writer.writeheader()
                        writer.writerows(rows)
                    with self.assertRaisesRegex(ValueError, message):
                        build_graph(target)


if __name__ == "__main__":
    unittest.main()
