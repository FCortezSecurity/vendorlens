"""Everything the dashboard shows, worked out in plain Python.

The Streamlit app (app.py) only draws what this module returns. Keeping the
numbers here means they can be tested without a browser, and the dashboard can
never disagree with the command-line tools, because it calls the same code.

    load_portfolio()        run the checks, questionnaires, scoring and tracker
    table_rows()            one row per vendor for the main table
    fix_options()           the things that could be fixed for one vendor
    simulate_fixes()        "what if we fixed these?": the new score and rating
    rating_counts()         how many vendors sit at each rating
"""

import csv
from dataclasses import dataclass, replace
from datetime import date
from typing import Iterable, Optional

from src.checks.dns_source import DEFAULT_SIMULATED_FILE, SimulatedDnsSource
from src.checks.runner import run_vendor_checks
from src.questionnaire.scoring import load_responses, score_all_questionnaires
from src.questionnaire.tracker import STATE_LABEL, build_tracker, load_renewals
from src.scoring.risk import RATING_ORDER, evaluate, rating_for, score_all
from src.scoring.tiering import DEFAULT_CSV, load_and_tier

FIRM_NAME = "Sandstone Harbor Realty Group"


@dataclass(frozen=True)
class Portfolio:
    """All results for one run, as of one date."""
    as_of: date
    vendors: dict            # vendor ID -> full inventory row plus its tier
    findings: list           # every technical finding
    questionnaires: dict     # vendor ID -> QuestionnaireResult
    scores: list             # VendorScore, riskiest first
    tracker: list            # TrackerRow, most urgent first
    renewals: dict           # vendor ID -> contract renewal date
    responses: dict          # raw questionnaire responses


def load_portfolio(as_of: Optional[date] = None, dns=None, responses: Optional[dict] = None,
                   soc2_overrides: Optional[dict] = None) -> Portfolio:
    """Run everything. By default this uses the sample data and its own date.

    The optional arguments swap in different inputs, which is how the
    remediation scenario asks "what if this vendor fixed that?" without
    touching any file: a different DNS source, different questionnaire
    responses, or a different SOC 2 status for some vendors.
    """
    file_date, file_responses = load_responses()
    as_of = as_of or file_date
    responses = file_responses if responses is None else responses
    dns = dns if dns is not None else SimulatedDnsSource.from_file(DEFAULT_SIMULATED_FILE)
    soc2_overrides = soc2_overrides or {}

    vendors = load_and_tier()
    findings = run_vendor_checks(dns)
    questionnaires = score_all_questionnaires(findings, responses=responses, as_of=as_of)
    scores = score_all(findings, questionnaires=questionnaires, soc2_overrides=soc2_overrides)
    renewals = load_renewals()
    tracker = build_tracker(vendors, questionnaires, responses, findings, renewals, as_of)
    with open(DEFAULT_CSV, newline="", encoding="utf-8") as f:
        inventory = {row["vendor_id"]: row for row in csv.DictReader(f)}
    merged = {v["vendor_id"]: {**inventory[v["vendor_id"]], **v} for v in vendors}
    for vid, value in soc2_overrides.items():
        merged[vid]["has_soc2"] = value
    return Portfolio(as_of, merged, findings, questionnaires, scores, tracker, renewals, responses)


def find_score(portfolio: Portfolio, vendor_id: str):
    """The VendorScore for one vendor ID."""
    for s in portfolio.scores:
        if s.vendor_id == vendor_id:
            return s
    raise KeyError(vendor_id)


def find_tracker_row(portfolio: Portfolio, vendor_id: str):
    for row in portfolio.tracker:
        if row.vendor_id == vendor_id:
            return row
    raise KeyError(vendor_id)


def vendor_findings(portfolio: Portfolio, vendor_id: str) -> list:
    return [f for f in portfolio.findings if f.vendor_id == vendor_id]


def rating_counts(scores: list) -> dict:
    """Vendors at each rating, highest rating first: {'Critical': 1, 'High': 4, ...}."""
    return {r: sum(1 for s in scores if s.rating == r) for r in reversed(RATING_ORDER)}


def questionnaire_label(score) -> str:
    if score.questionnaire_status == "scored" and score.questionnaire_score is not None:
        return f"{score.questionnaire_score:.0%}"
    return {"no_response": "No response", "expired": "Expired", "not_required": "Not required"}.get(
        score.questionnaire_status, "-")


def top_driver_text(score) -> str:
    """The single biggest thing to fix, in words."""
    if not score.drivers:
        return "Nothing open (risk comes from what the vendor holds)"
    d = score.drivers[0]
    prefix = "up to " if d.best_case else ""
    return f"{d.title} ({prefix}-{d.reduction})"


def table_rows(portfolio: Portfolio) -> list:
    """One dictionary per vendor, riskiest first, for the main table."""
    rows = []
    for rank, s in enumerate(portfolio.scores, start=1):
        review = find_tracker_row(portfolio, s.vendor_id)
        rows.append({
            "Rank": rank,
            "ID": s.vendor_id,
            "Vendor": s.vendor_name,
            "Tier": s.inherent_tier,
            "Inherent": s.inherent_score,
            "Residual": s.residual_score,
            "Control credit": round(s.inherent_score - s.residual_score, 1),
            "Rating": s.rating,
            "Questionnaire": questionnaire_label(s),
            "Review": STATE_LABEL[review.state],
            "Biggest fix": top_driver_text(s),
        })
    return rows


# ---------------------------------------------------------------------------
# "What if we fixed these?"
# ---------------------------------------------------------------------------

@dataclass(frozen=True)
class FixOption:
    key: str            # for example "technical:DMARC-001", "questionnaire:Q17", "assurance:SOC2"
    label: str
    source: str
    reduction: float    # the score drop if this is the only thing fixed
    best_case: bool     # True when the reduction assumes a perfect outcome


def fix_options(score) -> list:
    """What could be fixed for one vendor, biggest improvement first."""
    options = []
    for d in score.drivers:
        # The "no response / expired" driver has no rule ID worth showing.
        label = d.title if d.rule_id == "QUESTIONNAIRE" else f"{d.rule_id}: {d.title}"
        options.append(FixOption(f"{d.source}:{d.rule_id}", label, d.source, d.reduction, d.best_case))
    return options


@dataclass(frozen=True)
class Simulation:
    vendor_id: str
    before: float
    after: float
    rating_before: str
    rating_after: str

    @property
    def change(self) -> float:
        return round(self.after - self.before, 1)


def simulate_fixes(portfolio: Portfolio, vendor_id: str, fixed_keys: Iterable[str]) -> Simulation:
    """Score a vendor again as if the chosen items were fixed, all at once.

    Fixing several things together is not always the sum of fixing each one,
    so this re-runs the model instead of adding the individual numbers up.
    """
    keys = set(fixed_keys)
    s = find_score(portfolio, vendor_id)
    questionnaire = portfolio.questionnaires.get(vendor_id)

    fixed_rules = {k.split(":", 1)[1] for k in keys if k.startswith("technical:")}
    findings = [replace(f, status="PASS", severity="none") if f.rule_id in fixed_rules else f
                for f in vendor_findings(portfolio, vendor_id)]

    soc2 = "yes" if "assurance:SOC2" in keys else s.soc2_status

    q_gap = None if questionnaire is None else questionnaire.gap
    if questionnaire is not None:
        if "questionnaire:QUESTIONNAIRE" in keys:
            q_gap = 0.0
        else:
            fixed_questions = [k.split(":", 1)[1] for k in keys if k.startswith("questionnaire:")]
            if fixed_questions:
                q_gap = questionnaire.gap_if_fixed(*fixed_questions)

    after = round(evaluate(s.inherent_score, findings, soc2, q_gap).residual, 1)
    return Simulation(vendor_id, s.residual_score, after, s.rating, rating_for(after))
