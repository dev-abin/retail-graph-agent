"""Configured local Ollama model client."""

import os

from dotenv import load_dotenv
from langchain_ollama import ChatOllama

from retail_agent.common import ROOT


def make_model():
    load_dotenv(ROOT / ".env")
    return ChatOllama(
        model=os.getenv("OLLAMA_MODEL", "mimo-v2.6:9b-q4_K_M"),
        base_url=os.getenv("OLLAMA_BASE_URL", "http://127.0.0.1:11434"),
        temperature=0,
        reasoning=False,
        num_ctx=16384,
        num_predict=1800,
        client_kwargs={"timeout": float(os.getenv("OLLAMA_TIMEOUT_SECONDS", "240"))},
    )
