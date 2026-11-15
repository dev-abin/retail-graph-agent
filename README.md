# Retail recommendation agent

A local Python application that connects retail data and historical manager
decisions in a NetworkX knowledge graph. An Ollama agent uses that evidence to
propose an action, Python checks the proposal, and LangGraph pauses for manager
review. Approved decisions become memory for later reviews.

All data, manager notes and business actions are synthetic. Actions are simulated;
the application does not change a real catalog or run promotions.

## Setup

Use Python 3.12+ and run commands from the project root. Windows PowerShell:

```powershell
python -m venv .venv
.\.venv\Scripts\python.exe -m pip install -r requirements.txt
Copy-Item .env.example .env
```

On macOS/Linux, use `.venv/bin/python` and `cp .env.example .env`.
No package installation or `PYTHONPATH` change is needed beyond the dependencies.

## Explore the graph without a model

The six business CSVs and 15 historical notes are included. Build the graph,
verify its query results and run the offline tests:

```powershell
.\.venv\Scripts\python.exe -m retail_agent graph-build
.\.venv\Scripts\python.exe -m retail_agent graph-query --verify
.\.venv\Scripts\python.exe -m unittest discover -s tests -v
```

The tests create their own graph and labeled episode fixtures. They need neither
generated artifacts nor a running model.

## Run the agent

Install Ollama, start its local service and install a model that supports tools
and structured output. Set `OLLAMA_MODEL` in `.env` to its installed name;
`.env.example` contains the model used during development and the local endpoint.
No cloud API key is required. Extraction and agent reviews make real model calls.

After building the business graph, extract the historical notes and verify memory:

```powershell
.\.venv\Scripts\python.exe -m retail_agent notes-extract
.\.venv\Scripts\python.exe -m retail_agent memory-build
.\.venv\Scripts\python.exe -m retail_agent memory-verify
.\.venv\Scripts\python.exe -m retail_agent memory-retrieve --product B01
```

Start a battery review, inspect the paused proposal and submit example feedback:

```powershell
.\.venv\Scripts\python.exe -m retail_agent agent start --product B01 --thread my-review
.\.venv\Scripts\python.exe -m retail_agent agent show --thread my-review
.\.venv\Scripts\python.exe -m retail_agent agent resume --thread my-review --feedback examples/correct_b01.json
```

The example corrects the proposal to a five percent discount for three days.
Use a new thread ID for another review. Model outputs can vary; validation can
reject a proposal or stop a review when evidence is insufficient.

## Repository contents

| Path | Purpose |
|---|---|
| `retail_agent/` | Graph ingestion, memory extraction/retrieval, agent workflow and evaluation code |
| `data/`, `raw/manager_notes/` | Small synthetic source inputs |
| `config/`, `examples/` | Business rules and sample manager feedback |
| `evaluation/`, `tests/` | Expected answers and offline regression checks |
| `artifacts/` | Generated graphs, model caches, reports and runtime state; ignored by Git |

`python -m retail_agent generate-data` regenerates the six CSVs and
`evaluation/expected_results.json` using a fixed seed and reference date
(2026-11-09). It does not recreate manager notes or the other evaluation labels.
The inputs and generator are versioned so the data-to-graph pipeline is inspectable.

## Development and details

```powershell
.\.venv\Scripts\python.exe -m pip install -r requirements-dev.txt
.\.venv\Scripts\python.exe -m ruff format --check .
```

Use `ruff format .` to apply formatting. Every CLI command supports `--help`.
See the [agent guide](AGENT_README.md) for workflow, policy, persistence and live
verification.

This is a single-user local application with curated examples and heuristic
retrieval. Its synthetic evaluations do not establish performance on real retail data.
