"""The common result format that every technical check uses.

Each check (SPF and DMARC now, TLS and security headers later) reports what it
found as a list of Finding objects. Using one format means the scoring engine
in Phase 3 does not need to know which check produced a result.

A finding is one yes/no style test of one rule. A check that tests six rules
returns six findings, including the ones that passed. Keeping the passes is
deliberate: an auditor wants proof that a control was tested, not only the
list of failures.
"""

from dataclasses import asdict, dataclass, replace

# How bad each status is, used to pick the "worst" result for a vendor.
# ERROR means "we could not tell" (for example a DNS timeout). It ranks above
# WARN because an unknown result should not be mistaken for a clean one.
STATUS_RANK = {"PASS": 0, "WARN": 1, "ERROR": 2, "FAIL": 3}

SEVERITIES = ("none", "low", "medium", "high", "critical")


@dataclass(frozen=True)
class Finding:
    rule_id: str          # for example "DMARC-001"; stable so results can be tracked over time
    check: str            # "SPF" or "DMARC"
    domain: str           # the domain that was checked
    status: str           # PASS, WARN, FAIL, or ERROR
    severity: str         # none, low, medium, high, or critical
    title: str            # short name of the result
    detail: str           # what was found, in plain language
    recommendation: str = ""   # what the vendor should change
    vendor_id: str = ""        # filled in by the runner

    def __post_init__(self):
        if self.status not in STATUS_RANK:
            raise ValueError(f"status must be one of {sorted(STATUS_RANK)} (got {self.status!r})")
        if self.severity not in SEVERITIES:
            raise ValueError(f"severity must be one of {SEVERITIES} (got {self.severity!r})")

    def for_vendor(self, vendor_id: str) -> "Finding":
        """Return a copy of this finding tagged with a vendor ID."""
        return replace(self, vendor_id=vendor_id)

    def to_dict(self) -> dict:
        return asdict(self)


def worst_status(findings: list) -> str:
    """The most serious status in a list of findings, or "N/A" if the list is empty."""
    if not findings:
        return "N/A"
    return max((f.status for f in findings), key=STATUS_RANK.__getitem__)
