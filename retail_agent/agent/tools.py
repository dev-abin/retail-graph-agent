"""Read tools exposed to the recommendation agent."""

import copy
import re

from langchain_core.tools import tool

from retail_agent.memory.retrieval import current_situation, retrieve


def dates_in_reason(reason, as_of):
    """Say whether each YYYY-MM-DD date has passed; models compare dates poorly."""
    return {
        found: "passed" if found < as_of else "still ahead"
        for found in re.findall(r"\b\d{4}-\d{2}-\d{2}\b", reason or "")
    }


def compact_retrieval(result):
    """Keep the prompt small; full provenance remains available in the graph."""
    return {
        **{k: v for k, v in result.items() if k != "matches"},
        "matches": [
            {
                "episode_id": m["episode_id"],
                "product_id": m["product_id"],
                "decision_date": m["decision_date"],
                "source_type": m["source_type"],
                "score": m["score"],
                "action": m["action"],
                "parameters": m["parameters"],
                "recorded_reasoning": m["recorded_reasoning"],
                "dates_in_reason": dates_in_reason(
                    m["recorded_reasoning"], result["as_of_date"]
                ),
                "historical_situation": {
                    k: v
                    for k, v in m["historical_situation"].items()
                    if k != "source_passage"
                },
                "outcome": m["outcome"],
                "source_file": m["source"]["source_file"],
            }
            for m in result["matches"]
        ],
    }


def build_tools(resources):
    @tool
    def get_product_context(product_id: str) -> dict:
        """Read current product, batch expiry, stock, seven-day sales and replenishment facts."""
        return current_situation(resources.graph, product_id)

    @tool
    def retrieve_similar_decisions(product_id: str) -> dict:
        """Read comparable historical manager decisions with action, explanation, outcome and source."""
        return compact_retrieval(retrieve(resources.graph, product_id))

    @tool
    def get_business_rules() -> dict:
        """Read the configured fictional action limits, margin policy and evidence requirements."""
        return copy.deepcopy(resources.rules)

    return [get_product_context, retrieve_similar_decisions, get_business_rules]
