# Tonight's plan (about 6 hours)

The code runs offline already. Your job tonight is to make it yours, add the one missing result, and ship it.

| Time | Do this | Done when |
| --- | --- | --- |
| 0:00 to 1:00 | Read every file. Run `python cli.py --seed 1021` and `streamlit run app.py`. Change one thing (for example add a knob: "FICO measured at origination vs current"). | You can explain each file without looking |
| 1:00 to 1:30 | Get API access (`ant auth login` or an API key). Run `python cli.py --seed 1021 --mode llm`. | Claude ranks and explains one dispute |
| 1:30 to 2:30 | Run `python eval.py --n 20 --llm`. Put the real numbers in the README results table, including the LLM-only baseline. Do not edit numbers by hand. | README shows measured Claude results |
| 2:30 to 3:30 | One improvement you choose and measure (ideas: a harder dispute type, row-level residual search, a real EDGAR agreement clause). | Before and after numbers |
| 3:30 to 4:30 | Push to a public GitHub repo. Deploy on Streamlit Community Cloud (add the API key as a secret, or keep the public demo on heuristic mode). | A link anyone can open |
| 4:30 to 5:15 | Record a 2-minute video: the problem (20 s), run a dispute (60 s), an off-menu dispute where it refuses to force a fit (20 s), results and next step (20 s). | Video link |
| 5:15 to 6:00 | DM Mohit on LinkedIn (his post says to DM him about founding engineer roles). Short: what you built, why it matters to Levocred, links. | Sent |

## Questions to be ready for

- Why not let the LLM just compute the number? (Exactness, reproducibility, audit trail.)
- What if two explanations both fit? (We finish the search layer and report ambiguity.)
- What if nothing fits? (Off-menu test cases; residual by line; ask for the loan file.)
- How would this scale to 50 facilities and real agreements? (Contract-to-rule extraction, cached compiled facilities, ranking matters more as the menu grows.)
- What are the limits of your evaluation? (Synthetic data, hand-written menu, small search space.)
