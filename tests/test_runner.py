"""Tests for the runner and for the sample data it runs on."""

import csv
import json
from collections import Counter

import pytest

from src.checks.dns_source import DEFAULT_SIMULATED_FILE, SimulatedDnsSource
from src.checks.findings import Finding, worst_status
from src.checks.runner import main, run_vendor_checks
from src.scoring.tiering import DEFAULT_CSV


@pytest.fixture(scope="module")
def findings():
    """Results of running every check on the simulated vendor data."""
    return run_vendor_checks(SimulatedDnsSource.from_file(DEFAULT_SIMULATED_FILE))


def for_vendor(findings, vendor_id, check=None):
    return [f for f in findings if f.vendor_id == vendor_id and (check is None or f.check == check)]


# ---- the sample data is safe and complete ------------------------------

def test_every_vendor_has_a_domain_in_the_inventory():
    with open(DEFAULT_CSV, newline="", encoding="utf-8") as f:
        rows = list(csv.DictReader(f))
    assert len(rows) == 15
    assert all(row["domain"].strip() for row in rows)


def test_simulated_data_only_uses_reserved_example_domains():
    # .example can never resolve on the real internet, so the demo data cannot
    # be mistaken for, or point at, a real company.
    with open(DEFAULT_SIMULATED_FILE, encoding="utf-8") as f:
        names = [k for k in json.load(f) if not k.startswith("_comment")]
    assert names
    assert all(name.endswith(".example") for name in names)


def test_every_vendor_is_checked_for_spf_and_dmarc(findings):
    for vendor_id in [f"V{i:02d}" for i in range(1, 16)]:
        assert for_vendor(findings, vendor_id, "SPF")
        assert for_vendor(findings, vendor_id, "DMARC")


def test_every_finding_is_tagged_with_a_vendor(findings):
    assert all(f.vendor_id for f in findings)


# ---- the numbers quoted in the documentation ---------------------------

def test_overall_results_match_documentation(findings):
    counts = Counter(f.status for f in findings)
    assert len(findings) == 154
    assert (counts["PASS"], counts["WARN"], counts["FAIL"], counts["ERROR"]) == (139, 8, 7, 0)


def test_the_escrow_partner_fails_both_checks(findings):
    assert worst_status(for_vendor(findings, "V07", "SPF")) == "FAIL"
    assert worst_status(for_vendor(findings, "V07", "DMARC")) == "FAIL"


@pytest.mark.parametrize("vendor_id", ["V02", "V06", "V08", "V15"])
def test_well_configured_vendors_pass_everything(findings, vendor_id):
    assert all(f.status == "PASS" for f in for_vendor(findings, vendor_id))


def test_the_vendor_with_too_many_lookups_is_caught(findings):
    f = next(f for f in for_vendor(findings, "V09") if f.rule_id == "SPF-004")
    assert f.status == "FAIL"


def test_the_vendor_with_a_dangling_include_is_caught(findings):
    f = next(f for f in for_vendor(findings, "V14") if f.rule_id == "SPF-006")
    assert f.status == "FAIL"


# ---- the command line --------------------------------------------------

def test_default_run_prints_the_summary(capsys):
    assert main([]) == 0
    out = capsys.readouterr().out
    assert "SIMULATED DATA" in out
    assert "Keystone Title & Escrow" in out
    assert "Rules tested: 154" in out


def test_details_flag_lists_problems_but_not_passes(capsys):
    main(["--details"])
    out = capsys.readouterr().out
    assert "[FAIL] V07 DMARC-001" in out
    assert "[PASS]" not in out


def test_verbose_flag_includes_passes(capsys):
    main(["--verbose"])
    assert "[PASS]" in capsys.readouterr().out


def test_json_export_writes_every_finding(tmp_path):
    target = tmp_path / "findings.json"
    main(["--json", str(target)])
    data = json.loads(target.read_text(encoding="utf-8"))
    assert len(data) == 154
    assert {"rule_id", "status", "severity", "vendor_id", "domain"} <= set(data[0])


@pytest.mark.parametrize("bad", ["not a domain", "localhost", "a..com", "http://x.com", "-bad.com"])
def test_live_mode_rejects_invalid_domain_names_before_any_lookup(bad, capsys):
    # "--live=VALUE" hands the value over as-is, even when it starts with a dash.
    assert main([f"--live={bad}"]) == 2
    assert "Not a valid domain name" in capsys.readouterr().err


class FakeLive(SimulatedDnsSource):
    """Stands in for LiveDnsSource in the runner, with a fixed answer for "does it exist"."""

    exists = True

    def __init__(self):
        super().__init__({"_dmarc.real.example.com": ["v=DMARC1; p=reject; rua=mailto:r@real.example.com"],
                          "real.example.com": ["v=spf1 -all"]})

    def name_exists(self, name):
        return self.exists


def test_live_mode_reports_a_nonexistent_domain_instead_of_false_failures(monkeypatch, capsys):
    class Missing(FakeLive):
        exists = False

    monkeypatch.setattr("src.checks.runner.LiveDnsSource", Missing)
    assert main(["--live", "typo.example.com"]) == 1
    out = capsys.readouterr().out
    assert "does not exist in DNS" in out
    assert "[FAIL]" not in out          # no made-up "no SPF" findings


def test_live_mode_checks_a_domain_that_exists(monkeypatch, capsys):
    monkeypatch.setattr("src.checks.runner.LiveDnsSource", FakeLive)
    assert main(["--live", "real.example.com"]) == 0
    out = capsys.readouterr().out
    assert "[PASS] SPF-003" in out
    assert "[PASS] DMARC-003" in out
    assert "[FAIL]" not in out


# ---- the Finding object ------------------------------------------------

def test_finding_rejects_an_invalid_status():
    with pytest.raises(ValueError):
        Finding("X-1", "SPF", "a.example", "MAYBE", "low", "t", "d")


def test_finding_rejects_an_invalid_severity():
    with pytest.raises(ValueError):
        Finding("X-1", "SPF", "a.example", "FAIL", "enormous", "t", "d")


def test_worst_status_ranks_fail_above_error_above_warn():
    def make(status):
        return Finding("X-1", "SPF", "a.example", status, "none", "t", "d")

    assert worst_status([make("PASS"), make("WARN")]) == "WARN"
    assert worst_status([make("WARN"), make("ERROR")]) == "ERROR"
    assert worst_status([make("ERROR"), make("FAIL"), make("PASS")]) == "FAIL"
    assert worst_status([]) == "N/A"
