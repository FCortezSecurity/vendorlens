"""Tests for the DMARC check. All DNS answers are simulated, so no network is used."""

import pytest

from src.checks.dmarc import check_dmarc, find_dmarc_records, parse_tags
from src.checks.dns_source import DnsLookupError, SimulatedDnsSource

D = "vendor.example"


def dmarc_only(record: str) -> SimulatedDnsSource:
    """A source where the domain publishes just this one DMARC record."""
    return SimulatedDnsSource({f"_dmarc.{D}": [record]})


def rule(findings, rule_id):
    matches = [f for f in findings if f.rule_id == rule_id]
    assert len(matches) == 1, f"expected exactly one {rule_id}, got {len(matches)}"
    return matches[0]


def rule_ids(findings):
    return [f.rule_id for f in findings]


# ---- reading the record -------------------------------------------------

def test_parse_tags_handles_spaces_and_case():
    assert parse_tags("v=DMARC1;  P=Reject ; pct=100") == {"v": "DMARC1", "p": "Reject", "pct": "100"}


def test_parse_tags_first_duplicate_wins():
    assert parse_tags("v=DMARC1; p=none; p=reject")["p"] == "none"


def test_non_dmarc_txt_at_the_dmarc_name_is_ignored():
    assert find_dmarc_records(["something else", "v=DMARC1; p=none"]) == ["v=DMARC1; p=none"]


# ---- DMARC-001 and DMARC-002 -------------------------------------------

def test_missing_record_is_a_high_severity_failure_and_nothing_else_is_tested():
    findings = check_dmarc(D, SimulatedDnsSource({}))
    assert len(findings) == 1
    assert (findings[0].rule_id, findings[0].status, findings[0].severity) == ("DMARC-001", "FAIL", "high")


def test_two_records_fail_and_stop_further_checks():
    source = SimulatedDnsSource({f"_dmarc.{D}": ["v=DMARC1; p=none", "v=DMARC1; p=reject"]})
    findings = check_dmarc(D, source)
    assert rule(findings, "DMARC-002").status == "FAIL"
    assert rule_ids(findings) == ["DMARC-001", "DMARC-002"]


def test_dns_error_gives_error_status_not_a_false_failure():
    class AlwaysFails:
        def get_txt(self, name):
            raise DnsLookupError("simulated timeout")

    findings = check_dmarc(D, AlwaysFails())
    assert len(findings) == 1
    assert findings[0].status == "ERROR"


# ---- DMARC-003: the policy ---------------------------------------------

@pytest.mark.parametrize(
    "policy, status, severity",
    [
        ("reject", "PASS", "none"),
        ("quarantine", "PASS", "none"),
        ("none", "WARN", "medium"),
        ("banana", "FAIL", "medium"),
    ],
)
def test_policy_strength(policy, status, severity):
    f = rule(check_dmarc(D, dmarc_only(f"v=DMARC1; p={policy}; rua=mailto:r@vendor.example")), "DMARC-003")
    assert (f.status, f.severity) == (status, severity)


def test_missing_policy_tag_fails():
    f = rule(check_dmarc(D, dmarc_only("v=DMARC1; rua=mailto:r@vendor.example")), "DMARC-003")
    assert f.status == "FAIL"


def test_monitoring_only_policy_skips_rules_that_only_make_sense_when_enforcing():
    findings = check_dmarc(D, dmarc_only("v=DMARC1; p=none; rua=mailto:r@vendor.example"))
    assert rule_ids(findings) == ["DMARC-001", "DMARC-002", "DMARC-003", "DMARC-005"]


# ---- DMARC-004: pct -----------------------------------------------------

@pytest.mark.parametrize(
    "tag, status",
    [("pct=50", "WARN"), ("pct=100", "PASS"), ("", "PASS"), ("pct=abc", "WARN")],
)
def test_pct(tag, status):
    record = f"v=DMARC1; p=reject; {tag}; rua=mailto:r@vendor.example"
    assert rule(check_dmarc(D, dmarc_only(record)), "DMARC-004").status == status


# ---- DMARC-005: reporting ----------------------------------------------

def test_reporting_address_passes():
    assert rule(check_dmarc(D, dmarc_only("v=DMARC1; p=reject; rua=mailto:r@vendor.example")), "DMARC-005").status == "PASS"


def test_missing_reporting_address_warns():
    assert rule(check_dmarc(D, dmarc_only("v=DMARC1; p=reject")), "DMARC-005").status == "WARN"


def test_reporting_address_must_be_a_mailto():
    f = rule(check_dmarc(D, dmarc_only("v=DMARC1; p=reject; rua=https://vendor.example/report")), "DMARC-005")
    assert f.status == "WARN"


def test_several_reporting_addresses_are_accepted():
    record = "v=DMARC1; p=reject; rua=mailto:a@vendor.example,mailto:b@vendor.example"
    assert rule(check_dmarc(D, dmarc_only(record)), "DMARC-005").status == "PASS"


# ---- DMARC-006: subdomains ---------------------------------------------

@pytest.mark.parametrize(
    "p, sp, status",
    [
        ("reject", "none", "WARN"),
        ("reject", "quarantine", "WARN"),
        ("reject", "reject", "PASS"),
        ("quarantine", "reject", "PASS"),    # stricter subdomain policy is fine
        ("reject", None, "PASS"),            # no sp means subdomains inherit p
    ],
)
def test_subdomain_policy(p, sp, status):
    record = f"v=DMARC1; p={p}; rua=mailto:r@vendor.example" + (f"; sp={sp}" if sp else "")
    assert rule(check_dmarc(D, dmarc_only(record)), "DMARC-006").status == status


def test_a_clean_record_passes_every_rule():
    record = "v=DMARC1; p=reject; sp=reject; pct=100; rua=mailto:r@vendor.example"
    findings = check_dmarc(D, dmarc_only(record))
    assert rule_ids(findings) == [f"DMARC-00{i}" for i in range(1, 7)]
    assert all(f.status == "PASS" for f in findings)
