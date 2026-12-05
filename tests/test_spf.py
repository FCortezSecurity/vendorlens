"""Tests for the SPF check. All DNS answers are simulated, so no network is used."""

import pytest

from src.checks.dns_source import DnsLookupError, SimulatedDnsSource
from src.checks.spf import check_spf, count_lookups, find_spf_records

D = "vendor.example"


def dns(records: dict) -> SimulatedDnsSource:
    return SimulatedDnsSource(records)


def spf_only(record: str) -> SimulatedDnsSource:
    """A source where the domain publishes just this one SPF record."""
    return dns({D: [record]})


def rule(findings, rule_id):
    """Pick one finding out of a list by its rule ID."""
    matches = [f for f in findings if f.rule_id == rule_id]
    assert len(matches) == 1, f"expected exactly one {rule_id}, got {len(matches)}"
    return matches[0]


class FlakyDns(SimulatedDnsSource):
    """A source that fails with a DNS error for chosen names."""

    def __init__(self, records, failing):
        super().__init__(records)
        self._failing = set(failing)

    def get_txt(self, name):
        if name.lower() in self._failing:
            raise DnsLookupError("simulated timeout")
        return super().get_txt(name)


# ---- finding the record -------------------------------------------------

def test_non_spf_txt_records_are_ignored():
    assert find_spf_records(["MS=ms123", "v=spf1 -all", "google-site-verification=x"]) == ["v=spf1 -all"]


def test_record_detection_ignores_case():
    assert find_spf_records(["V=SPF1 -all"]) == ["V=SPF1 -all"]


def test_a_record_that_only_starts_like_spf_is_not_spf():
    assert find_spf_records(["v=spf10 -all"]) == []


# ---- SPF-001 and SPF-002 ------------------------------------------------

def test_missing_record_is_a_high_severity_failure_and_nothing_else_is_tested():
    findings = check_spf(D, dns({}))
    assert len(findings) == 1
    assert (findings[0].rule_id, findings[0].status, findings[0].severity) == ("SPF-001", "FAIL", "high")


def test_two_records_fail_and_stop_further_checks():
    findings = check_spf(D, dns({D: ["v=spf1 -all", "v=spf1 ~all"]}))
    assert rule(findings, "SPF-002").status == "FAIL"
    assert [f.rule_id for f in findings] == ["SPF-001", "SPF-002"]


def test_dns_error_gives_error_status_not_a_false_failure():
    class AlwaysFails:
        def get_txt(self, name):
            raise DnsLookupError("simulated timeout")

    findings = check_spf(D, AlwaysFails())
    assert len(findings) == 1
    assert findings[0].status == "ERROR"


# ---- SPF-003: how the record ends --------------------------------------

@pytest.mark.parametrize(
    "ending, status, severity",
    [
        ("-all", "PASS", "none"),
        ("~all", "WARN", "low"),
        ("?all", "FAIL", "medium"),
        ("+all", "FAIL", "critical"),
        ("all", "FAIL", "critical"),      # a bare "all" means "+all"
    ],
)
def test_all_ending(ending, status, severity):
    f = rule(check_spf(D, spf_only(f"v=spf1 ip4:192.0.2.1 {ending}")), "SPF-003")
    assert (f.status, f.severity) == (status, severity)


def test_record_without_an_all_ending_fails():
    f = rule(check_spf(D, spf_only("v=spf1 ip4:192.0.2.1")), "SPF-003")
    assert (f.status, f.severity) == ("FAIL", "medium")


def test_redirect_uses_the_other_domains_ending():
    source = dns({D: ["v=spf1 redirect=_spf.other.example"],
                  "_spf.other.example": ["v=spf1 ip4:192.0.2.1 -all"]})
    assert rule(check_spf(D, source), "SPF-003").status == "PASS"


# ---- SPF-004: the 10 lookup limit --------------------------------------

def test_ten_lookups_is_allowed():
    record = "v=spf1 " + " ".join(["a"] * 10) + " -all"
    f = rule(check_spf(D, spf_only(record)), "SPF-004")
    assert f.status == "PASS"


def test_eleven_lookups_fails():
    record = "v=spf1 " + " ".join(["a"] * 11) + " -all"
    f = rule(check_spf(D, spf_only(record)), "SPF-004")
    assert (f.status, f.severity) == ("FAIL", "medium")


def test_ip_ranges_do_not_count_as_lookups():
    record = "v=spf1 " + " ".join(f"ip4:192.0.2.{i}" for i in range(1, 30)) + " -all"
    assert count_lookups(record, spf_only(record)).total == 0


def test_lookups_inside_includes_are_counted():
    source = dns({"a.example": ["v=spf1 a mx -all"]})
    # one for the include itself, plus "a" and "mx" inside it
    assert count_lookups("v=spf1 include:a.example -all", source).total == 3


def test_include_loop_terminates_and_is_reported_as_incomplete():
    source = dns({D: ["v=spf1 include:a.example -all"],
                  "a.example": ["v=spf1 include:b.example -all"],
                  "b.example": ["v=spf1 include:a.example -all"]})
    f = rule(check_spf(D, source), "SPF-004")
    assert f.status == "WARN"


def test_dns_failure_inside_an_include_is_incomplete_not_broken():
    source = FlakyDns({D: ["v=spf1 include:slow.example -all"]}, failing={"slow.example"})
    findings = check_spf(D, source)
    assert rule(findings, "SPF-004").status == "WARN"
    assert rule(findings, "SPF-006").status == "PASS"


# ---- SPF-005: ptr -------------------------------------------------------

def test_ptr_is_flagged():
    assert rule(check_spf(D, spf_only("v=spf1 ptr -all")), "SPF-005").status == "WARN"


def test_no_ptr_passes():
    assert rule(check_spf(D, spf_only("v=spf1 a -all")), "SPF-005").status == "PASS"


# ---- SPF-006: includes that point at nothing ---------------------------

def test_include_with_no_spf_record_fails():
    f = rule(check_spf(D, spf_only("v=spf1 include:gone.example -all")), "SPF-006")
    assert (f.status, f.severity) == ("FAIL", "medium")
    assert "gone.example" in f.detail


def test_include_pointing_at_two_records_fails():
    source = dns({D: ["v=spf1 include:dup.example -all"],
                  "dup.example": ["v=spf1 -all", "v=spf1 ~all"]})
    assert rule(check_spf(D, source), "SPF-006").status == "FAIL"


def test_valid_includes_pass():
    source = dns({D: ["v=spf1 include:ok.example -all"], "ok.example": ["v=spf1 ip4:192.0.2.1 -all"]})
    assert rule(check_spf(D, source), "SPF-006").status == "PASS"


def test_a_clean_record_passes_every_rule():
    source = dns({D: ["v=spf1 include:ok.example -all"], "ok.example": ["v=spf1 ip4:192.0.2.1 -all"]})
    findings = check_spf(D, source)
    assert [f.rule_id for f in findings] == [f"SPF-00{i}" for i in range(1, 7)]
    assert all(f.status == "PASS" for f in findings)
