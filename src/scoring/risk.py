"""Vendor residual risk scoring.

Phase 1 measured how much a vendor COULD hurt the firm (inherent risk).
Phases 2 and 4 measured how well the vendor protects itself. This module
combines everything into one number per vendor: RESIDUAL RISK, the risk that
is left after giving the vendor credit for the controls it has shown.

There are three sources of evidence about controls:

    technical      what we can observe ourselves (the Phase 2 DNS checks)
    questionnaire  what the vendor tells us (Phase 4), checked against the
                   technical findings where possible
    assurance      whether the vendor holds an independent SOC 2 report

The whole model fits in three lines:

    control_gap = weighted average of the gaps from each source that applies
                  (0.0 = every control is in place, 1.0 = none are)

    residual    = inherent x (1 - MAX_CONTROL_REDUCTION x (1 - control_gap))

    rating      = Critical, High, Medium, or Low, from the residual score

Two things follow from the formula, and both are tested:
  - With NO control evidence (gap 1.0), residual equals inherent risk.
    Controls can only earn a reduction, never an increase.
  - With PERFECT controls (gap 0.0), residual is still 60% of inherent risk,
    because controls fail and vendors get breached anyway.

Run it from the repo root:

    python -m src.scoring.risk                 ranking of all vendors
    python -m src.scoring.risk --explain V07   show every step behind one score
    python -m src.scoring.risk --json out.json save the scores to a file
"""

import argparse
import csv
import json
import sys
from dataclasses import asdict, dataclass, replace
from pathlib import Path
from typing import NamedTuple, Optional

from src.checks.findings import Finding
from src.questionnaire.scoring import QuestionnaireResult, score_all_questionnaires

from .tiering import DEFAULT_CSV, load_and_tier

# ---------------------------------------------------------------------------
# The numbers that drive the model. Everything is here so that a different
# firm can change its risk appetite without touching any logic.
# ---------------------------------------------------------------------------

# Points charged for one technical finding, by how severe it is.
SEVERITY_POINTS = {"none": 0, "low": 5, "medium": 15, "high": 25, "critical": 40}

# A WARN is a weakness, a FAIL is a missing or broken control, so a WARN
# counts for half. A PASS costs nothing.
STATUS_MULTIPLIER = {"PASS": 0.0, "WARN": 0.5, "FAIL": 1.0}

# A check that could not run (ERROR) is not treated as clean. It costs a
# moderate fixed amount until someone finds out the truth.
UNKNOWN_POINTS = 10.0

# Technical points at which the technical controls count as fully failed.
# 50 is "no SPF record and no DMARC record", the two most basic controls.
TECHNICAL_GAP_CAP = 50.0

# How much each evidence source counts toward the control gap.
#   technical      observed by us, so it is the strongest evidence
#   questionnaire  detailed, but it is the vendor's own account
#   assurance      a single yes/no/unknown entry, so it counts least
SOURCE_WEIGHTS = {"technical": 0.4, "questionnaire": 0.4, "assurance": 0.2}

# Gap for each value of the "has_soc2" column in vendors.csv.
# "unknown" is nearly as bad as "no": a vendor that cannot show an independent
# report has not earned the credit. "not_applicable" removes the source
# entirely (a paper-shredding service has no SOC 2 to show).
ASSURANCE_GAP = {"yes": 0.0, "no": 1.0, "unknown": 0.6}

# The most that controls can reduce inherent risk. 0.4 means even a vendor
# with perfect controls keeps 60% of its inherent risk.
MAX_CONTROL_REDUCTION = 0.4

# Residual score cut-offs, checked from the top down.
RATING_THRESHOLDS = [(70.0, "Critical"), (50.0, "High"), (30.0, "Medium"), (0.0, "Low")]
RATING_ORDER = ["Low", "Medium", "High", "Critical"]


# ---------------------------------------------------------------------------
# The building blocks. Each one is small, pure (same input, same output),
# and tested on its own.
# ---------------------------------------------------------------------------

def finding_points(finding: Finding) -> float:
    """How many points one technical finding costs the vendor."""
    if finding.status == "ERROR":
        return UNKNOWN_POINTS
    return SEVERITY_POINTS[finding.severity] * STATUS_MULTIPLIER[finding.status]


def technical_gap(findings: list) -> tuple:
    """Turn a vendor's technical findings into (total points, gap from 0 to 1).

    No findings at all means we have no evidence, so the vendor gets no
    credit: the gap is 1.0.
    """
    if not findings:
        return 0.0, 1.0
    total = sum(finding_points(f) for f in findings)
    return total, min(1.0, total / TECHNICAL_GAP_CAP)


def assurance_gap(soc2_status: str) -> Optional[float]:
    """Turn the has_soc2 value into a gap, or None if it does not apply."""
    status = soc2_status.strip().lower()
    if status == "not_applicable":
        return None
    if status in ASSURANCE_GAP:
        return ASSURANCE_GAP[status]
    allowed = sorted(list(ASSURANCE_GAP) + ["not_applicable"])
    raise ValueError(f"has_soc2 must be one of {allowed} (got {soc2_status!r})")


def combine_gaps(gaps: dict) -> float:
    """Weighted average of the gaps from each source that applies.

    A source whose gap is None does not apply and is left out, and the weights
    of the remaining sources are scaled up to fill the space. If no source
    applies at all there is no evidence, so the gap is 1.0.
    """
    applicable = {name: gap for name, gap in gaps.items() if gap is not None}
    if not applicable:
        return 1.0
    total_weight = sum(SOURCE_WEIGHTS[name] for name in applicable)
    return sum(SOURCE_WEIGHTS[name] * gap for name, gap in applicable.items()) / total_weight


def residual_score(inherent: float, gap: float) -> float:
    """Inherent risk reduced by however much credit the controls have earned."""
    return inherent * (1 - MAX_CONTROL_REDUCTION * (1 - gap))


def rating_for(score: float) -> str:
    """Pick Critical, High, Medium, or Low for a residual score."""
    for cutoff, rating in RATING_THRESHOLDS:
        if score >= cutoff:
            return rating
    return "Low"


# ---------------------------------------------------------------------------
# Putting it together for one vendor
# ---------------------------------------------------------------------------

class Evaluation(NamedTuple):
    """Every intermediate number from one run of the model."""
    technical_points: float
    technical_gap: float
    assurance_gap: Optional[float]
    questionnaire_gap: Optional[float]
    control_gap: float
    residual: float


def evaluate(inherent: float, findings: list, soc2_status: str,
             questionnaire_gap: Optional[float] = None) -> Evaluation:
    points, tech_gap = technical_gap(findings)
    assur_gap = assurance_gap(soc2_status)
    gap = combine_gaps({"technical": tech_gap, "questionnaire": questionnaire_gap, "assurance": assur_gap})
    return Evaluation(points, tech_gap, assur_gap, questionnaire_gap, gap, residual_score(inherent, gap))


@dataclass(frozen=True)
class Driver:
    """One thing that is pushing a vendor's score up, and what fixing it would be worth."""
    source: str        # "technical", "questionnaire", or "assurance"
    rule_id: str       # for example "DMARC-001", "Q17", or "SOC2"
    title: str
    status: str
    points: float      # technical points charged (0 for the other sources)
    reduction: float   # residual points that disappear if this one thing is fixed
    best_case: bool = False   # True when the reduction assumes everything goes perfectly


@dataclass(frozen=True)
class VendorScore:
    vendor_id: str
    vendor_name: str
    inherent_score: float
    inherent_tier: str
    soc2_status: str
    technical_points: float
    technical_gap: float
    assurance_gap: Optional[float]
    questionnaire_status: str          # scored, no_response, expired, not_required, or not_provided
    questionnaire_score: Optional[float]
    questionnaire_gap: Optional[float]
    control_gap: float
    residual_score: float
    rating: str
    drivers: tuple     # biggest improvement first


def score_vendor(vendor_id, vendor_name, inherent_score, inherent_tier, findings, soc2_status,
                 questionnaire: Optional[QuestionnaireResult] = None) -> VendorScore:
    """Score one vendor and work out what is driving the result.

    Passing no questionnaire means that source does not apply.
    """
    findings = list(findings)
    q_gap = None if questionnaire is None else questionnaire.gap
    base = evaluate(inherent_score, findings, soc2_status, q_gap)

    def residual_with(**changes) -> float:
        args = {"findings": findings, "soc2_status": soc2_status, "questionnaire_gap": q_gap}
        args.update(changes)
        return evaluate(inherent_score, **args).residual

    drivers = []

    # Technical findings: "what if only this one thing were fixed?" Swap the
    # finding for a PASS, score again, and see how far the residual score drops.
    for index, finding in enumerate(findings):
        points = finding_points(finding)
        if points <= 0:
            continue
        fixed = findings[:index] + [replace(finding, status="PASS", severity="none")] + findings[index + 1:]
        reduction = base.residual - residual_with(findings=fixed)
        drivers.append(Driver("technical", finding.rule_id, finding.title,
                              finding.status, points, round(reduction, 1)))

    # Independent assurance. A gap of 0.0 or None means there is nothing to fix.
    if base.assurance_gap:
        reduction = base.residual - residual_with(soc2_status="yes")
        drivers.append(Driver("assurance", "SOC2", f"No verified SOC 2 report (status: {soc2_status})",
                              "FAIL" if base.assurance_gap >= 1.0 else "WARN", 0.0, round(reduction, 1)))

    # Questionnaire.
    if questionnaire is not None and q_gap:
        if questionnaire.status == "scored":
            for r in questionnaire.results:
                if r.credit is None or r.credit >= 1.0:
                    continue
                reduction = base.residual - residual_with(questionnaire_gap=questionnaire.gap_if_fixed(r.question_id))
                drivers.append(Driver("questionnaire", r.question_id, r.title or r.text,
                                      "FAIL" if r.credit == 0.0 else "WARN", 0.0, round(reduction, 1)))
        else:
            # No response or an expired one. The value of getting a good response
            # is a best case: it assumes the vendor answers perfectly.
            label = "No questionnaire response" if questionnaire.status == "no_response" \
                else "Questionnaire expired"
            reduction = base.residual - residual_with(questionnaire_gap=0.0)
            drivers.append(Driver("questionnaire", "QUESTIONNAIRE", label, "FAIL", 0.0,
                                  round(reduction, 1), best_case=True))

    drivers.sort(key=lambda d: -d.reduction)
    score = round(base.residual, 1)
    return VendorScore(
        vendor_id, vendor_name, inherent_score, inherent_tier, soc2_status,
        base.technical_points, base.technical_gap, base.assurance_gap,
        questionnaire.status if questionnaire is not None else "not_provided",
        questionnaire.score if questionnaire is not None else None,
        q_gap, base.control_gap, score, rating_for(score), tuple(drivers))


def score_all(findings: list, vendors_csv: Path = DEFAULT_CSV, questionnaires: dict = None,
              soc2_overrides: dict = None) -> list:
    """Score every vendor in the inventory, riskiest first.

    `questionnaires` maps vendor ID to a QuestionnaireResult. If it is not
    given, the sample responses are scored. Pass {} to leave the questionnaire
    source out entirely. `soc2_overrides` maps vendor ID to a replacement
    has_soc2 value, for "what if" scenarios.
    """
    with open(vendors_csv, newline="", encoding="utf-8") as f:
        soc2 = {row["vendor_id"]: row["has_soc2"] for row in csv.DictReader(f)}
    soc2.update(soc2_overrides or {})
    if questionnaires is None:
        questionnaires = score_all_questionnaires(findings, vendors_csv)

    scores = []
    for vendor in load_and_tier(vendors_csv):
        vid = vendor["vendor_id"]
        mine = [f for f in findings if f.vendor_id == vid]
        scores.append(score_vendor(vid, vendor["vendor_name"], vendor["score"], vendor["tier"],
                                   mine, soc2[vid], questionnaires.get(vid)))
    scores.sort(key=lambda s: (-s.residual_score, s.vendor_id))
    return scores


# ---------------------------------------------------------------------------
# Printing
# ---------------------------------------------------------------------------

def _short(text: str, width: int) -> str:
    return text if len(text) <= width else text[: width - 3] + "..."


def _questionnaire_label(s: VendorScore) -> str:
    if s.questionnaire_status == "scored" and s.questionnaire_score is not None:
        return f"{s.questionnaire_score:.0%}"
    return {"no_response": "none", "expired": "expired"}.get(s.questionnaire_status, "-")


def _reduction_text(d: Driver) -> str:
    """The score change from a fix, such as '-9.6', or 'up to -12.8' when it assumes a perfect outcome."""
    return f"up to -{d.reduction}" if d.best_case else f"-{d.reduction}"


def print_ranking(scores: list) -> None:
    print(f"{'#':<4}{'ID':<5}{'Vendor':<28}{'Inherent':>9}{'Residual':>10}  {'Rating':<10}{'Quest.':<9}Biggest driver")
    print("-" * 124)
    for rank, s in enumerate(scores, start=1):
        if s.drivers:
            top = s.drivers[0]
            driver = _short(f"{top.rule_id} {top.title}", 40) + f" ({_reduction_text(top)})"
        else:
            driver = "no open findings (risk comes from impact)"
        print(f"{rank:<4}{s.vendor_id:<5}{s.vendor_name:<28}{s.inherent_score:>9}{s.residual_score:>10}  "
              f"{s.rating:<10}{_questionnaire_label(s):<9}{driver}")

    print()
    print("   ".join(f"{r}: {sum(1 for s in scores if s.rating == r)}" for r in reversed(RATING_ORDER)))

    fixes = sorted(((d, s) for s in scores for d in s.drivers), key=lambda pair: -pair[0].reduction)[:5]
    print("\nFive fixes that would lower risk the most:")
    for number, (driver, s) in enumerate(fixes, start=1):
        print(f"  {number}. {s.vendor_name}: {driver.rule_id} {_short(driver.title, 40)}  "
              f"({_reduction_text(driver)} points)")


def _combination_text(parts: list) -> str:
    """Show how the source gaps were combined, for example '0.4 x 0.80 + 0.4 x 0.25 + 0.2 x 0.60 = 0.53'."""
    total_weight = sum(w for _, w, _ in parts)
    terms = " + ".join(f"{w} x {g:.2f}" for _, w, g in parts)
    combined = sum(w * g for _, w, g in parts) / total_weight
    if len(parts) == 1:
        return f"{parts[0][0]} only = {combined:.2f}"
    if abs(total_weight - 1.0) < 1e-9:
        return f"{terms} = {combined:.2f}"
    return f"({terms}) / {total_weight:.1f} = {combined:.2f}"


def print_explanation(s: VendorScore) -> None:
    """Show every step behind one vendor's score, so the number can be defended."""
    w = SOURCE_WEIGHTS
    print(f"{s.vendor_id}  {s.vendor_name}")
    print(f"\n1. Inherent risk: {s.inherent_score} ({s.inherent_tier} tier, from Phase 1)")

    print(f"\n2. Technical controls (weight {w['technical']}): gap {s.technical_gap:.2f}")
    technical = [d for d in s.drivers if d.source == "technical"]
    if technical:
        for d in sorted(technical, key=lambda d: -d.points):
            print(f"     {d.rule_id:<10}{d.status:<5}{d.points:>5}  {d.title}")
        print(f"     total {s.technical_points} points / {TECHNICAL_GAP_CAP:.0f} point cap")
    else:
        print("     no problems found" if s.technical_gap == 0 else "     no data: no credit given")

    if s.questionnaire_gap is None:
        print(f"\n3. Questionnaire: does not apply (status: {s.questionnaire_status})")
    else:
        if s.questionnaire_status == "scored":
            detail = f"scored {s.questionnaire_score:.0%}"
        elif s.questionnaire_status == "expired":
            detail = "expired: counted as no response"
        else:
            detail = "no response: no evidence, no credit"
        print(f"\n3. Questionnaire (weight {w['questionnaire']}): {detail}, gap {s.questionnaire_gap:.2f}")
        for d in [d for d in s.drivers if d.source == "questionnaire" and not d.best_case][:5]:
            print(f"     {d.rule_id:<5}{d.status:<5}  {d.title}")

    if s.assurance_gap is None:
        print(f"\n4. Independent assurance: does not apply (status: {s.soc2_status})")
    else:
        print(f"\n4. Independent assurance (weight {w['assurance']}): SOC 2 status '{s.soc2_status}', "
              f"gap {s.assurance_gap:.2f}")

    parts = [("technical", w["technical"], s.technical_gap)]
    if s.questionnaire_gap is not None:
        parts.append(("questionnaire", w["questionnaire"], s.questionnaire_gap))
    if s.assurance_gap is not None:
        parts.append(("assurance", w["assurance"], s.assurance_gap))
    print(f"\n5. Control gap: {_combination_text(parts)}")

    factor = 1 - MAX_CONTROL_REDUCTION * (1 - s.control_gap)
    print(f"\n6. Residual = {s.inherent_score} x (1 - {MAX_CONTROL_REDUCTION} x (1 - {s.control_gap:.2f}))"
          f" = {s.inherent_score} x {factor:.3f} = {s.residual_score}  ->  {s.rating}")

    if s.drivers:
        print("\nBiggest improvements:")
        for d in s.drivers[:5]:
            print(f"  {'up to ' if d.best_case else ''}-{d.reduction:<5} {d.rule_id}  {d.title}")


# ---------------------------------------------------------------------------
# Command line
# ---------------------------------------------------------------------------

def main(argv=None) -> int:
    parser = argparse.ArgumentParser(description="VendorLens residual risk scoring.")
    parser.add_argument("--explain", metavar="ID", help="show every step behind one vendor's score, e.g. V07")
    parser.add_argument("--json", metavar="FILE", help="save all scores to a JSON file")
    args = parser.parse_args(argv)

    # Imported here so that using the scoring functions never needs the checks runner.
    from src.checks.dns_source import DEFAULT_SIMULATED_FILE, SimulatedDnsSource
    from src.checks.runner import run_vendor_checks

    findings = run_vendor_checks(SimulatedDnsSource.from_file(DEFAULT_SIMULATED_FILE))
    scores = score_all(findings)

    if args.explain:
        wanted = args.explain.strip().upper()
        match = next((s for s in scores if s.vendor_id == wanted), None)
        if match is None:
            print(f"No vendor with ID {args.explain!r}. Valid IDs: "
                  + ", ".join(sorted(s.vendor_id for s in scores)), file=sys.stderr)
            return 2
        print_explanation(match)
    else:
        print("SIMULATED DATA: fictional vendors, invented DNS records and invented answers.\n")
        print_ranking(scores)

    if args.json:
        with open(args.json, "w", encoding="utf-8") as f:
            json.dump([asdict(s) for s in scores], f, indent=2)
        print(f"\nSaved {len(scores)} scores to {args.json}")
    return 0


if __name__ == "__main__":
    sys.exit(main())
