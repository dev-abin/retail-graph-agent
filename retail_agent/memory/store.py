"""Durable manager-feedback journal; NetworkX remains the runtime retrieval graph."""

import copy
import json
import sqlite3
from contextlib import closing
from datetime import datetime, timezone

from retail_agent.policy import ManagerFeedback, Recommendation


class DecisionStore:
    def __init__(self, path):
        self.path = path

    def records(self):
        if not self.path.exists():
            return []
        with closing(sqlite3.connect(self.path)) as connection:
            exists = connection.execute(
                "SELECT 1 FROM sqlite_master WHERE type='table' AND name='episodes'"
            ).fetchone()
            return (
                [
                    json.loads(row[0])
                    for row in connection.execute(
                        "SELECT record FROM episodes ORDER BY rowid"
                    )
                ]
                if exists
                else []
            )

    def save(self, thread_id, context, proposal, final, feedback, seed_ids, validation):
        Recommendation.model_validate(proposal)
        Recommendation.model_validate(final)
        manager = ManagerFeedback.model_validate(feedback)
        if manager.decision == "reject" or not validation["valid"]:
            raise ValueError(
                "only a validated, accepted/corrected decision can become an episode"
            )
        self.path.parent.mkdir(parents=True, exist_ok=True)
        with closing(sqlite3.connect(self.path)) as connection, connection:
            connection.execute(
                "CREATE TABLE IF NOT EXISTS episodes (episode_id TEXT PRIMARY KEY, thread_id TEXT UNIQUE NOT NULL, record TEXT NOT NULL)"
            )
            connection.execute("BEGIN IMMEDIATE")
            previous = connection.execute(
                "SELECT record FROM episodes WHERE thread_id=?", (thread_id,)
            ).fetchone()
            if previous:
                record = json.loads(previous[0])
                if record["final_decision"] != final or record["feedback"] != feedback:
                    raise ValueError("this review already saved a different decision")
                return record
            ids = list(seed_ids) + [
                row[0] for row in connection.execute("SELECT episode_id FROM episodes")
            ]
            number = (
                max(
                    [
                        int(eid[1:])
                        for eid in ids
                        if eid.startswith("E") and eid[1:].isdigit()
                    ]
                    or [0]
                )
                + 1
            )
            record = {
                "episode_id": f"E{number:02d}",
                "thread_id": thread_id,
                "product_id": context["product_id"],
                "decision_date": context["as_of_date"],
                "recorded_at": datetime.now(timezone.utc).isoformat(),
                "context": copy.deepcopy(context),
                "original_proposal": copy.deepcopy(proposal),
                "final_decision": copy.deepcopy(final),
                "feedback": copy.deepcopy(feedback),
                "validation": copy.deepcopy(validation),
                "outcome": None,
                "is_synthetic": True,
            }
            connection.execute(
                "INSERT INTO episodes VALUES (?, ?, ?)",
                (record["episode_id"], thread_id, json.dumps(record, allow_nan=False)),
            )
            return record


def project_feedback(graph, records, source_file):
    """Rehydrate committed feedback after any graph rebuild. Replay is idempotent."""
    for record in records:
        final = Recommendation.model_validate(record["final_decision"])
        feedback = ManagerFeedback.model_validate(record["feedback"])
        if (
            feedback.decision not in {"accept", "correct"}
            or not record["validation"]["valid"]
        ):
            raise ValueError("feedback journal contains an unapproved/invalid episode")
        context, eid = record["context"], record["episode_id"]
        decision_id, situation_id = (
            f"ManagerDecision:{eid}",
            f"HistoricalSituation:{eid}",
        )
        if (
            decision_id in graph
            and graph.nodes[decision_id]["properties"].get("memory_origin")
            != "manager_feedback"
        ):
            raise ValueError(f"feedback ID collides with a seed episode: {eid}")
        if (
            f"Product:{final.product_id}" not in graph
            or final.product_id != context["product_id"]
        ):
            raise ValueError("feedback product is missing or inconsistent")
        provenance = {
            "source_file": str(source_file),
            "source_record_id": eid,
            "source_id": "synthetic_manager_feedback",
            "recorded_at": record["recorded_at"],
            "manager_id": feedback.manager_id,
            "thread_id": record["thread_id"],
        }
        graph.add_node(
            decision_id,
            type="ManagerDecision",
            provenance=copy.deepcopy(provenance),
            properties={
                "episode_id": eid,
                "product_id": final.product_id,
                "category_id": context["category_id"],
                "decision_date": record["decision_date"],
                "action": final.action,
                "parameters": final.parameters.model_dump(),
                "recorded_reasoning": feedback.reason,
                "original_proposal": record["original_proposal"],
                "memory_origin": "manager_feedback",
                "manager_status": feedback.decision,
                "is_synthetic": True,
            },
        )
        graph.add_node(
            situation_id,
            type="HistoricalSituation",
            provenance=copy.deepcopy(provenance),
            properties={**copy.deepcopy(context), "is_synthetic": True},
        )
        graph.add_edge(
            decision_id,
            f"Product:{final.product_id}",
            type="CONCERNS",
            provenance=copy.deepcopy(provenance),
        )
        graph.add_edge(
            decision_id,
            situation_id,
            type="HAS_SITUATION",
            provenance=copy.deepcopy(provenance),
        )
    graph.graph.update(
        node_count=graph.number_of_nodes(),
        edge_count=graph.number_of_edges(),
        episode_count=sum(
            n["type"] == "ManagerDecision" for _, n in graph.nodes(data=True)
        ),
        feedback_episode_count=len(records),
    )
    return graph
