"""Read tools exposed to the recommendation agent."""

import copy

from langchain_core.tools import tool

from retail_agent.memory.retrieval import current_situation, retrieve


def compact_retrieval(result):
    """Keep the prompt small; full provenance remains available in the graph."""
    return {
        **{k: v for k, v in result.items() if k != "matches"},
        "matches": [
            {
                "episode_id": m["episode_id"],
                "product_id": m["product_id"],
                "score": m["score"],
                "action": m["action"],
                "parameters": m["parameters"],
                "recorded_reasoning": m["recorded_reasoning"],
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
