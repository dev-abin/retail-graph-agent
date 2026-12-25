"""LangGraph routing, validation and persistent manager review."""

import copy
import json

from langchain_core.messages import HumanMessage, SystemMessage, ToolMessage
from langgraph.graph import END, START, StateGraph
from langgraph.types import interrupt

from retail_agent.agent.model import make_model
from retail_agent.agent.prompts import DRAFT_PROMPT, SYSTEM_PROMPT
from retail_agent.agent.state import AgentState
from retail_agent.agent.tools import build_tools
from retail_agent.common import require
from retail_agent.memory.retrieval import current_situation
from retail_agent.policy import (
    ManagerFeedback,
    Recommendation,
    limits_today,
    load_rules,
    validate_recommendation,
)


def readable_json(message):
    try:
        value = json.loads(message.content)
    except (AttributeError, TypeError, ValueError):
        return {}
    return value if isinstance(value, dict) else {}


def build_workflow(
    resources, checkpointer, model=None, max_tool_rounds=6, max_repairs=2
):
    model = make_model() if model is None else model

    tools = build_tools(resources)
    tools_by_name = {item.name: item for item in tools}
    keys = {
        "get_product_context": "context",
        "retrieve_similar_decisions": "retrieval",
        "get_business_rules": "rules",
    }
    bound_model = model.bind_tools(tools)
    draft_model = model.with_structured_output(
        Recommendation, method="json_schema", include_raw=True
    )

    def agent(state):
        rounds = state.get("tool_rounds", 0)
        if rounds >= max_tool_rounds:
            return {
                "status": "failed",
                "error": "Tool round limit reached; no recommendation was accepted.",
                "trace": [{"node": "agent", "event": "tool_limit"}],
            }
        try:
            response = bound_model.invoke(
                [SystemMessage(content=SYSTEM_PROMPT), *state["messages"]]
            )
            return {
                "messages": [response],
                "tool_rounds": rounds + 1,
                "trace": [
                    {
                        "node": "agent",
                        "tool_names": [c["name"] for c in response.tool_calls],
                    }
                ],
            }
        except Exception as error:
            return {
                "status": "failed",
                "error": f"Model call failed: {error}",
                "trace": [{"node": "agent", "event": "model_error"}],
            }

    def route_agent(state):
        if state.get("status") == "failed":
            return END
        if state["messages"][-1].tool_calls:
            return "tools"
        return (
            "check_evidence"
            if all(state.get(k) for k in keys.values())
            else "request_tools"
        )

    def request_tools(state):
        missing = [name for name, key in keys.items() if not state.get(key)]
        return {
            "messages": [
                HumanMessage(
                    content=f"Call the missing required tools now: {missing}. Product: {state['product_id']}."
                )
            ]
        }

    def execute_tools(state):
        changes, messages, trace = {}, [], []
        for call in state["messages"][-1].tool_calls:
            try:
                name, arguments = call["name"], call["args"]
                require(name in tools_by_name, f"unknown tool {name}")
                if name != "get_business_rules":
                    require(
                        arguments.get("product_id") == state["product_id"],
                        "tool must use the reviewed product ID",
                    )
                observation = tools_by_name[name].invoke(arguments)
                changes[keys[name]] = observation
                trace.append(
                    {
                        "node": "tools",
                        "name": name,
                        "arguments": arguments,
                        "result": observation,
                        "ok": True,
                    }
                )
            except (ValueError, KeyError) as error:
                observation = {"error": str(error)}
                trace.append(
                    {
                        "node": "tools",
                        "name": call["name"],
                        "ok": False,
                        "error": str(error),
                    }
                )
            messages.append(
                ToolMessage(
                    content=json.dumps(observation),
                    tool_call_id=call["id"],
                    name=call["name"],
                )
            )
        return {**changes, "messages": messages, "trace": trace}

    def route_tools(state):
        return "check_evidence" if all(state.get(k) for k in keys.values()) else "agent"

    def check_evidence(state):
        retrieval = state["retrieval"]
        if retrieval["status"] != "matched" or not retrieval["matches"]:
            result = {
                "status": "insufficient_evidence",
                "product_id": state["product_id"],
                "reason": retrieval["reason"],
                "current_situation": state["context"],
                "supporting_episodes": [],
            }
            return {
                "status": "insufficient_evidence",
                "result": result,
                "trace": [{"node": "check_evidence", "supported": False}],
            }
        return {
            "status": "drafting",
            "trace": [{"node": "check_evidence", "supported": True}],
        }

    def draft(state):
        payload = {
            "current": state["context"],
            "retrieved": state["retrieval"],
            "rules": state["rules"],
            "limits_today": limits_today(state["context"], state["rules"]),
            "previous_proposal": state.get("proposal"),
            "validation_errors": state.get("validation", {}).get("errors", []),
        }
        try:
            response = draft_model.invoke(
                [
                    SystemMessage(content=DRAFT_PROMPT),
                    HumanMessage(content=json.dumps(payload)),
                ]
            )
            parsed = response.get("parsed")
            if parsed is not None:
                proposal = (
                    parsed.model_dump()
                    if isinstance(parsed, Recommendation)
                    else parsed
                )
                error = None
            else:
                # Keep readable JSON so the validator can name the exact problem.
                proposal, error = readable_json(response.get("raw")), None
                if not proposal:
                    error = "the reply was not complete JSON; answer more briefly"
            return {
                "proposal": proposal,
                "error": error or "",
                "trace": [
                    {"node": "draft", "proposal": proposal, "parsing_error": error}
                ],
            }
        except Exception as error:
            return {
                "proposal": {},
                "error": str(error),
                "trace": [{"node": "draft", "error": str(error)}],
            }

    def validate(state):
        validation = validate_recommendation(
            state["proposal"], state["context"], state["retrieval"], state["rules"]
        )
        if state.get("error"):
            validation = {"valid": False, "errors": [state["error"]]}
        if validation["valid"]:
            result = {
                "status": "awaiting_review",
                "recommendation": state["proposal"],
                "validation": validation,
                "current_situation": state["context"],
                "supporting_episodes": state["retrieval"]["matches"],
                "evidence": {
                    "metrics": state["retrieval"]["features"],
                    "policy_calculations": validation["calculations"],
                    "business_sources": resources.graph.graph["sources"],
                },
                "execution": "local_simulation_only",
            }
            return {
                "status": "awaiting_review",
                "validation": validation,
                "result": result,
                "trace": [{"node": "validate_recommendation", **validation}],
            }
        repairs = state.get("repairs", 0) + 1
        status = "repairing" if repairs <= max_repairs else "failed"
        return {
            "status": status,
            "repairs": repairs,
            "validation": validation,
            "error": "; ".join(validation["errors"]),
            "trace": [{"node": "validate_recommendation", **validation}],
        }

    def manager_review(state):
        feedback = interrupt(
            {
                "recommendation": state["result"],
                "feedback_errors": state.get("feedback_errors", []),
                "instructions": "Submit accept/correct/reject with manager_id; corrections require parameters and reason.",
            }
        )
        return {
            "feedback_input": feedback,
            "trace": [{"node": "manager_review", "feedback_received": True}],
        }

    def validate_feedback(state):
        attempts = state.get("feedback_attempts", 0) + 1
        try:
            feedback = ManagerFeedback.model_validate(state["feedback_input"])
            if feedback.decision == "reject":
                return {
                    "status": "rejected",
                    "feedback": feedback.model_dump(),
                    "result": {**state["result"], "status": "rejected"},
                    "trace": [{"node": "validate_feedback", "status": "rejected"}],
                }
            current = current_situation(resources.load_view(), state["product_id"])
            rules = load_rules(resources.rules_path)
            if current != state["context"] or rules != state["rules"]:
                return {
                    "status": "stale_review",
                    "error": "Business facts or policy changed; start a new review.",
                    "trace": [{"node": "validate_feedback", "status": "stale_review"}],
                }
            final = copy.deepcopy(state["proposal"])
            if feedback.decision == "correct":
                final.update(
                    action=feedback.action,
                    parameters=feedback.parameters.model_dump(),
                    explanation=feedback.reason,
                )
            final = Recommendation.model_validate(final).model_dump()
            validation = validate_recommendation(
                final,
                current,
                state["retrieval"],
                rules,
                manager_decision=True,
            )
            require(validation["valid"], "; ".join(validation["errors"]))
            return {
                "status": "ready_to_save",
                "feedback": feedback.model_dump(),
                "final_decision": final,
                "final_validation": validation,
                "feedback_attempts": attempts,
                "feedback_errors": [],
                "trace": [{"node": "validate_feedback", **validation}],
            }
        except ValueError as error:
            return {
                "status": "invalid_feedback" if attempts < 3 else "failed",
                "feedback_errors": [str(error)],
                "feedback_attempts": attempts,
                "error": str(error),
                "trace": [
                    {"node": "validate_feedback", "valid": False, "error": str(error)}
                ],
            }

    def save_episode(state):
        # Idempotent transaction: a checkpoint replay cannot duplicate this decision.
        graph = resources.load_view()
        current = current_situation(graph, state["product_id"])
        require(
            current == state["context"]
            and load_rules(resources.rules_path) == state["rules"],
            "facts/policy changed before save",
        )
        ids = [
            n["properties"]["episode_id"]
            for _, n in graph.nodes(data=True)
            if n["type"] == "ManagerDecision"
        ]
        record = resources.store.save(
            state["thread_id"],
            state["context"],
            state["proposal"],
            state["final_decision"],
            state["feedback"],
            ids,
            state["final_validation"],
        )
        resources.refresh_projection()
        return {
            "status": "saved",
            "saved_episode_id": record["episode_id"],
            "result": {
                "status": "saved",
                "original_proposal": state["proposal"],
                "final_decision": state["final_decision"],
                "validation": state["final_validation"],
                "saved_episode_id": record["episode_id"],
                "current_situation": state["context"],
                "supporting_episodes": state["retrieval"]["matches"],
                "evidence": {
                    "metrics": state["retrieval"]["features"],
                    "policy_calculations": state["final_validation"]["calculations"],
                    "business_sources": resources.graph.graph["sources"],
                },
                "outcome": None,
                "execution": "local_simulation_only",
            },
            "trace": [{"node": "save_episode", "episode_id": record["episode_id"]}],
        }

    builder = StateGraph(AgentState)
    for name, function in (
        ("agent", agent),
        ("request_tools", request_tools),
        ("tools", execute_tools),
        ("check_evidence", check_evidence),
        ("draft", draft),
        ("validate", validate),
        ("manager_review", manager_review),
        ("validate_feedback", validate_feedback),
        ("save_episode", save_episode),
    ):
        builder.add_node(name, function)
    builder.add_edge(START, "agent")
    builder.add_conditional_edges("agent", route_agent)
    builder.add_edge("request_tools", "agent")
    builder.add_conditional_edges("tools", route_tools)
    builder.add_conditional_edges(
        "check_evidence",
        lambda s: END if s["status"] == "insufficient_evidence" else "draft",
    )
    builder.add_edge("draft", "validate")
    builder.add_conditional_edges(
        "validate",
        lambda s: (
            "manager_review"
            if s["status"] == "awaiting_review"
            else ("draft" if s["status"] == "repairing" else END)
        ),
    )
    builder.add_edge("manager_review", "validate_feedback")
    builder.add_conditional_edges(
        "validate_feedback",
        lambda s: (
            "save_episode"
            if s["status"] == "ready_to_save"
            else ("manager_review" if s["status"] == "invalid_feedback" else END)
        ),
    )
    builder.add_edge("save_episode", END)
    return builder.compile(checkpointer=checkpointer)
