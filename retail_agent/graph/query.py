"""Answer four business questions by traversing a saved NetworkX graph."""

import argparse
import json
from datetime import date, timedelta
from pathlib import Path

import networkx as nx

from retail_agent.common import ROOT, require, write_json
from retail_agent.graph.storage import load_graph


# Thresholds for describing a product. Limits on actions are in business_rules.json.
DEFAULT_THRESHOLDS = {
    "recent_window_days": 7,
    "expiring_within_days": 14,
    "high_inventory_min_units": 100,
    "slow_sales_max_units_per_day": 4,
    "low_traffic_max_visits_per_day": 30,
    "healthy_conversion_min_pct": 5,
    "healthy_conversion_min_visits_in_window": 100,
    "healthy_conversion_min_purchases_in_window": 5,
    "scarcity_min_sales_growth_pct": 25,
    "scarcity_max_stock_days_of_cover": 7,
    "scarcity_min_days_to_replenishment": 14,
}


class GraphQueries:
    def __init__(self, graph):
        require(
            isinstance(graph, nx.DiGraph) and not graph.is_multigraph(),
            "expected a NetworkX DiGraph",
        )
        require(graph.graph["schema_version"] == 2, "unsupported graph schema")
        self.graph = graph
        self.nodes = graph.nodes
        self.as_of = date.fromisoformat(graph.graph["as_of_date"])

    def connected(self, node_id, relationship):
        return [
            self.nodes[source]["properties"]
            for source, _, edge in self.graph.in_edges(node_id, data=True)
            if edge["type"] == relationship
        ]

    def product_metrics(self):
        days = DEFAULT_THRESHOLDS["recent_window_days"]
        start = self.as_of - timedelta(days=days)
        previous_start = start - timedelta(days=days)
        window_dates = {str(start + timedelta(days=i)) for i in range(days)}
        previous_dates = {str(previous_start + timedelta(days=i)) for i in range(days)}
        metrics = {}
        for node_id, node in self.nodes.items():
            if node["type"] != "Product":
                continue
            p = node["properties"]
            observations = self.connected(node_id, "MEASURES")
            recent = [r for r in observations if r["date"] in window_dates]
            previous = [r for r in observations if r["date"] in previous_dates]
            require(
                len(recent) == days and {r["date"] for r in recent} == window_dates,
                f"{node_id}: incomplete {days}-day sales window",
            )
            sold = sum(r["units_sold"] for r in recent)
            prior_known = (
                len(previous) == days
                and {r["date"] for r in previous} == previous_dates
            )
            prior = sum(r["units_sold"] for r in previous) if prior_known else None
            known = all(
                r["page_visits"] is not None and r["purchases"] is not None
                for r in recent
            )
            visits = sum(r["page_visits"] for r in recent) if known else None
            purchases = sum(r["purchases"] for r in recent) if known else None
            # Separate traversals avoid multiplying stock by the number of daily rows.
            stock = sum(
                b["available_quantity"] for b in self.connected(node_id, "CONTAINS")
            )
            metrics[p["product_id"]] = {
                "last_7d_units_sold": sold,
                "previous_7d_units_sold": prior,
                "average_daily_units_sold": round(sold / days, 4),
                "available_quantity": stock,
                "stock_days_of_cover": round(stock * days / sold, 4) if sold else None,
                "last_7d_page_visits": visits,
                "last_7d_purchases": purchases,
                "conversion_pct": round(100 * purchases / visits, 4)
                if visits
                else None,
                "sales_growth_pct": round(100 * (sold - prior) / prior, 4)
                if prior
                else None,
            }
        return metrics

    def expiring_batches(self, days=14):
        require(days >= 0, "expiry horizon must be nonnegative")
        end = self.as_of + timedelta(days=days)
        return sorted(
            node["properties"]["batch_id"]
            for node in self.nodes.values()
            if node["type"] == "InventoryBatch"
            and node["properties"]["expiry_date"] is not None
            and self.as_of
            <= date.fromisoformat(node["properties"]["expiry_date"])
            <= end
        )

    def run(self):
        t = DEFAULT_THRESHOLDS
        metrics = self.product_metrics()
        ranked = sorted(
            metrics, key=lambda pid: (-metrics[pid]["last_7d_units_sold"], pid)
        )[:3]
        # Compare unrounded ratios to thresholds; round only the displayed metrics.
        slow = sorted(
            pid
            for pid, m in metrics.items()
            if m["available_quantity"] >= t["high_inventory_min_units"]
            and m["last_7d_units_sold"] / 7 <= t["slow_sales_max_units_per_day"]
        )
        low_traffic = sorted(
            pid
            for pid, m in metrics.items()
            if m["last_7d_page_visits"] is not None
            and m["last_7d_page_visits"] >= t["healthy_conversion_min_visits_in_window"]
            and m["last_7d_page_visits"] / 7 <= t["low_traffic_max_visits_per_day"]
            and m["last_7d_purchases"]
            >= t["healthy_conversion_min_purchases_in_window"]
            and 100 * m["last_7d_purchases"] / m["last_7d_page_visits"]
            >= t["healthy_conversion_min_pct"]
        )
        return {
            "as_of_date": str(self.as_of),
            "window_start": str(self.as_of - timedelta(days=7)),
            "window_end": str(self.as_of - timedelta(days=1)),
            "thresholds": dict(t),
            "metrics_by_product": metrics,
            "query_answers": {
                "top_three_by_units_sold_last_7_days": [
                    {
                        "product_id": pid,
                        "units_sold": metrics[pid]["last_7d_units_sold"],
                    }
                    for pid in ranked
                ],
                "batches_expiring_within_14_days": self.expiring_batches(),
                "high_inventory_and_slow_sales": slow,
                "low_traffic_and_healthy_conversion": low_traffic,
            },
        }


def verify_results(actual, expected):
    """Compare query results with the separately calculated expected results."""
    failures = []
    for field in ("as_of_date", "window_start", "window_end", "metrics_by_product"):
        if actual[field] != expected[field]:
            failures.append(field)
    require(
        set(actual["query_answers"]) == set(expected["query_answers"]),
        "query names differ",
    )
    for name, value in actual["query_answers"].items():
        reference = expected["query_answers"][name]
        matches = (
            value == reference
            if name == "top_three_by_units_sold_last_7_days"
            else sorted(value) == sorted(reference)
        )
        if not matches:
            failures.append(name)
    require(not failures, f"verification failed: {', '.join(failures)}")
    return {
        "status": "passed",
        "business_queries_checked": len(actual["query_answers"]),
        "product_metrics_checked": len(actual["metrics_by_product"]),
    }


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument(
        "--graph", type=Path, default=ROOT / "artifacts" / "knowledge_graph.json"
    )
    parser.add_argument(
        "--output", type=Path, default=ROOT / "artifacts" / "query_results.json"
    )
    parser.add_argument(
        "--verify",
        action="store_true",
        help="compare with the independent expected-results file",
    )
    parser.add_argument(
        "--expected", type=Path, default=ROOT / "evaluation" / "expected_results.json"
    )
    args = parser.parse_args()
    try:
        graph = load_graph(args.graph)
        result = GraphQueries(graph).run()
        if args.verify:
            expected = json.loads(args.expected.read_text(encoding="utf-8"))
            result["verification"] = verify_results(result, expected)
        write_json(args.output, result)
    except (ValueError, OSError, KeyError, TypeError) as error:
        parser.exit(1, f"Graph query failed: {error}\n")
    print(json.dumps(result["query_answers"], indent=2))
    if args.verify:
        checked = result["verification"]
        print(
            f"PASS: {checked['business_queries_checked']} business queries and "
            f"{checked['product_metrics_checked']} product metric records match the reference."
        )
    print(f"Saved results to {args.output}")


if __name__ == "__main__":
    main()
