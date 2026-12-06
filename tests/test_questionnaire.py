"""Tests for questionnaire scoring. No network is used; all DNS answers are simulated."""

from datetime import date

import pytest

from src.checks.dns_source import DEFAULT_SIMULATED_FILE, SimulatedDnsSource
from src.checks.findings import Finding
from src.checks.runner import run_vendor_checks
from src.questionnaire.policy import REVIEW_POLICY, required_level, review_interval_days
from src.questionnaire.scoring import (
    ANSWERS,
    DEFAULT_RESPONSES,
    Question,
    QuestionnaireResult,
    load_questions,
    load_responses,
    main,
    questions_for,
    score_all_questionnaires,
    score_response,
)
from src.scoring.tiering import load_and_tier

AS_OF = date(2026, 12, 4)


def q(qid="Q01", weight=2, good="yes", na=False, verify=(), level="core"):
    """A small question for testing the rubric."""
    return Question(id=qid, section="Section", level=level, weight=weight, good_answer=good,
                    na_allowed=na, verify_with=tuple(verify), title=f"Title {qid}",
                    text=f"Question {qid}?", why="Because.")


def finding(rule_id, status):
    return Finding(rule_id, "DMARC", "vendor.example", status, "medium", f"Title of {rule_id}",
                   "A detail", vendor_id="V99")


def score(questions, answers, tier="Critical", findings=(), as_of=AS_OF, submitted="2026-06-01"):
    entry = {"requested": "2026-05-15", "submitted": submitted, "answers": answers}
    return score_response("V99", tier, entry, list(findings), questions, as_of)


# ---- the rubric ---------------------------------------------------------

def test_yes_partial_no_earn_full_half_and_no_credit():
    result = score([q("Q01"), q("Q02"), q("Q03")], {"Q01": "yes", "Q02": "partial", "Q03": "no"})
    assert [r.credit for r in result.results] == [1.0, 0.5, 0.0]
    assert result.score == pytest.approx(0.5)


def test_heavier_questions_move_the_score_more():
    result = score([q("Q01", weight=3), q("Q02", weight=1)], {"Q01": "yes", "Q02": "no"})
    assert result.score == pytest.approx(0.75)


@pytest.mark.parametrize("answer, credit", [("no", 1.0), ("partial", 0.5), ("yes", 0.0)])
def test_a_question_where_no_is_the_good_answer_is_scored_the_other_way_round(answer, credit):
    result = score([q("Q15", good="no")], {"Q15": answer})
    assert result.results[0].credit == credit


def test_not_applicable_is_left_out_of_the_score_when_the_question_allows_it():
    result = score([q("Q01", weight=2), q("Q02", weight=3, na=True)], {"Q01": "yes", "Q02": "na"})
    assert result.results[1].credit is None
    assert result.score == pytest.approx(1.0)


def test_not_applicable_counts_as_no_when_the_question_does_not_allow_it():
    result = score([q("Q01", weight=2), q("Q02", weight=3, na=False)], {"Q01": "yes", "Q02": "na"})
    assert result.results[1].credit == 0.0
    assert "not allowed" in result.results[1].note
    assert result.score == pytest.approx(2 / 5)


def test_a_missing_answer_counts_as_no():
    result = score([q("Q01"), q("Q02")], {"Q01": "yes"})
    assert (result.results[1].answer, result.results[1].credit) == ("unanswered", 0.0)


def test_a_blank_answer_counts_as_missing():
    result = score([q("Q01")], {"Q01": "  "})
    assert result.results[0].answer == "unanswered"


def test_answers_ignore_capital_letters_and_spaces():
    assert score([q("Q01")], {"Q01": " YES "}).results[0].credit == 1.0


@pytest.mark.parametrize("bad", ["maybe", "true", "n/a", "1"])
def test_an_unrecognised_answer_is_an_error_not_a_guess(bad):
    with pytest.raises(ValueError, match="Q01"):
        score([q("Q01")], {"Q01": bad})


def test_answers_to_questions_that_do_not_exist_are_an_error():
    with pytest.raises(ValueError, match="Q99"):
        score([q("Q01")], {"Q01": "yes", "Q99": "yes"})


# ---- evidence beats claims ---------------------------------------------

@pytest.mark.parametrize("status", ["FAIL", "WARN"])
def test_a_yes_that_the_evidence_contradicts_earns_nothing_and_is_flagged(status):
    questions = [q("Q19", verify=["DMARC-003"])]
    result = score(questions, {"Q19": "yes"}, findings=[finding("DMARC-003", status)])
    assert result.results[0].credit == 0.0
    assert result.mismatches == ("Q19",)
    assert "Title of DMARC-003" in result.results[0].note


def test_a_yes_that_the_evidence_confirms_keeps_full_credit():
    result = score([q("Q19", verify=["DMARC-003"])], {"Q19": "yes"}, findings=[finding("DMARC-003", "PASS")])
    assert result.results[0].credit == 1.0 and result.mismatches == ()


def test_a_check_that_could_not_run_does_not_contradict_the_claim():
    result = score([q("Q19", verify=["DMARC-003"])], {"Q19": "yes"}, findings=[finding("DMARC-003", "ERROR")])
    assert result.results[0].credit == 1.0 and result.mismatches == ()


def test_a_finding_for_a_different_rule_does_not_affect_the_claim():
    result = score([q("Q19", verify=["DMARC-003"])], {"Q19": "yes"}, findings=[finding("SPF-001", "FAIL")])
    assert result.results[0].credit == 1.0


def test_a_question_with_no_matching_check_is_taken_at_the_vendors_word():
    result = score([q("Q04")], {"Q04": "yes"}, findings=[finding("DMARC-003", "FAIL")])
    assert result.results[0].credit == 1.0


def test_a_partial_answer_is_not_checked_against_the_evidence():
    result = score([q("Q19", verify=["DMARC-003"])], {"Q19": "partial"}, findings=[finding("DMARC-003", "FAIL")])
    assert (result.results[0].credit, result.mismatches) == (0.5, ())


def test_an_honest_no_is_not_a_mismatch():
    result = score([q("Q19", verify=["DMARC-003"])], {"Q19": "no"}, findings=[finding("DMARC-003", "FAIL")])
    assert (result.results[0].credit, result.mismatches) == (0.0, ())


# ---- who answers what, and for how long --------------------------------

def test_policy_matches_the_program_document():
    assert {tier: (p["level"], p["interval_days"]) for tier, p in REVIEW_POLICY.items()} == {
        "Critical": ("full", 365), "High": ("full", 365), "Medium": ("short", 730), "Low": ("none", 1095)}


def test_an_unknown_tier_is_an_error():
    with pytest.raises(ValueError):
        required_level("Severe")
    with pytest.raises(ValueError):
        review_interval_days("Severe")


def test_low_tier_vendors_need_no_questionnaire():
    result = score_response("V99", "Low", None, [], [q()], AS_OF)
    assert (result.status, result.score, result.gap) == ("not_required", None, None)


def test_medium_tier_vendors_answer_only_the_core_questions():
    questions = [q("Q01", level="core"), q("Q02", level="full"), q("Q03", level="core")]
    result = score(questions, {"Q01": "yes", "Q03": "yes"}, tier="Medium")
    assert [r.question_id for r in result.results] == ["Q01", "Q03"]
    assert result.level == "short"


def test_critical_and_high_tier_vendors_answer_everything():
    questions = [q("Q01", level="core"), q("Q02", level="full")]
    assert len(score(questions, {}, tier="Critical").results) == 2
    assert len(score(questions, {}, tier="High").results) == 2


def test_questions_for_the_none_level_is_empty():
    assert questions_for("none", [q()]) == []


@pytest.mark.parametrize("entry", [None, {}, {"requested": "2026-05-01"}])
def test_no_submission_means_no_response_and_no_credit(entry):
    result = score_response("V99", "Critical", entry, [], [q()], AS_OF)
    assert (result.status, result.score, result.gap) == ("no_response", None, 1.0)


def test_a_response_is_still_valid_on_its_due_date_and_expired_the_day_after():
    on_the_day = score([q()], {"Q01": "yes"}, submitted="2025-12-04", as_of=date(2026, 12, 4))
    day_after = score([q()], {"Q01": "yes"}, submitted="2025-12-04", as_of=date(2026, 12, 5))
    assert on_the_day.status == "scored" and on_the_day.next_due == date(2026, 12, 4)
    assert day_after.status == "expired"


def test_an_expired_response_is_not_counted_even_if_every_answer_was_perfect():
    result = score([q()], {"Q01": "yes"}, submitted="2024-01-01")
    assert (result.status, result.score, result.gap, result.results) == ("expired", None, 1.0, ())


def test_medium_tier_answers_last_two_years():
    result = score([q()], {"Q01": "yes"}, tier="Medium", submitted="2025-01-01")
    assert result.next_due == date(2027, 1, 1)


# ---- the gap ------------------------------------------------------------

def test_gap_is_one_minus_the_score():
    result = score([q("Q01"), q("Q02")], {"Q01": "yes", "Q02": "no"})
    assert result.gap == pytest.approx(1 - result.score) == pytest.approx(0.5)


def test_gap_if_fixed_shows_what_one_better_answer_is_worth():
    result = score([q("Q01"), q("Q02"), q("Q03")], {"Q01": "yes", "Q02": "no", "Q03": "partial"})
    assert result.gap == pytest.approx(0.5)
    assert result.gap_if_fixed("Q02") == pytest.approx(1 / 6)
    assert result.gap_if_fixed("Q03") == pytest.approx(1 / 3)
    assert result.gap_if_fixed("Q01") == pytest.approx(0.5)      # already perfect
    assert result.gap_if_fixed("Q99") == pytest.approx(0.5)      # no such question


def test_gap_if_fixed_on_a_vendor_that_was_not_scored_is_unchanged():
    result = QuestionnaireResult("V99", "Critical", "full", "no_response")
    assert result.gap_if_fixed("Q01") == 1.0


# ---- the question file --------------------------------------------------

HEADER = "question_id,section,level,weight,good_answer,na_allowed,verify_with,short_title,question,why_it_matters"


def write_questions(tmp_path, *rows):
    path = tmp_path / "questions.csv"
    path.write_text("\n".join([HEADER, *rows]) + "\n", encoding="utf-8")
    return path


def test_a_valid_question_file_loads(tmp_path):
    path = write_questions(tmp_path, "Q01,Sec,core,2,yes,no,DMARC-001;DMARC-003,Title,Question?,Why")
    (loaded,) = load_questions(path)
    assert (loaded.id, loaded.weight, loaded.na_allowed, loaded.verify_with) == ("Q01", 2, False, ("DMARC-001", "DMARC-003"))


@pytest.mark.parametrize(
    "rows, message",
    [
        (["Q01,Sec,core,2,yes,no,,T,Q?,W", "Q01,Sec,core,2,yes,no,,T,Q?,W"], "Duplicate"),
        (["Q01,Sec,medium,2,yes,no,,T,Q?,W"], "level"),
        (["Q01,Sec,core,4,yes,no,,T,Q?,W"], "weight"),
        (["Q01,Sec,core,0,yes,no,,T,Q?,W"], "weight"),
        (["Q01,Sec,core,2,maybe,no,,T,Q?,W"], "good_answer"),
        (["Q01,Sec,core,2,yes,maybe,,T,Q?,W"], "na_allowed"),
        (["Q01,Sec,core,2,yes,no,, ,Q?,W"], "short_title"),
    ],
)
def test_a_bad_question_file_is_rejected_with_a_clear_message(tmp_path, rows, message):
    with pytest.raises(ValueError, match=message):
        load_questions(write_questions(tmp_path, *rows))


@pytest.fixture(scope="module")
def sample_questions():
    return load_questions()


def test_the_sample_questionnaire_has_twenty_five_questions_nine_of_them_core(sample_questions):
    assert [x.id for x in sample_questions] == [f"Q{i:02d}" for i in range(1, 26)]
    assert sum(1 for x in sample_questions if x.level == "core") == 9
    assert sum(x.weight for x in sample_questions) == 51
    assert sum(x.weight for x in sample_questions if x.level == "core") == 21


def test_the_breach_question_is_the_one_where_no_is_good(sample_questions):
    reversed_questions = [x.id for x in sample_questions if x.good_answer == "no"]
    assert reversed_questions == ["Q15"]


def test_only_payment_questions_may_be_answered_not_applicable(sample_questions):
    assert [x.id for x in sample_questions if x.na_allowed] == ["Q05", "Q20", "Q21"]


def test_every_question_has_a_short_title_and_a_reason(sample_questions):
    assert all(x.title and x.why and x.text.endswith("?") for x in sample_questions)


def test_the_rules_a_question_is_checked_against_really_exist(sample_questions):
    produced = {f.rule_id for f in run_vendor_checks(SimulatedDnsSource.from_file(DEFAULT_SIMULATED_FILE))}
    for question in sample_questions:
        assert set(question.verify_with) <= produced, question.id


# ---- the sample responses ----------------------------------------------

def test_sample_responses_only_name_real_vendors_and_skip_low_tier_ones():
    _, responses = load_responses()
    tiers = {v["vendor_id"]: v["tier"] for v in load_and_tier()}
    assert set(responses) <= set(tiers)
    assert all(tiers[vid] != "Low" for vid in responses)


def test_every_sample_answer_is_a_valid_answer_to_a_real_question(sample_questions):
    _, responses = load_responses()
    valid_ids = {x.id for x in sample_questions}
    for vid, entry in responses.items():
        for qid, answer in entry.get("answers", {}).items():
            assert qid in valid_ids and answer in ANSWERS, (vid, qid, answer)


def test_sample_vendors_answered_the_questions_their_tier_requires(sample_questions):
    _, responses = load_responses()
    tiers = {v["vendor_id"]: v["tier"] for v in load_and_tier()}
    for vid, entry in responses.items():
        if entry.get("answers"):
            expected = 25 if required_level(tiers[vid]) == "full" else 9
            assert len(entry["answers"]) == expected, vid


def test_the_sample_responses_say_which_date_they_describe():
    as_of, _ = load_responses(DEFAULT_RESPONSES)
    assert as_of == date(2026, 12, 4)


@pytest.fixture(scope="module")
def sample_results():
    findings = run_vendor_checks(SimulatedDnsSource.from_file(DEFAULT_SIMULATED_FILE))
    return score_all_questionnaires(findings)


def test_sample_statuses(sample_results):
    by_status = {}
    for vid, r in sample_results.items():
        by_status.setdefault(r.status, []).append(vid)
    assert {k: sorted(v) for k, v in by_status.items()} == {
        "scored": ["V01", "V02", "V03", "V04", "V05", "V06", "V09", "V11", "V13"],
        "no_response": ["V07"],
        "expired": ["V10", "V12"],
        "not_required": ["V08", "V14", "V15"],
    }


@pytest.mark.parametrize(
    "vendor_id, expected",
    [("V01", 0.8587), ("V02", 0.9783), ("V03", 0.9348), ("V04", 1.0), ("V05", 0.75),
     ("V06", 0.9902), ("V09", 0.9674), ("V11", 0.6522), ("V13", 0.3333)],
)
def test_sample_scores_match_documentation(sample_results, vendor_id, expected):
    assert sample_results[vendor_id].score == pytest.approx(expected, abs=0.0001)


def test_exactly_one_sample_vendor_claims_something_the_evidence_contradicts(sample_results):
    assert {vid: r.mismatches for vid, r in sample_results.items() if r.mismatches} == {"V05": ("Q19",)}


def test_a_vendor_that_never_replied_and_an_expired_one_both_get_no_credit(sample_results):
    assert sample_results["V07"].gap == 1.0 and sample_results["V10"].gap == 1.0


# ---- the command line ---------------------------------------------------

def test_default_run_prints_every_vendor(capsys):
    assert main([]) == 0
    out = capsys.readouterr().out
    assert "SIMULATED DATA" in out and "Keystone Title & Escrow" in out
    assert "claim contradicted by evidence: Q19" in out


def test_explain_shows_the_contradicted_claim(capsys):
    assert main(["--explain", "v05"]) == 0
    out = capsys.readouterr().out
    assert "Score 75.0%" in out and "Claimed yes, but the evidence shows: Monitoring only (p=none)" in out


def test_explain_for_a_vendor_that_never_replied(capsys):
    main(["--explain", "V07"])
    assert "No response received" in capsys.readouterr().out


def test_explain_with_an_unknown_id_fails_cleanly(capsys):
    assert main(["--explain", "V99"]) == 2
    assert "No vendor with ID" in capsys.readouterr().err


def test_the_as_of_date_changes_the_result(capsys):
    main(["--as-of", "2027-06-03"])      # the day after PropertyPilot's response expires
    out = capsys.readouterr().out
    line = next(row for row in out.splitlines() if row.startswith("V05"))
    assert "Expired" in line


def test_an_invalid_as_of_date_is_rejected_by_the_command_line():
    with pytest.raises(SystemExit) as error:
        main(["--as-of", "tomorrow"])
    assert error.value.code == 2
