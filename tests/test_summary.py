"""Tests for the executive summary."""

from datetime import date

import pytest

from src.dashboard.data import load_portfolio
from src.reporting.summary import MINOR_FIX_POINTS, build_summary, main


@pytest.fixture(scope="module")
def text():
    return build_summary(load_portfolio())


def section(text, heading):
    """The lines under one '## heading'."""
    part = text.split(f"## {heading}\n")[1]
    return part.split("\n## ")[0]


def test_it_opens_with_the_firm_the_date_and_a_simulated_data_notice(text):
    first = text.splitlines()[:2]
    assert first[0] == "# Third-Party Risk: Executive Summary"
    assert "Sandstone Harbor Realty Group" in first[1] and "as of 2026-12-04" in first[1]
    assert "simulated data" in first[1]


def test_the_bottom_line_gives_the_counts_and_names_the_critical_vendor(text):
    bottom = section(text, "Bottom line")
    assert "15 vendors were assessed: 1 Critical, 4 High, 7 Medium, 3 Low." in bottom
    assert "1 vendor needs action now: Keystone Title & Escrow." in bottom


def test_act_now_lists_the_biggest_fixes_with_their_numbers(text):
    act = section(text, "Act now")
    assert "residual risk 74.9, rated Critical" in act
    assert "No questionnaire response (up to -12.8 points)" in act
    assert "DMARC-001: No DMARC record published (-6.4 points)" in act
    assert "SPF-003: Neutral default rule (?all) (-3.8 points)" in act


def test_act_now_says_where_the_score_would_land_if_everything_were_fixed(text):
    assert "fall to 48.0 (Medium)" in section(text, "Act now")


def test_vendors_with_nothing_left_to_fix_are_told_to_plan_for_it(text):
    high = section(text, "Rated High")
    assert "**Skybridge Workspace** (60.3): little to fix" in high
    assert "**RentFlow Payments** (54.1): little to fix" in high
    assert "**PropertyPilot** (60.5): biggest fix is DMARC-003" in high


def test_a_vendor_with_a_real_fix_is_not_told_there_is_little_to_fix(text):
    high = section(text, "Rated High")
    line = next(l for l in high.splitlines() if "LedgerWorks" in l)
    assert "little to fix" not in line and "up to -11.2" in line


def test_followup_covers_every_kind_of_overdue_item(text):
    follow = section(text, "Follow-up")
    assert "Chase Keystone Title & Escrow: questionnaire not returned (80 days since requested)" in follow
    assert "LedgerWorks Accounting: review overdue (64 days late)" in follow
    assert "ClearLine Voice: review overdue (14 days late)" in follow
    assert "RentFlow Payments: review due soon (due in 47 days)" in follow
    assert "PropertyPilot: questionnaire claim contradicted by evidence (Q19)" in follow
    assert "ShieldPoint Endpoint: contract renews in 59 days" in follow


def test_followup_does_not_list_vendors_with_nothing_wrong(text):
    follow = section(text, "Follow-up")
    assert "NameAnchor" not in follow and "VaultCloud" not in follow


def test_it_ends_by_saying_how_to_read_the_numbers(text):
    how = section(text, "How to read these numbers")
    assert "not probabilities" in how and "\"Up to\" means" in how and "vendor's own account" in how


def test_every_number_in_the_summary_comes_from_the_results(text):
    portfolio = load_portfolio()
    for s in portfolio.scores:
        if s.rating in ("Critical", "High"):
            assert str(s.residual_score) in text


def test_the_summary_fits_on_about_one_page(text):
    assert len(text.splitlines()) <= 60


def test_a_later_date_changes_the_follow_up_list():
    later = build_summary(load_portfolio(date(2027, 3, 1)))
    assert "as of 2027-03-01" in later
    assert "ShieldPoint Endpoint: review overdue" in later


def test_when_no_vendor_is_critical_it_says_so():
    portfolio = load_portfolio()
    calm = portfolio.__class__(**{**portfolio.__dict__, "scores": [s for s in portfolio.scores if s.rating != "Critical"]})
    text = build_summary(calm)
    assert "No vendor is rated Critical." in text and "## Act now" not in text


def test_the_threshold_for_little_to_fix_is_one_point():
    assert MINOR_FIX_POINTS == 1.0


def test_the_command_line_prints_the_summary(capsys):
    assert main([]) == 0
    assert "# Third-Party Risk: Executive Summary" in capsys.readouterr().out


def test_the_command_line_can_save_a_file(tmp_path, capsys):
    target = tmp_path / "summary.md"
    assert main(["--out", str(target)]) == 0
    assert target.read_text(encoding="utf-8").startswith("# Third-Party Risk")
    assert "Saved" in capsys.readouterr().out


def test_an_invalid_date_is_rejected_by_the_command_line():
    with pytest.raises(SystemExit) as error:
        main(["--as-of", "next week"])
    assert error.value.code == 2


def test_a_contract_that_renewed_yesterday_is_not_listed_but_one_renewing_today_is():
    from dataclasses import replace
    portfolio = load_portfolio()
    renewals = dict(portfolio.renewals)
    renewals["V08"] = date(2026, 12, 3)        # yesterday
    renewals["V14"] = date(2026, 12, 4)        # today
    text = build_summary(replace(portfolio, renewals=renewals))
    follow = section(text, "Follow-up")
    assert "PhishSafe" not in follow
    assert "SiteForge Hosting: contract renews in 0 days" in follow
