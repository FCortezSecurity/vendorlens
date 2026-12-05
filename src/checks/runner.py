"""Runs the technical checks and prints the results.

Usage (from the repo root):

    python -m src.checks.runner                   demo on the simulated vendor DNS data
    python -m src.checks.runner --details         also list every problem found
    python -m src.checks.runner --verbose         list every finding, including passes
    python -m src.checks.runner --json out.json   save all findings to a file
    python -m src.checks.runner --live DOMAIN     check a real domain with live DNS

--live sends ordinary public TXT lookups for the domain you name, the same
lookups any mail server makes. Use it only on domains you own or on large,
well-known public domains.
"""

import argparse
import csv
import json
import re
import sys
from collections import Counter
from pathlib import Path

from src.scoring.tiering import DEFAULT_CSV, TIER_ORDER, load_and_tier

from .dmarc import check_dmarc
from .dns_source import DEFAULT_SIMULATED_FILE, DnsLookupError, LiveDnsSource, SimulatedDnsSource
from .findings import STATUS_RANK, worst_status
from .spf import check_spf

# A plain domain name such as example.com. Rejects anything odd before it reaches DNS.
_DOMAIN = re.compile(r"^(?=.{1,253}$)([a-z0-9]([a-z0-9-]{0,61}[a-z0-9])?\.)+[a-z]{2,63}$")


def run_checks_for_domain(domain: str, dns, vendor_id: str = "") -> list:
    """Run every check against one domain."""
    findings = check_spf(domain, dns) + check_dmarc(domain, dns)
    return [f.for_vendor(vendor_id) for f in findings]


def run_vendor_checks(dns, vendors_csv: Path = DEFAULT_CSV) -> list:
    """Run every check against every vendor that has a domain in the inventory."""
    findings = []
    with open(vendors_csv, newline="", encoding="utf-8") as f:
        for row in csv.DictReader(f):
            domain = row.get("domain", "").strip()
            if domain:
                findings += run_checks_for_domain(domain, dns, row["vendor_id"])
    return findings


# ---------------------------------------------------------------- printing

def print_summary(findings: list) -> None:
    """One row per vendor: its tier and the worst SPF and DMARC result."""
    vendors = load_and_tier()
    vendors.sort(key=lambda v: (-TIER_ORDER.index(v["tier"]), -v["score"]))

    print(f"{'ID':<5}{'Vendor':<28}{'Tier':<10}{'SPF':<7}{'DMARC':<7}")
    print("-" * 57)
    for v in vendors:
        mine = [f for f in findings if f.vendor_id == v["vendor_id"]]
        spf = worst_status([f for f in mine if f.check == "SPF"])
        dmarc = worst_status([f for f in mine if f.check == "DMARC"])
        print(f"{v['vendor_id']:<5}{v['vendor_name']:<28}{v['tier']:<10}{spf:<7}{dmarc:<7}")

    counts = Counter(f.status for f in findings)
    print()
    print(f"Rules tested: {len(findings)}   "
          + "   ".join(f"{s}: {counts.get(s, 0)}" for s in ("PASS", "WARN", "FAIL", "ERROR")))


def print_findings(findings: list, show_passes: bool) -> None:
    """List findings, worst first. Passes are hidden unless asked for."""
    shown = [f for f in findings if show_passes or f.status != "PASS"]
    shown.sort(key=lambda f: (-STATUS_RANK[f.status], f.vendor_id, f.rule_id))
    for f in shown:
        who = f"{f.vendor_id} " if f.vendor_id else ""
        print(f"[{f.status}] {who}{f.rule_id} ({f.severity}) {f.domain}")
        print(f"       {f.title}")
        print(f"       {f.detail}")
        if f.recommendation and f.status != "PASS":
            print(f"       Fix: {f.recommendation}")
        print()


# ---------------------------------------------------------------- command line

def main(argv=None) -> int:
    parser = argparse.ArgumentParser(description="VendorLens technical checks (SPF and DMARC).")
    parser.add_argument("--details", action="store_true", help="list every problem found")
    parser.add_argument("--verbose", action="store_true", help="list every finding, including passes")
    parser.add_argument("--json", metavar="FILE", help="save all findings to a JSON file")
    parser.add_argument("--live", nargs="+", metavar="DOMAIN",
                        help="check real domains with live DNS instead of the simulated data")
    args = parser.parse_args(argv)
    exit_code = 0

    if args.live:
        domains = [d.strip().lower().rstrip(".") for d in args.live]
        bad = [d for d in domains if not _DOMAIN.match(d)]
        if bad:
            print(f"Not a valid domain name: {', '.join(bad)}", file=sys.stderr)
            return 2
        print("LIVE MODE: ordinary public DNS TXT lookups only.\n")
        dns = LiveDnsSource()
        findings = []
        skipped = []
        for domain in domains:
            # Make sure the domain exists first, so a typo or a DNS-blocking
            # network is not reported as "no SPF and no DMARC".
            try:
                exists = dns.name_exists(domain)
            except DnsLookupError as exc:
                print(f"{domain}: could not be checked ({exc}). Try again later.\n")
                skipped.append(domain)
                continue
            if not exists:
                print(f"{domain}: this domain does not exist in DNS, so nothing was checked. "
                      "Check the spelling. If it is a real domain, your network's DNS may be "
                      "blocking lookups.\n")
                skipped.append(domain)
                continue
            findings += run_checks_for_domain(domain, dns)
        print_findings(findings, show_passes=True)
        if skipped:
            exit_code = 1
    else:
        print("SIMULATED DATA: fictional vendors and invented DNS records.\n")
        dns = SimulatedDnsSource.from_file(DEFAULT_SIMULATED_FILE)
        findings = run_vendor_checks(dns)
        print_summary(findings)
        if args.details or args.verbose:
            print()
            print_findings(findings, show_passes=args.verbose)

    if args.json:
        with open(args.json, "w", encoding="utf-8") as f:
            json.dump([x.to_dict() for x in findings], f, indent=2)
        print(f"Saved {len(findings)} findings to {args.json}")
    return exit_code


if __name__ == "__main__":
    sys.exit(main())
