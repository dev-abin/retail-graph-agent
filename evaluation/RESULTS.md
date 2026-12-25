# Results: is the agent better than something simpler?

32 made-up decision scenarios, with the accepted answers set before any model ran
([SCENARIOS.md](SCENARIOS.md)). 10 were used while improving the agent and 22 were
held back. Model: `mimo-v2.6:9b-q4_K_M` (ID `cc58eacf0e3e`), Ollama 0.40.15.

## Held-back scenarios (22)

| Approach | Before | After |
|---|---:|---:|
| **Full agent** | 12 | **19** |
| Rule table (no memory, no model) | 16 | 16 |
| Copy the most similar past decision | 14 | 14 |
| Same model without past decisions | 11 | 13 |

| Group, after | Agent | Rules | Copy | Model only |
|---|---:|---:|---:|---:|
| Straightforward (7) | 7 | 7 | 7 | 5 |
| Old numbers do not fit (5) | 5 | 5 | 1 | 4 |
| Manager corrections (4) | 3 | 1 | 2 | 1 |
| Past results disagree (3) | 1 | 0 | 1 | 0 |
| Not enough evidence (3) | 3 | 3 | 3 | 3 |

On the 10 development scenarios the agent went from 8 to 9.

## What changed between before and after

- A check that rejected any digit in the explanation made 6 of the 22 reviews
  fail outright. It now warns the manager instead.
- Code works out the largest amounts allowed today and whether dates in a past
  reason have passed. The model no longer has to.
- The model is told which past decisions were manager corrections.
- Rejected proposals come back with one precise error.

The rule table and the model-only approach received the same calculated limits.

## How to read this

- The agent's lead over the rule table is small: it alone was right on 4
  scenarios and the rule table alone on 1 (exact McNemar p = 0.38). With 22
  scenarios, that could be chance.
- The improvement over the earlier agent (8 against 1, p = 0.04) and over the same
  model without memory (6 against 0, p = 0.03) is clearer.
- There were two "after" runs. The first scored 20 (`after_round1.json`), but a
  separate live check then found that it treated limits as targets and could fail
  on a saved correction. After that fix the held-back set was run once more: 19.
- The author of the fixes also wrote the scenarios, so they are held back but not
  truly unseen.

## Known weaknesses, from reading every answer

- S22 and S23: the agent follows a manager correction whose reason has expired.
- S25 and S27: it repeats an action that had failed before.
- S19 and S21: the decision is right, but the explanation gets a date wrong. Only
  decisions are scored, so explanations need a human reader.
- S02 and S16: it sometimes picks the largest discount allowed. The scenarios accept
  this, but a manager may prefer a smaller one.

## Run it again

Takes about 8 minutes on one GPU:

    python -m retail_agent.evaluation.compare --label my_run

Raw answers, explanations and timings are in [results/](results/). `dev_try1` to
`dev_try3` are the development runs, including one that made the agent worse.
