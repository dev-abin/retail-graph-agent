"""Command-line entry point: python -m retail_agent COMMAND [OPTIONS]."""

import argparse
import importlib
import sys


COMMANDS = {
    "generate-data": (
        "fixtures.generate",
        "Generate the sample CSV data and expected query results",
    ),
    "graph-build": ("graph.build", "Build the business graph from CSV data"),
    "graph-query": (
        "graph.query",
        "Query the business graph; optionally verify results",
    ),
    "notes-extract": ("memory.extraction", "Extract historical episodes using Ollama"),
    "memory-build": (
        "memory.build",
        "Attach historical episodes and saved feedback to the graph",
    ),
    "memory-retrieve": ("memory.retrieval", "Retrieve comparable historical decisions"),
    "memory-verify": (
        "evaluation.memory",
        "Check extraction and retrieval against expected answers",
    ),
    "agent": ("agent.cli", "Start, show or resume a product review"),
    "agent-verify": (
        "evaluation.agent",
        "Check the agent end to end with the local model",
    ),
}


def main():
    descriptions = "\n".join(
        f"  {name:18} {description}" for name, (_, description) in COMMANDS.items()
    )
    parser = argparse.ArgumentParser(
        prog="python -m retail_agent",
        description="Retail knowledge graph and recommendation agent.",
        epilog="Commands:\n" + descriptions,
        formatter_class=argparse.RawDescriptionHelpFormatter,
    )
    parser.add_argument("command", choices=COMMANDS, metavar="COMMAND")
    parser.add_argument(
        "options",
        nargs=argparse.REMAINDER,
        help="options passed to the selected command",
    )
    args = parser.parse_args()
    module_name, _ = COMMANDS[args.command]
    # Let each command own its argument parser, including its --help output.
    original_argv = sys.argv
    try:
        sys.argv = [f"{parser.prog} {args.command}", *args.options]
        importlib.import_module(f"retail_agent.{module_name}").main()
    finally:
        sys.argv = original_argv


if __name__ == "__main__":
    main()
