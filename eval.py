"""Evaluate tie-out modes on generated disputes with known causes.

python eval.py --n 30                     # offline: brute force vs heuristic ranking
python eval.py --n 20 --llm               # adds Claude ranking and the LLM-only baseline (costs API tokens)
"""
import argparse
import json
import statistics as st
import time
from pathlib import Path

from tieout import agent
from tieout.data import make_dispute, make_tape
from tieout.pipeline import run_tieout

ap = argparse.ArgumentParser()
ap.add_argument("--n", type=int, default=30)
ap.add_argument("--llm", action="store_true")
ap.add_argument("--off-menu-every", type=int, default=5, help="every k-th dispute also has a cause not on the menu (0 = never)")
a = ap.parse_args()

modes = ["brute", "heuristic"] + (["llm"] if a.llm else [])
tape = make_tape(seed=7)  # one tape, many disputes
rows = []
for seed in range(1000, 1000 + a.n):
    off = bool(a.off_menu_every) and (seed % a.off_menu_every == 0)
    d = make_dispute(seed, tape=tape, off_menu=off)
    truth = sorted(h.id for h in d.truth)
    row = {"seed": seed, "truth": truth, "off_menu": off,
           "gap": round(d.borrower.borrowing_base - d.lender.borrowing_base, 2)}
    for m in modes:
        out = run_tieout(d.tape, d.lender, d.borrower, m, explain=False)
        r = out["search"]
        found = [sorted(h.id for h in s) for s in r.solutions]
        row[m] = {"solved": r.solved, "correct": (not r.solved) if off else truth in found, "top_is_truth": bool(found) and found[0] == truth,
                  "ambiguous": r.ambiguous, "runs": r.runs, "runs_to_first": r.runs_to_first,
                  "seconds": out["seconds"], "usage": out["usage"]}
    if a.llm:
        usage = {}
        guess = sorted(agent.llm_only_baseline(d, usage))
        row["llm_only"] = {"guess": guess, "correct": guess == truth, "usage": usage}
    rows.append(row)
    print(seed, truth, {m: (row[m]["correct"], row[m]["runs_to_first"]) for m in modes})

def summary(m):
    on = [r[m] for r in rows if not r["off_menu"]]
    off = [r[m] for r in rows if r["off_menu"]]
    xs = on
    rtf = [x["runs_to_first"] for x in xs if x["runs_to_first"]]
    s = {"on_menu_disputes": len(on),
         "exact_reproduction": sum(x["solved"] for x in xs) / len(xs),
         "true_cause_found": sum(x["correct"] for x in xs) / len(xs),
         "top_explanation_correct": sum(x["top_is_truth"] for x in xs) / len(xs),
         "off_menu_disputes": len(off),
         "off_menu_correctly_flagged_unexplained": (sum(x["correct"] for x in off) / len(off)) if off else None,
         "ambiguous_cases": sum(x["ambiguous"] for x in xs),
         "median_runs_to_first_match": st.median(rtf) if rtf else None,
         "mean_seconds": round(st.mean(x["seconds"] for x in on + off), 2)}
    if m == "llm":
        s["tokens_in"] = sum(x["usage"].get("input_tokens", 0) for x in on + off)
        s["tokens_out"] = sum(x["usage"].get("output_tokens", 0) for x in on + off)
    return s

report = {m: summary(m) for m in modes}
if a.llm:
    on_rows = [r for r in rows if not r["off_menu"]]
    report["llm_only_baseline"] = {"cause_set_exactly_right_on_menu": sum(r["llm_only"]["correct"] for r in on_rows) / len(on_rows)}
report["n_disputes"] = len(rows)
Path("results").mkdir(exist_ok=True)
stamp = time.strftime("%Y%m%d-%H%M%S")
Path(f"results/eval-{stamp}.json").write_text(json.dumps({"summary": report, "rows": rows}, indent=2, default=str))
print(json.dumps(report, indent=2))
