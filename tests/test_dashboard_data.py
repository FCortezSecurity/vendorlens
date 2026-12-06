"""Tests for the dashboard's data layer. No browser or Streamlit is needed."""

from datetime import date

import pytest

from src.dashboard.data import (
    fix_options, find_score, load_portfolio, questionnaire_label, rating_counts, simulate_fixes, table_rows,
    top_driver_text, vendor_findings,
)
from src.scoring.risk import MAX_CONTROL_REDUCTION


@pytest.fixture(scope="module")
def portfolio():
    return load_portfolio()


def test_the_portfolio_describes_the_date_the_sample_data_was_built(portfolio):
    assert portfolio.as_of == date(2026, 12, 4)


def test_the_portfolio_covers_all_fifteen_vendors_everywhere(portfolio):
    ids = {f"V{n:02d}" for n in range(1, 16)}
    assert {s.vendor_id for s in portfolio.scores} == ids
    assert {r.vendor_id for r in portfolio.tracker} == ids
    assert set(portfolio.vendors) == ids and set(portfolio.questionnaires) == ids


def test_the_inventory_row_has_the_tier_and_the_original_columns(portfolio):
    v = portfolio.vendors["V07"]
    assert v["tier"] == "Critical" and v["internal_owner"] == "Controller" and v["contract_renewal"]


def test_the_dashboard_agrees_with_the_scoring_command_line(portfolio, capsys):
    from src.scoring.risk import main
    main([])
    printed = capsys.readouterr().out
    lines = {line.split()[1]: line for line in printed.splitlines() if line[:1].isdigit()}
    for s in portfolio.scores:
        assert str(s.residual_score) in lines[s.vendor_id].split()
        assert s.rating in lines[s.vendor_id].split()


def test_a_different_date_changes_the_review_states():
    later = load_portfolio(date(2027, 3, 1))
    states = [r.state for r in later.tracker]
    assert states.count("overdue") == 4 and states.count("due_soon") == 2


def test_a_later_date_expires_more_questionnaires():
    later = load_portfolio(date(2027, 6, 3))        # the day after PropertyPilot's response expires
    assert later.questionnaires["V05"].status == "expired"
    assert find_score(later, "V05").residual_score > find_score(load_portfolio(), "V05").residual_score


def test_rating_counts_are_listed_highest_first_and_add_up(portfolio):
    counts = rating_counts(portfolio.scores)
    assert list(counts) == ["Critical", "High", "Medium", "Low"]
    assert list(counts.values()) == [1, 4, 7, 3]


def test_table_rows_are_ranked_riskiest_first(portfolio):
    rows = table_rows(portfolio)
    assert [r["Rank"] for r in rows] == list(range(1, 16))
    residuals = [r["Residual"] for r in rows]
    assert residuals == sorted(residuals, reverse=True)
    assert rows[0]["ID"] == "V07" and rows[0]["Rating"] == "Critical"


def test_control_credit_is_the_distance_between_inherent_and_residual(portfolio):
    for row in table_rows(portfolio):
        assert row["Control credit"] == pytest.approx(row["Inherent"] - row["Residual"], abs=0.051)


def test_table_rows_show_review_status_and_questionnaire_state(portfolio):
    by_id = {r["ID"]: r for r in table_rows(portfolio)}
    assert (by_id["V07"]["Questionnaire"], by_id["V07"]["Review"]) == ("No response", "Response overdue")
    assert (by_id["V10"]["Questionnaire"], by_id["V10"]["Review"]) == ("Expired", "Review overdue")
    assert by_id["V08"]["Questionnaire"] == "Not required"
    assert by_id["V04"]["Questionnaire"] == "100%"


def test_top_driver_text_marks_best_case_and_empty_cases(portfolio):
    assert top_driver_text(find_score(portfolio, "V07")) == "No questionnaire response (up to -12.8)"
    assert "Nothing open" in top_driver_text(find_score(portfolio, "V08"))


def test_questionnaire_label_covers_every_status(portfolio):
    labels = {questionnaire_label(find_score(portfolio, v)) for v in ("V07", "V10", "V08", "V04")}
    assert labels == {"No response", "Expired", "Not required", "100%"}


def test_vendor_findings_only_returns_that_vendors_results(portfolio):
    findings = vendor_findings(portfolio, "V07")
    assert findings and {f.vendor_id for f in findings} == {"V07"}


# ---- what-if ------------------------------------------------------------

def test_fixing_nothing_changes_nothing(portfolio):
    for s in portfolio.scores:
        sim = simulate_fixes(portfolio, s.vendor_id, [])
        assert sim.after == sim.before == s.residual_score and sim.change == 0


def test_fixing_one_thing_matches_the_single_fix_number_shown_in_the_ranking(portfolio):
    for s in portfolio.scores:
        for option in fix_options(s):
            sim = simulate_fixes(portfolio, s.vendor_id, [option.key])
            assert sim.before - sim.after == pytest.approx(option.reduction, abs=0.11), (s.vendor_id, option.key)


def test_fixing_everything_reaches_the_floor_for_every_vendor(portfolio):
    for s in portfolio.scores:
        everything = simulate_fixes(portfolio, s.vendor_id, [o.key for o in fix_options(s)])
        floor = s.inherent_score * (1 - MAX_CONTROL_REDUCTION)
        if s.drivers:
            assert everything.after == pytest.approx(floor, abs=0.11), s.vendor_id


def test_fixing_more_never_makes_the_score_worse(portfolio):
    for s in portfolio.scores:
        keys = [o.key for o in fix_options(s)]
        previous = s.residual_score
        for n in range(1, len(keys) + 1):
            now = simulate_fixes(portfolio, s.vendor_id, keys[:n]).after
            assert now <= previous + 1e-9
            previous = now


def test_the_rating_follows_the_new_score(portfolio):
    keys = [o.key for o in fix_options(find_score(portfolio, "V07"))]
    sim = simulate_fixes(portfolio, "V07", keys)
    assert (sim.rating_before, sim.rating_after, sim.after) == ("Critical", "Medium", 48.0)
    assert sim.change == -26.9


def test_fixing_the_missing_questionnaire_is_a_best_case(portfolio):
    sim = simulate_fixes(portfolio, "V07", ["questionnaire:QUESTIONNAIRE"])
    assert (sim.after, sim.rating_after) == (62.1, "High")


def test_fixing_several_questions_at_once_is_not_just_the_sum_of_one_at_a_time(portfolio):
    s = find_score(portfolio, "V05")
    questions = [o.key for o in fix_options(s) if o.source == "questionnaire"]
    together = simulate_fixes(portfolio, "V05", questions)
    assert together.after < simulate_fixes(portfolio, "V05", questions[:1]).after
    assert together.before - together.after == pytest.approx(
        sum(o.reduction for o in fix_options(s) if o.source == "questionnaire"), abs=0.3)


def test_an_unknown_vendor_is_an_error(portfolio):
    with pytest.raises(KeyError):
        simulate_fixes(portfolio, "V99", [])


def test_fix_options_are_biggest_first_and_labelled_without_noise(portfolio):
    options = fix_options(find_score(portfolio, "V07"))
    assert [o.reduction for o in options] == sorted((o.reduction for o in options), reverse=True)
    assert options[0].label == "No questionnaire response" and options[0].best_case
    assert any(o.label.startswith("DMARC-001: ") for o in options)
