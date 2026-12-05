"""Vendor inherent-risk tiering.

Reads data/vendors.csv and gives every vendor a risk score (0-100) and a
tier: Critical, High, Medium, or Low.

"Inherent risk" means the risk a vendor creates just by existing in our
business, BEFORE we look at how well the vendor protects itself. Later
phases add technical checks and questionnaires on top of this.

Run it from the repo root:
    python -m src.scoring.tiering
"""

import csv
from pathlib import Path

# How much each factor counts. The weights must add up to 1.0.
# Data sensitivity counts the most, because a vendor holding tenant
# data can hurt us even if it is not critical to daily operations.
WEIGHTS = {
    "data_sensitivity": 0.40,
    "access_level": 0.30,
    "business_criticality": 0.30,
}

# Score cut-offs, checked from the top down.
# A score of 80 or more is Critical, 55 or more is High, and so on.
TIER_THRESHOLDS = [
    (80.0, "Critical"),
    (55.0, "High"),
    (35.0, "Medium"),
    (0.0, "Low"),
]

# Used to compare tiers ("is High lower than Critical?").
TIER_ORDER = ["Low", "Medium", "High", "Critical"]

# Floor rule: a vendor that can change our DNS, email routing, or payment
# instructions is at least this tier, whatever its score says.
FLOOR_TIER = "High"

DEFAULT_CSV = Path(__file__).resolve().parents[2] / "data" / "vendors.csv"


def inherent_score(data_sensitivity: int, access_level: int, business_criticality: int) -> float:
    """Turn the three 1-4 ratings into one 0-100 score.

    Example: ratings of 4, 4, 4 give 100.0. Ratings of 1, 1, 1 give 0.0.
    """
    ratings = {
        "data_sensitivity": data_sensitivity,
        "access_level": access_level,
        "business_criticality": business_criticality,
    }
    for name, value in ratings.items():
        if value not in (1, 2, 3, 4):
            raise ValueError(f"{name} must be 1, 2, 3, or 4 (got {value!r})")

    # Weighted average of the ratings, somewhere between 1.0 and 4.0.
    weighted = sum(WEIGHTS[name] * value for name, value in ratings.items())

    # Stretch 1.0-4.0 onto a 0-100 scale so the numbers are easy to read.
    return round((weighted - 1) / 3 * 100, 1)


def score_to_tier(score: float) -> str:
    """Pick the tier for a score using TIER_THRESHOLDS."""
    for cutoff, tier in TIER_THRESHOLDS:
        if score >= cutoff:
            return tier
    return "Low"


def apply_floor(tier: str, can_change_dns_email_or_payments: bool) -> tuple[str, bool]:
    """Raise the tier to FLOOR_TIER if the vendor has high-impact control.

    Returns the final tier and whether the floor rule changed it.
    """
    if can_change_dns_email_or_payments and TIER_ORDER.index(tier) < TIER_ORDER.index(FLOOR_TIER):
        return FLOOR_TIER, True
    return tier, False


def tier_vendor(row: dict) -> dict:
    """Score and tier one vendor row from the CSV."""
    score = inherent_score(
        int(row["data_sensitivity"]),
        int(row["access_level"]),
        int(row["business_criticality"]),
    )
    base_tier = score_to_tier(score)
    final_tier, floor_applied = apply_floor(
        base_tier, row["can_change_dns_email_or_payments"].strip().lower() == "yes"
    )
    return {
        "vendor_id": row["vendor_id"],
        "vendor_name": row["vendor_name"],
        "category": row["category"],
        "score": score,
        "score_tier": base_tier,
        "tier": final_tier,
        "floor_applied": floor_applied,
    }


def load_and_tier(path: Path = DEFAULT_CSV) -> list[dict]:
    """Read the vendor CSV and return every vendor with its tier."""
    with open(path, newline="", encoding="utf-8") as f:
        return [tier_vendor(row) for row in csv.DictReader(f)]


def main() -> None:
    vendors = load_and_tier()
    # Show the riskiest vendors first.
    vendors.sort(key=lambda v: (-TIER_ORDER.index(v["tier"]), -v["score"]))

    print(f"{'ID':<5}{'Vendor':<28}{'Score':>6}  {'Tier':<9}Note")
    print("-" * 64)
    for v in vendors:
        note = f"raised from {v['score_tier']} (floor rule)" if v["floor_applied"] else ""
        print(f"{v['vendor_id']:<5}{v['vendor_name']:<28}{v['score']:>6}  {v['tier']:<9}{note}")

    print()
    for tier in reversed(TIER_ORDER):
        count = sum(1 for v in vendors if v["tier"] == tier)
        print(f"{tier}: {count}")


if __name__ == "__main__":
    main()
