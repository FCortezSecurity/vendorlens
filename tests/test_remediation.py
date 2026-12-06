"""Tests for the fix-and-remeasure scenario."""

import json
from dataclasses import replace
from datetime import date

import pytest

from src.checks.dns_source import DEFAULT_SIMULATED_FILE, SimulatedDnsSource
from src.dashboard.data import find_score, load_portfolio
from src.questionnaire.scoring import QuestionnaireResult, QuestionResult
from src.remediation.scenario import (
    DEFAULT_SCENARIO, State, Step, apply_step, cutoff_note, load_scenario, main, run_scenario, to_markdown,
)
from src.scoring.risk import score_all

VALID = {
    "vendor_id": "v07",
    "steps": [
        {"id": "a", "title": "Fix A", "dns": {"x.example": ["v=spf1 -all"]}},
        {"id": "b", "title": "Fix B", "soc2": "yes"},
        {"id": "c", "title": "Fix C", "questionnaire": {"submitted": "2026-12-04", "answers": {"Q01": "yes"}}},
    ],
}


def write(tmp_path, doc, name="scenario.json"):
    path = tmp_path / name
    path.write_text(json.dumps(doc), encoding="utf-8")
    return path


@pytest.fixture(scope="module")
def report():
    return run_scenario(load_scenario())


# ---- reading a scenario -------------------------------------------------

def test_a_valid_scenario_loads_and_the_vendor_id_is_tidied(tmp_path):
    scenario = load_scenario(write(tmp_path, VALID))
    assert scenario.vendor_id == "V07" and [s.id for s in scenario.steps] == ["a", "b", "c"]
    assert scenario.steps[1].soc2 == "yes" and scenario.steps[0].dns == {"x.example": ["v=spf1 -all"]}


def mutate(**changes):
    doc = json.loads(json.dumps(VALID))
    doc.update(changes)
    return doc


@pytest.mark.parametrize(
    "doc, message",
    [
        (mutate(vendor_id=""), "vendor_id"),
        (mutate(steps=[]), "at least one step"),
        (mutate(steps=[{"id": "", "title": "T", "soc2": "yes"}]), "id and a title"),
        (mutate(steps=[{"id": "a", "title": "", "soc2": "yes"}]), "id and a title"),
        (mutate(steps=[{"id": "a", "title": "T", "soc2": "yes"}, {"id": "a", "title": "U", "soc2": "no"}]), "duplicate"),
        (mutate(steps=[{"id": "a", "title": "T"}]), "changes nothing"),
        (mutate(steps=[{"id": "a", "title": "T", "soc2": "maybe"}]), "has_soc2"),
        (mutate(steps=[{"id": "a", "title": "T", "dns": {"x.example": "v=spf1 -all"}}]), "list of text records"),
        (mutate(steps=[{"id": "a", "title": "T", "dns": {"x.example": [1]}}]), "list of text records"),
        (mutate(steps=[{"id": "a", "title": "T", "questionnaire": {"submitted": "2026-12-04"}}]), "answers"),
        (mutate(steps=[{"id": "a", "title": "T", "questionnaire": {"answers": {"Q01": "yes"}}}]), "submitted"),
    ],
)
def test_a_bad_scenario_is_rejected_with_a_clear_message(tmp_path, doc, message):
    with pytest.raises(ValueError, match=message):
        load_scenario(write(tmp_path, doc))


def test_the_sample_scenario_has_the_five_expected_steps():
    scenario = load_scenario()
    assert scenario.vendor_id == "V07"
    assert [s.id for s in scenario.steps] == ["dmarc-monitor", "spf-hardfail", "questionnaire", "soc2", "dmarc-enforce"]


def test_the_sample_questionnaire_has_an_answer_for_all_25_questions():
    entry = next(s for s in load_scenario().steps if s.id == "questionnaire").questionnaire
    assert len(entry["answers"]) == 25


# ---- applying a step ----------------------------------------------------

def base_state():
    return State({"a.example": ["old"]}, {"V07": {"submitted": "2026-01-01", "answers": {"Q01": "no"}}}, {})


def test_applying_a_step_does_not_change_the_state_it_started_from():
    state = base_state()
    step = Step("s", "S", dns={"a.example": ["new"]}, soc2="yes",
                questionnaire={"submitted": "2026-12-04", "answers": {"Q01": "yes"}})
    new = apply_step(state, "V07", step)
    assert state.dns == {"a.example": ["old"]} and state.soc2 == {}
    assert state.responses["V07"]["answers"] == {"Q01": "no"}
    assert new.dns == {"a.example": ["new"]} and new.soc2 == {"V07": "yes"}
    assert new.responses["V07"]["answers"] == {"Q01": "yes"}


def test_a_step_replaces_only_the_records_it_names():
    new = apply_step(State({"a.example": ["old"], "b.example": ["keep"]}, {}, {}), "V07",
                     Step("s", "S", dns={"a.example": ["new"]}))
    assert new.dns == {"a.example": ["new"], "b.example": ["keep"]}


def test_changing_the_step_afterwards_cannot_change_the_state():
    answers = {"Q01": "yes"}
    step = Step("s", "S", questionnaire={"submitted": "2026-12-04", "answers": answers})
    new = apply_step(State({}, {}, {}), "V07", step)
    answers["Q01"] = "no"
    assert new.responses["V07"]["answers"]["Q01"] == "yes"


def test_a_step_with_no_changes_in_a_category_leaves_that_category_alone():
    state = base_state()
    new = apply_step(state, "V07", Step("s", "S", soc2="yes"))
    assert new.dns == state.dns and new.responses == state.responses


# ---- the sample results -------------------------------------------------

def test_the_before_and_after_numbers(report):
    assert (report.before_score, report.after_score) == (74.9, 49.4)
    assert find_score(report.baseline, "V07").rating == "Critical" and report.steps[-1].rating == "Medium"


def test_each_step_score_and_rating(report):
    assert [(r.score, r.rating) for r in report.steps] == [
        (70.4, "Critical"), (66.6, "High"), (55.1, "High"), (51.3, "High"), (49.4, "Medium")]


def test_each_step_change_is_measured_from_the_one_before(report):
    assert [r.change for r in report.steps] == [-4.5, -3.8, -11.5, -3.8, -1.9]
    assert [r.total_change for r in report.steps] == [-4.5, -8.3, -19.8, -23.6, -25.5]


def test_the_alone_column_is_each_step_applied_to_todays_data(report):
    assert [r.alone_score for r in report.steps] == [70.4, 71.0, 63.5, 71.0, 68.5]


def test_the_first_step_alone_equals_the_first_step_cumulative(report):
    assert report.steps[0].alone_score == report.steps[0].score


def test_fixing_the_same_record_twice_overlaps(report):
    # Enforcing DMARC alone also publishes the record, so alone is worth more than it adds on top of step 1.
    assert 74.9 - report.steps[4].alone_score > -report.steps[4].change


def test_the_review_state_changes_when_the_questionnaire_is_returned(report):
    assert [r.review for r in report.steps] == [
        "Response overdue", "Response overdue", "Current", "Current", "Current"]


def test_the_findings_that_changed_in_each_step(report):
    changes = [[(c.rule_id, c.before, c.after) for c in r.finding_changes] for r in report.steps]
    assert changes == [
        [("DMARC-001", "FAIL", "PASS"), ("DMARC-003", "not tested", "WARN")],
        [("SPF-003", "FAIL", "PASS")],
        [], [],
        [("DMARC-003", "WARN", "PASS")],
    ]


def test_publishing_a_dmarc_record_creates_a_new_warning_that_costs_something(report):
    # The record turns a high-severity FAIL into a smaller WARN: a real improvement, not a perfect one.
    assert report.steps[0].change > -find_score(report.baseline, "V07").drivers[1].reduction


def test_the_honest_partial_answer_to_the_dmarc_question_is_not_a_contradiction(report):
    q = report.steps[2].portfolio.questionnaires["V07"]
    assert q.status == "scored" and q.mismatches == ()


def test_claiming_enforcement_before_it_exists_is_caught():
    scenario = load_scenario()
    steps = list(scenario.steps)
    entry = json.loads(json.dumps(steps[2].questionnaire))
    entry["answers"]["Q19"] = "yes"                       # the vendor over-claims while DMARC is still p=none
    steps[2] = replace(steps[2], questionnaire=entry)
    result = run_scenario(replace(scenario, steps=tuple(steps)))
    assert result.steps[2].portfolio.questionnaires["V07"].mismatches == ("Q19",)
    # The voided claim earns nothing, which is worse than the honest "partial" answer (half credit).
    assert result.steps[2].score > run_scenario(scenario).steps[2].score


# ---- invariants ---------------------------------------------------------

def test_the_baseline_is_exactly_the_normal_results():
    normal = load_portfolio()
    baseline = run_scenario(load_scenario()).baseline
    assert [(s.vendor_id, s.residual_score) for s in baseline.scores] == [
        (s.vendor_id, s.residual_score) for s in normal.scores]


def test_the_fixes_never_raise_this_vendors_score(report):
    scores = [report.before_score] + [r.score for r in report.steps]
    assert scores == sorted(scores, reverse=True)


def test_no_step_goes_below_the_floor(report):
    assert all(r.score >= report.floor for r in report.steps)
    assert report.floor == 48.0


def test_inherent_risk_never_changes(report):
    for r in report.steps:
        assert find_score(r.portfolio, "V07").inherent_score == report.inherent == 80.0


def test_every_other_vendor_is_untouched_by_the_fixes(report):
    assert report.other_vendors_unchanged()


def test_the_unchanged_check_would_notice_a_change(report):
    tampered = replace(report, baseline=load_portfolio(soc2_overrides={"V09": "no"}))
    assert not tampered.other_vendors_unchanged()


def test_the_portfolio_ratings_before_and_after(report):
    from src.dashboard.data import rating_counts
    assert list(rating_counts(report.baseline.scores).values()) == [1, 4, 7, 3]
    assert list(rating_counts(report.final.scores).values()) == [0, 4, 8, 3]


def test_the_vendor_must_exist():
    with pytest.raises(KeyError):
        run_scenario(replace(load_scenario(), vendor_id="V99"))


def test_the_scenario_can_be_measured_on_another_date():
    later = run_scenario(load_scenario(), date(2027, 3, 1))
    assert later.as_of == date(2027, 3, 1) and later.after_score <= later.before_score


# ---- the hooks in the other modules ------------------------------------

def test_the_simulated_dns_records_are_a_copy():
    source = SimulatedDnsSource.from_file(DEFAULT_SIMULATED_FILE)
    records = source.records()
    records["keystone-title.example"].append("junk")
    records["new.example"] = ["x"]
    assert "junk" not in source.get_txt("keystone-title.example") and source.get_txt("new.example") == []


def test_a_soc2_override_changes_only_that_vendors_score():
    portfolio = load_portfolio()
    from src.checks.runner import run_vendor_checks
    findings = run_vendor_checks(SimulatedDnsSource.from_file(DEFAULT_SIMULATED_FILE))
    changed = {s.vendor_id: s.residual_score for s in score_all(findings, soc2_overrides={"V07": "yes"})}
    for s in portfolio.scores:
        assert (changed[s.vendor_id] == s.residual_score) == (s.vendor_id != "V07")
    assert changed["V07"] < find_score(portfolio, "V07").residual_score


def test_an_unrecognised_soc2_override_is_an_error():
    with pytest.raises(ValueError):
        load_portfolio(soc2_overrides={"V07": "maybe"})


def test_overriding_soc2_is_visible_in_the_inventory_row():
    assert load_portfolio(soc2_overrides={"V07": "yes"}).vendors["V07"]["has_soc2"] == "yes"


def test_several_questions_can_be_fixed_at_once():
    results = tuple(QuestionResult(f"Q0{i}", "S", "?", "no", 0.0, 2) for i in range(1, 4))
    q = QuestionnaireResult("V99", "Critical", "full", "scored", date(2026, 6, 1), date(2027, 6, 1), results)
    assert q.gap == 1.0
    assert q.gap_if_fixed("Q01", "Q02") == pytest.approx(1 / 3)
    assert q.gap_if_fixed("Q01", "Q02", "Q03") == pytest.approx(0.0)


# ---- the borderline note ------------------------------------------------

@pytest.mark.parametrize(
    "score, expected",
    [(49.4, "below the High"), (49.0, "below the High"), (48.9, ""), (50.0, "above the High"),
     (50.9, "above the High"), (51.0, ""), (69.5, "below the Critical"), (70.0, "above the Critical"),
     (29.5, "below the Medium"), (100.0, ""), (10.0, ""), (0.5, "")],
)
def test_the_borderline_note_covers_both_sides_of_each_cutoff(score, expected):
    note = cutoff_note(score)
    assert (expected in note) if expected else note == ""


def test_the_borderline_note_gives_the_distance():
    assert cutoff_note(49.4).startswith("49.4 is only 0.6 below the High cut-off (50)")


# ---- the report text and the command line -------------------------------

def test_the_markdown_report_has_the_headline_and_every_step(report):
    text = to_markdown(report)
    assert "**74.9 Critical -> 49.4 Medium** after 5 fixes." in text
    for n, title in enumerate(["Publish a DMARC record", "Change the SPF rule", "Return the security questionnaire",
                               "Provide an independent SOC 2 report", "Enforce DMARC"], start=1):
        assert f"| {n}. {title}" in text
    assert "DMARC-003 Monitoring only (p=none): not tested -> WARN" in text


def test_the_markdown_report_says_what_did_not_change(report):
    text = to_markdown(report)
    assert "Inherent risk is still 80.0" in text and "The floor is 48.0" in text
    assert "Borderline: 49.4 is only 0.6 below the High cut-off" in text
    assert "Other vendors' scores are unchanged." in text
    assert "Portfolio ratings: Critical 1->0, High 4->4, Medium 7->8, Low 3->3." in text


def test_default_run_prints_the_table(capsys):
    assert main([]) == 0
    out = capsys.readouterr().out
    assert "SIMULATED DATA" in out and "74.9 Critical -> 49.4 Medium." in out
    assert "5. Enforce DMARC (quarantine)" in out and "Other vendors' scores: unchanged" in out


def test_the_command_line_can_save_markdown_and_json(tmp_path, capsys):
    md, js = tmp_path / "r.md", tmp_path / "r.json"
    assert main(["--out", str(md), "--json", str(js)]) == 0
    assert md.read_text(encoding="utf-8").startswith("# Remediation: Keystone Title & Escrow (V07)")
    data = json.loads(js.read_text(encoding="utf-8"))
    assert (data["before"], data["after"]) == (74.9, 49.4) and len(data["steps"]) == 5
    assert data["steps"][2]["review"] == "Current"
    assert "SIMULATED" not in capsys.readouterr().out          # saving files does not also print the report


def test_a_scenario_file_can_be_chosen(tmp_path, capsys):
    path = write(tmp_path, {"vendor_id": "V07", "steps": [{"id": "s", "title": "Provide SOC 2", "soc2": "yes"}]})
    assert main(["--scenario", str(path)]) == 0
    assert "1. Provide SOC 2" in capsys.readouterr().out


def test_a_bad_scenario_file_fails_cleanly(tmp_path, capsys):
    assert main(["--scenario", str(write(tmp_path, {"vendor_id": "V07", "steps": []}))]) == 2
    assert "Cannot run the scenario" in capsys.readouterr().err


def test_an_unknown_vendor_fails_cleanly(tmp_path, capsys):
    path = write(tmp_path, {"vendor_id": "V99", "steps": [{"id": "s", "title": "T", "soc2": "yes"}]})
    assert main(["--scenario", str(path)]) == 2
    assert "Cannot run the scenario" in capsys.readouterr().err


def test_a_missing_scenario_file_fails_cleanly(tmp_path, capsys):
    assert main(["--scenario", str(tmp_path / "nope.json")]) == 2


def test_an_invalid_date_is_rejected_by_the_command_line():
    with pytest.raises(SystemExit) as error:
        main(["--as-of", "later"])
    assert error.value.code == 2


def test_the_default_scenario_file_is_in_the_data_folder():
    assert DEFAULT_SCENARIO.name == "remediation_scenario.json" and DEFAULT_SCENARIO.parent.name == "data"
