"""Synthetic loan tapes and planted disputes (ground truth for evaluation)."""
from __future__ import annotations

import random
from dataclasses import dataclass

import numpy as np
import pandas as pd

from .rules import ALL_HYPOTHESES, LENDER, Certificate, Hypothesis, apply, compute

STATES = ["CA", "TX", "FL", "NY", "IL", "GA", "OH", "PA", "NC", "AZ", "WA", "NJ"]


def make_tape(n_loans: int = 3000, seed: int = 7) -> pd.DataFrame:
    """A June 2026 receivables tape with enough edge cases that every convention matters."""
    rng = np.random.default_rng(seed)
    # Obligors: a long tail plus a few heavy obligors that sit near the 1.5% to 2.5% caps.
    n_obligors = int(n_loans * 0.45)
    obligor_ids = np.array([f"MER-{i:04d}" for i in range(n_obligors)])
    weights = rng.pareto(2.2, n_obligors) + 1
    weights[:6] *= 55  # heavy obligors
    weights /= weights.sum()
    obligor = rng.choice(obligor_ids, size=n_loans, p=weights)

    principal = np.round(rng.lognormal(mean=9.4, sigma=0.7, size=n_loans), 2)  # ~$12k median
    accrued = np.round(principal * rng.uniform(0.0, 0.02, n_loans), 2)

    dpd_contract = np.where(rng.random(n_loans) < 0.82, 0, rng.integers(1, 121, n_loans))
    # Paid-through basis differs for some loans (partial payments), usually lower.
    shift = np.where(rng.random(n_loans) < 0.35, rng.integers(5, 40, n_loans), 0)
    dpd_paid = np.clip(dpd_contract - shift, 0, None)

    fico = np.clip(np.round(rng.normal(680, 55, n_loans)), 520, 830).astype(int)
    state = rng.choice(STATES, size=n_loans, p=[.16, .13, .11, .08, .06, .07, .06, .06, .06, .06, .08, .07])
    modified = rng.random(n_loans) < 0.04

    start = np.datetime64("2024-01-01")
    days = rng.integers(0, (np.datetime64("2026-07-15") - start).astype(int) + 1, n_loans)
    orig = (start + days.astype("timedelta64[D]")).astype(str)

    return pd.DataFrame({
        "loan_id": [f"L{100000 + i}" for i in range(n_loans)],
        "obligor_id": obligor,
        "state": state,
        "fico": fico,
        "orig_date": orig,
        "principal_balance": principal,
        "accrued_interest": accrued,
        "dpd_contractual": dpd_contract,
        "dpd_paid_through": dpd_paid,
        "modified": modified,
    })


@dataclass
class Dispute:
    seed: int
    tape: pd.DataFrame
    lender: Certificate
    borrower: Certificate
    truth: list[Hypothesis]
    off_menu: bool = False  # True if the borrower also did something no hypothesis covers


def _same(a: Certificate, b: Certificate) -> bool:
    return all(abs(getattr(a, k) - getattr(b, k)) < 0.005 for k in Certificate.LINES)


def make_dispute(seed: int, n_causes: int | None = None, tape: pd.DataFrame | None = None,
                 off_menu: bool = False) -> Dispute:
    """Pick 1 to 3 conventions at random, apply them as the borrower would, and keep the answer key.

    off_menu=True also runs the borrower's numbers on a stale tape missing a few loans: a cause the
    agent has no hypothesis for. The right behaviour is to say so, not to force a fit.
    """
    rnd = random.Random(seed)
    tape = tape if tape is not None else make_tape(seed=seed)
    lender = compute(tape, LENDER)
    k = n_causes or rnd.choice([1, 1, 2, 2, 3])
    for _ in range(100):
        picks, used = [], set()
        for h in rnd.sample(ALL_HYPOTHESES, len(ALL_HYPOTHESES)):
            if h.knob not in used:
                picks.append(h)
                used.add(h.knob)
            if len(picks) == k:
                break
        borrower_tape = tape.drop(tape.sample(n=8, random_state=seed).index) if off_menu else tape
        borrower = compute(borrower_tape, apply(LENDER, picks))
        if off_menu:
            return Dispute(seed, tape, lender, borrower, picks, True)
        # Every planted cause must be necessary: drop any one and the certificate changes.
        # Otherwise a smaller explanation is equally true and the answer key would be wrong.
        necessary = all(
            not _same(compute(tape, apply(LENDER, [x for x in picks if x is not h])), borrower) for h in picks)
        if necessary and abs(borrower.borrowing_base - lender.borrowing_base) >= 1:
            return Dispute(seed, tape, lender, borrower, picks)
    raise RuntimeError("could not build an identifiable dispute")
