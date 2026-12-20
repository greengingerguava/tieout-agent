"""Find the smallest set of convention changes that reproduces the borrower's number exactly.

The proposer (LLM or heuristic) only orders the candidates. Code decides what is true.
"""
from __future__ import annotations

import itertools
import time
from dataclasses import dataclass, field

import pandas as pd

from .rules import LENDER, Certificate, Hypothesis, apply, compute

LINE_TOL = 0.005  # a cent


def matches(a: Certificate, b: Certificate) -> bool:
    return all(abs(getattr(a, k) - getattr(b, k)) < LINE_TOL for k in Certificate.LINES)


@dataclass
class SearchResult:
    solutions: list[list[Hypothesis]]
    runs: int
    runs_to_first: int | None
    seconds: float
    closest: list[Hypothesis] = field(default_factory=list)
    closest_gap: float | None = None          # borrowing base gap left after the closest explanation
    residual_lines: dict = field(default_factory=dict)

    @property
    def solved(self) -> bool:
        return bool(self.solutions)

    @property
    def ambiguous(self) -> bool:
        return len(self.solutions) > 1


def _combos(ranked: list[Hypothesis], k: int):
    """Combinations of k hypotheses on distinct knobs, best-ranked first."""
    rank = {h.id: i for i, h in enumerate(ranked)}
    combos = [c for c in itertools.combinations(ranked, k) if len({h.knob for h in c}) == k]
    combos.sort(key=lambda c: sum(rank[h.id] for h in c))
    return combos


def search(tape: pd.DataFrame, borrower: Certificate, ranked: list[Hypothesis],
           max_size: int = 3, budget: int = 5000) -> SearchResult:
    """Match every certificate line, not only the final number, so explanations are not coincidences."""
    t0 = time.perf_counter()
    runs, first = 0, None
    best, best_dist, best_cert = [], float("inf"), None
    for k in range(1, max_size + 1):
        found = []
        for combo in _combos(ranked, k):
            if runs >= budget:
                break
            runs += 1
            cert = compute(tape, apply(LENDER, combo))
            # Closest = fewest dollars left unexplained across every certificate line.
            dist = sum(abs(getattr(cert, k) - getattr(borrower, k)) for k in Certificate.LINES if k != "advance_rate") \
                + (1e12 if abs(cert.advance_rate - borrower.advance_rate) > 1e-9 else 0)
            if dist < best_dist:
                best, best_dist, best_cert = list(combo), dist, cert
            if matches(cert, borrower):
                found.append(list(combo))
                first = first or runs
        if found:  # finish the whole size-k layer so we can say when two explanations fit
            return SearchResult(found, runs, first, time.perf_counter() - t0, found[0], 0.0)
    # No exact fit. Also try "no change" so a single small off-menu issue is not forced onto a hypothesis.
    base = compute(tape, LENDER)
    base_dist = sum(abs(getattr(base, k) - getattr(borrower, k)) for k in Certificate.LINES if k != "advance_rate") \
        + (1e12 if abs(base.advance_rate - borrower.advance_rate) > 1e-9 else 0)
    if base_dist <= best_dist:
        best, best_cert = [], base
    residual = {k: round(getattr(borrower, k) - getattr(best_cert, k), 2) for k in Certificate.LINES}
    return SearchResult([], runs, None, time.perf_counter() - t0, best,
                        abs(residual["borrowing_base"]), residual)


def waterfall(tape: pd.DataFrame, solution: list[Hypothesis]) -> list[dict]:
    """Walk from the lender's number to the borrower's one change at a time.

    The order matters when changes interact, so the last row is always checked against the total.
    """
    steps, applied = [], []
    prev = compute(tape, LENDER, keep_rows=True)
    for h in solution:
        applied.append(h)
        cur = compute(tape, apply(LENDER, applied), keep_rows=True)
        flips = (prev.rows["eligible"] != cur.rows["eligible"])
        steps.append({
            "change": h.id,
            "describe": h.describe(),
            "delta": round(cur.borrowing_base - prev.borrowing_base, 2),
            "running_total": cur.borrowing_base,
            "loans_flipped": int(flips.sum()),
            "flipped_balance": round(float(cur.rows.loc[flips, "balance"].sum()), 2),
            "sample_loans": cur.rows.loc[flips, "loan_id"].head(5).tolist(),
        })
        prev = cur
    return steps
