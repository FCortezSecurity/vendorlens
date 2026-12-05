"""Tests for the vendor tiering logic.

Run from the repo root with:  pytest
"""

import pytest

from src.scoring.tiering import (
    apply_floor,
    inherent_score,
    load_and_tier,
    score_to_tier,
)


def test_lowest_ratings_score_zero():
    assert inherent_score(1, 1, 1) == 0.0


def test_highest_ratings_score_one_hundred():
    assert inherent_score(4, 4, 4) == 100.0


def test_data_sensitivity_counts_more_than_access():
    # Same ratings swapped: sensitive data should push the score higher.
    assert inherent_score(4, 1, 1) > inherent_score(1, 4, 1)


@pytest.mark.parametrize("bad_value", [0, 5, -1])
def test_out_of_range_rating_is_rejected(bad_value):
    with pytest.raises(ValueError):
        inherent_score(bad_value, 2, 2)


@pytest.mark.parametrize(
    "score, expected",
    [
        (100.0, "Critical"),
        (80.0, "Critical"),   # exactly on the boundary
        (79.9, "High"),
        (55.0, "High"),
        (54.9, "Medium"),
        (35.0, "Medium"),
        (34.9, "Low"),
        (0.0, "Low"),
    ],
)
def test_tier_boundaries(score, expected):
    assert score_to_tier(score) == expected


def test_floor_raises_a_low_tier_to_high():
    assert apply_floor("Medium", True) == ("High", True)


def test_floor_does_not_lower_a_critical_vendor():
    assert apply_floor("Critical", True) == ("Critical", False)


def test_floor_ignored_when_vendor_has_no_high_impact_control():
    assert apply_floor("Medium", False) == ("Medium", False)


# ---- Checks on the real sample data ----

def test_sample_inventory_has_fifteen_vendors():
    assert len(load_and_tier()) == 15


def test_every_vendor_gets_a_valid_tier():
    for vendor in load_and_tier():
        assert vendor["tier"] in {"Critical", "High", "Medium", "Low"}


def test_registrar_is_raised_by_floor_rule():
    registrar = next(v for v in load_and_tier() if v["vendor_id"] == "V01")
    assert registrar["score_tier"] == "Medium"
    assert registrar["tier"] == "High"
    assert registrar["floor_applied"] is True


def test_tier_counts_match_documentation():
    counts = {}
    for vendor in load_and_tier():
        counts[vendor["tier"]] = counts.get(vendor["tier"], 0) + 1
    assert counts == {"Critical": 4, "High": 5, "Medium": 3, "Low": 3}
