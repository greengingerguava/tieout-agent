# Tie-out Agent

**A borrower certifies one borrowing base. The lender's recomputation says another. This agent finds out why, to the dollar.**

Every month, each originator on a warehouse facility sends a loan tape and a borrowing base certificate. The lender recomputes it. When the two numbers differ, an analyst rebuilds both calculations in Excel and emails back and forth for days, and the draw waits.

This project treats tie-out as a **search problem**:

1. An LLM reads the credit agreement and the two certificates and **proposes** which conventions the borrower probably applied differently (a different delinquency basis, the pre-amendment concentration limit, interest included in balances, rounding, and so on).
2. A **deterministic engine** tests those hypotheses against the loan tape and accepts only an explanation that reproduces **every line** of the borrower's certificate exactly.
3. The agent returns a **waterfall** from the lender's number to the borrower's, the loans that change eligibility at each step, a plain-English explanation with clause citations, and a draft email to the borrower.
4. When no known convention explains the gap, it **says so** and asks for the borrower's loan-level file instead of forcing a fit.

The LLM never computes a dollar. Code does.

## Architecture

```
agreement.md ─┐
loan tape ────┼─> proposer (Claude, or heuristic baseline) ── ranked hypotheses
certificates ─┘                                              │
                                                             v
                     deterministic engine (pandas) <── search controller (code)
                                                             │  exact match on every line?
                                         yes ────────────────┴──────────── no
                                          v                                 v
                         waterfall + loan-level flips          closest partial fit + residual by line
                                          v                                 v
                          explainer (Claude): summary + email     "cannot reconcile; send loan file"
```

| File | What it does |
| --- | --- |
| `agreement.md` | Short mock credit agreement (eligibility, concentration limit with an amendment, advance rate, rounding) |
| `tieout/rules.py` | Deterministic borrowing base engine. Every convention is a parameter; the lender's reading is the default |
| `tieout/data.py` | Synthetic 3,000-loan tape and dispute generator with an answer key, including "off-menu" causes the agent cannot know about |
| `tieout/search.py` | Finds the smallest set of changes that reproduces every certificate line; reports ambiguity; builds the waterfall |
| `tieout/agent.py` | Claude proposer and explainer (structured outputs via Pydantic), plus a rules-based heuristic baseline |
| `tieout/pipeline.py` | One run: propose, search, waterfall, explain |
| `eval.py` | Scores modes on generated disputes |
| `app.py` | Streamlit demo |

## Try it in the browser

`web/` holds a no-install interactive demo (JavaScript port of the engine and the rule-based proposer). Open `web/index.html` in a browser: pick a random dispute or play the borrower, run the agent, and run the 40-dispute evaluation. The Claude proposer runs only in the Python version.

## Run it

```bash
pip install -r requirements.txt
python cli.py --seed 1021                 # offline, heuristic proposer
streamlit run app.py                      # demo UI

ant auth login   # or set ANTHROPIC_API_KEY
python cli.py --seed 1021 --mode llm      # Claude proposes and explains
python eval.py --n 20 --llm               # adds the LLM rows and the LLM-only baseline (uses API tokens)
```

## Results so far (offline, measured)

40 generated disputes on one tape: 32 with 1 to 3 planted convention differences, 8 that also include a stale tape (8 loans missing) that no hypothesis covers.

| Metric | Brute-force order | Heuristic ranking |
| --- | --- | --- |
| On-menu disputes reproduced exactly (every line) | 32/32 | 32/32 |
| Planted causes recovered exactly | 32/32 | 32/32 |
| Off-menu disputes correctly flagged as "not reconcilable" | 8/8 | 8/8 |
| Median engine runs to first exact match | 37.5 | 28 |
| Mean time per dispute | ~1 s | ~1 s |

**What these numbers do and don't show.** The hypothesis menu is small (18 conventions, up to 3 at once), so even brute force solves every case in about a second. The value of a good proposer shows up as fewer engine runs, and it will matter more as the menu grows (row-level hypotheses, many facilities, slower engines). The Claude rows (`--llm`) and the **LLM-only baseline** (ask Claude for the causes with no engine to check against) have not been run yet; that comparison is the most important result to add.

## Design decisions worth discussing

- **Match every line, not just the total.** Two different explanations can produce the same final number by coincidence. Requiring gross, ineligible, eligible, excess concentration, advance rate and borrowing base to all match makes accidental fits very unlikely.
- **Planted causes must each be necessary.** The generator rejects disputes where a cause has no effect in combination (for example, rounding that changes nothing). Otherwise the "answer key" would be wrong.
- **Finish the whole layer before answering.** When a 2-change explanation is found, all 2-change combinations are still tested, so the agent can report when more than one explanation fits.
- **Say "I can't reconcile this".** Off-menu disputes are part of the evaluation, so the agent is scored on not forcing a fit.
- **Waterfall order matters.** When changes interact, each step's delta depends on order; the running total always ends at the borrower's number.

## Limitations

- Synthetic tape and a mock agreement written for this demo, not real customer data or a real contract.
- The hypothesis menu is fixed and written by hand. Turning a real credit agreement into this menu automatically is the next step (see roadmap).
- No row-level hypotheses yet (for example "borrower excluded these 12 loans manually").

## Roadmap

1. Run the Claude proposer and the LLM-only baseline; report accuracy, engine runs, tokens and cost per dispute.
2. Replace the mock agreement with a real warehouse agreement from SEC EDGAR, and extract the rules and the hypothesis menu from it with Claude (each rule citing its clause).
3. Row-level hypotheses: find the smallest set of loans whose inclusion or exclusion explains a residual.
4. Slack bot: forward a borrower's email with the tape and certificate, get the waterfall and draft reply back.
