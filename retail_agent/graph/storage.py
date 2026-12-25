"""Load and save the NetworkX node-link graph format."""

import json
from pathlib import Path

import networkx as nx

from retail_agent.common import require, write_json


def save_graph(path, graph):
    write_json(path, nx.node_link_data(graph, edges="edges"))


def load_graph(path):
    """Load node-link JSON, rejecting endpoints NetworkX would silently create."""
    require(
        Path(path).exists(),
        f"{path} not found; run the README steps that build it "
        "(graph-build, then notes-extract and memory-build)",
    )
    data = json.loads(Path(path).read_text(encoding="utf-8"))
    require(
        data.get("graph", {}).get("schema_version") == 2,
        "unsupported graph schema; rebuild with python -m retail_agent graph-build",
    )
    require(
        data.get("directed") is True and data.get("multigraph") is False,
        "expected a directed graph without parallel edges",
    )
    ids = [node["id"] for node in data["nodes"]]
    node_ids = set(ids)
    require(len(ids) == len(node_ids), "saved graph contains duplicate node IDs")
    pairs = set()
    for edge in data["edges"]:
        pair = (edge["source"], edge["target"])
        require(set(pair) <= node_ids, "saved graph contains a dangling relationship")
        require(pair not in pairs, "saved graph contains parallel relationships")
        pairs.add(pair)
    return nx.node_link_graph(data, edges="edges")
