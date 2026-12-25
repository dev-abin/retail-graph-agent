"""Start, inspect or resume the local retail recommendation agent."""

import argparse
import json
import re
import sys
import textwrap
from pathlib import Path

from dotenv import load_dotenv
from langchain_core.messages import HumanMessage, messages_to_dict
from langgraph.checkpoint.sqlite import SqliteSaver
from langgraph.types import Command

from retail_agent.agent.resources import AgentResources
from retail_agent.agent.workflow import build_workflow
from retail_agent.common import ROOT, require, write_json
from retail_agent.policy import describe_action


def initial_state(product_id, thread_id):
    return {
        "product_id": product_id,
        "thread_id": thread_id,
        "messages": [
            HumanMessage(
                content=f"Review product {product_id} and recommend what we should do. Call all three read tools."
            )
        ],
        "trace": [],
        "status": "started",
        "tool_rounds": 0,
        "repairs": 0,
    }


def export_state(state, thread_id, runtime_dir, pending=()):
    output = {k: v for k, v in state.items() if k not in {"messages", "__interrupt__"}}
    output["messages"] = messages_to_dict(state.get("messages", []))
    output["pending_nodes"] = list(pending)
    path = runtime_dir / "traces" / f"{thread_id}.json"
    write_json(path, output)
    return path


def summary(state):
    """The parts of a review a manager needs; the trace file has everything."""
    now, result = state.get("context"), state.get("result")
    if not now or not result:
        return []
    margin = 100 * (now["unit_price"] - now["unit_cost"]) / now["unit_price"]
    lines = [
        f"Today:     {now['product_id']} at INR {now['unit_price']:g} ({margin:.1f}% margin), "
        f"{now['available_quantity']} in stock, {now['last_7d_units_sold']} sold last week"
    ]
    if now["batch_expiry_date"]:
        lines.append(
            f"           {now['expiring_batch_quantity']} units expire on {now['batch_expiry_date']}"
        )
    if result["status"] == "insufficient_evidence":
        return [*lines, f"No recommendation: {result['reason']}"]
    decision = result.get("final_decision") or result["recommendation"]
    label = "Decided:  " if "final_decision" in result else "Recommend:"
    lines.append(
        f"{label} {describe_action(decision['action'], decision['parameters'])}"
    )
    money = result["validation"]["calculations"]
    if money:
        lines.append(
            f"           new price INR {money['new_price']:g}, margin {money['gross_margin_pct']:.1f}%"
        )
    lines.append(f"Why:       {decision['explanation']}")
    for match in result["supporting_episodes"]:
        if match["episode_id"] in decision["supporting_episode_ids"]:
            kind = match["source_type"].replace("_", " ")
            lines.append(
                f"Based on:  {match['episode_id']}, {kind} on {match['decision_date']}: "
                f"{match['product_id']} {describe_action(match['action'], match['parameters'])}"
            )
    lines += [f"Note:      {text}" for text in result["validation"]["warnings"]]
    return lines


def main():
    if hasattr(sys.stdout, "reconfigure"):
        # Model text can contain symbols an older Windows console cannot print.
        sys.stdout.reconfigure(errors="replace")
    load_dotenv(ROOT / ".env")
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("command", choices=["start", "resume", "show"])
    parser.add_argument(
        "--thread", required=True, help="stable review ID; use the same ID to resume"
    )
    parser.add_argument("--product", help="required for start, e.g. B01")
    parser.add_argument(
        "--feedback", type=Path, help="JSON manager feedback file for resume"
    )
    parser.add_argument(
        "--runtime-dir", type=Path, default=ROOT / "artifacts" / "agent"
    )
    args = parser.parse_args()
    try:
        require(
            bool(re.fullmatch(r"[A-Za-z0-9_-]{1,64}", args.thread)),
            "thread must be a short filename-safe identifier",
        )
        resources = AgentResources(runtime_dir=args.runtime_dir)
        args.runtime_dir.mkdir(parents=True, exist_ok=True)
        config = {"configurable": {"thread_id": args.thread}, "recursion_limit": 64}
        with SqliteSaver.from_conn_string(
            str(args.runtime_dir / "checkpoints.sqlite")
        ) as checkpointer:
            workflow = build_workflow(resources, checkpointer)
            previous = workflow.get_state(config)
            if args.command == "start":
                require(
                    not previous.values,
                    "thread already exists; use show/resume or a new thread ID",
                )
                require(
                    args.product is not None
                    and f"Product:{args.product}" in resources.graph,
                    "start requires a known --product",
                )
                workflow.invoke(initial_state(args.product, args.thread), config)
            elif args.command == "resume":
                require(
                    bool(previous.values) and bool(previous.next),
                    "thread has no pending work",
                )
                if "manager_review" in previous.next:
                    require(
                        args.feedback is not None,
                        "manager review requires --feedback JSON",
                    )
                    feedback = json.loads(args.feedback.read_text(encoding="utf-8"))
                    workflow.invoke(Command(resume=feedback), config)
                else:
                    require(
                        args.feedback is None,
                        "pending execution recovery does not take manager feedback",
                    )
                    workflow.invoke(None, config)
            else:
                require(bool(previous.values), "unknown thread")
            snapshot = workflow.get_state(config)
            state = snapshot.values
            trace_path = export_state(
                state, args.thread, args.runtime_dir, snapshot.next
            )
        print(f"{args.thread}: {state['status']}")
        for line in summary(state):
            print(textwrap.fill(line, width=88, subsequent_indent=" " * 11))
        if state.get("saved_episode_id"):
            print(
                f"Saved manager decision as {state['saved_episode_id']}; outcome is unknown."
            )
        if state.get("feedback_errors"):
            print("Feedback errors: " + "; ".join(state["feedback_errors"]))
        if state.get("error") and state["status"] in {"failed", "stale_review"}:
            print(state["error"])
        trace_path = trace_path.resolve()
        if trace_path.is_relative_to(ROOT):
            trace_path = trace_path.relative_to(ROOT)
        print(f"Full details: {trace_path.as_posix()}")
        if state["status"] in {"failed", "stale_review"}:
            parser.exit(1)
    except (ValueError, OSError, KeyError) as error:
        parser.exit(1, f"Agent run failed: {error}\n")


if __name__ == "__main__":
    main()
