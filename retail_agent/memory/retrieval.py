"""Retrieve comparable situations from the memory graph using transparent feature scoring."""

import argparse
from datetime import date
from pathlib import Path

from retail_agent.common import ROOT, require, write_json
from retail_agent.graph.storage import load_graph
from retail_agent.graph.query import DEFAULT_THRESHOLDS, GraphQueries


def situation_features(snapshot):
    t = DEFAULT_THRESHOLDS
    s = snapshot
    sold, prior = s["last_7d_units_sold"], s["previous_7d_units_sold"]
    visits, purchases = s["last_7d_page_visits"], s["last_7d_purchases"]
    daily = sold / 7
    as_of = date.fromisoformat(s["as_of_date"])
    expiry = (
        (date.fromisoformat(s["batch_expiry_date"]) - as_of).days
        if s["batch_expiry_date"]
        else None
    )
    arrival = (
        (date.fromisoformat(s["replenishment_expected_date"]) - as_of).days
        if s["replenishment_expected_date"]
        else None
    )
    stock_cover = s["available_quantity"] / daily if daily else None
    conversion = 100 * purchases / visits if visits and purchases is not None else None
    growth = 100 * (sold - prior) / prior if prior else None
    expiry_pressure = (
        expiry is not None
        and 0 <= expiry <= t["expiring_within_days"]
        and s["expiring_batch_quantity"] > daily * expiry
    )
    scarce = (
        growth is not None
        and growth >= t["scarcity_min_sales_growth_pct"]
        and stock_cover is not None
        and stock_cover <= t["scarcity_max_stock_days_of_cover"]
        and s["replenishment_status"] == "delayed"
        and arrival is not None
        and arrival >= t["scarcity_min_days_to_replenishment"]
    )
    traffic_known = visits is not None and purchases is not None
    attention = (
        traffic_known
        and visits >= t["healthy_conversion_min_visits_in_window"]
        and visits / 7 <= t["low_traffic_max_visits_per_day"]
        and purchases >= t["healthy_conversion_min_purchases_in_window"]
        and conversion is not None
        and conversion >= t["healthy_conversion_min_pct"]
    )
    if expiry_pressure:
        context = "expiry_pressure"
    elif scarce:
        context = "rising_demand_scarcity_delayed_delivery"
    elif not traffic_known:
        context = "insufficient_evidence"
    elif attention:
        context = "low_traffic_healthy_conversion"
    else:
        context = "no_supported_intervention_signal"
    return {
        "category_id": s["category_id"],
        "context": context,
        "available_quantity": s["available_quantity"],
        "average_daily_units_sold": daily,
        "days_to_expiry": expiry,
        "days_to_replenishment": arrival,
        "stock_days_of_cover": stock_cover,
        "average_daily_visits": visits / 7 if visits is not None else None,
        "conversion_pct": conversion,
        "sales_growth_pct": growth,
    }


def current_situation(graph, product_id):
    node_id = f"Product:{product_id}"
    require(node_id in graph, f"unknown product {product_id}")
    query = GraphQueries(graph)
    metrics = query.product_metrics()[product_id]
    product = graph.nodes[node_id]["properties"]
    batches = query.connected(node_id, "CONTAINS")
    dated = [b for b in batches if b["expiry_date"] is not None]
    nearest = min(dated, key=lambda b: b["expiry_date"]) if dated else None
    # Multiple warehouses can hold batches with the same nearest expiry date.
    expiring_quantity = (
        sum(
            b["available_quantity"]
            for b in dated
            if b["expiry_date"] == nearest["expiry_date"]
        )
        if nearest
        else None
    )
    arrivals = query.connected(node_id, "SUPPLIES")
    arrival = (
        min(arrivals, key=lambda r: r["expected_arrival_date"]) if arrivals else None
    )
    return {
        "product_id": product_id,
        "category_id": product["category_id"],
        "as_of_date": str(query.as_of),
        "unit_price": product["price"],
        "unit_cost": product["cost"],
        "available_quantity": metrics["available_quantity"],
        "last_7d_units_sold": metrics["last_7d_units_sold"],
        "previous_7d_units_sold": metrics["previous_7d_units_sold"],
        "last_7d_page_visits": metrics["last_7d_page_visits"],
        "last_7d_purchases": metrics["last_7d_purchases"],
        "batch_expiry_date": nearest["expiry_date"] if nearest else None,
        "expiring_batch_quantity": expiring_quantity,
        "replenishment_expected_date": arrival["expected_arrival_date"]
        if arrival
        else None,
        "replenishment_status": arrival["status"] if arrival else None,
    }


# Field -> (weight, scale). Score contributions are weight / (1 + distance/scale).
# Outcomes, past actions and product IDs do not affect the score.
SIMILARITY_FIELDS = {
    "expiry_pressure": {
        "days_to_expiry": (2, 7),
        "average_daily_units_sold": (1, 4),
        "available_quantity": (1, 100),
    },
    "low_traffic_healthy_conversion": {
        "average_daily_visits": (2, 20),
        "conversion_pct": (2, 5),
        "available_quantity": (1, 100),
    },
    "rising_demand_scarcity_delayed_delivery": {
        "sales_growth_pct": (1, 100),
        "stock_days_of_cover": (2, 7),
        "days_to_replenishment": (2, 14),
    },
    "no_supported_intervention_signal": {
        "average_daily_units_sold": (1, 4),
        "stock_days_of_cover": (2, 14),
        "conversion_pct": (1, 5),
        "days_to_expiry": (1, 7),
    },
}


def similarity(current, previous):
    fields = SIMILARITY_FIELDS[current["context"]]
    total, weight = 0.0, 0.0
    for name, (importance, scale) in fields.items():
        left, right = current[name], previous[name]
        value = 1.0 if left is None and right is None else 0.0
        if left is not None and right is not None:
            value = 1 / (1 + abs(left - right) / scale)
        total += importance * value
        weight += importance
    return total / weight


def retrieve(graph, product_id, top_k=3, minimum_score=0.55):
    require(top_k > 0 and 0 <= minimum_score <= 1, "invalid retrieval limits")
    snapshot = current_situation(graph, product_id)
    current = situation_features(snapshot)
    result = {
        "product_id": product_id,
        "as_of_date": snapshot["as_of_date"],
        "current_situation": snapshot,
        "features": current,
        "matches": [],
    }
    if current["context"] == "insufficient_evidence":
        result.update(
            status="insufficient_evidence",
            reason="Traffic/purchase evidence is missing and no independently supported expiry or scarcity context is present.",
        )
        return result
    matches = []
    for node_id, node in graph.nodes(data=True):
        if node["type"] != "ManagerDecision":
            continue
        decision = node["properties"]
        # Committed manager feedback from an earlier run on this same simulated
        # business day is eligible. Seed notes must still precede the snapshot.
        if decision["decision_date"] > snapshot["as_of_date"] or (
            decision["decision_date"] == snapshot["as_of_date"]
            and decision.get("memory_origin") != "manager_feedback"
        ):
            continue
        situations = [
            target
            for _, target, edge in graph.out_edges(node_id, data=True)
            if edge["type"] == "HAS_SITUATION"
        ]
        require(
            len(situations) == 1,
            f"{node_id}: expected exactly one historical situation",
        )
        historical = graph.nodes[situations[0]]["properties"]
        previous = situation_features(historical)
        if (
            previous["category_id"] != current["category_id"]
            or previous["context"] != current["context"]
        ):
            continue
        score = similarity(current, previous)
        if score < minimum_score:
            continue
        outcomes = [
            graph.nodes[target]["properties"]
            for _, target, edge in graph.out_edges(node_id, data=True)
            if edge["type"] == "HAS_OUTCOME"
        ]
        matches.append(
            {
                "episode_id": decision["episode_id"],
                "product_id": decision["product_id"],
                "score": round(score, 6),
                "decision_date": decision["decision_date"],
                "source_type": (
                    "manager_correction"
                    if decision.get("manager_status", "correct") == "correct"
                    and decision.get("memory_origin") == "manager_feedback"
                    else "past_decision"
                ),
                "matched_context": current["context"],
                "similarity_fields": list(SIMILARITY_FIELDS[current["context"]]),
                "action": decision["action"],
                "parameters": decision["parameters"],
                "recorded_reasoning": decision["recorded_reasoning"],
                "historical_situation": historical,
                "outcome": outcomes[0] if outcomes else None,
                "source": node["provenance"],
            }
        )
    matches.sort(key=lambda row: (-row["score"], row["episode_id"]))
    result["matches"] = matches[:top_k]
    result["status"] = "matched" if result["matches"] else "insufficient_evidence"
    result["reason"] = (
        "Matched category and historical situation; ranked by numeric similarity."
        if matches
        else "No comparable historical situation met the minimum score."
    )
    return result


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument(
        "--graph", type=Path, default=ROOT / "artifacts" / "memory_graph.json"
    )
    parser.add_argument("--product", default="B01")
    parser.add_argument("--top-k", type=int, default=3)
    parser.add_argument(
        "--output", type=Path, default=ROOT / "artifacts" / "retrieval_result.json"
    )
    args = parser.parse_args()
    try:
        result = retrieve(load_graph(args.graph), args.product, args.top_k)
        write_json(args.output, result)
    except (ValueError, OSError, KeyError) as error:
        parser.exit(1, f"Episode retrieval failed: {error}\n")
    print(f"{args.product}: {result['status']} ({result['features']['context']})")
    for match in result["matches"]:
        print(
            f"  {match['episode_id']} / {match['product_id']}: {match['action']}, score={match['score']}"
        )
    print(args.output)


if __name__ == "__main__":
    main()
