"""Vendor review tracker.

Answers the practical question: "Who do we need to chase, and who is due for a
review?" It applies the review schedule from the program policy to the
questionnaire dates, and raises flags for the trigger events the policy lists.

For each vendor it reports a state:

  response_overdue   we asked, and the vendor has not replied within 30 days
  overdue            a completed review is past its due date
  never_assessed     required, but never requested or completed
  due_soon           due within 60 days
  awaiting           asked recently, vendor still has time to reply
  current            valid, and not due soon
  not_required       this tier does not need a questionnaire

and any of these flags:

  - a high-severity technical failure (a policy trigger to reassess sooner)
  - a questionnaire claim that the evidence contradicts
  - questionnaire evidence that has expired
  - a contract that renews within 90 days

Run it from the repo root:

    python -m src.questionnaire.tracker
    python -m src.questionnaire.tracker --as-of 2027-03-01
"""

import argparse
import csv
import sys
from dataclasses import dataclass
from datetime import date
from pathlib import Path
from typing import Optional

from src.scoring.tiering import DEFAULT_CSV, TIER_ORDER, load_and_tier

from .policy import DUE_SOON_DAYS, RENEWAL_WARNING_DAYS, RESPONSE_WAIT_DAYS
from .scoring import LEVEL_LABEL, load_responses, score_all_questionnaires

# Lower number = needs attention sooner.
STATE_PRIORITY = {
    "response_overdue": 0, "overdue": 1, "never_assessed": 2, "due_soon": 3,
    "awaiting": 4, "current": 5, "not_required": 6,
}
STATE_LABEL = {
    "response_overdue": "Response overdue", "overdue": "Review overdue", "never_assessed": "Never assessed",
    "due_soon": "Due soon", "awaiting": "Awaiting response", "current": "Current", "not_required": "Not required",
}


def _days(n: int) -> str:
    """'1 day' or '5 days', so the report reads correctly."""
    return f"{n} day" if n == 1 else f"{n} days"


@dataclass(frozen=True)
class TrackerRow:
    vendor_id: str
    vendor_name: str
    tier: str
    level: str                    # full, short, or none
    last_review: Optional[date]
    next_due: Optional[date]
    state: str
    detail: str                   # for example "79 days waiting" or "due in 47 days"
    flags: tuple


def load_renewals(vendors_csv: Path = DEFAULT_CSV) -> dict:
    """Contract renewal date for each vendor."""
    with open(vendors_csv, newline="", encoding="utf-8") as f:
        return {row["vendor_id"]: date.fromisoformat(row["contract_renewal"]) for row in csv.DictReader(f)}


def build_tracker(vendors: list, questionnaires: dict, responses: dict, findings: list,
                  renewals: dict, as_of: date) -> list:
    """Work out the review state and flags for every vendor, most urgent first."""
    rows = []
    for v in vendors:
        vid = v["vendor_id"]
        q = questionnaires[vid]
        entry = responses.get(vid) or {}

        # State
        if q.status == "not_required":
            state, detail = "not_required", ""
        elif q.status == "no_response":
            if entry.get("requested"):
                waited = (as_of - date.fromisoformat(entry["requested"])).days
                state = "awaiting" if waited <= RESPONSE_WAIT_DAYS else "response_overdue"
                detail = f"{_days(waited)} since requested"
            else:
                state, detail = "never_assessed", "no request on record"
        else:
            days_left = (q.next_due - as_of).days
            if days_left < 0:
                state, detail = "overdue", f"{_days(-days_left)} late"
            elif days_left <= DUE_SOON_DAYS:
                state, detail = "due_soon", f"due in {_days(days_left)}"
            else:
                state, detail = "current", f"due in {_days(days_left)}"

        # Flags
        flags = []
        severe = sorted({f.rule_id for f in findings if f.vendor_id == vid
                         and f.status == "FAIL" and f.severity in ("high", "critical")})
        if severe:
            flags.append("High-severity technical failure (" + ", ".join(severe) + "): reassess sooner")
        if q.mismatches:
            flags.append("Questionnaire claim contradicted by evidence (" + ", ".join(q.mismatches) + ")")
        if q.status == "expired":
            flags.append("Questionnaire expired: counted as no response in the risk score")
        days_to_renewal = (renewals[vid] - as_of).days
        if 0 <= days_to_renewal <= RENEWAL_WARNING_DAYS:
            flags.append(f"Contract renews in {_days(days_to_renewal)}: reassess before renewing")

        rows.append(TrackerRow(vid, v["vendor_name"], v["tier"], q.level, q.submitted, q.next_due,
                               state, detail, tuple(flags)))

    rows.sort(key=lambda r: (STATE_PRIORITY[r.state], -TIER_ORDER.index(r.tier), r.vendor_id))
    return rows


def print_tracker(rows: list, as_of: date) -> None:
    print(f"Review status as of {as_of}\n")
    print(f"{'ID':<5}{'Vendor':<28}{'Tier':<10}{'Asked':<7}{'Last review':<13}{'Next due':<12}Status")
    print("-" * 106)
    for r in rows:
        last = str(r.last_review) if r.last_review else "-"
        due = str(r.next_due) if r.next_due else "-"
        status = STATE_LABEL[r.state] + (f" ({r.detail})" if r.detail else "")
        print(f"{r.vendor_id:<5}{r.vendor_name:<28}{r.tier:<10}{LEVEL_LABEL[r.level]:<7}{last:<13}{due:<12}{status}")

    flagged = [r for r in rows if r.flags]
    if flagged:
        print("\nNeeds attention:")
        for r in flagged:
            print(f"  {r.vendor_id} {r.vendor_name}")
            for flag in r.flags:
                print(f"      - {flag}")


def main(argv=None) -> int:
    parser = argparse.ArgumentParser(description="VendorLens review tracker.")
    parser.add_argument("--as-of", metavar="YYYY-MM-DD", type=date.fromisoformat,
                        help="report as of this date (default: the date the sample data was built)")
    args = parser.parse_args(argv)

    # Imported here so the tracker functions do not need the checks runner.
    from src.checks.dns_source import DEFAULT_SIMULATED_FILE, SimulatedDnsSource
    from src.checks.runner import run_vendor_checks

    file_date, responses = load_responses()
    as_of = args.as_of or file_date
    findings = run_vendor_checks(SimulatedDnsSource.from_file(DEFAULT_SIMULATED_FILE))
    questionnaires = score_all_questionnaires(findings, responses=responses, as_of=as_of)
    rows = build_tracker(load_and_tier(), questionnaires, responses, findings, load_renewals(), as_of)
    print("SIMULATED DATA: fictional vendors and invented dates.\n")
    print_tracker(rows, as_of)
    return 0


if __name__ == "__main__":
    sys.exit(main())
