"""Vendor residual risk scoring.

Phase 1 measured how much a vendor COULD hurt the firm (inherent risk).
Phase 2 measured how well the vendor protects itself (technical findings).
This module combines them into one number per vendor: RESIDUAL RISK, the risk
that is left after giving the vendor credit for the controls it has.

The whole model fits in three lines:

    control_gap = weighted average of the gaps from each evidence source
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
# Phase 4 will add a third source (the questionnaire).
SOURCE_WEIGHTS = {"technical": 0.6, "assurance": 0.4}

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
    control_gap: float
    residual: float


def evaluate(inherent: float, findings: list, soc2_status: str) -> Evaluation:
    points, tech_gap = technical_gap(findings)
    assur_gap = assurance_gap(soc2_status)
    gap = combine_gaps({"technical": tech_gap, "assurance": assur_gap})
    return Evaluation(points, tech_gap, assur_gap, gap, residual_score(inherent, gap))


@dataclass(frozen=True)
class Driver:
    """One thing that is pushing a vendor's score up, and what fixing it would be worth."""
    source: str        # "technical" or "assurance"
    rule_id: str       # for example "DMARC-001", or "SOC2" for the assurance source
    title: str
    status: str
    points: float      # technical points charged (0 for the assurance source)
    reduction: float   # residual points that disappear if this one thing is fixed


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
    control_gap: float
    residual_score: float
    rating: str
    drivers: tuple     # biggest improvement first


def score_vendor(vendor_id, vendor_name, inherent_score, inherent_tier,
                 findings, soc2_status) -> VendorScore:
    """Score one vendor and work out what is driving the result."""
    findings = list(findings)
    base = evaluate(inherent_score, findings, soc2_status)

    drivers = []
    for index, finding in enumerate(findings):
        points = finding_points(finding)
        if points <= 0:
            continue
        # "What if only this one thing were fixed?" Swap this finding for a
        # PASS, score again, and see how far the residual score drops.
        fixed = findings[:index] + [replace(finding, status="PASS", severity="none")] + findings[index + 1:]
        reduction = base.residual - evaluate(inherent_score, fixed, soc2_status).residual
        drivers.append(Driver("technical", finding.rule_id, finding.title,
                              finding.status, points, round(reduction, 1)))

    if base.assurance_gap:     # a gap of 0.0 or None means nothing to fix
        reduction = base.residual - evaluate(inherent_score, findings, "yes").residual
        drivers.append(Driver("assurance", "SOC2", f"No verified SOC 2 report (status: {soc2_status})",
                              "FAIL" if base.assurance_gap >= 1.0 else "WARN", 0.0, round(reduction, 1)))

    drivers.sort(key=lambda d: -d.reduction)
    score = round(base.residual, 1)
    return VendorScore(vendor_id, vendor_name, inherent_score, inherent_tier, soc2_status,
                       base.technical_points, base.technical_gap, base.assurance_gap,
                       base.control_gap, score, rating_for(score), tuple(drivers))


def score_all(findings: list, vendors_csv: Path = DEFAULT_CSV) -> list:
    """Score every vendor in the inventory, riskiest first."""
    with open(vendors_csv, newline="", encoding="utf-8") as f:
        soc2 = {row["vendor_id"]: row["has_soc2"] for row in csv.DictReader(f)}

    scores = []
    for vendor in load_and_tier(vendors_csv):
        mine = [f for f in findings if f.vendor_id == vendor["vendor_id"]]
        scores.append(score_vendor(vendor["vendor_id"], vendor["vendor_name"], vendor["score"],
                                   vendor["tier"], mine, soc2[vendor["vendor_id"]]))
    scores.sort(key=lambda s: (-s.residual_score, s.vendor_id))
    return scores


# ---------------------------------------------------------------------------
# Printing
# ---------------------------------------------------------------------------

def _short(text: str, width: int) -> str:
    return text if len(text) <= width else text[: width - 3] + "..."


def print_ranking(scores: list) -> None:
    print(f"{'#':<4}{'ID':<5}{'Vendor':<28}{'Inherent':>9}{'Residual':>10}  {'Rating':<10}Biggest driver")
    print("-" * 112)
    for rank, s in enumerate(scores, start=1):
        if s.drivers:
            top = s.drivers[0]
            driver = _short(f"{top.rule_id} {top.title}", 42) + f" (-{top.reduction})"
        else:
            driver = "no open findings (risk comes from impact)"
        print(f"{rank:<4}{s.vendor_id:<5}{s.vendor_name:<28}{s.inherent_score:>9}{s.residual_score:>10}  "
              f"{s.rating:<10}{driver}")

    print()
    print("   ".join(f"{r}: {sum(1 for s in scores if s.rating == r)}" for r in reversed(RATING_ORDER)))

    fixes = sorted(((d, s) for s in scores for d in s.drivers), key=lambda pair: -pair[0].reduction)[:5]
    print("\nFive fixes that would lower risk the most:")
    for number, (driver, s) in enumerate(fixes, start=1):
        print(f"  {number}. {s.vendor_name}: {driver.rule_id} {_short(driver.title, 46)}  "
              f"(-{driver.reduction} points)")


def print_explanation(s: VendorScore) -> None:
    """Show every step behind one vendor's score, so the number can be defended."""
    w_tech, w_assur = SOURCE_WEIGHTS["technical"], SOURCE_WEIGHTS["assurance"]
    print(f"{s.vendor_id}  {s.vendor_name}")
    print(f"\n1. Inherent risk: {s.inherent_score} ({s.inherent_tier} tier, from Phase 1)")

    print(f"\n2. Technical controls (weight {w_tech}): gap {s.technical_gap:.2f}")
    technical = [d for d in s.drivers if d.source == "technical"]
    if technical:
        for d in sorted(technical, key=lambda d: -d.points):
            print(f"     {d.rule_id:<10}{d.status:<5}{d.points:>5}  {d.title}")
        print(f"     total {s.technical_points} points / {TECHNICAL_GAP_CAP:.0f} point cap")
    else:
        print("     no problems found" if s.technical_gap == 0 else "     no data: no credit given")

    if s.assurance_gap is None:
        print(f"\n3. Independent assurance: does not apply (status: {s.soc2_status})")
        print(f"\n4. Control gap: technical only = {s.control_gap:.2f}")
    else:
        print(f"\n3. Independent assurance (weight {w_assur}): SOC 2 status '{s.soc2_status}', "
              f"gap {s.assurance_gap:.2f}")
        print(f"\n4. Control gap: {w_tech} x {s.technical_gap:.2f} + {w_assur} x {s.assurance_gap:.2f}"
              f" = {s.control_gap:.2f}")

    factor = 1 - MAX_CONTROL_REDUCTION * (1 - s.control_gap)
    print(f"\n5. Residual = {s.inherent_score} x (1 - {MAX_CONTROL_REDUCTION} x (1 - {s.control_gap:.2f}))"
          f" = {s.inherent_score} x {factor:.3f} = {s.residual_score}  ->  {s.rating}")

    if s.drivers:
        print("\nBiggest improvements:")
        for d in s.drivers[:5]:
            print(f"  -{d.reduction:<5} {d.rule_id}  {d.title}")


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
        print("SIMULATED DATA: fictional vendors and invented DNS records.\n")
        print_ranking(scores)

    if args.json:
        with open(args.json, "w", encoding="utf-8") as f:
            json.dump([asdict(s) for s in scores], f, indent=2)
        print(f"\nSaved {len(scores)} scores to {args.json}")
    return 0


if __name__ == "__main__":
    sys.exit(main())
