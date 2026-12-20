"""Streamlit demo:  streamlit run app.py"""
import pandas as pd
import streamlit as st

from tieout.agent import AGREEMENT
from tieout.data import make_dispute, make_tape
from tieout.pipeline import run_tieout
from tieout.rules import Certificate

st.set_page_config(page_title="Tie-out Agent", layout="wide")
st.title("Tie-out Agent")
st.caption("Borrower says one borrowing base, the lender computes another. The agent finds out why. "
           "The LLM only proposes explanations; code computes and verifies every dollar.")

with st.sidebar:
    st.header("Scenario")
    seed = st.number_input("Dispute seed", 0, 10_000, 1021)
    causes = st.selectbox("Planted causes", [None, 1, 2, 3], format_func=lambda x: "random" if x is None else str(x))
    off_menu = st.checkbox("Also add a cause the agent has no hypothesis for (stale tape)")
    mode = st.radio("Proposer", ["heuristic", "llm", "brute"],
                    help="llm needs ANTHROPIC_API_KEY or `ant auth login`")
    with st.expander("Credit agreement"):
        st.markdown(AGREEMENT)


@st.cache_data
def tape():
    return make_tape(seed=7)


d = make_dispute(int(seed), causes, tape=tape(), off_menu=off_menu)

c1, c2 = st.columns(2)
fmt = lambda c: pd.DataFrame({"line": Certificate.LINES,
                              "amount": [f"{v:.0%}" if k == "advance_rate" else f"${v:,.2f}" for k, v in c.lines().items()]})
c1.subheader("Lender recomputation")
c1.dataframe(fmt(d.lender), hide_index=True, width="stretch")
c2.subheader("Borrower certificate")
c2.dataframe(fmt(d.borrower), hide_index=True, width="stretch")
gap = d.borrower.borrowing_base - d.lender.borrowing_base
st.metric("Gap to explain", f"${gap:,.2f}")

if st.button("Run tie-out agent", type="primary"):
    with st.spinner("Proposing hypotheses and testing them against the engine..."):
        out = run_tieout(d.tape, d.lender, d.borrower, mode)
    r = out["search"]
    a, b, c = st.columns(3)
    a.metric("Engine runs", r.runs)
    b.metric("First exact match at run", r.runs_to_first or "none")
    c.metric("Time", f"{out['seconds']}s")

    if r.solved:
        st.success("Every line of the borrower's certificate reproduced exactly."
                   + (" More than one explanation fits; see below." if r.ambiguous else ""))
    else:
        st.warning("Not fully explained by any known convention. The agent will not force a fit.")

    if out["steps"]:
        st.subheader("Waterfall: lender to borrower, one change at a time")
        st.dataframe(pd.DataFrame(out["steps"])[["change", "delta", "running_total", "loans_flipped",
                                                 "flipped_balance", "sample_loans"]],
                     hide_index=True, width="stretch")
    if out.get("unexplained"):
        st.subheader("Still unexplained, by line")
        st.json({k: v for k, v in out["unexplained"].items() if abs(v) >= 0.01})

    if out["explanation"]:
        st.subheader("Explanation")
        st.markdown(out["explanation"]["summary"])
        st.subheader("Draft email to borrower")
        st.text_area("Email", out["explanation"]["email"], height=220, label_visibility="collapsed")

    with st.expander("Agent trace"):
        st.write("Hypotheses in the order tested:", out["ranked"])
        if out["proposal"]:
            st.json(out["proposal"])
        st.write("Token usage:", out["usage"])
    with st.expander("Answer key (hidden from the agent)"):
        st.write([h.id for h in d.truth] + (["OFF-MENU: stale tape, 8 loans missing"] if d.off_menu else []))
