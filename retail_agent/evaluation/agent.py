"""Run/reuse real Ollama agent demos and verify the persistent feedback loop."""

import argparse
import json
import os
from pathlib import Path

from dotenv import load_dotenv
from langgraph.checkpoint.sqlite import SqliteSaver
from langgraph.types import Command

from retail_agent.agent.resources import AgentResources
from retail_agent.agent.workflow import build_workflow
from retail_agent.common import ROOT, require, write_json
from retail_agent.agent.cli import export_state, initial_state
from retail_agent.policy import validate_recommendation
from retail_agent.memory.retrieval import retrieve


CASES = [
    ("b01-verified", "B01", "discount"),
    ("air-fryer-review", "A01", "advertise"),
    ("fan-review", "F01", "increase_price"),
    ("battery-unchanged", "B03", "keep_unchanged"),
    ("missing-evidence", "A04", None),
]


def run_case(runtime_dir, thread, product_id):
    resources = AgentResources(runtime_dir=runtime_dir)
    config = {"configurable": {"thread_id": thread}, "recursion_limit": 64}
    with SqliteSaver.from_conn_string(
        str(runtime_dir / "checkpoints.sqlite")
    ) as checkpointer:
        workflow = build_workflow(resources, checkpointer)
        previous = workflow.get_state(config)
        reused = bool(previous.values)
        if not reused:
            workflow.invoke(initial_state(product_id, thread), config)
        snapshot = workflow.get_state(config)
        state = snapshot.values
        export_state(state, thread, runtime_dir, snapshot.next)
    return state, reused


def main():
    load_dotenv(ROOT / ".env")
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument(
        "--runtime-dir", type=Path, default=ROOT / "artifacts" / "agent_demo"
    )
    parser.add_argument(
        "--live",
        action="store_true",
        help="required: this may call the configured local model",
    )
    args = parser.parse_args()
    if not args.live:
        parser.error(
            "use --live to run the actual local Ollama model; offline checks are in tests/"
        )
    args.runtime_dir.mkdir(parents=True, exist_ok=True)
    try:
        results = []
        for thread, product_id, action in CASES:
            print(f"Checking {product_id}...", flush=True)
            state, reused = run_case(args.runtime_dir, thread, product_id)
            called = {
                e["name"]
                for e in state["trace"]
                if e["node"] == "tools" and e.get("ok")
            }
            require(
                called
                >= {
                    "get_product_context",
                    "retrieve_similar_decisions",
                    "get_business_rules",
                },
                f"{product_id}: missing real tool calls",
            )
            if action is None:
                require(
                    state["status"] == "insufficient_evidence",
                    f"{product_id}: expected insufficient evidence",
                )
            else:
                require(
                    state["status"] in {"awaiting_review", "saved"},
                    f"{product_id}: failed to reach manager review: {state.get('error')}",
                )
                require(
                    state["proposal"]["action"] == action, f"{product_id}: wrong action"
                )
                require(
                    validate_recommendation(
                        state["proposal"],
                        state["context"],
                        state["retrieval"],
                        state["rules"],
                    )["valid"],
                    f"{product_id}: invalid proposal",
                )
            results.append(
                {
                    "product_id": product_id,
                    "status": state["status"],
                    "action": action,
                    "proposal": state.get("proposal"),
                    "reused_checkpoint": reused,
                    "trace": str(args.runtime_dir / "traces" / f"{thread}.json"),
                }
            )
            print(f"PASS {product_id}: {state['status']}", flush=True)
        # This is explicitly simulated manager feedback against fictional data.
        resources = AgentResources(runtime_dir=args.runtime_dir)
        config = {"configurable": {"thread_id": "b01-verified"}, "recursion_limit": 64}
        feedback = json.loads(
            (ROOT / "examples/correct_b01.json").read_text(encoding="utf-8")
        )
        with SqliteSaver.from_conn_string(
            str(args.runtime_dir / "checkpoints.sqlite")
        ) as checkpointer:
            workflow = build_workflow(resources, checkpointer)
            state = workflow.get_state(config).values
            if state["status"] == "awaiting_review":
                workflow.invoke(Command(resume=feedback), config)
            state = workflow.get_state(config).values
            require(state["status"] == "saved", "manager correction was not saved")
            saved_id = state["saved_episode_id"]
            export_state(state, "b01-verified", args.runtime_dir)
        # Reload from the journal, not the previous graph object/checkpointer.
        fresh = AgentResources(runtime_dir=args.runtime_dir)
        matches = retrieve(fresh.load_view(), "B01")["matches"]
        require(
            matches and matches[0]["episode_id"] == saved_id,
            "saved correction was not retrieved after restart/rebuild",
        )
        print(f"PASS: saved correction {saved_id} retrieved after reload.", flush=True)
        later, reused = run_case(args.runtime_dir, "after-feedback", "B01")
        require(
            later["status"] == "awaiting_review" and later["validation"]["valid"],
            "later agent run failed",
        )
        require(
            saved_id in later["proposal"]["supporting_episode_ids"],
            "later agent did not cite the manager correction",
        )
        report = {
            "status": "passed",
            "provider": "ollama",
            "model": os.getenv("OLLAMA_MODEL"),
            "scenarios": results,
            "feedback_loop": {
                "simulated_manager_feedback": True,
                "saved_episode_id": saved_id,
                "retrieved_after_restart": True,
                "cited_by_later_agent": True,
                "original_proposal": state["proposal"],
                "manager_final_decision": state["final_decision"],
                "later_proposal": later["proposal"],
                "outcome": None,
            },
        }
        write_json(args.runtime_dir / "verification.json", report)
        print(
            f"PASS: later agent cited {saved_id}. Report: {args.runtime_dir / 'verification.json'}",
            flush=True,
        )
    except (ValueError, OSError, KeyError) as error:
        parser.exit(1, f"Agent demo verification failed: {error}\n")


if __name__ == "__main__":
    main()
