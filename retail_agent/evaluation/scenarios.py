"""Load the decision scenarios, check they are usable and write the readable page.

Runs the real retrieval and validation code but never calls a model:
python -m retail_agent.evaluation.scenarios
"""

import copy
import json
from datetime import date, timedelta

from retail_agent.agent.tools import compact_retrieval
from retail_agent.common import ROOT, digest, require
from retail_agent.graph.build import build_graph
from retail_agent.memory.build import add_episodes
from retail_agent.memory.retrieval import current_situation, retrieve
from retail_agent.policy import (
    UNITS,
    describe_action,
    load_rules,
    validate_recommendation,
)

SCENARIOS = ROOT / "evaluation" / "scenarios.json"
REVIEW_PAGE = ROOT / "evaluation" / "SCENARIOS.md"


def load_scenarios():
    return json.loads(SCENARIOS.read_text(encoding="utf-8"))


def seed_records():
    """The 15 notes with their hand-written expected facts; no extraction model."""
    path = ROOT / "evaluation" / "expected_episodes.json"
    records = []
    for eid, episode in json.loads(path.read_text(encoding="utf-8"))[
        "episodes"
    ].items():
        file = f"raw/manager_notes/{eid}.md"
        text = (ROOT / file).read_text(encoding="utf-8")
        records.append(
            {
                "episode": episode,
                "source": {"file": file, "text": text, "sha256": digest(text)},
                "extraction": {"provider": "hand_labelled"},
            }
        )
    return records


def days_from(day, offset):
    return None if offset is None else str(day + timedelta(days=offset))


def set_today(graph, product_id, today):
    """Replace one product's current facts so normal graph queries read the scenario."""
    as_of = date.fromisoformat(graph.graph["as_of_date"])
    product = f"Product:{product_id}"
    graph.nodes[product]["properties"].update(
        price=today["unit_price"], cost=today["unit_cost"]
    )
    old = {"InventoryBatch", "Replenishment"}
    graph.remove_nodes_from(
        [n for n in list(graph.predecessors(product)) if graph.nodes[n]["type"] in old]
    )
    expiring = today["expiring_batch_quantity"]
    batches = [(today["available_quantity"], None)]
    if expiring is not None:
        batches = [(expiring, days_from(as_of, today["days_to_expiry"]))]
        require(expiring == today["available_quantity"], "use a single batch")
    for quantity, expiry in batches:
        graph.add_node(
            "InventoryBatch:SCENARIO",
            type="InventoryBatch",
            properties={"available_quantity": quantity, "expiry_date": expiry},
        )
        graph.add_edge("InventoryBatch:SCENARIO", product, type="CONTAINS")
    if today["days_to_replenishment"] is not None:
        graph.add_node(
            "Replenishment:SCENARIO",
            type="Replenishment",
            properties={
                "expected_arrival_date": days_from(
                    as_of, today["days_to_replenishment"]
                ),
                "status": today["replenishment_status"],
            },
        )
        graph.add_edge("Replenishment:SCENARIO", product, type="SUPPLIES")
    visits = today["last_7d_page_visits"]
    for back in range(1, 15):
        day = as_of - timedelta(days=back)
        row = graph.nodes[f"DailyPerformance:DP_{product_id}_{day:%Y%m%d}"]
        recent = back <= 7
        sold = today["last_7d_units_sold" if recent else "previous_7d_units_sold"]
        share = sold // 7 + ((back - 1) % 7 < sold % 7)
        row["properties"]["units_sold"] = share
        if recent:
            row["properties"].update(
                purchases=None if visits is None else share,
                page_visits=None
                if visits is None
                else visits // 7 + (back - 1 < visits % 7),
            )


def add_history(graph, number, past):
    as_of = date.fromisoformat(graph.graph["as_of_date"])
    decided = as_of - timedelta(days=past["days_ago"])
    eid, facts = f"E{number}", past["situation"]
    category = graph.nodes[f"Product:{past['product_id']}"]["properties"]["category_id"]
    shared = {"product_id": past["product_id"], "category_id": category}
    provenance = {"source_file": "evaluation/scenarios.json"}
    decision = {
        **shared,
        "episode_id": eid,
        "decision_date": str(decided),
        "action": past["action"],
        "parameters": past["parameters"],
        "recorded_reasoning": past["reason"],
    }
    if past["source"] == "manager_correction":
        decision["memory_origin"] = "manager_feedback"
    situation = {
        **shared,
        **{k: v for k, v in facts.items() if not k.startswith("days_to")},
        "as_of_date": str(decided),
        "last_7d_purchases": facts["last_7d_units_sold"],
        "batch_expiry_date": days_from(decided, facts["days_to_expiry"]),
        "replenishment_expected_date": days_from(
            decided, facts["days_to_replenishment"]
        ),
    }
    nodes = [
        ("ManagerDecision", None, decision),
        ("HistoricalSituation", "HAS_SITUATION", situation),
    ]
    if "outcome" in past:
        outcome = {
            "recorded_date": str(decided + timedelta(days=7)),
            "window_start": str(decided),
            "window_end": str(decided + timedelta(days=6)),
            "units_sold": past["outcome"]["units_sold"],
            "page_visits": past["outcome"]["page_visits"],
            "source_passage": past["outcome"]["text"],
        }
        nodes.append(("Outcome", "HAS_OUTCOME", outcome))
    for label, relation, properties in nodes:
        graph.add_node(
            f"{label}:{eid}", type=label, provenance=provenance, properties=properties
        )
        if relation:
            graph.add_edge(f"ManagerDecision:{eid}", f"{label}:{eid}", type=relation)


def scenario_graph(seed, scenario):
    graph = copy.deepcopy(seed)
    set_today(graph, scenario["product_id"], scenario["today"])
    for number, past in enumerate(scenario["extra_history"], 16):
        add_history(graph, number, past)
    return graph


def prepare(seed, scenario):
    """Return exactly what the agent's tools would return for this scenario."""
    graph, pid = scenario_graph(seed, scenario), scenario["product_id"]
    return current_situation(graph, pid), compact_retrieval(retrieve(graph, pid))


def is_acceptable(scenario, action, parameters):
    """An answer passes if it matches one acceptable action and all its ranges."""
    for option in scenario["acceptable"]:
        ranges = {k: v for k, v in option.items() if k != "action"}
        if option["action"] == action and all(
            parameters.get(name) is not None and low <= parameters[name] <= high
            for name, (low, high) in ranges.items()
        ):
            return True
    return False


def check(scenario, context, retrieval, rules):
    """Problems that would make a scenario unfair or impossible to answer."""
    problems = []
    today = scenario["today"]
    for field in ("unit_price", "unit_cost", "available_quantity"):
        if context[field] != today[field]:
            problems.append(f"{field} was not applied")
    for field in ("last_7d_units_sold", "last_7d_page_visits"):
        if context[field] != today[field]:
            problems.append(f"{field} was not applied")
    matches = retrieval["matches"]
    found = {m["episode_id"] for m in matches}
    for number in range(16, 16 + len(scenario["extra_history"])):
        if f"E{number}" not in found:
            problems.append(f"added past decision E{number} is not retrieved")
    for option in scenario["acceptable"]:
        if option["action"] == "insufficient_evidence":
            if matches:
                problems.append("evidence was found but the answer says none")
            continue
        if not matches:
            continue  # allowed only next to insufficient_evidence, checked below
        cited = [m["episode_id"] for m in matches if m["action"] == option["action"]]
        for end in (0, 1):
            proposal = {
                "product_id": scenario["product_id"],
                "action": option["action"],
                "parameters": {k: v[end] for k, v in option.items() if k != "action"},
                "supporting_episode_ids": cited or sorted(found),
                "explanation": "check",
            }
            errors = validate_recommendation(proposal, context, retrieval, rules)
            problems.extend(errors["errors"])
    actions = {o["action"] for o in scenario["acceptable"]}
    if not matches and "insufficient_evidence" not in actions:
        problems.append("nothing is retrieved, so the answer cannot be given")
    return problems


def describe(facts):
    margin = 100 * (facts["unit_price"] - facts["unit_cost"]) / facts["unit_price"]
    visits = facts["last_7d_page_visits"]
    sold = facts["last_7d_units_sold"]
    parts = [
        f"INR {facts['unit_price']} ({margin:.1f}% margin)",
        f"{facts['available_quantity']} in stock",
        f"{sold} sold last week, {facts['previous_7d_units_sold']} the week before",
        "visits not recorded"
        if visits is None
        else f"{visits} visits ({100 * sold / visits:.1f}% buy)",
    ]
    if facts["days_to_expiry"] is not None:
        parts.append(f"expires in {facts['days_to_expiry']} days")
    if facts["days_to_replenishment"] is not None:
        parts.append(
            f"{facts['replenishment_status']} delivery in {facts['days_to_replenishment']} days"
        )
    return "; ".join(parts)


def describe_option(option):
    words = []
    for name, (low, high) in ((k, v) for k, v in option.items() if k != "action"):
        if name == "review_after_days":
            words.append(f"review within {high} days")
        elif name == "duration_days":
            words.append(f"for up to {high} days")
        else:
            words.append(UNITS[name].replace("{:g}", f"{low:g} to {high:g}"))
    name = option["action"].replace("_", " ")
    return f"**{name}**" + (f", {', '.join(words)}" if words else "")


def review_page(document, prepared):
    lines = [
        "# Decision scenarios",
        "",
        "32 made-up situations used to compare the agent with simpler approaches",
        "([results](RESULTS.md)). The accepted answers were set before any model ran.",
        f"Today is {document['as_of_date']} in every scenario.",
        "",
        "*dev* scenarios were used to improve the agent; *test* scenarios were held back.",
        "This page is generated from `scenarios.json` by",
        "`python -m retail_agent.evaluation.scenarios`.",
        "",
        "## The rules behind the answers",
        "",
        *(f"{n}. {text}" for n, text in document["principles"].items()),
    ]
    group = None
    for scenario in document["scenarios"]:
        if scenario["group"] != group:
            group = scenario["group"]
            lines += ["", f"## {group.replace('_', ' ').capitalize()}"]
        _, retrieval = prepared[scenario["id"]]
        lines += [
            "",
            f"### {scenario['id']}: {scenario['title']} ({scenario['product_id']}, {scenario['split']})",
            "",
            f"- **Today:** {describe(scenario['today'])}",
        ]
        extra = {f"E{n}": p for n, p in enumerate(scenario["extra_history"], 16)}
        for match in retrieval["matches"]:
            text = f"- **Past decision {match['episode_id']}** ({match['product_id']}, similarity {match['score']:.2f}): {describe_action(match['action'], match['parameters'])}"
            past = extra.get(match["episode_id"])
            if past:
                kind = past["source"].replace("_", " ")
                text += f'. Added {kind}, {past["days_ago"]} day{"" if past["days_ago"] == 1 else "s"} ago: "{past["reason"]}"'
                if "outcome" in past:
                    text += f" Result: {past['outcome']['text']}"
            lines.append(text)
        if not retrieval["matches"]:
            lines.append("- **Past decisions:** nothing comparable found")
        answer = " or ".join(describe_option(o) for o in scenario["acceptable"])
        lines += [
            f"- **Accepted answer:** {answer}",
            f"- **Why (rule {scenario['principle']}):** {scenario['why']}",
        ]
    return "\n".join(lines) + "\n"


def main():
    document, rules, seed = (
        load_scenarios(),
        load_rules(),
        add_episodes(build_graph(), seed_records()),
    )
    prepared, failed = {}, 0
    for scenario in document["scenarios"]:
        context, retrieval = prepare(seed, scenario)
        prepared[scenario["id"]] = context, retrieval
        problems = check(scenario, context, retrieval, rules)
        failed += bool(problems)
        found = [(m["episode_id"], m["action"]) for m in retrieval["matches"]]
        print(scenario["id"], retrieval["features"]["context"], found, *problems)
    if failed:
        raise SystemExit(f"{failed} scenarios have problems")
    REVIEW_PAGE.write_text(
        review_page(document, prepared), encoding="utf-8", newline="\n"
    )
    print(f"{len(prepared)} scenarios are usable. Saved {REVIEW_PAGE}")


if __name__ == "__main__":
    main()
