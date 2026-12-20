"""One tie-out run: propose -> search (code) -> waterfall (code) -> explain."""
from __future__ import annotations

import time

from . import agent
from .search import search, waterfall


def run_tieout(tape, lender, borrower, mode: str = "heuristic", explain: bool = True) -> dict:
    """mode: 'heuristic' (offline), 'llm' (Claude ranks + explains), or 'brute' (no ranking)."""
    usage, t0 = {}, time.perf_counter()
    proposal = None
    if mode == "llm":
        ranked, proposal = agent.llm_rank(lender, borrower, usage)
    elif mode == "heuristic":
        ranked = agent.heuristic_rank(lender, borrower)
    else:
        ranked = list(agent.ALL_HYPOTHESES)

    res = search(tape, borrower, ranked)
    out = {"mode": mode, "ranked": [h.id for h in ranked], "search": res, "steps": [], "explanation": None,
           "proposal": proposal.model_dump() if proposal else None, "usage": usage}
    if res.solved or res.closest:
        sol = res.solutions[0] if res.solved else res.closest
        out["steps"] = waterfall(tape, sol)
        others = [" + ".join(h.id for h in s) for s in res.solutions[1:]]
        if not res.solved:
            others = None
            out["unexplained"] = res.residual_lines
        if explain:
            if mode == "llm":
                out["explanation"] = agent.llm_explain(lender, borrower, out["steps"], usage, others,
                                                       out.get("unexplained"))
            else:
                out["explanation"] = agent.heuristic_explain(lender, borrower, out["steps"], others,
                                                             out.get("unexplained"))
    elif explain:
        out["unexplained"] = res.residual_lines
        out["explanation"] = agent.heuristic_explain(lender, borrower, [], None, res.residual_lines)
    out["seconds"] = round(time.perf_counter() - t0, 2)
    return out
