"""Deterministic borrowing base engine.

Every dollar is computed here, never by the LLM. Each `Params` field is a
"convention" a borrower might apply differently from the agreement. The
lender's reading of the agreement is `Params()` (the defaults).
"""
from __future__ import annotations

import math
from dataclasses import dataclass, field, replace, asdict
from typing import Any

import numpy as np
import pandas as pd


@dataclass(frozen=True)
class Params:
    dpd_field: str = "dpd_contractual"          # §1.01(a) measured from contractual due date
    dpd_max: int = 60                            # §1.01(a)
    min_fico: int = 600                          # §1.01(b)
    excluded_states: tuple = ("IL", "NY")        # §1.01(c)
    exclude_modified: bool = True                # §1.01(d)
    cutoff_date: str = "2026-06-30"              # §1.01(e), §1.03
    balance_basis: str = "principal"             # §1.02
    advance_rate: float = 0.85                   # §2.01(a)
    conc_limit: float = 0.02                     # §2.02 as amended
    conc_base: str = "eligible"                  # §2.02: % of Eligible Pool Balance
    rounding: str = "floor"                      # §2.03


LENDER = Params()


@dataclass(frozen=True)
class Knob:
    name: str
    clause: str
    description: str
    alternatives: tuple  # values a borrower might plausibly use instead


KNOBS: list[Knob] = [
    Knob("dpd_field", "§1.01(a)", "Days past due measured from contractual due date vs paid-through date",
         ("dpd_paid_through",)),
    Knob("dpd_max", "§1.01(a)", "Delinquency cut-off for eligibility (agreement: 60 days)", (30, 90)),
    Knob("min_fico", "§1.01(b)", "Minimum FICO at origination (agreement: 600)", (580, 620)),
    Knob("excluded_states", "§1.01(c)", "Excluded states (agreement: IL and NY)", (("NY",), ("IL",), ())),
    Knob("exclude_modified", "§1.01(d)", "Whether modified loans are excluded (agreement: yes)", (False,)),
    Knob("cutoff_date", "§1.01(e), §1.03", "Cut-off date for origination (agreement: 2026-06-30)", ("2026-07-15",)),
    Knob("balance_basis", "§1.02", "Balance used: principal only vs principal plus accrued interest",
         ("principal_plus_interest",)),
    Knob("advance_rate", "§2.01(a)", "Advance rate (agreement: 85%)", (0.80, 0.90)),
    Knob("conc_limit", "§2.02, Amendment No. 1", "Obligor concentration limit (2.0% as amended; 1.5% before)",
         (0.015, 0.025)),
    Knob("conc_base", "§2.02", "Concentration limit measured against eligible pool vs gross pool", ("gross",)),
    Knob("rounding", "§2.03", "Rounding of the final borrowing base (agreement: round down to dollar)",
         ("round", "cents")),
]
KNOB_BY_NAME = {k.name: k for k in KNOBS}


@dataclass(frozen=True)
class Hypothesis:
    knob: str
    value: Any

    @property
    def id(self) -> str:
        v = self.value
        if isinstance(v, tuple):
            v = "+".join(v) if v else "none"
        return f"{self.knob}={v}"

    def describe(self) -> str:
        k = KNOB_BY_NAME[self.knob]
        default = getattr(LENDER, self.knob)
        return f"{k.description}. Borrower may have used {self.value!r} instead of {default!r} ({k.clause})."


ALL_HYPOTHESES: list[Hypothesis] = [Hypothesis(k.name, v) for k in KNOBS for v in k.alternatives]
HYP_BY_ID = {h.id: h for h in ALL_HYPOTHESES}


def apply(params: Params, hyps) -> Params:
    return replace(params, **{h.knob: h.value for h in hyps})


@dataclass
class Certificate:
    gross_balance: float
    ineligible_balance: float
    eligible_balance: float
    excess_concentration: float
    advance_rate: float
    borrowing_base: float
    loans_total: int = 0
    loans_eligible: int = 0
    rows: pd.DataFrame | None = field(default=None, repr=False)

    LINES = ["gross_balance", "ineligible_balance", "eligible_balance",
             "excess_concentration", "advance_rate", "borrowing_base"]

    def lines(self) -> dict:
        return {k: getattr(self, k) for k in self.LINES}


def _round_bb(x: float, mode: str) -> float:
    if mode == "floor":
        return float(math.floor(x + 1e-9))
    if mode == "round":
        return float(round(x))
    return round(x, 2)


def compute(tape: pd.DataFrame, p: Params = LENDER, keep_rows: bool = False) -> Certificate:
    bal = tape["principal_balance"].to_numpy(dtype=float)
    if p.balance_basis == "principal_plus_interest":
        bal = bal + tape["accrued_interest"].to_numpy(dtype=float)
    bal = np.round(bal, 2)

    reason = np.full(len(tape), "", dtype=object)

    def flag(mask, label):
        nonlocal reason
        reason = np.where((reason == "") & mask, label, reason)

    flag(tape[p.dpd_field].to_numpy() > p.dpd_max, "§1.01(a) delinquent")
    flag(tape["fico"].to_numpy() < p.min_fico, "§1.01(b) FICO")
    flag(tape["state"].isin(p.excluded_states).to_numpy(), "§1.01(c) excluded state")
    if p.exclude_modified:
        flag(tape["modified"].to_numpy(dtype=bool), "§1.01(d) modified")
    flag((tape["orig_date"] > p.cutoff_date).to_numpy(), "§1.01(e) after cut-off")

    eligible = reason == ""
    gross = round(float(bal.sum()), 2)
    elig_bal = round(float(bal[eligible].sum()), 2)

    base = elig_bal if p.conc_base == "eligible" else gross
    cap = p.conc_limit * base
    per_obligor = pd.Series(bal[eligible]).groupby(tape["obligor_id"].to_numpy()[eligible]).sum()
    excess = round(float((per_obligor - cap).clip(lower=0).sum()), 2)

    bb = _round_bb(p.advance_rate * (elig_bal - excess), p.rounding)
    rows = None
    if keep_rows:
        rows = tape[["loan_id", "obligor_id"]].copy()
        rows["balance"] = bal
        rows["eligible"] = eligible
        rows["reason"] = reason
    return Certificate(gross, round(gross - elig_bal, 2), elig_bal, excess, p.advance_rate, bb,
                       len(tape), int(eligible.sum()), rows)


def params_dict(p: Params) -> dict:
    return asdict(p)
