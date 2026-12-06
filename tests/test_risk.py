"""Tests for the residual risk scoring engine."""

import json
from datetime import date

import pytest

from src.checks.dns_source import DEFAULT_SIMULATED_FILE, SimulatedDnsSource
from src.checks.findings import Finding
from src.checks.runner import run_vendor_checks
from src.questionnaire.scoring import QuestionnaireResult, QuestionResult
from src.scoring import risk
from src.scoring.risk import (
    MAX_CONTROL_REDUCTION,
    SOURCE_WEIGHTS,
    assurance_gap,
    combine_gaps,
    finding_points,
    main,
    rating_for,
    residual_score,
    score_all,
    score_vendor,
    technical_gap,
)


def finding(status="FAIL", severity="high", rule_id="X-001"):
    return Finding(rule_id, "SPF", "vendor.example", status, severity, "A title", "A detail")


def passing(n=3):
    return [finding("PASS", "none", f"P-00{i}") for i in range(n)]


# ---- the model's settings make sense -----------------------------------

def test_source_weights_add_up_to_one():
    assert sum(SOURCE_WEIGHTS.values()) == pytest.approx(1.0)


def test_severity_points_increase_with_severity():
    points = [risk.SEVERITY_POINTS[s] for s in ("none", "low", "medium", "high", "critical")]
    assert points == sorted(points) and len(set(points)) == len(points)


def test_rating_thresholds_are_listed_from_highest_to_lowest():
    cutoffs = [cutoff for cutoff, _ in risk.RATING_THRESHOLDS]
    assert cutoffs == sorted(cutoffs, reverse=True)


# ---- points for one finding --------------------------------------------

@pytest.mark.parametrize(
    "status, severity, expected",
    [
        ("FAIL", "critical", 40.0),
        ("FAIL", "high", 25.0),
        ("FAIL", "medium", 15.0),
        ("WARN", "medium", 7.5),      # a warning counts for half
        ("WARN", "low", 2.5),
        ("PASS", "none", 0.0),
        ("ERROR", "none", 10.0),      # "could not check" is not treated as clean
    ],
)
def test_finding_points(status, severity, expected):
    assert finding_points(finding(status, severity)) == expected


# ---- technical gap ------------------------------------------------------

def test_no_findings_means_no_evidence_and_no_credit():
    assert technical_gap([]) == (0.0, 1.0)


def test_all_passing_findings_give_no_gap():
    assert technical_gap(passing()) == (0.0, 0.0)


def test_gap_is_points_divided_by_the_cap():
    points, gap = technical_gap([finding("FAIL", "high")])      # 25 points
    assert (points, gap) == (25.0, 0.5)


def test_gap_never_goes_above_one():
    _, gap = technical_gap([finding("FAIL", "critical"), finding("FAIL", "critical")])   # 80 points
    assert gap == 1.0


# ---- assurance gap (SOC 2 status) --------------------------------------

@pytest.mark.parametrize(
    "status, expected",
    [("yes", 0.0), ("no", 1.0), ("unknown", 0.6), ("not_applicable", None), ("  YES ", 0.0), ("No", 1.0)],
)
def test_assurance_gap(status, expected):
    assert assurance_gap(status) == expected


@pytest.mark.parametrize("bad", ["", "maybe", "true", "n/a"])
def test_unrecognised_soc2_value_is_an_error_not_a_silent_guess(bad):
    with pytest.raises(ValueError):
        assurance_gap(bad)


# ---- combining sources --------------------------------------------------

def test_combined_gap_is_the_weighted_average_of_all_three_sources():
    gaps = {"technical": 0.8, "questionnaire": 0.25, "assurance": 0.6}
    assert combine_gaps(gaps) == pytest.approx(0.4 * 0.8 + 0.4 * 0.25 + 0.2 * 0.6)     # 0.54


def test_weights_are_scaled_up_when_one_source_does_not_apply():
    # technical 0.4 and assurance 0.2 only add up to 0.6, so each is divided by 0.6
    assert combine_gaps({"technical": 0.8, "questionnaire": None, "assurance": 0.6}) == pytest.approx(
        (0.4 * 0.8 + 0.2 * 0.6) / 0.6)


def test_a_source_that_does_not_apply_is_left_out_and_the_rest_count_in_full():
    assert combine_gaps({"technical": 0.3, "assurance": None}) == pytest.approx(0.3)


def test_no_applicable_source_means_no_evidence():
    assert combine_gaps({"technical": None, "assurance": None}) == 1.0


# ---- residual score and rating -----------------------------------------

def test_without_any_control_evidence_residual_equals_inherent():
    assert residual_score(80.0, 1.0) == 80.0


def test_with_perfect_controls_residual_is_sixty_percent_of_inherent():
    assert residual_score(80.0, 0.0) == pytest.approx(80.0 * (1 - MAX_CONTROL_REDUCTION))


def test_worse_controls_never_lower_the_score():
    scores = [residual_score(70.0, gap / 10) for gap in range(11)]
    assert scores == sorted(scores)


@pytest.mark.parametrize(
    "score, rating",
    [(100, "Critical"), (70.0, "Critical"), (69.9, "High"), (50.0, "High"), (49.9, "Medium"),
     (30.0, "Medium"), (29.9, "Low"), (0, "Low")],
)
def test_rating_boundaries(score, rating):
    assert rating_for(score) == rating


# ---- scoring one vendor -------------------------------------------------

def test_a_vendor_with_perfect_controls_keeps_sixty_percent_and_has_nothing_to_fix():
    s = score_vendor("V99", "Perfect Co", 80.0, "Critical", passing(), "yes")
    assert s.residual_score == 48.0
    assert s.drivers == ()


def test_a_vendor_with_no_technical_data_gets_no_technical_credit():
    s = score_vendor("V99", "Silent Co", 80.0, "Critical", [], "yes")
    assert s.technical_gap == 1.0
    # no questionnaire, so only technical (0.4 x 1.0) and assurance (0.2 x 0.0) count, divided by 0.6
    assert s.control_gap == pytest.approx(0.4 / 0.6)


def test_a_check_that_could_not_run_costs_points():
    s = score_vendor("V99", "Flaky Co", 80.0, "Critical", [finding("ERROR", "none")], "yes")
    assert s.technical_points == 10.0


def test_assurance_that_does_not_apply_is_reported_as_none():
    s = score_vendor("V99", "Paper Co", 30.0, "Low", passing(), "not_applicable")
    assert s.assurance_gap is None
    assert s.control_gap == 0.0


def test_adding_a_failing_finding_never_lowers_the_score():
    before = score_vendor("V99", "Co", 60.0, "High", passing(), "yes")
    after = score_vendor("V99", "Co", 60.0, "High", passing() + [finding("WARN", "low")], "yes")
    assert after.residual_score >= before.residual_score


def test_drivers_are_listed_biggest_improvement_first():
    s = score_vendor("V99", "Co", 80.0, "Critical",
                     passing() + [finding("WARN", "low", "A"), finding("FAIL", "high", "B")], "unknown")
    reductions = [d.reduction for d in s.drivers]
    assert reductions == sorted(reductions, reverse=True)


def test_fixing_every_driver_would_reach_the_floor():
    # With the technical gap below its cap, each fix is worth its own share, so the
    # shares add up to the whole distance between the current score and the floor.
    findings = passing() + [finding("FAIL", "high", "A"), finding("FAIL", "medium", "B")]   # 40 points
    s = score_vendor("V99", "Co", 80.0, "Critical", findings, "unknown")
    floor = 80.0 * (1 - MAX_CONTROL_REDUCTION)
    assert sum(d.reduction for d in s.drivers) == pytest.approx(s.residual_score - floor, abs=0.2)


def test_a_bad_soc2_status_surfaces_as_a_fix_for_the_assurance_source():
    s = score_vendor("V99", "Co", 80.0, "Critical", passing(), "no")
    assert [d.source for d in s.drivers] == ["assurance"]
    assert s.drivers[0].reduction > 0


# ---- the sample vendors -------------------------------------------------

@pytest.fixture(scope="module")
def scores():
    findings = run_vendor_checks(SimulatedDnsSource.from_file(DEFAULT_SIMULATED_FILE))
    return score_all(findings)


def by_id(scores, vendor_id):
    return next(s for s in scores if s.vendor_id == vendor_id)


def test_all_fifteen_vendors_are_scored_and_ranked_highest_first(scores):
    assert len(scores) == 15
    residuals = [s.residual_score for s in scores]
    assert residuals == sorted(residuals, reverse=True)


def test_no_vendor_is_scored_above_inherent_or_below_the_floor(scores):
    for s in scores:
        assert s.residual_score <= s.inherent_score + 0.05
        assert s.residual_score >= s.inherent_score * (1 - MAX_CONTROL_REDUCTION) - 0.05


def test_the_escrow_partner_is_the_top_risk_and_rated_critical(scores):
    assert scores[0].vendor_id == "V07"
    assert (scores[0].residual_score, scores[0].rating) == (74.9, "Critical")


def test_rating_counts_match_documentation(scores):
    counts = {r: sum(1 for s in scores if s.rating == r) for r in ("Critical", "High", "Medium", "Low")}
    assert counts == {"Critical": 1, "High": 4, "Medium": 7, "Low": 3}


@pytest.mark.parametrize("vendor_id", ["V08", "V15"])
def test_vendors_with_nothing_wrong_have_no_drivers(scores, vendor_id):
    assert by_id(scores, vendor_id).drivers == ()


@pytest.mark.parametrize("vendor_id", ["V02", "V06"])
def test_vendors_with_only_minor_questionnaire_gaps_have_only_questionnaire_drivers(scores, vendor_id):
    drivers = by_id(scores, vendor_id).drivers
    assert drivers and {d.source for d in drivers} == {"questionnaire"}
    assert max(d.reduction for d in drivers) < 1.0


def test_a_high_impact_vendor_with_nearly_perfect_controls_is_still_rated_high(scores):
    skybridge = by_id(scores, "V02")
    assert skybridge.residual_score == pytest.approx(60.3, abs=0.05) and skybridge.rating == "High"


def test_the_non_sending_domain_with_no_soc2_requirement_is_scored_on_technical_controls_alone(scores):
    shredder = by_id(scores, "V15")
    assert shredder.assurance_gap is None and shredder.rating == "Low"


# ---- how much do the results depend on the model's assumptions? --------

@pytest.mark.parametrize(
    "setting, value",
    [
        ("SOURCE_WEIGHTS", {"technical": 0.5, "questionnaire": 0.3, "assurance": 0.2}),
        ("SOURCE_WEIGHTS", {"technical": 0.34, "questionnaire": 0.33, "assurance": 0.33}),
        ("MAX_CONTROL_REDUCTION", 0.3),
        ("MAX_CONTROL_REDUCTION", 0.5),
        ("TECHNICAL_GAP_CAP", 40.0),
        ("TECHNICAL_GAP_CAP", 60.0),
    ],
)
def test_the_top_ranked_vendor_does_not_depend_on_one_particular_setting(monkeypatch, setting, value):
    # Change one assumption at a time. The escrow partner should stay first.
    monkeypatch.setattr(risk, setting, value)
    findings = run_vendor_checks(SimulatedDnsSource.from_file(DEFAULT_SIMULATED_FILE))
    assert score_all(findings)[0].vendor_id == "V07"


# ---- the command line ---------------------------------------------------

def test_default_run_prints_the_ranking(capsys):
    assert main([]) == 0
    out = capsys.readouterr().out
    assert "SIMULATED DATA" in out
    assert "Keystone Title & Escrow" in out
    assert "Critical: 1   High: 4   Medium: 7   Low: 3" in out
    assert "Five fixes that would lower risk the most" in out


def test_explain_shows_every_step_with_the_real_numbers(capsys):
    assert main(["--explain", "V07"]) == 0
    out = capsys.readouterr().out
    assert "0.4 x 0.80 + 0.4 x 1.00 + 0.2 x 0.60 = 0.84" in out
    assert "= 80.0 x 0.936 = 74.9" in out
    assert "DMARC-001" in out


def test_explain_accepts_lowercase_ids(capsys):
    assert main(["--explain", "v07"]) == 0
    assert "Keystone" in capsys.readouterr().out


def test_explain_with_an_unknown_id_fails_cleanly(capsys):
    assert main(["--explain", "V99"]) == 2
    assert "No vendor with ID" in capsys.readouterr().err


def test_json_export_has_every_vendor(tmp_path):
    target = tmp_path / "scores.json"
    main(["--json", str(target)])
    data = json.loads(target.read_text(encoding="utf-8"))
    assert len(data) == 15
    assert {"vendor_id", "inherent_score", "residual_score", "rating", "drivers"} <= set(data[0])


# ---- the questionnaire as the third evidence source ---------------------

def scored_questionnaire(*credits):
    """A scored questionnaire where every question has weight 2 and the given credit."""
    results = tuple(QuestionResult(f"Q{i + 1:02d}", "Section", f"Question {i + 1}?", "x", c, 2, title=f"Title {i + 1}")
                    for i, c in enumerate(credits))
    return QuestionnaireResult("V99", "Critical", "full", "scored", date(2026, 6, 1), date(2027, 6, 1), results)


def test_perfect_evidence_from_all_three_sources_still_leaves_sixty_percent():
    s = score_vendor("V99", "Perfect Co", 80.0, "Critical", passing(), "yes", scored_questionnaire(1.0, 1.0))
    assert (s.residual_score, s.drivers, s.questionnaire_status) == (48.0, (), "scored")


def test_the_questionnaire_gap_feeds_into_the_control_gap():
    s = score_vendor("V99", "Co", 80.0, "Critical", passing(), "yes", scored_questionnaire(1.0, 0.0))
    assert s.questionnaire_gap == pytest.approx(0.5)
    assert s.control_gap == pytest.approx(0.4 * 0.5)
    assert s.residual_score == pytest.approx(80 * (1 - 0.4 * (1 - 0.2)), abs=0.05)


def test_each_imperfect_answer_becomes_a_driver_worth_its_own_share():
    s = score_vendor("V99", "Co", 80.0, "Critical", passing(), "yes", scored_questionnaire(1.0, 0.0, 0.5))
    drivers = {d.rule_id: d for d in s.drivers}
    assert set(drivers) == {"Q02", "Q03"} and all(d.source == "questionnaire" for d in drivers.values())
    assert drivers["Q02"].status == "FAIL" and drivers["Q03"].status == "WARN"
    assert drivers["Q02"].reduction > drivers["Q03"].reduction > 0
    assert not any(d.best_case for d in drivers.values())


@pytest.mark.parametrize("status, label", [("no_response", "No questionnaire response"),
                                           ("expired", "Questionnaire expired")])
def test_a_missing_or_expired_questionnaire_is_a_best_case_driver(status, label):
    q = QuestionnaireResult("V99", "Critical", "full", status)
    s = score_vendor("V99", "Co", 80.0, "Critical", passing(), "yes", q)
    assert s.residual_score == pytest.approx(60.8, abs=0.05)
    (driver,) = s.drivers
    assert (driver.title, driver.best_case, driver.status) == (label, True, "FAIL")
    assert driver.reduction == pytest.approx(12.8, abs=0.05)


def test_a_questionnaire_that_is_not_required_is_left_out_of_the_score():
    q = QuestionnaireResult("V99", "Low", "none", "not_required")
    with_q = score_vendor("V99", "Co", 30.0, "Low", passing(), "yes", q)
    without = score_vendor("V99", "Co", 30.0, "Low", passing(), "yes")
    assert with_q.residual_score == without.residual_score and with_q.drivers == ()
    assert with_q.questionnaire_status == "not_required"


def test_passing_no_questionnaire_is_reported_as_not_provided():
    s = score_vendor("V99", "Co", 80.0, "Critical", passing(), "yes")
    assert (s.questionnaire_status, s.questionnaire_score, s.questionnaire_gap) == ("not_provided", None, None)


def test_a_worse_questionnaire_never_lowers_the_score():
    good = score_vendor("V99", "Co", 80.0, "Critical", passing(), "yes", scored_questionnaire(1.0, 1.0))
    worse = score_vendor("V99", "Co", 80.0, "Critical", passing(), "yes", scored_questionnaire(1.0, 0.0))
    none = score_vendor("V99", "Co", 80.0, "Critical", passing(), "yes",
                        QuestionnaireResult("V99", "Critical", "full", "no_response"))
    assert good.residual_score < worse.residual_score < none.residual_score


def test_leaving_the_questionnaire_out_of_score_all_removes_the_source():
    findings = run_vendor_checks(SimulatedDnsSource.from_file(DEFAULT_SIMULATED_FILE))
    scores = score_all(findings, questionnaires={})
    assert {s.questionnaire_status for s in scores} == {"not_provided"}
    assert not any(d.source == "questionnaire" for s in scores for d in s.drivers)


def test_the_sample_run_uses_the_sample_responses_by_default():
    findings = run_vendor_checks(SimulatedDnsSource.from_file(DEFAULT_SIMULATED_FILE))
    by_id = {s.vendor_id: s for s in score_all(findings)}
    assert by_id["V07"].questionnaire_status == "no_response"
    assert by_id["V10"].questionnaire_status == "expired"
    assert by_id["V08"].questionnaire_status == "not_required"
