"""Authored episode fixtures for offline tests, never production extraction."""

import json

from retail_agent.common import ROOT, digest


def episode_records():
    episodes = json.loads(
        (ROOT / "evaluation/expected_episodes.json").read_text(encoding="utf-8")
    )["episodes"]
    records = []
    for eid, episode in episodes.items():
        source_file = f"raw/manager_notes/{eid}.md"
        text = (ROOT / source_file).read_text(encoding="utf-8")
        records.append(
            {
                "episode": episode,
                "source": {"file": source_file, "text": text, "sha256": digest(text)},
                "extraction": {
                    "provider": "offline_test_fixture",
                    "model": "not_an_llm_run",
                },
            }
        )
    return records
