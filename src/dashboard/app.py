"""The VendorLens dashboard.

Run it from the repo root:

    pip install -r requirements-dashboard.txt
    streamlit run src/dashboard/app.py

This file only draws things. Every number comes from src/dashboard/data.py,
which calls the same code as the command-line tools.
"""

import sys
from datetime import date
from pathlib import Path

# Streamlit runs this file as a script, so make "src" importable from the repo root.
sys.path.insert(0, str(Path(__file__).resolve().parents[2]))

import altair as alt  # noqa: E402
import pandas as pd  # noqa: E402
import streamlit as st  # noqa: E402

from src.dashboard.data import (  # noqa: E402
    FIRM_NAME, find_score, find_tracker_row, fix_options, load_portfolio, questionnaire_label,
    rating_counts, simulate_fixes, table_rows, vendor_findings,
)
from src.questionnaire.tracker import STATE_LABEL  # noqa: E402
from src.remediation.scenario import cutoff_note, load_scenario, run_scenario, to_markdown  # noqa: E402
from src.reporting.summary import build_summary  # noqa: E402
from src.scoring.risk import RATING_ORDER, RATING_THRESHOLDS, SOURCE_WEIGHTS  # noqa: E402

# Colors that read on both light and dark backgrounds. The rating is always
# written out as text as well, so color is never the only signal.
INHERENT_COLOR = "#8b95a5"
RESIDUAL_COLOR = "#3b82f6"

st.set_page_config(page_title="VendorLens", page_icon=":mag:", layout="wide")


@st.cache_data(show_spinner=False)
def get_portfolio(as_of: date):
    return load_portfolio(as_of)


@st.cache_resource(show_spinner=False)
def get_remediation(as_of: date):
    return run_scenario(load_scenario(), as_of)


# ---------------------------------------------------------------------------
# Sidebar
# ---------------------------------------------------------------------------

default_date = load_portfolio().as_of
with st.sidebar:
    st.title("VendorLens")
    st.caption("Third-party risk management for a fictional commercial real estate firm.")
    st.warning("Simulated data. Every vendor, DNS record, answer and date is invented.")
    as_of = st.date_input(
        "Report date", value=default_date,
        help="Move this forward to see reviews become overdue and questionnaires expire.")
    portfolio = get_portfolio(as_of)
    st.caption(f"{len(portfolio.scores)} vendors | {FIRM_NAME}")

tab_overview, tab_vendor, tab_reviews, tab_fix, tab_summary, tab_method = st.tabs(
    ["Overview", "Vendor detail", "Review tracker", "Remediation", "Executive summary", "How it works"])

# ---------------------------------------------------------------------------
# Overview
# ---------------------------------------------------------------------------

with tab_overview:
    st.subheader("Which vendors should we worry about first?")
    counts = rating_counts(portfolio.scores)
    for column, (rating, n) in zip(st.columns(len(counts)), counts.items()):
        column.metric(rating, n)

    rows = pd.DataFrame(table_rows(portfolio))

    chart_data = rows.sort_values("Residual", ascending=False)
    order = list(chart_data["Vendor"])
    x_scale = alt.Scale(domain=[0, 100])
    y_axis = alt.Y("Vendor:N", sort=order, title=None, axis=alt.Axis(labelLimit=240, labelOverlap=False))
    tooltip = ["Vendor", "Rating", "Measure", "Score", "Control credit", "Biggest fix"]

    # One dot per measure, in long format so the chart has a proper legend.
    dots = chart_data.melt(id_vars=["Vendor", "Rating", "Control credit", "Biggest fix"],
                           value_vars=["Inherent", "Residual"], var_name="Measure", value_name="Score")
    link = alt.Chart(chart_data).mark_rule(strokeWidth=2, opacity=0.5).encode(
        y=y_axis, x=alt.X("Residual:Q", scale=x_scale, title="Risk score (0 to 100)"), x2="Inherent:Q")
    points = alt.Chart(dots).mark_circle(size=110, opacity=1).encode(
        y=y_axis, x=alt.X("Score:Q", scale=x_scale),
        color=alt.Color("Measure:N", sort=["Inherent", "Residual"],
                        scale=alt.Scale(domain=["Inherent", "Residual"], range=[INHERENT_COLOR, RESIDUAL_COLOR]),
                        legend=alt.Legend(title=None, orient="top")),
        tooltip=tooltip)
    cutoffs = pd.DataFrame({"x": [c for c, _ in RATING_THRESHOLDS if c > 0]})
    rules = alt.Chart(cutoffs).mark_rule(strokeDash=[3, 4], opacity=0.35).encode(x="x:Q")
    st.altair_chart((rules + link + points).properties(height=26 * len(order) + 30), width="stretch")
    st.caption(
        "Inherent risk is what the vendor could cost us. Residual risk is what is left after crediting its "
        "controls, and the line between them is the credit earned. Dashed lines mark the rating cut-offs at "
        + ", ".join(str(int(c)) for c, _ in reversed(RATING_THRESHOLDS) if c > 0) + ".")

    selected = st.multiselect("Show ratings", RATING_ORDER[::-1], default=RATING_ORDER[::-1])
    shown = rows[rows["Rating"].isin(selected)]
    st.dataframe(
        shown, hide_index=True, width="stretch", height=38 + 35 * len(shown),
        column_config={
            "Inherent": st.column_config.NumberColumn(format="%.1f"),
            "Residual": st.column_config.ProgressColumn(min_value=0, max_value=100, format="%.1f"),
            "Control credit": st.column_config.NumberColumn(format="%.1f"),
        })

# ---------------------------------------------------------------------------
# Vendor detail
# ---------------------------------------------------------------------------

with tab_vendor:
    ids = {f"{s.vendor_id}  {s.vendor_name}": s.vendor_id for s in portfolio.scores}
    choice = st.selectbox("Vendor", list(ids), index=0)
    vid = ids[choice]
    score = find_score(portfolio, vid)
    inventory = portfolio.vendors[vid]
    review = find_tracker_row(portfolio, vid)

    st.subheader(f"{score.vendor_name}: {score.rating}")
    st.caption(f"{inventory['category']} | owner: {inventory['internal_owner']} | "
               f"contract renews {inventory['contract_renewal']}")
    m1, m2, m3 = st.columns(3)
    m1.metric("Inherent risk", score.inherent_score, help=f"{score.inherent_tier} tier")
    m2.metric("Residual risk", score.residual_score, delta=f"{score.residual_score - score.inherent_score:.1f}",
              delta_color="inverse")
    m3.metric("Rating", score.rating)
    st.markdown(f"**Review:** {STATE_LABEL[review.state]}" + (f" ({review.detail})" if review.detail else ""))

    st.markdown("**Evidence behind the score**")
    e1, e2, e3 = st.columns(3)
    e1.metric(f"Technical (weight {SOURCE_WEIGHTS['technical']})", f"gap {score.technical_gap:.2f}",
              help="0 means every check passed. 1 means the technical controls have failed completely.")
    q_text = "does not apply" if score.questionnaire_gap is None else f"gap {score.questionnaire_gap:.2f}"
    e2.metric(f"Questionnaire (weight {SOURCE_WEIGHTS['questionnaire']})", q_text,
              help=questionnaire_label(score))
    a_text = "does not apply" if score.assurance_gap is None else f"gap {score.assurance_gap:.2f}"
    e3.metric(f"SOC 2 (weight {SOURCE_WEIGHTS['assurance']})", a_text, help=f"Status: {score.soc2_status}")
    st.caption(f"Combined control gap: {score.control_gap:.2f}. "
               "A gap of 0 means every control is in place and 1 means none are.")

    for flag in review.flags:
        st.warning(flag)

    st.markdown("**What if we fixed something?**")
    options = fix_options(score)
    if not options:
        st.info("Nothing is open for this vendor. Its rating comes from what it holds, not from weak controls. "
                "The response is contingency planning: backups, an exit plan and monitoring.")
    else:
        labels = {o.key: f"{o.label}  ({'up to ' if o.best_case else ''}-{o.reduction} alone)" for o in options}
        picked = st.multiselect("Choose what to fix", list(labels), format_func=labels.get)
        result = simulate_fixes(portfolio, vid, picked)
        c1, c2 = st.columns(2)
        c1.metric("Residual risk after the fixes", result.after,
                  delta=f"{result.change:.1f}" if picked else None, delta_color="inverse")
        c2.metric("Rating after the fixes", result.rating_after)
        if result.rating_after != result.rating_before:
            c2.caption(f"Changes from {result.rating_before} to {result.rating_after}.")
        if any(o.best_case and o.key in picked for o in options):
            st.caption("Fixing the questionnaire assumes the vendor answers perfectly, so that part is a best case.")

    with st.expander("Technical findings"):
        findings = vendor_findings(portfolio, vid)
        if not findings:
            st.write("No technical checks apply to this vendor.")
        for f in sorted(findings, key=lambda f: ["FAIL", "ERROR", "WARN", "PASS"].index(f.status)):
            if f.status == "PASS":
                continue
            st.markdown(f"**[{f.status}] {f.rule_id}** ({f.severity}) {f.title}")
            st.write(f.detail)
            if f.recommendation:
                st.caption(f"Fix: {f.recommendation}")
        passed = sum(1 for f in findings if f.status == "PASS")
        st.caption(f"{passed} of {len(findings)} checks passed.")

    with st.expander("Questionnaire answers"):
        q = portfolio.questionnaires.get(vid)
        if q is None or q.status != "scored":
            st.write(f"Status: {questionnaire_label(score)}. No answers are counted.")
        else:
            st.caption(f"Submitted {q.submitted}, valid until {q.next_due}.")
            table = pd.DataFrame([{
                "Question": r.question_id, "Topic": r.title or r.text, "Weight": r.weight, "Answer": r.answer,
                "Credit": "excluded" if r.credit is None else r.credit,
                "Note": r.note,
            } for r in q.results])
            st.dataframe(table, hide_index=True, width="stretch")

# ---------------------------------------------------------------------------
# Review tracker
# ---------------------------------------------------------------------------

with tab_reviews:
    st.subheader("Who do we need to chase?")
    state_counts = {}
    for r in portfolio.tracker:
        state_counts[r.state] = state_counts.get(r.state, 0) + 1
    shown_states = ["response_overdue", "overdue", "due_soon", "current", "not_required"]
    for column, state in zip(st.columns(len(shown_states)), shown_states):
        column.metric(STATE_LABEL[state], state_counts.get(state, 0))

    tracker = pd.DataFrame([{
        "ID": r.vendor_id, "Vendor": r.vendor_name, "Tier": r.tier,
        "Last review": str(r.last_review) if r.last_review else "-",
        "Next due": str(r.next_due) if r.next_due else "-",
        "Status": STATE_LABEL[r.state] + (f" ({r.detail})" if r.detail else ""),
        "Flags": "; ".join(r.flags),
    } for r in portfolio.tracker])
    st.dataframe(tracker, hide_index=True, width="stretch", height=38 + 35 * len(tracker),
                 column_config={"Flags": st.column_config.TextColumn(width="large")})
    st.caption(f"As of {portfolio.as_of}. Change the report date in the sidebar to see what becomes overdue.")

    flagged = [r for r in portfolio.tracker if r.flags]
    if flagged:
        st.markdown("**Needs attention**")
        for r in flagged:
            st.markdown(f"- **{r.vendor_name}** ({r.vendor_id}): " + "; ".join(r.flags))

# ---------------------------------------------------------------------------
# Remediation
# ---------------------------------------------------------------------------

with tab_fix:
    report = get_remediation(as_of)
    st.subheader(f"If {report.vendor_name} fixes things, does the score come down?")
    st.caption("A simulated set of fixes is applied one at a time and the whole program is re-run after each. "
               f"Everything is measured as of {report.as_of}, so only the fixes change the numbers.")
    final_rating = report.steps[-1].rating
    before = find_score(report.baseline, report.vendor_id)
    f1, f2, f3 = st.columns(3)
    f1.metric("Today", report.before_score, help=before.rating)
    f2.metric("After all fixes", report.after_score, delta=f"{report.after_score - report.before_score:.1f}",
              delta_color="inverse", help=final_rating)
    f3.metric("Rating after all fixes", final_rating)
    if final_rating != before.rating:
        f3.caption(f"Changes from {before.rating} to {final_rating}.")

    labels = ["0. Today"] + [f"{n}. {r.step.title}" for n, r in enumerate(report.steps, start=1)]
    trail = pd.DataFrame({
        "Step": labels,
        "Order": list(range(len(labels))),
        "Score": [report.before_score] + [r.score for r in report.steps],
        "Rating": [before.rating] + [r.rating for r in report.steps],
    })
    line_axis = alt.Axis(labelAngle=0, labelLimit=140, title=None, labelExpr="split(datum.label, '. ')[0]")
    base_chart = alt.Chart(trail).encode(
        x=alt.X("Step:N", sort=labels, axis=line_axis),
        y=alt.Y("Score:Q", scale=alt.Scale(domain=[40, 80]), title="Residual risk score"))
    y_scale = alt.Scale(domain=[40, 80])
    cutoffs = pd.DataFrame({"y": [50.0, 70.0], "name": ["High from 50", "Critical from 70"]})
    floor = pd.DataFrame({"y": [report.floor], "name": [f"Floor {report.floor:g}"]})
    guide_lines = alt.Chart(pd.concat([cutoffs, floor])).mark_rule(strokeDash=[3, 4], opacity=0.4).encode(
        y=alt.Y("y:Q", scale=y_scale))
    # Cut-off labels sit above their lines and the floor label below, so the two near 50 do not collide.
    cutoff_text = alt.Chart(cutoffs).mark_text(align="left", dx=4, dy=-6, fontSize=11, opacity=0.7).encode(
        y=alt.Y("y:Q", scale=y_scale), text="name:N", x=alt.value(4))
    floor_text = alt.Chart(floor).mark_text(align="left", dx=4, dy=10, fontSize=11, opacity=0.7).encode(
        y=alt.Y("y:Q", scale=y_scale), text="name:N", x=alt.value(4))
    guide_text = cutoff_text + floor_text
    path = base_chart.mark_line(color=RESIDUAL_COLOR, strokeWidth=2)
    dots = base_chart.mark_circle(size=110, color=RESIDUAL_COLOR, opacity=1).encode(
        tooltip=["Step", "Score", "Rating"])
    numbers = base_chart.mark_text(dy=-14, fontSize=12).encode(text=alt.Text("Score:Q", format=".1f"))
    st.altair_chart((guide_lines + guide_text + path + dots + numbers).properties(height=300), width="stretch")
    st.caption("The vertical axis starts at 40, not 0, so the steps are visible. The dashed lines are the rating "
               "cut-offs and the floor: even perfect controls leave 60% of the inherent risk.")

    table = pd.DataFrame(
        [{"Step": "0. Today", "Score": report.before_score, "Change": None, "Rating": before.rating,
          "Alone": None, "Review": STATE_LABEL[find_tracker_row(report.baseline, report.vendor_id).state]}] +
        [{"Step": f"{n}. {r.step.title}", "Score": r.score, "Change": r.change, "Rating": r.rating,
          "Alone": r.alone_score, "Review": r.review} for n, r in enumerate(report.steps, start=1)])
    st.dataframe(table, hide_index=True, width="stretch", height=38 + 35 * len(table),
                 column_config={"Score": st.column_config.NumberColumn(format="%.1f"),
                                "Change": st.column_config.NumberColumn(format="%+.1f"),
                                "Alone": st.column_config.NumberColumn(
                                    format="%.1f", help="The score if only this step were applied to today's data.")})

    note = cutoff_note(report.after_score)
    if note:
        st.warning(f"Borderline: {note}")
    st.markdown(f"**What did not change.** Inherent risk is still {report.inherent}, and the floor is "
                f"{report.floor}. Other vendors' scores are "
                f"{'unchanged' if report.other_vendors_unchanged() else 'CHANGED'}.")

    for n, r in enumerate(report.steps, start=1):
        with st.expander(f"{n}. {r.step.title}"):
            st.write(r.step.description)
            for c in r.finding_changes:
                st.markdown(f"- `{c.rule_id}` {c.title}: {c.before} to {c.after}")
            if not r.finding_changes:
                st.caption("No technical finding changed in this step.")
    st.download_button("Download the report as Markdown", to_markdown(report),
                       file_name=f"remediation-{report.vendor_id}.md", mime="text/markdown")

# ---------------------------------------------------------------------------
# Executive summary
# ---------------------------------------------------------------------------

with tab_summary:
    summary = build_summary(portfolio)
    st.markdown(summary)
    st.download_button("Download as Markdown", summary, file_name=f"vendor-risk-summary-{portfolio.as_of}.md",
                       mime="text/markdown")

# ---------------------------------------------------------------------------
# How it works
# ---------------------------------------------------------------------------

with tab_method:
    st.subheader("How a score is made")
    st.markdown(f"""
1. **Inherent risk (0 to 100)** says how much a vendor could hurt the firm, from the data it holds, the access
   it has and how much the business depends on it.
2. **Control gap (0 to 1)** says how far the vendor is from having every control in place. It combines three kinds
   of evidence: technical checks we run ourselves (weight {SOURCE_WEIGHTS['technical']}), the vendor's security
   questionnaire (weight {SOURCE_WEIGHTS['questionnaire']}) and whether an independent SOC 2 report exists
   (weight {SOURCE_WEIGHTS['assurance']}). Evidence that does not apply is left out. Evidence that is missing or
   expired earns no credit.
3. **Residual risk** = inherent x (1 - 0.4 x (1 - gap)). Perfect controls still leave 60% of the risk, and no
   evidence leaves all of it.
4. **Rating**: Critical from 70, High from 50, Medium from 30, otherwise Low.

The full method, with worked examples and limits, is in `docs/scoring-methodology.md`.
""")
