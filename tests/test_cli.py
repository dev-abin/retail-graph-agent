"""Run the documented commands end to end with a fake model and temporary files."""

import contextlib
import io
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

from retail_agent.__main__ import main
from retail_agent.agent.resources import AgentResources
from retail_agent.common import ROOT, write_json
from tests.fixtures import episode_records
from tests.test_agent import FakeModel


class CommandTests(unittest.TestCase):
    def setUp(self):
        temporary = tempfile.TemporaryDirectory()
        self.addCleanup(temporary.cleanup)
        self.folder = Path(temporary.name)
        self.graph = self.folder / "graph.json"
        self.episodes = self.folder / "episodes.json"

    def run_command(self, *arguments):
        """Return (exit code, printed text) for python -m retail_agent ARGUMENTS."""
        output, code = io.StringIO(), 0
        with (
            patch("sys.argv", ["retail_agent", *map(str, arguments)]),
            contextlib.redirect_stdout(output),
            contextlib.redirect_stderr(output),
        ):
            try:
                main()
            except SystemExit as stop:
                code = stop.code
        return code, output.getvalue()

    def agent(self, *arguments):
        product = "A04" if "A04" in arguments else "B01"

        def resources(runtime_dir):
            return AgentResources(runtime_dir, self.graph, self.episodes)

        with (
            patch("retail_agent.agent.cli.AgentResources", resources),
            patch("retail_agent.agent.workflow.make_model", lambda: FakeModel(product)),
        ):
            return self.run_command(
                "agent", *arguments, "--runtime-dir", self.folder / "agent"
            )

    def build_inputs(self):
        code, text = self.run_command("graph-build", "--output", self.graph)
        self.assertEqual(code, 0, text)
        write_json(self.episodes, {"records": episode_records()})

    def test_graph_build_and_verified_query(self):
        self.build_inputs()
        code, text = self.run_command(
            "graph-query",
            "--verify",
            "--graph",
            self.graph,
            "--output",
            self.folder / "answers.json",
        )
        self.assertEqual(code, 0, text)
        self.assertIn("PASS: 4 business queries", text)

    def test_review_start_show_and_resume(self):
        self.build_inputs()
        thread = ("--thread", "demo")
        code, text = self.agent("start", "--product", "B01", *thread)
        self.assertEqual(code, 0, text)
        self.assertIn("demo: awaiting_review", text)
        self.assertIn("Recommend: discount (8%, 7 days)", text)
        self.assertIn("new price INR 184, margin 23.9%", text)
        self.assertIn("Based on:  E03, past decision on 2026-09-05", text)
        code, text = self.agent("start", "--product", "B01", *thread)
        self.assertEqual(code, 1)
        self.assertIn("thread already exists", text)
        code, text = self.agent("resume", *thread)
        self.assertEqual(code, 1)
        self.assertIn("requires --feedback", text)
        feedback = ROOT / "examples" / "correct_b01.json"
        code, text = self.agent("resume", *thread, "--feedback", feedback)
        self.assertEqual(code, 0, text)
        self.assertIn("Saved manager decision as E16", text)
        self.assertIn("Decided:   discount (5%, 3 days)", text)
        code, text = self.agent("show", *thread)
        self.assertEqual(code, 0, text)
        self.assertIn("demo: saved", text)

    def test_missing_evidence_is_explained(self):
        self.build_inputs()
        code, text = self.agent("start", "--product", "A04", "--thread", "demo")
        self.assertEqual(code, 0, text)
        self.assertIn("No recommendation: Traffic/purchase evidence is missing", text)

    def test_skipped_setup_steps_are_explained(self):
        code, text = self.agent("start", "--product", "B01", "--thread", "demo")
        self.assertEqual(code, 1)
        self.assertIn("notes-extract first", text)
        write_json(self.episodes, {"records": episode_records()})
        code, text = self.agent("start", "--product", "B01", "--thread", "demo")
        self.assertEqual(code, 1)
        self.assertIn("graph-build", text)


if __name__ == "__main__":
    unittest.main()
