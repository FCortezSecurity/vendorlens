"""One-page executive summary of the vendor risk results.

Written for a manager who has two minutes: how many vendors need attention,
which one needs action now, what to do about it, and what is overdue. Every
number comes from the same code as the rest of VendorLens, so the summary can
never disagree with the dashboard or the command-line tools.

Run it from the repo root:

    python -m src.reporting.summary                    print the summary
    python -m src.reporting.summary --out summary.md   save it as a Markdown file
    python -m src.reporting.summary --as-of 2027-03-01 use a different date
"""

import argparse
import sys
from datetime import date

from src.dashboard.data import FIRM_NAME, Portfolio, fix_options, load_portfolio, rating_counts, simulate_fixes
from src.questionnaire.policy import RENEWAL_WARNING_DAYS

# A vendor whose biggest available fix is worth less than this many points has
# nothing meaningful left to fix; what keeps it high is what it holds.
MINOR_FIX_POINTS = 1.0

# How many fixes to name for each vendor.
FIXES_SHOWN = 3


def _plural(n: int, singular: str, plural: str = None) -> str:
    return f"{n} {singular if n == 1 else (plural or singular + 's')}"


def _fix_text(option) -> str:
    prefix = "up to " if option.best_case else ""
    return f"{option.label} ({prefix}-{option.reduction} points)"


def _act_now(portfolio: Portfolio, score) -> list:
    """The block of lines for one Critical vendor."""
    options = fix_options(score)
    review = next(r for r in portfolio.tracker if r.vendor_id == score.vendor_id)
    lines = [f"**{score.vendor_name}** ({score.vendor_id}): residual risk {score.residual_score}, rated {score.rating}."]
    if options:
        lines.append("  - Biggest fixes: " + "; ".join(_fix_text(o) for o in options[:FIXES_SHOWN]) + ".")
        everything = simulate_fixes(portfolio, score.vendor_id, [o.key for o in options])
        lines.append(f"  - If everything open were fixed, the score would fall to {everything.after} "
                     f"({everything.rating_after}).")
    if review.state in ("response_overdue", "overdue", "never_assessed"):
        lines.append(f"  - Review status: {review.detail} ({review.state.replace('_', ' ')}).")
    return lines


def build_summary(portfolio: Portfolio) -> str:
    """The executive summary as Markdown."""
    scores = portfolio.scores
    counts = rating_counts(scores)
    critical = [s for s in scores if s.rating == "Critical"]
    high = [s for s in scores if s.rating == "High"]
    out = []

    out.append("# Third-Party Risk: Executive Summary")
    out.append(f"{FIRM_NAME} | as of {portfolio.as_of} | *simulated data: fictional vendors and invented results*")

    # 1. Bottom line
    out.append("\n## Bottom line")
    split = ", ".join(f"{n} {r}" for r, n in counts.items())
    out.append(f"{len(scores)} vendors were assessed: {split}.")
    if critical:
        names = " and ".join(s.vendor_name for s in critical)
        out.append(f"**{_plural(len(critical), 'vendor needs', 'vendors need')} action now: {names}.**")
    else:
        out.append("No vendor is rated Critical.")

    # 2. Act now
    if critical:
        out.append("\n## Act now")
        for s in critical:
            out.extend(_act_now(portfolio, s))

    # 3. High-rated vendors
    if high:
        out.append("\n## Rated High")
        for s in high:
            options = fix_options(s)
            biggest = options[0] if options else None
            if biggest is None or biggest.reduction < MINOR_FIX_POINTS:
                out.append(f"- **{s.vendor_name}** ({s.residual_score}): little to fix. The rating comes from "
                           f"what the vendor holds, so plan for it: backups, an exit plan and monitoring.")
            else:
                out.append(f"- **{s.vendor_name}** ({s.residual_score}): biggest fix is {_fix_text(biggest)}.")

    # 4. Reviews and follow-up
    by_state = {}
    for row in portfolio.tracker:
        by_state.setdefault(row.state, []).append(row)
    chase = by_state.get("response_overdue", []) + by_state.get("never_assessed", [])
    overdue = by_state.get("overdue", [])
    due_soon = by_state.get("due_soon", [])
    claims = [(r.vendor_name, portfolio.questionnaires[r.vendor_id].mismatches)
              for r in portfolio.tracker if portfolio.questionnaires[r.vendor_id].mismatches]
    renewing = sorted(((portfolio.renewals[v] - portfolio.as_of).days, portfolio.vendors[v]["vendor_name"])
                      for v in portfolio.vendors
                      if 0 <= (portfolio.renewals[v] - portfolio.as_of).days <= RENEWAL_WARNING_DAYS)

    out.append("\n## Follow-up")
    if not (chase or overdue or due_soon or claims or renewing):
        out.append("Nothing is overdue.")
    for row in chase:
        out.append(f"- Chase {row.vendor_name}: questionnaire not returned ({row.detail}).")
    for row in overdue:
        out.append(f"- {row.vendor_name}: review overdue ({row.detail}).")
    for row in due_soon:
        out.append(f"- {row.vendor_name}: review due soon ({row.detail}).")
    for name, questions in claims:
        out.append(f"- {name}: questionnaire claim contradicted by evidence ({', '.join(questions)}).")
    for days, name in renewing:
        out.append(f"- {name}: contract renews in {_plural(days, 'day')}. Reassess before renewing.")

    # 5. Decisions
    out.append("\n## Decisions for the executive sponsor")
    if critical:
        out.append("- Set a deadline for the Critical vendor(s) above to fix the listed items, "
                   "and agree what happens if the deadline is missed.")
    if chase or overdue:
        out.append("- Decide whether vendors that have not returned a questionnaire, or whose answers have "
                   "expired, may keep access while the review is open.")
    out.append("- Accept, in writing, the exposure that remains for vendors that cannot be improved further.")

    # 6. How to read this
    out.append("\n## How to read these numbers")
    out.append("- Residual risk is what a vendor could cost the firm after crediting the controls it has shown. "
               "Scores rank vendors against each other. They are not probabilities or dollar amounts.")
    out.append("- Technical results are observed by us. Questionnaire answers are the vendor's own account, "
               "checked against evidence where possible. A missing or expired questionnaire earns no credit.")
    out.append("- \"Up to\" means the improvement assumes a perfect outcome, such as a flawless questionnaire.")
    return "\n".join(out) + "\n"


def main(argv=None) -> int:
    parser = argparse.ArgumentParser(description="VendorLens executive summary.")
    parser.add_argument("--as-of", metavar="YYYY-MM-DD", type=date.fromisoformat,
                        help="report as of this date (default: the date the sample data was built)")
    parser.add_argument("--out", metavar="FILE", help="save the summary as a Markdown file instead of printing it")
    args = parser.parse_args(argv)

    text = build_summary(load_portfolio(args.as_of))
    if args.out:
        with open(args.out, "w", encoding="utf-8") as f:
            f.write(text)
        print(f"Saved {args.out}")
    else:
        print(text)
    return 0


if __name__ == "__main__":
    sys.exit(main())
