"""Attach validated LLM-extracted historical episodes to a copy of the business graph."""

import argparse
import copy
import json
from pathlib import Path

from retail_agent.common import ROOT, digest, require
from retail_agent.graph.storage import load_graph, save_graph
from retail_agent.memory.schema import Episode, validate_source
from retail_agent.memory.store import DecisionStore, project_feedback


def add_episodes(business_graph, records):
    graph = copy.deepcopy(business_graph)
    seen, note_sources = set(), []
    for record in records:
        episode = Episode.model_validate(record["episode"])
        source = record["source"]
        require(
            episode.episode_id not in seen, f"duplicate episode {episode.episode_id}"
        )
        seen.add(episode.episode_id)
        path = (ROOT / source["file"]).resolve()
        require(
            path.is_relative_to((ROOT / "raw" / "manager_notes").resolve()),
            "note source is outside manager_notes",
        )
        text = path.read_text(encoding="utf-8")
        require(
            text == source["text"] and digest(text) == source["sha256"],
            f"source changed: {source['file']}; extract again",
        )
        validate_source(episode, path.stem, text, business_graph)
        data = episode.model_dump(mode="json")
        eid = episode.episode_id
        category = graph.nodes[f"Product:{episode.product_id}"]["properties"][
            "category_id"
        ]
        provenance = {
            "source_file": source["file"],
            "source_sha256": source["sha256"],
            "source_record_id": eid,
            "source_id": "synthetic_manager_notes_v1",
            "extraction": record["extraction"],
        }
        decision_id, situation_id = (
            f"ManagerDecision:{eid}",
            f"HistoricalSituation:{eid}",
        )
        graph.add_node(
            decision_id,
            type="ManagerDecision",
            provenance=copy.deepcopy(provenance),
            properties={
                "episode_id": eid,
                "product_id": episode.product_id,
                "category_id": category,
                "decision_date": data["decision_date"],
                "action": episode.action,
                "parameters": data["parameters"],
                "recorded_reasoning": episode.recorded_reasoning,
                "action_source_passage": episode.action_source_passage,
                "is_synthetic": True,
            },
        )
        graph.add_node(
            situation_id,
            type="HistoricalSituation",
            provenance=copy.deepcopy(provenance),
            properties={
                **data["snapshot"],
                "as_of_date": data["decision_date"],
                "product_id": episode.product_id,
                "category_id": category,
                "source_passage": episode.situation,
                "is_synthetic": True,
            },
        )
        edges = [
            (decision_id, f"Product:{episode.product_id}", "CONCERNS"),
            (decision_id, situation_id, "HAS_SITUATION"),
        ]
        if episode.outcome is not None:
            outcome_id = f"Outcome:{eid}"
            graph.add_node(
                outcome_id,
                type="Outcome",
                provenance=copy.deepcopy(provenance),
                properties={
                    **data["outcome"],
                    "causal_effect_established": False,
                    "is_synthetic": True,
                },
            )
            edges.append((decision_id, outcome_id, "HAS_OUTCOME"))
        for source_id, target, relation in edges:
            graph.add_edge(
                source_id, target, type=relation, provenance=copy.deepcopy(provenance)
            )
        note_sources.append({"file": source["file"], "sha256": source["sha256"]})
    graph.graph.update(
        node_count=graph.number_of_nodes(),
        edge_count=graph.number_of_edges(),
        episode_count=len(seen),
        manager_note_sources=note_sources,
    )
    return graph


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument(
        "--graph", type=Path, default=ROOT / "artifacts" / "knowledge_graph.json"
    )
    parser.add_argument(
        "--episodes", type=Path, default=ROOT / "artifacts" / "episodes.json"
    )
    parser.add_argument(
        "--output", type=Path, default=ROOT / "artifacts" / "memory_graph.json"
    )
    parser.add_argument(
        "--feedback-db",
        type=Path,
        default=ROOT / "artifacts" / "agent" / "episodes.sqlite",
    )
    args = parser.parse_args()
    try:
        require(
            args.episodes.exists(),
            f"{args.episodes} not found; run python -m retail_agent notes-extract first",
        )
        records = json.loads(args.episodes.read_text(encoding="utf-8"))["records"]
        require(bool(records), "no episodes to import")
        graph = add_episodes(load_graph(args.graph), records)
        graph = project_feedback(
            graph, DecisionStore(args.feedback_db).records(), args.feedback_db
        )
        save_graph(args.output, graph)
    except (ValueError, OSError, KeyError) as error:
        parser.exit(1, f"Memory graph build failed: {error}\n")
    print(
        f"Saved {graph.graph['episode_count']} episodes: {graph.number_of_nodes()} nodes, {graph.number_of_edges()} relationships."
    )
    print(args.output)


if __name__ == "__main__":
    main()
