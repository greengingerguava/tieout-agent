"""Proposers rank hypotheses; explainers write the answer. Neither computes a dollar.

Two implementations of each:
- heuristic: rules that read which certificate lines differ (works offline, the baseline)
- llm: Claude reads the agreement and both certificates (needs ANTHROPIC_API_KEY or `ant auth login`)
"""
from __future__ import annotations

from pathlib import Path

from pydantic import BaseModel, Field

from .rules import ALL_HYPOTHESES, HYP_BY_ID, LENDER, Certificate, Hypothesis

MODEL = "claude-opus-5-5"
AGREEMENT = (Path(__file__).resolve().parent.parent / "agreement.md").read_text()

ELIGIBILITY_KNOBS = {"dpd_field", "dpd_max", "min_fico", "excluded_states", "exclude_modified", "cutoff_date"}


def line_deltas(lender: Certificate, borrower: Certificate) -> dict:
    return {k: round(getattr(borrower, k) - getattr(lender, k), 2) for k in Certificate.LINES}


def fmt_cert(c: Certificate) -> str:
    return "\n".join(f"  {k}: {v:,.2f}" if k != "advance_rate" else f"  {k}: {v:.2%}" for k, v in c.lines().items())


# ---------------------------------------------------------------- heuristic baseline
def heuristic_rank(lender: Certificate, borrower: Certificate) -> list[Hypothesis]:
    d = line_deltas(lender, borrower)
    score = {}
    for h in ALL_HYPOTHESES:
        s = 0
        if h.knob == "balance_basis" and d["gross_balance"]:
            s += 3
        if h.knob in ELIGIBILITY_KNOBS and d["ineligible_balance"]:
            s += 2
        if h.knob in ("conc_limit", "conc_base") and d["excess_concentration"]:
            s += 2
        if h.knob == "advance_rate" and d["advance_rate"]:
            s += 5 if abs(h.value - borrower.advance_rate) < 1e-9 else -5
        if h.knob == "rounding":
            s += 1 if abs(d["borrowing_base"]) < 1 else -1
        score[h.id] = s
    return sorted(ALL_HYPOTHESES, key=lambda h: -score[h.id])


def heuristic_explain(lender, borrower, steps, ambiguous_with=None, unexplained=None) -> dict:
    lines = [f"- **{s['change']}** moves the borrowing base by ${s['delta']:,.2f}"
             + (f" ({s['loans_flipped']} loans, ${s['flipped_balance']:,.2f} change eligibility)" if s["loans_flipped"] else "")
             for s in steps]
    gap = borrower.borrowing_base - lender.borrowing_base
    if unexplained is not None:
        left = {k: v for k, v in unexplained.items() if abs(v) >= 0.01}
        summary = (f"The ${gap:,.2f} gap is NOT fully explained by any known convention. "
                   + (f"{len(steps)} difference(s) explain part of it:\n" + "\n".join(lines) if steps else "")
                   + f"\n\nStill unexplained (borrower minus best fit): {left}. "
                   "This usually means the borrower used a different loan list (stale or edited tape). "
                   "Ask for their loan-level eligibility file before signing.")
        email = ("Hi team,\n\nOur June borrowing base recomputation does not match your certificate "
                 f"(${lender.borrowing_base:,.0f} vs ${borrower.borrowing_base:,.2f}), and we cannot reconcile it from "
                 "the tape you sent. Could you share the loan-level file behind your certificate, including which "
                 "loans you treated as eligible?\n\nThanks")
        return {"summary": summary, "email": email}
    summary = f"The ${gap:,.2f} gap is fully explained by {len(steps)} convention difference(s):\n" + "\n".join(lines)
    if ambiguous_with:
        summary += "\n\nNote: another combination also reproduces the number exactly: " + ", ".join(ambiguous_with)
    email = ("Hi team,\n\nWe recomputed the June borrowing base at "
             f"${lender.borrowing_base:,.0f} against your ${borrower.borrowing_base:,.2f}. "
             "We can reproduce your figure exactly if the following were applied:\n"
             + "\n".join(f"- {s['describe']}" for s in steps)
             + "\n\nCould you confirm, or send the calculation you used? Loan-level detail attached.\n\nThanks")
    return {"summary": summary, "email": email}


# ---------------------------------------------------------------- LLM
class RankedHypothesis(BaseModel):
    hypothesis_id: str = Field(description="Exactly one id from the menu")
    clause: str = Field(description="The agreement section this concerns, e.g. §1.01(a)")
    rationale: str = Field(description="One sentence: which certificate line difference points here")


class Proposal(BaseModel):
    ranked: list[RankedHypothesis] = Field(description="Most likely first. Include every menu id you consider plausible.")
    best_guess: list[str] = Field(description="Your best guess of the exact set of menu ids that together cause the difference")
    new_conventions: list[str] = Field(description="Other possible causes NOT on the menu, for a human to check. May be empty.")


class Explanation(BaseModel):
    summary: str = Field(description="Plain-English explanation for a credit analyst, 3 to 6 sentences, cite clauses")
    email: str = Field(description="Short, polite email to the borrower asking them to confirm, quoting dollar amounts given")


def _client():
    import anthropic
    return anthropic.Anthropic()


def _parse(output_format, prompt: str, usage: dict):
    resp = _client().beta.messages.parse(
        model=MODEL,
        max_tokens=16000,
        betas=["server-side-fallback-2026-07-01"],
        fallbacks="default",  # if a safety classifier declines, the API retries on a fallback model
        output_config={"effort": "medium"},
        messages=[{"role": "user", "content": prompt}],
        output_format=output_format,
    )
    if resp.stop_reason == "refusal":
        raise RuntimeError("model declined the request")
    usage["input_tokens"] = usage.get("input_tokens", 0) + resp.usage.input_tokens
    usage["output_tokens"] = usage.get("output_tokens", 0) + resp.usage.output_tokens
    usage["calls"] = usage.get("calls", 0) + 1
    return resp.parsed_output


def llm_rank(lender: Certificate, borrower: Certificate, usage: dict) -> tuple[list[Hypothesis], Proposal]:
    menu = "\n".join(f"- {h.id}: {h.describe()}" for h in ALL_HYPOTHESES)
    prompt = f"""You are a credit operations analyst at a lender. A borrower's borrowing base certificate does not
match the lender's recomputation from the same loan tape. Rank the menu of hypotheses by how likely each one
contributes to the difference. Read the line-by-line differences carefully: which lines moved, and in which direction.
Do not compute the final answer; code will test your hypotheses exactly.

<agreement>
{AGREEMENT}
</agreement>

<lender_certificate>
{fmt_cert(lender)}
  loans: {lender.loans_total}, eligible: {lender.loans_eligible}
</lender_certificate>

<borrower_certificate>
{fmt_cert(borrower)}
</borrower_certificate>

<line_differences borrower_minus_lender>
{line_deltas(lender, borrower)}
</line_differences>

<hypothesis_menu>
{menu}
</hypothesis_menu>"""
    proposal = _parse(Proposal, prompt, usage)
    ranked, seen = [], set()
    for r in proposal.ranked:
        h = HYP_BY_ID.get(r.hypothesis_id)
        if h and h.id not in seen:
            ranked.append(h)
            seen.add(h.id)
    # Anything the model left out goes to the back of the queue, so search stays complete.
    ranked += [h for h in heuristic_rank(lender, borrower) if h.id not in seen]
    return ranked, proposal


def llm_explain(lender, borrower, steps, usage: dict, ambiguous_with=None, unexplained=None) -> dict:
    prompt = f"""Write an explanation of a borrowing base discrepancy for a credit analyst, and a short email to the borrower.
Use ONLY the numbers given below. Do not calculate new figures. Cite agreement sections.

<agreement>
{AGREEMENT}
</agreement>

Lender borrowing base: {lender.borrowing_base:,.2f}
Borrower borrowing base: {borrower.borrowing_base:,.2f}

Verified by recomputation, applied in this order (each delta is exact):
{steps}

Other combinations that also reproduce the borrower's number exactly: {ambiguous_with or 'none'}

{"IMPORTANT: these changes do NOT fully reproduce the borrower's certificate. Amounts still unexplained, by line (borrower minus best fit): " + str(unexplained) + ". Say clearly that the gap is not fully explained, do not invent a cause, and ask the borrower for their loan-level file." if unexplained else "The changes above reproduce every line of the borrower's certificate exactly."}"""
    exp = _parse(Explanation, prompt, usage)
    return {"summary": exp.summary, "email": exp.email}


def llm_only_baseline(dispute, usage: dict) -> list[str]:
    """Baseline: ask the LLM for the causes directly, with no engine to test against."""
    lender, borrower = dispute.lender, dispute.borrower
    _, proposal = llm_rank(lender, borrower, usage)
    return [i for i in proposal.best_guess if i in HYP_BY_ID]
