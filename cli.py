"""Run one tie-out in the terminal.  python cli.py --seed 3 [--mode llm]"""
import argparse

from tieout.data import make_dispute
from tieout.pipeline import run_tieout

ap = argparse.ArgumentParser()
ap.add_argument("--seed", type=int, default=3)
ap.add_argument("--causes", type=int, default=None)
ap.add_argument("--mode", choices=["heuristic", "llm", "brute"], default="heuristic")
a = ap.parse_args()

d = make_dispute(a.seed, a.causes)
print(f"Lender borrowing base:   ${d.lender.borrowing_base:,.2f}")
print(f"Borrower borrowing base: ${d.borrower.borrowing_base:,.2f}")
print(f"Gap: ${d.borrower.borrowing_base - d.lender.borrowing_base:,.2f}\n")
out = run_tieout(d.tape, d.lender, d.borrower, a.mode)
r = out["search"]
print(f"Engine runs: {r.runs} (first exact match at run {r.runs_to_first}), {r.seconds:.2f}s")
if r.solved:
    print("Explanation found:" + ("  (AMBIGUOUS: more than one fits)" if r.ambiguous else ""))
    for s in out["steps"]:
        print(f"  {s['change']:<38} {s['delta']:>14,.2f}  -> {s['running_total']:>16,.2f}   loans flipped: {s['loans_flipped']}")
    print("\n" + out["explanation"]["summary"] + "\n\n--- draft email ---\n" + out["explanation"]["email"])
else:
    print(f"No exact explanation. Closest: {[h.id for h in r.closest]} (gap ${r.closest_gap:,.2f})")
print("\nAnswer key (hidden from the agent):", [h.id for h in d.truth])
