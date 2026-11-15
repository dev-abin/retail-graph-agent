# LangGraph retailer agent

One tool-using Ollama agent reviews the synthetic retailer data. LangGraph
controls the workflow; NetworkX remains the business/episode graph.

Complete the [setup and graph/memory pipeline](README.md) before running reviews.
This guide covers workflow behavior and local persistence. Agent commands need
Ollama running with the tool-capable model configured in `.env`.

## Start, pause and resume

```powershell
# A new thread performs real model/tool calls and pauses for manager feedback.
.\.venv\Scripts\python.exe -m retail_agent agent start --product B01 --thread my-review

# Inspect persisted state, including after restarting the process.
.\.venv\Scripts\python.exe -m retail_agent agent show --thread my-review

# Simulate a manager correction: five percent off for three days.
.\.venv\Scripts\python.exe -m retail_agent agent resume --thread my-review --feedback examples/correct_b01.json

# A new run can retrieve the committed correction.
.\.venv\Scripts\python.exe -m retail_agent agent start --product B01 --thread later-review
```

`examples/accept.json` and `examples/reject.json` demonstrate the other review
responses. These files are explicitly synthetic demonstration feedback. In a
normal review, supply your own JSON with the manager's actual input. The
application does not invent acceptance or a manager explanation.

Reuse the same thread ID to resume; use a new ID for a new review. Invalid
feedback returns to the review interrupt with errors, up to three attempts.
Rejected proposals remain in the workflow audit trail and do not become
approved episodes. A completed thread cannot be overwritten with a new start.
If execution failed after a checkpoint, `resume --thread ID` without a feedback
file retries pending execution; a manager-review pause still requires feedback.

## Workflow

1. **Agent/tool loop:** the model requests `get_product_context`,
   `retrieve_similar_decisions` and `get_business_rules`. The dispatcher executes
   our existing Python functions. All three must succeed before drafting; tool
   requests are scoped to the reviewed product. Maximum six model/tool rounds.
2. **Evidence gate:** missing comparable evidence returns an explanation and
   facts. A04 ends here without a recommendation or review interrupt.
3. **Structured proposal:** the same model chooses action, parameters and episode
   citations using the gathered evidence. It does not follow a programmed action
   lookup or use expected answers as input.
4. **Mandatory validation node:** Python validates the schema, action parameters,
   cited retrieved episodes, situation support and financial limits. An invalid
   proposal gets at most two repairs, then fails without a recommendation being
   approved. The model cannot choose to skip this node.
5. **Manager interrupt:** LangGraph checkpoints state and exposes the validated
   recommendation. `Command(resume=...)` supplies acceptance, correction or
   rejection in a later invocation.
6. **Feedback validation:** corrections use the same rules and evidence/context
   checks. Changed business facts or policies make the review stale and require
   a new review. The policy is not bypassed by manager feedback in this baseline.
7. **Durable save:** accepted/corrected decisions are journaled transactionally,
   then projected into NetworkX. The proposal and manager's final action are kept
   separately, with the original situation, manager identity, explanation and
   recording timestamp. Outcome remains unknown.

Saving the local accepted/corrected decision is the simulated execution.

## Policy and evidence

`config/business_rules.json` contains explicitly fictional limits:

| Constraint | Limit |
|---|---:|
| Minimum resulting gross margin for a price change | 20% |
| Maximum discount | 15% |
| Maximum price increase | 5% |
| Maximum total advertising budget | INR 3000 |
| Maximum active action duration | 7 days |
| Maximum unchanged-strategy review interval | 14 days |

Active actions require available stock and a compatible current situation. A
cited retrieved episode must support the chosen action. These are baseline
evidence constraints, not claims that a historical action is always optimal.

Python uses Decimal arithmetic, rounds the new selling price to two decimals,
and checks `(new_price - cost) / new_price * 100` against the margin limit.
Numeric facts, features, prices and margins are attached separately from the
model's qualitative explanation. Digit/percentage claims in the explanation
are rejected; product and episode IDs are allowed. This prevents the model's
arithmetic from being presented as validated financial evidence. It is not a
general semantic verifier for arbitrary prose, which still receives human review.
Recorded manager explanations are preserved as attributed human input and may
contain numbers; the model-only prose restriction does not rewrite or reject
those remarks. The corrected action still receives every financial/policy check.

For B01, the example five percent manager correction gives INR 190 and 26.3158%
gross margin. The current catalog price remains INR 200; execution is simulated.

## Two kinds of persistence

| File under `artifacts/agent/` | Purpose |
|---|---|
| `checkpoints.sqlite` | Per-thread LangGraph state, messages, tool results, retries and manager-review cursor |
| `episodes.sqlite` | Durable accepted/corrected decision journal; one committed episode per review thread |
| `memory_graph.json` | NetworkX graph projection containing current business facts, seed notes and committed feedback |
| `traces/THREAD.json` | Inspectable workflow state, tool results, proposals and validation results |

Checkpointing is not the same as writing long-term episodic memory. A paused or
rejected proposal creates no approved episode. A unique thread constraint makes
the journal write idempotent if a save is replayed after a crash. Connections are
closed explicitly, including on Windows. The journal is committed before graph
projection: projection can be rebuilt if interrupted.

The agent rebuilds its view from `knowledge_graph.json`, the extracted seed
episodes and its feedback journal at each new invocation. `memory-build` also
replays the default journal if it exists. For a different journal, pass
`--feedback-db PATH`. This keeps corrections across seed/business graph rebuilds.
Runtime retrieval still queries NetworkX; the journal is durable input to that
graph, not a separate vector/episode retrieval service. Preserve the SQLite files
to preserve local state; they are ignored by Git.

The dataset reference date stays 2026-11-09. A committed correction on that
simulated business date is eligible in a subsequent run on the same snapshot.
Its actual UTC recording timestamp is preserved separately. Uncommitted
proposals and future-dated decisions remain ineligible. Updating CSVs requires
rebuilding the business graph before reviewing the new snapshot.

## Verification

```powershell
# Deterministic regression tests with explicitly labeled fake model responses.
.\.venv\Scripts\python.exe -m unittest discover -s tests -v

# Live local-model scenarios, simulated manager correction and later recall.
.\.venv\Scripts\python.exe -m retail_agent agent-verify --live
```

The live demo uses `artifacts/agent_demo/`, separate from normal agent state.
It reuses completed checkpoints when rerun; use another `--runtime-dir` to run a
fresh demonstration. It checks B01 discount, A01 advertising, F01 price increase,
B03 unchanged and A04 insufficient evidence. It also resumes review, saves a
synthetic manager correction, reloads/rebuilds memory and checks that a later
actual agent response cites the new episode. Results are in
`artifacts/agent_demo/verification.json`, with per-thread traces alongside it.
Unit tests separately cover policy rejection, invalid-feedback retry, rejected
decisions, idempotent saves, stale data, bounded repairs and wrong-product tools.

`memory-verify` checks the fixed 15-note extraction/retrieval baseline on a
seed-only view. Its authored labels describe the original notes; `agent-verify`
checks evolving feedback.

This is a single-user local POC. SQLite provides workflow/journal persistence;
the implementation is not designed as a concurrent multi-user service. It uses
curated synthetic scenarios and heuristic retrieval. It does not update model
weights. Automated outcome attachment, real business execution and a production
UI remain outside this implementation.

