"""Tests for the vendor review tracker."""

from collections import Counter
from datetime import date, timedelta

import pytest

from src.checks.findings import Finding
from src.questionnaire.scoring import QuestionnaireResult, QuestionResult
from src.questionnaire.tracker import _days, build_tracker, load_renewals, main

AS_OF = date(2026, 12, 4)


def vendor(vid="V1", tier="High"):
    return {"vendor_id": vid, "vendor_name": f"Vendor {vid}", "tier": tier, "score": 70.0}


def scored(vid="V1", tier="High", days_until_due=200, results=()):
    due = AS_OF + timedelta(days=days_until_due)
    return QuestionnaireResult(vid, tier, "full", "scored", due - timedelta(days=365), due, tuple(results))


def one_row(q, entry=None, findings=(), renewal_in=1000, vid="V1", tier="High"):
    renewals = {vid: AS_OF + timedelta(days=renewal_in)}
    responses = {vid: entry} if entry else {}
    return build_tracker([vendor(vid, tier)], {vid: q}, responses, list(findings), renewals, AS_OF)[0]


def failure(rule_id="DMARC-001", status="FAIL", severity="high"):
    return Finding(rule_id, "DMARC", "vendor.example", status, severity, "A title", "A detail", vendor_id="V1")


# ---- the review state ---------------------------------------------------

@pytest.mark.parametrize(
    "days_until_due, state",
    [(-1, "overdue"), (0, "due_soon"), (60, "due_soon"), (61, "current"), (400, "current")],
)
def test_state_of_a_completed_review(days_until_due, state):
    assert one_row(scored(days_until_due=days_until_due)).state == state


def test_an_overdue_review_says_how_late_it_is():
    assert one_row(scored(days_until_due=-5)).detail == "5 days late"


def test_one_day_is_not_written_as_one_days():
    assert one_row(scored(days_until_due=-1)).detail == "1 day late"
    assert _days(1) == "1 day" and _days(0) == "0 days" and _days(2) == "2 days"


@pytest.mark.parametrize("days_waiting, state", [(0, "awaiting"), (30, "awaiting"), (31, "response_overdue")])
def test_state_of_a_request_the_vendor_has_not_answered(days_waiting, state):
    asked = (AS_OF - timedelta(days=days_waiting)).isoformat()
    q = QuestionnaireResult("V1", "High", "full", "no_response")
    row = one_row(q, entry={"requested": asked})
    assert row.state == state and row.detail == f"{_days(days_waiting)} since requested"


def test_a_required_vendor_nobody_has_asked_is_never_assessed():
    q = QuestionnaireResult("V1", "High", "full", "no_response")
    assert one_row(q).state == "never_assessed"


def test_a_tier_that_needs_no_questionnaire_is_not_required():
    row = one_row(QuestionnaireResult("V1", "Low", "none", "not_required"), tier="Low")
    assert (row.state, row.level) == ("not_required", "none")


def test_an_expired_response_shows_as_overdue_and_is_flagged():
    q = QuestionnaireResult("V1", "High", "full", "expired", AS_OF - timedelta(days=400), AS_OF - timedelta(days=35))
    row = one_row(q)
    assert row.state == "overdue" and row.detail == "35 days late"
    assert any("expired" in flag for flag in row.flags)


# ---- the flags ----------------------------------------------------------

@pytest.mark.parametrize(
    "status, severity, flagged",
    [("FAIL", "high", True), ("FAIL", "critical", True), ("FAIL", "medium", False),
     ("WARN", "high", False), ("PASS", "none", False)],
)
def test_only_a_high_severity_failure_triggers_an_early_reassessment(status, severity, flagged):
    row = one_row(scored(), findings=[failure(status=status, severity=severity)])
    assert any("High-severity technical failure" in flag for flag in row.flags) == flagged


def test_the_flag_names_the_rules_that_failed():
    row = one_row(scored(), findings=[failure("SPF-001"), failure("DMARC-001")])
    assert "DMARC-001, SPF-001" in row.flags[0]


def test_a_contradicted_questionnaire_claim_is_flagged():
    results = [QuestionResult("Q19", "Fraud", "Question?", "yes", 0.0, 3, mismatch=True)]
    row = one_row(scored(results=results))
    assert any("contradicted by evidence (Q19)" in flag for flag in row.flags)


@pytest.mark.parametrize("renews_in, flagged", [(-1, False), (0, True), (90, True), (91, False)])
def test_contracts_renewing_within_ninety_days_are_flagged(renews_in, flagged):
    row = one_row(scored(), renewal_in=renews_in)
    assert any("Contract renews" in flag for flag in row.flags) == flagged


def test_a_vendor_with_nothing_wrong_has_no_flags():
    assert one_row(scored()).flags == ()


# ---- ordering -----------------------------------------------------------

def test_the_most_urgent_vendors_come_first_and_ties_go_to_the_higher_tier():
    vendors = [vendor("V1", "Medium"), vendor("V2", "Critical"), vendor("V3", "Low"),
               vendor("V4", "High"), vendor("V5", "High"), vendor("V6", "High"), vendor("V7", "High")]
    questionnaires = {
        "V1": QuestionnaireResult("V1", "Medium", "short", "no_response"),      # awaiting
        "V2": scored("V2", "Critical", days_until_due=300),                      # current
        "V3": QuestionnaireResult("V3", "Low", "none", "not_required"),
        "V4": scored("V4", "High", days_until_due=-10),                          # overdue
        "V5": QuestionnaireResult("V5", "High", "full", "no_response"),          # response overdue
        "V6": scored("V6", "High", days_until_due=20),                           # due soon
        "V7": scored("V7", "High", days_until_due=-3),                           # overdue
    }
    responses = {"V1": {"requested": (AS_OF - timedelta(days=5)).isoformat()},
                 "V5": {"requested": (AS_OF - timedelta(days=90)).isoformat()}}
    renewals = {v["vendor_id"]: AS_OF + timedelta(days=1000) for v in vendors}
    rows = build_tracker(vendors, questionnaires, responses, [], renewals, AS_OF)
    assert [r.vendor_id for r in rows] == ["V5", "V4", "V7", "V6", "V1", "V2", "V3"]


# ---- the renewal dates --------------------------------------------------

def test_renewal_dates_are_read_from_the_inventory():
    renewals = load_renewals()
    assert len(renewals) == 15 and renewals["V01"] == date(2027, 3, 15)


# ---- the sample vendors -------------------------------------------------

def run(args=()):
    return main(list(args))


def test_default_run_reports_the_state_of_the_sample_vendors(capsys):
    assert run() == 0
    out = capsys.readouterr().out
    assert "Review status as of 2026-12-04" in out
    assert "Response overdue (80 days since requested)" in out
    assert "Review overdue (64 days late)" in out
    assert "Due soon (due in 47 days)" in out


def test_the_most_urgent_sample_vendor_is_the_one_that_never_replied(capsys):
    run()
    rows = [line for line in capsys.readouterr().out.splitlines() if line.startswith("V")]
    assert rows[0].startswith("V07") and "Response overdue" in rows[0]


def test_default_run_lists_who_needs_attention(capsys):
    run()
    out = capsys.readouterr().out
    attention = out.split("Needs attention:")[1]
    assert "V05 PropertyPilot" in attention and "contradicted by evidence (Q19)" in attention
    assert "V07 Keystone Title & Escrow" in attention and "DMARC-001" in attention
    assert "V02 Skybridge Workspace" not in attention


def test_sample_state_counts(capsys):
    run()
    rows = [line for line in capsys.readouterr().out.splitlines() if line.startswith("V")]
    labels = Counter(
        next(label for label in ("Response overdue", "Review overdue", "Due soon", "Current", "Not required") if label in row)
        for row in rows)
    assert labels == {"Response overdue": 1, "Review overdue": 2, "Due soon": 1, "Current": 8, "Not required": 3}


def test_moving_the_date_forward_makes_more_reviews_overdue(capsys):
    run(["--as-of", "2027-03-01"])
    out = capsys.readouterr().out
    assert "Review status as of 2027-03-01" in out
    for vendor_id in ("V06", "V03"):
        assert next(r for r in out.splitlines() if r.startswith(vendor_id)).count("Review overdue") == 1
    assert "Due soon (due in 11 days)" in out


def test_an_invalid_date_is_rejected_by_the_command_line():
    with pytest.raises(SystemExit) as error:
        run(["--as-of", "soon"])
    assert error.value.code == 2
