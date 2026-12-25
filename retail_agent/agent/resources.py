"""Business graph, policy and durable episode resources for a review."""

import json
from pathlib import Path

from retail_agent.common import ROOT, require
from retail_agent.graph.storage import load_graph, save_graph
from retail_agent.memory.build import add_episodes
from retail_agent.memory.store import DecisionStore, project_feedback
from retail_agent.policy import load_rules


class AgentResources:
    def __init__(
        self,
        runtime_dir=ROOT / "artifacts" / "agent",
        graph_path=ROOT / "artifacts" / "knowledge_graph.json",
        seed_path=ROOT / "artifacts" / "episodes.json",
        rules_path=ROOT / "config" / "business_rules.json",
    ):
        self.runtime_dir, self.graph_path, self.seed_path, self.rules_path = map(
            Path, (runtime_dir, graph_path, seed_path, rules_path)
        )
        self.store = DecisionStore(self.runtime_dir / "episodes.sqlite")
        self.graph = self.load_view()
        self.rules = load_rules(self.rules_path)

    def load_view(self):
        require(
            self.seed_path.exists(),
            f"{self.seed_path} not found; run python -m retail_agent notes-extract first",
        )
        records = json.loads(self.seed_path.read_text(encoding="utf-8"))["records"]
        graph = add_episodes(load_graph(self.graph_path), records)
        return project_feedback(graph, self.store.records(), self.store.path)

    def refresh_projection(self):
        graph = self.load_view()
        save_graph(self.runtime_dir / "memory_graph.json", graph)
        return graph
