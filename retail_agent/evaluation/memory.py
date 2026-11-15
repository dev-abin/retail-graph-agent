"""Compare live LLM extraction and scenario retrieval with independent gold labels."""

import argparse
import json
from pathlib import Path

from retail_agent.common import ROOT, require, write_json
from retail_agent.graph.storage import load_graph
from retail_agent.memory.schema import Episode, validate_source
from retail_agent.memory.retrieval import retrieve


def check_extraction(records, expected, graph):
    actual = {r["episode"]["episode_id"]: r for r in records}
    require(
        len(actual) == len(records) and set(actual) == set(expected),
        "episode coverage differs from gold labels",
    )
    failures = []
    for eid, gold in expected.items():
        record = actual[eid]
        e = Episode.model_validate(record["episode"])
        validate_source(e, eid, record["source"]["text"], graph)
        candidate = e.model_dump(mode="json")
        for field in (
            "episode_id",
            "product_id",
            "decision_date",
            "snapshot",
            "action",
            "parameters",
        ):
            if candidate[field] != gold[field]:
                failures.append(f"{eid}.{field}")
        outcome = candidate["outcome"]
        gold_outcome = gold["outcome"]
        if (outcome is None) != (gold_outcome is None):
            failures.append(f"{eid}.outcome")
        elif outcome:
            for field in (
                "recorded_date",
                "window_start",
                "window_end",
                "units_sold",
                "page_visits",
            ):
                if outcome[field] != gold_outcome[field]:
                    failures.append(f"{eid}.outcome.{field}")
    require(
        not failures, f"extraction differs from authored facts: {', '.join(failures)}"
    )
    return {"status": "passed", "episodes_checked": len(actual)}


def seed_only_graph(graph):
    """Fixed gold labels describe the 15 notes, not an evolving feedback journal."""
    view = graph.copy()
    view.remove_nodes_from(
        [
            node_id
            for node_id, node in graph.nodes(data=True)
            if node.get("provenance", {}).get("source_id")
            == "synthetic_manager_feedback"
        ]
    )
    return view


def check_retrieval(graph, cases):
    results = []
    for case in cases:
        result = retrieve(graph, case["product_id"])
        matches = result["matches"]
        if case.get("status") == "insufficient_evidence":
            require(
                result["status"] == "insufficient_evidence" and not matches,
                f"{case['product_id']}: expected no supported matches",
            )
        else:
            require(
                bool(matches) and matches[0]["episode_id"] == case["top_episode"],
                f"{case['product_id']}: incorrect top episode",
            )
            require(
                all(
                    m["episode_id"] in case["allowed_episodes"]
                    and m["action"] == case["expected_action"]
                    for m in matches
                ),
                f"{case['product_id']}: inappropriate historical situation retrieved",
            )
            if case["cross_product_match_required"]:
                require(
                    any(m["product_id"] != case["product_id"] for m in matches),
                    f"{case['product_id']}: no cross-product retrieval",
                )
        results.append(result)
    return {"status": "passed", "cases_checked": len(cases), "results": results}


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument(
        "--graph", type=Path, default=ROOT / "artifacts" / "memory_graph.json"
    )
    parser.add_argument(
        "--episodes", type=Path, default=ROOT / "artifacts" / "episodes.json"
    )
    parser.add_argument(
        "--output", type=Path, default=ROOT / "artifacts" / "memory_verification.json"
    )
    args = parser.parse_args()
    try:
        graph = seed_only_graph(load_graph(args.graph))
        extraction = json.loads(args.episodes.read_text(encoding="utf-8"))
        require(
            extraction["provider"] == "ollama"
            and all(
                r["extraction"]["provider"] == "ollama" for r in extraction["records"]
            ),
            "live verification requires real Ollama extraction records",
        )
        expected = json.loads(
            (ROOT / "evaluation" / "expected_episodes.json").read_text(encoding="utf-8")
        )["episodes"]
        cases = json.loads(
            (ROOT / "evaluation" / "expected_retrieval.json").read_text(
                encoding="utf-8"
            )
        )["cases"]
        report = {
            "model": extraction["model"],
            "scope": "Authored seed notes only; runtime feedback is checked by python -m retail_agent agent-verify.",
            "extraction": check_extraction(extraction["records"], expected, graph),
            "retrieval": check_retrieval(graph, cases),
        }
        write_json(args.output, report)
    except (ValueError, OSError, KeyError) as error:
        parser.exit(1, f"Memory verification failed: {error}\n")
    print(
        f"PASS: {report['extraction']['episodes_checked']} LLM-extracted episodes match the authored facts."
    )
    for result in report["retrieval"]["results"]:
        print(
            f"PASS seed baseline: {result['product_id']} -> {[m['episode_id'] for m in result['matches']]} ({result['status']})"
        )
    print(args.output)


if __name__ == "__main__":
    main()
