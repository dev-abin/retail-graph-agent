# Retail decision agent

[![tests](https://github.com/dev-abin/retail-graph-agent/actions/workflows/tests.yml/badge.svg)](https://github.com/dev-abin/retail-graph-agent/actions/workflows/tests.yml)

An AI agent that suggests what to do about a product: discount it, advertise it, raise
the price or leave it alone. A manager approves or corrects each suggestion, and the
agent uses those decisions in later reviews.

This is a personal project for learning about agents, knowledge graphs and memory. It
runs on your own computer with LangGraph, NetworkX and a 9B model in Ollama, using
made-up shop data.

## How it works

```mermaid
%%{init: {"flowchart": {"wrappingWidth": 400}}}%%
flowchart TD
    A[Sales and stock data] --> C[Knowledge graph]
    B[Past manager decisions] --> C
    C --> D[LLM drafts an action]
    D --> E[Python checks limits]
    E -- rejected, with the reason --> D
    E --> F[Manager accepts, corrects or rejects]
    F -- saved as evidence --> C
```

- **The LLM suggests and code decides what is allowed.** Python enforces the margin,
  discount and budget limits in [business_rules.json](config/business_rules.json).
- **Reviews can wait.** Each one pauses for the manager and can continue later.
- **No evidence, no guess.** With missing data or no similar past decision, the agent
  says so and stops.

## Example

A batch of batteries is about to expire, so the agent suggests a discount:

```text
> python -m retail_agent agent start --product B01 --thread first

Today:     B01 at INR 200, 30.0% margin, 220 in stock, 28 sold last week
           180 units expire on 2026-11-21
Recommend: discount (12.5%, 7 days)
           new price INR 175, margin 20.0%
Based on:  E03 past decision, 2026-09-05: B01 discount (8%, 7 days)
```

The manager prefers a smaller discount and corrects it:

```text
> python -m retail_agent agent resume --thread first --feedback examples/correct_b01.json

Decided:   discount (5%, 3 days)
Saved manager decision as E16; outcome is unknown.
```

The next review of the same product follows that correction:

```text
> python -m retail_agent agent start --product B01 --thread second

Recommend: discount (5%, 3 days)
Based on:  E16 manager correction, 2026-11-09: B01 discount (5%, 3 days)
```

Output is shortened here. The full output also includes the LLM's explanation.

## Setup

You need Python 3.12 or newer and [Ollama](https://ollama.com). In Windows PowerShell:

```powershell
git clone https://github.com/dev-abin/retail-graph-agent.git
cd retail-graph-agent
python -m venv .venv
.venv\Scripts\Activate.ps1
python -m pip install -r requirements.txt
Copy-Item .env.example .env
ollama pull mimo-v2.6:9b-q4_K_M
```

On macOS or Linux, activate with `source .venv/bin/activate` and copy with
`cp .env.example .env`. The model is about 6.6 GB. To use another one that supports
tools and structured output, set `OLLAMA_MODEL` in `.env`.

Then build the graph and read the 15 past decision notes into it. The notes take about
6 minutes on a laptop GPU:

```powershell
python -m retail_agent graph-build
python -m retail_agent notes-extract
```

## Usage

Run the commands from the example above, or try products `A01`, `F01` and `A04`
(`A04` has missing data). `--thread` is a name you choose for each review. To see one
again, use `agent show --thread first`.

[examples/](examples/) has sample manager replies for accepting, correcting and
rejecting. Approved decisions are saved in `artifacts/agent/episodes.sqlite`, so keep
that file. After editing the CSV files in [data/](data/), run `graph-build` again.

## Does the memory help?

The agent and three simpler approaches answered 22 scenarios held back from development:

| Approach | Correct |
|---|---:|
| **This agent** | **19 of 22** |
| Rule table, no LLM and no memory | 16 |
| Copy the most similar past decision | 14 |
| Same LLM without past decisions | 13 |

An answer is correct if the action is right and its amounts are in an accepted range. The
accepted answers were set before any model ran.

- **Memory helps:** the agent was right on 6 scenarios that the same LLM without past
  decisions got wrong, and never the other way round (p = 0.03).
- **The lead over the rule table could be chance:** they disagreed on only 5 scenarios, and
  the agent was right on 4 (p = 0.38).
- **The first version scored only 12.** A check that was too strict failed 6 reviews
  outright, and the LLM did its own arithmetic. Now code calculates the limits.
- **The test is not fully independent.** The scenarios and the fixes have the same author.
  The held-back set was also run twice after the fixes, scoring 20 and then 19 after one
  more fix.

**Where it still fails:** it followed a correction whose reason had expired, and twice
repeated an action that had failed before. Explanations are not scored, and some get a date
wrong.

The [scenarios](evaluation/scenarios.json) and [raw answers](evaluation/results/) are in the
repo. To run the comparison again, which takes about 8 minutes on a laptop GPU:

```powershell
python -m retail_agent.evaluation.compare --label my_run
```

## Project layout

| Path | What it does |
|---|---|
| [retail_agent/graph/](retail_agent/graph/) | Builds and queries the graph |
| [retail_agent/memory/](retail_agent/memory/) | Reads, saves and finds past decisions |
| [retail_agent/agent/](retail_agent/agent/) | Runs a review, step by step |
| [retail_agent/policy.py](retail_agent/policy.py) | Enforces the business limits |
| [evaluation/](evaluation/) | Test scenarios and results |
| [data/](data/), [raw/manager_notes/](raw/manager_notes/) | Made-up sales data and manager notes |

## Tests

The 49 tests don't need a model:

```powershell
python -m unittest discover -s tests
```

## License

[MIT](LICENSE)
