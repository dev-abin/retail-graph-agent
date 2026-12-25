# How the agent works

A closer look at the workflow, limits and saved files. Start with the
[README](README.md) for setup. Commands assume the virtual environment is active.

## A review, step by step

LangGraph runs these steps and saves its state after each one, so a review can
stop and continue in another process.

1. **Gather evidence.** The model calls three read-only tools: today's facts for the
   product, similar past decisions and the business rules. All three must succeed,
   within six rounds.
2. **Check there is evidence.** With missing data or no comparable decision, the
   review ends here and says why. Product `A04` shows this.
3. **Draft.** The model picks an action, amounts and the past decisions it relies on.
   Code supplies the largest amounts allowed today, whether dates in a past reason
   have passed and which decisions were manager corrections.
4. **Validate.** Python checks the draft against the limits below. A rejected draft
   goes back with the exact error, at most twice, and then the review fails.
5. **Ask the manager.** The review pauses until someone accepts, corrects or rejects.
6. **Check the answer.** Invalid feedback can be resubmitted, up to three attempts in
   total. If prices, stock or rules changed during the pause, a new review is needed.
7. **Save.** Accepted and corrected decisions become evidence for later reviews.
   Rejected ones stay in the review's own record only.

## Commands

```powershell
python -m retail_agent agent start --product B01 --thread my-review
python -m retail_agent agent show --thread my-review
python -m retail_agent agent resume --thread my-review --feedback examples/correct_b01.json
```

`--thread` names a review. Use the same name to continue it and a new one to start
another. `examples/` has sample files for accepting, correcting and rejecting. If a
review stopped because of an error, `resume` without `--feedback` retries it.

## Limits

Set in [business_rules.json](config/business_rules.json) and enforced in
[policy.py](retail_agent/policy.py).

| Limit | Value |
|---|---|
| Lowest gross margin after a price change | 20% |
| Largest discount | 15% |
| Largest price increase | 5% |
| Largest ad budget | INR 3000, or one week's gross profit if lower |
| Longest action | 7 days, or days to expiry for a discount if fewer |
| Longest wait before reviewing again | 14 days |

- Discounts, ads and price increases need stock on hand.
- The model must cite a similar past decision that used the same action. A manager
  may choose any action, and later reviews can then cite it.
- Limits apply to managers too.
- The model's explanation is not checked for truth. If it contains digits, the
  output adds a note, and the manager should read it with care.

## How similar decisions are found

[retrieval.py](retail_agent/memory/retrieval.py) puts each product in one situation:
stock about to expire, few visitors but good conversion, rising demand with a late
delivery, or nothing needing action. It then ranks past decisions from the same
category and situation by how close their numbers are, and returns the top three.
Past actions and results do not affect the ranking.

## Saved files

Everything is under `artifacts/`, which Git ignores.

| File in `artifacts/agent/` | Holds |
|---|---|
| `checkpoints.sqlite` | The state of each review, so it can continue later |
| `episodes.sqlite` | Accepted and corrected decisions, one per review |
| `memory_graph.json` | The graph with those decisions added |
| `traces/NAME.json` | Every tool result, draft and check in a review |

`episodes.sqlite` is the lasting record. The graph is rebuilt from it each time, so
corrections survive when the graph or notes are rebuilt. Saving twice after a crash
does not create a duplicate.

Today is fixed at 2026-11-09 to match the data. After editing the CSV files, run
`graph-build` again.

## Checks that use the model

- `python -m retail_agent agent-verify --live` reviews five products, saves a
  correction and confirms that a later review cites it. It reuses finished reviews,
  so pass a new `--runtime-dir` to start fresh.
- `python -m retail_agent memory-verify` compares the extracted notes with
  hand-written answers.
- `python -m retail_agent.evaluation.compare --label my_run` repeats the comparison
  in [RESULTS.md](evaluation/RESULTS.md).
