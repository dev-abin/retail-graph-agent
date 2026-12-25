# Retail recommendation agent

[![tests](https://github.com/dev-abin/retail-graph-agent/actions/workflows/tests.yml/badge.svg)](https://github.com/dev-abin/retail-graph-agent/actions/workflows/tests.yml)

An AI agent that suggests what to do about a product (discount it, advertise it,
raise the price or leave it alone), asks a manager, and uses their corrections in
later reviews.

**The question:** does an LLM that remembers past manager decisions choose better than
a simple rule table? At first it did not: it lost 12 to 16 on 22 held-back
scenarios. After the causes were found and fixed, it scored 19 to 16.

```mermaid
flowchart TD
    A[Sales and stock data] --> C[Knowledge graph]
    B[Past manager decisions] --> C
    C --> D[LLM drafts an action]
    D --> E[Python checks limits]
    E -- rejected, with the reason --> D
    E --> F[Manager accepts, corrects or rejects]
    F -- saved as evidence --> C
```

Built with Python, LangGraph, NetworkX, Pydantic and a local 9B model in Ollama.

## Demo

A batch of batteries is about to expire. The agent suggests a discount:

```text
> python -m retail_agent agent start --product B01 --thread first

first: awaiting_review
Today:     B01 at INR 200, 30.0% margin, 220 in stock, 28 sold last week
           180 units expire on 2026-11-21
Recommend: discount (12.5%, 7 days)
           new price INR 175, margin 20.0%
Why:       E03 used a modest 8% discount for 7 days under expiry
           pressure; the current stock and margin headroom support a
           larger but still compliant 12.5% discount for 7 days. The 20%
           minimum gross margin is preserved at ₹174, and the action
           stays within the today's discount ceiling of 12.5% for 7
           days. No advertising is added because the current conversion
           and stock cover do not indicate a traffic shortfall.
Based on:  E03, past decision on 2026-09-05: B01 discount (8%, 7 days)
Note:      the explanation contains figures that code has not checked
Full details: artifacts/agent/traces/first.json
```

The note is there because code checks the decision, not the LLM's wording: it wrote ₹174
where the real price is INR 175.

The manager thinks a smaller discount is enough, and corrects it:

```text
> python -m retail_agent agent resume --thread first --feedback examples/correct_b01.json

first: saved
Today:     B01 at INR 200, 30.0% margin, 220 in stock, 28 sold last week
           180 units expire on 2026-11-21
Decided:   discount (5%, 3 days)
           new price INR 190, margin 26.3%
Why:       A smaller three-day promotion is sufficient for this
           simulated review; reassess the remaining batch afterward.
Based on:  E03, past decision on 2026-09-05: B01 discount (8%, 7 days)
Saved manager decision as E16; outcome is unknown.
Full details: artifacts/agent/traces/first.json
```

The next review of the same product follows that correction:

```text
> python -m retail_agent agent start --product B01 --thread second

second: awaiting_review
Today:     B01 at INR 200, 30.0% margin, 220 in stock, 28 sold last week
           180 units expire on 2026-11-21
Recommend: discount (5%, 3 days)
           new price INR 190, margin 26.3%
Why:       The manager correction E16 sets a 5% discount for 3 days,
           keeping the discounted price above the 140 INR cost and
           within the 15% cap. E03 and E01 show that modest discounts
           help slow expiry without guaranteeing clearance, so the
           smaller three-day promotion is the safer choice. The 200 INR
           price and 12.5% today's discount ceiling both remain within
           policy limits.
Based on:  E16, manager correction on 2026-11-09: B01 discount (5%, 3
           days)
Based on:  E03, past decision on 2026-09-05: B01 discount (8%, 7 days)
Based on:  E01, past decision on 2026-09-01: B02 discount (8%, 7 days)
Note:      the explanation contains figures that code has not checked
Full details: artifacts/agent/traces/second.json
```

## Results

The test has 32 decision scenarios, with the right answers agreed before any model ran.
Ten were used to improve the agent and 22 were held back.

| Approach | Before the fixes | After the fixes |
|---|---:|---:|
| **This agent** | 12 of 22 | **19 of 22** |
| Rule table, no LLM and no memory | 16 | 16 |
| Copy the most similar past decision | 14 | 14 |
| Same LLM without past decisions | 11 | 13 |

- **What was wrong:** a check that rejected any digit in the LLM's explanation caused 6
  of the 10 misses. The LLM also had to do its own arithmetic, and could not tell
  manager corrections from old notes.
- **What changed:** code now does the arithmetic and labels corrections. The LLM only
  makes the judgement.
- **Where the LLM helps:** manager corrections, with 3 of 4 right against 1 of 4 for the
  rule table. On routine cases the two are equal.

[Full results](evaluation/RESULTS.md) · [All 32 scenarios](evaluation/SCENARIOS.md) ·
[Raw answers](evaluation/results/)

## Limitations

- The data is made up and the test is small. A lead of 3 in 22 over the rule table could
  be chance (p = 0.38).
- The scenarios and the fixes were written together, so the 22 were held back but not truly
  unseen. An earlier run scored 20. A separate check then found a bug, and the score after
  that fix is the one reported.
- The agent sometimes follows a correction whose reason has expired, or repeats an action
  that failed before.
- Its explanations can contain mistakes even when the decision is right, so a manager
  should read them.
- At this size, ordinary tables would work as well as a graph.

## Setup

You need Python 3.12 or newer. In Windows PowerShell:

```powershell
git clone https://github.com/dev-abin/retail-graph-agent.git
cd retail-graph-agent
python -m venv .venv
.venv\Scripts\Activate.ps1
python -m pip install -r requirements.txt
Copy-Item .env.example .env
```

On macOS or Linux, activate with `source .venv/bin/activate` and copy with
`cp .env.example .env`. If PowerShell blocks the activation script, use
`.venv\Scripts\python.exe` in place of `python` below.

## Usage

**Without a model**, build the graph and check its answers:

```powershell
python -m retail_agent graph-build
python -m retail_agent graph-query --verify
```

**With the agent**, install [Ollama](https://ollama.com), start it and download the model
(about 6.6 GB). Then read the 15 past decision notes into the graph, which took about
6 minutes on the development PC:

```powershell
ollama pull mimo-v2.6:9b-q4_K_M
python -m retail_agent notes-extract
python -m retail_agent memory-build
```

Now run the demo commands above, or try products `A01`, `F01`, `B03` and `A04`.
Tested with Ollama 0.40.15 and model ID `cc58eacf0e3e`. Set `OLLAMA_MODEL` in `.env` to
try another model that supports tools and structured output.

## What is where

| Path | What it does |
|---|---|
| [retail_agent/agent/workflow.py](retail_agent/agent/workflow.py) | The review steps, retries and manager pause |
| [retail_agent/policy.py](retail_agent/policy.py) | Business limits, enforced in code |
| [retail_agent/memory/retrieval.py](retail_agent/memory/retrieval.py) | Finds similar past decisions |
| [retail_agent/memory/extraction.py](retail_agent/memory/extraction.py) | Turns written notes into checked records |
| [retail_agent/graph/](retail_agent/graph/) | Builds and queries the graph |
| [retail_agent/evaluation/](retail_agent/evaluation/) | Scenarios, baselines and comparison |
| [data/](data/), [raw/manager_notes/](raw/manager_notes/) | Made-up sales data and manager notes |

[How the agent works](AGENT_README.md) covers the steps, limits and saved files.

## Tests

The 48 tests run without a model, on every push:

```powershell
python -m unittest discover -s tests
```

## License

[MIT](LICENSE)
