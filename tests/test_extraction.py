"""Note extraction with canned model replies; no Ollama server is contacted."""

import copy
import json
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

from langchain_core.messages import AIMessage

from retail_agent.common import ROOT
from retail_agent.graph.build import build_graph
from retail_agent.memory import extraction
from tests.fixtures import episode_records

NOTE = ROOT / "raw" / "manager_notes" / "E01.md"


def reply(episode):
    return {
        "model": "canned",
        "done": True,
        "done_reason": "stop",
        "message": {"role": "assistant", "content": json.dumps(episode)},
    }


class ExtractionTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.graph = build_graph()
        cls.good = episode_records()[0]["episode"]
        cls.bad = copy.deepcopy(cls.good)
        cls.bad["recorded_reasoning"] = "Reasoning the note never contained."

    def setUp(self):
        temporary = tempfile.TemporaryDirectory()
        self.addCleanup(temporary.cleanup)
        self.cache = Path(temporary.name)

    def extract(self, replies, model="canned"):
        with patch.object(extraction, "call_ollama", side_effect=replies) as call:
            result = extraction.extract_note(
                NOTE, self.graph, "http://unused", model, 1, self.cache
            )
        return result, call

    def test_valid_reply_is_cached_until_the_model_changes(self):
        (episode, _, _, cached), call = self.extract([reply(self.good)])
        self.assertEqual(episode.action, "discount")
        self.assertFalse(cached)
        self.assertEqual(call.call_count, 1)
        (_, _, _, cached), call = self.extract([])
        self.assertTrue(cached)
        self.assertEqual(call.call_count, 0)
        (_, _, _, cached), call = self.extract([reply(self.good)], model="other")
        self.assertFalse(cached)
        self.assertEqual(call.call_count, 1)

    def test_invented_quote_is_sent_back_for_one_correction(self):
        (episode, *_), call = self.extract([reply(self.bad), reply(self.good)])
        self.assertEqual(episode.recorded_reasoning, self.good["recorded_reasoning"])
        messages = call.call_args.args[2]
        self.assertIn("not an exact substring", messages[-1]["content"])

    def test_second_invalid_reply_fails_and_is_never_reused(self):
        with self.assertRaisesRegex(ValueError, "extraction failed validation"):
            self.extract([reply(self.bad), reply(self.bad)])
        (_, _, _, cached), call = self.extract([reply(self.good)])
        self.assertFalse(cached)
        self.assertEqual(call.call_count, 1)

    def test_truncated_reply_is_an_error(self):
        cut_off = AIMessage(
            content="{", response_metadata={"done": True, "done_reason": "length"}
        )
        with patch.object(extraction, "ChatOllama") as client:
            client.return_value.invoke.return_value = cut_off
            with self.assertRaisesRegex(ValueError, "did not finish"):
                extraction.call_ollama("http://unused", "canned", [], 1)

    def test_connection_failure_is_a_clear_error(self):
        with patch.object(extraction, "ChatOllama") as client:
            client.return_value.invoke.side_effect = ConnectionError("no server")
            with self.assertRaisesRegex(ValueError, "Ollama call failed: no server"):
                extraction.call_ollama("http://unused", "canned", [], 1)


if __name__ == "__main__":
    unittest.main()
