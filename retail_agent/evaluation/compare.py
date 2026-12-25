"""Compare the agent with simpler approaches on the approved decision scenarios.

python -m retail_agent.evaluation.compare --label NAME

Four systems answer the same scenarios:
- rules: a fixed table from situation to action, no memory and no model
- copy: repeat the most similar past decision exactly, no model
- llm_only: the model with today's facts and the policy, but no past decisions
- agent: the full workflow, with past decisions and validation

Raw answers go to evaluation/results/NAME.json. The screen shows details for dev
scenarios only, so the held-back test scenarios cannot steer improvements.
"""

import argparse
import json
import os
import time
import urllib.request
from collections import defaultdict
from types import SimpleNamespace

from dotenv import load_dotenv
from langchain_core.messages import HumanMessage, SystemMessage
from langgraph.checkpoint.memory import InMemorySaver

from retail_agent.agent import prompts
from retail_agent.agent.cli import initial_state
from retail_agent.agent.model import make_model
from retail_agent.agent.workflow import build_workflow
from retail_agent.common import ROOT, digest, require, write_json
from retail_agent.evaluation.scenarios import (
    SCENARIOS,
    is_acceptable,
    load_scenarios,
    prepare,
    scenario_graph,
    seed_records,
)
from retail_agent.graph.build import build_graph
from retail_agent.memory.build import add_episodes
from retail_agent.policy import (
    Action,
    ActionParameters,
    StrictRecord,
    limits_today,
    load_rules,
    validate_recommendation,
)

NO_ANSWER = "insufficient_evidence"


def answer(action, parameters=None, **details):
    used = {k: v for k, v in (parameters or {}).items() if v is not None}
    return {"action": action, "parameters": used, **details}


def rules_answer(context, retrieval, rules):
    """What a developer would write without memory: usual amounts, capped for today."""
    limit = limits_today(context, rules)
    label = retrieval["features"]["context"]
    if label == "insufficient_evidence":
        return answer(NO_ANSWER)
    if label == "low_traffic_healthy_conversion":
        return answer(
            "advertise",
            {
                "budget_inr": min(1000, limit["advertise"]["budget_inr"]),
                "duration_days": 7,
            },
        )
    if label == "rising_demand_scarcity_delayed_delivery":
        return answer("increase_price", {"increase_pct": 3, "duration_days": 7})
    if label == "expiry_pressure":
        discount = min(8, limit["discount"]["discount_pct"])
        if discount > 0:
            days = limit["discount"]["duration_days"]
            return answer("discount", {"discount_pct": discount, "duration_days": days})
    return answer("keep_unchanged", {"review_after_days": 7})


def copy_answer(context, retrieval, rules):
    if not retrieval["matches"]:
        return answer(NO_ANSWER)
    top = retrieval["matches"][0]
    return answer(top["action"], top["parameters"])


class UncitedRecommendation(StrictRecord):
    action: Action
    parameters: ActionParameters
    explanation: str


def llm_only_answer(model, scenario, context, retrieval, rules):
    """Same model, facts, policy checks and repair limit, but no past decisions."""
    if retrieval["features"]["context"] == "insufficient_evidence":
        return answer(NO_ANSWER)
    cite = (
        "current facts, retrieved episodes and fictional policy. Cite retrieved episode\n"
        "IDs that support the action."
    )
    require(cite in prompts.DRAFT_PROMPT, "update llm_only to match the prompt")
    prompt = prompts.DRAFT_PROMPT.replace(
        cite, "current facts and fictional policy. No past decisions are available."
    )
    drafter = model.with_structured_output(
        UncitedRecommendation, method="json_schema", include_raw=True
    )
    # The policy check expects a cited episode; this stand-in satisfies only that.
    stand_in = {"status": "matched", "matches": [{"episode_id": "E00", "action": ""}]}
    errors, previous = [], None
    for attempt in range(3):
        payload = {
            "current": context,
            "retrieved": {"features": retrieval["features"], "matches": []},
            "rules": rules,
            "limits_today": limits_today(context, rules),
            "previous_proposal": previous,
            "validation_errors": errors,
        }
        parsed = drafter.invoke(
            [SystemMessage(prompt), HumanMessage(json.dumps(payload))]
        )["parsed"]
        if parsed is None:
            errors = ["reply did not match the schema"]
            continue
        proposal = {
            **parsed.model_dump(),
            "product_id": scenario["product_id"],
            "supporting_episode_ids": ["E00"],
        }
        previous = parsed.model_dump()
        errors = validate_recommendation(
            proposal, context, stand_in, rules, manager_decision=True
        )["errors"]
        if not errors:
            return answer(
                proposal["action"],
                proposal["parameters"],
                explanation=proposal["explanation"],
                repairs=attempt,
            )
    return answer("failed", error="; ".join(errors), repairs=3)


def agent_answer(model, scenario, graph, rules):
    """Run the real workflow up to the point where a manager would review it."""
    workflow = build_workflow(
        SimpleNamespace(graph=graph, rules=rules), InMemorySaver(), model
    )
    config = {"configurable": {"thread_id": scenario["id"]}, "recursion_limit": 64}
    state = workflow.invoke(
        initial_state(scenario["product_id"], scenario["id"]), config
    )
    if state["status"] == "insufficient_evidence":
        return answer(NO_ANSWER)
    if state["status"] != "awaiting_review":
        return answer("failed", error=state.get("error"), repairs=state["repairs"])
    proposal = state["proposal"]
    return answer(
        proposal["action"],
        proposal["parameters"],
        cited=proposal["supporting_episode_ids"],
        explanation=proposal["explanation"],
        repairs=state["repairs"],
    )


def summarise(rows):
    """Correct and total answers per system, by split and by group within split."""
    table = defaultdict(lambda: defaultdict(lambda: [0, 0]))
    for row in rows:
        for system, result in row["answers"].items():
            for key in (row["split"], f"{row['split']}/{row['group']}"):
                table[key][system][0] += result["correct"]
                table[key][system][1] += 1
    return {key: dict(systems) for key, systems in table.items()}


def model_details():
    base = os.getenv("OLLAMA_BASE_URL", "http://127.0.0.1:11434").rstrip("/")
    name = os.getenv("OLLAMA_MODEL")
    with urllib.request.urlopen(f"{base}/api/tags", timeout=10) as reply:
        installed = {m["name"]: m["digest"][:12] for m in json.load(reply)["models"]}
    with urllib.request.urlopen(f"{base}/api/version", timeout=10) as reply:
        version = json.load(reply)["version"]
    return {"name": name, "id": installed.get(name), "ollama": version}


def main():
    load_dotenv(ROOT / ".env")
    parser = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    parser.add_argument("--label", required=True, help="name of the results file")
    parser.add_argument("--split", choices=["dev", "test"], help="default: both")
    parser.add_argument(
        "--systems",
        nargs="+",
        choices=["rules", "copy", "llm_only", "agent"],
        default=["rules", "copy", "llm_only", "agent"],
    )
    args = parser.parse_args()
    output = ROOT / "evaluation" / "results" / f"{args.label}.json"
    rules, model = load_rules(), make_model()
    seed = add_episodes(build_graph(), seed_records())
    report = {
        "label": args.label,
        "model": model_details(),
        "scenarios_sha256": digest(SCENARIOS.read_text(encoding="utf-8")),
        "prompt_sha256": digest(prompts.SYSTEM_PROMPT + prompts.DRAFT_PROMPT),
        "summary": {},
        "rows": [],
    }
    for scenario in load_scenarios()["scenarios"]:
        if args.split and scenario["split"] != args.split:
            continue
        context, retrieval = prepare(seed, scenario)
        graph = scenario_graph(seed, scenario)
        systems = {
            "rules": lambda c=context, r=retrieval: rules_answer(c, r, rules),
            "copy": lambda c=context, r=retrieval: copy_answer(c, r, rules),
            "llm_only": lambda s=scenario, c=context, r=retrieval: llm_only_answer(
                model, s, c, r, rules
            ),
            "agent": lambda s=scenario, g=graph: agent_answer(model, s, g, rules),
        }
        answers = {}
        for name in args.systems:
            run = systems[name]
            started = time.perf_counter()
            result = run()
            result["seconds"] = round(time.perf_counter() - started, 2)
            result["correct"] = is_acceptable(
                scenario, result["action"], result["parameters"]
            )
            answers[name] = result
        row = {k: scenario[k] for k in ("id", "split", "group", "acceptable")}
        report["rows"].append({**row, "answers": answers})
        report["summary"] = summarise(report["rows"])
        write_json(output, report)
        if scenario["split"] == "dev":
            marks = {n: "ok" if a["correct"] else "WRONG" for n, a in answers.items()}
            print(scenario["id"], marks, flush=True)
        else:
            print(scenario["id"], "done", flush=True)
    for key in sorted(report["summary"]):
        scores = report["summary"][key]
        print(f"{key:32}", {n: f"{c}/{t}" for n, (c, t) in scores.items()})
    print(output)


if __name__ == "__main__":
    main()
