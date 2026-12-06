"""Fix-and-remeasure: what happens to a vendor's score when it fixes things?

Everything so far measured the vendors as they are. This module answers the
question that makes a risk program worth running: *if the vendor does what we
ask, does the number go down, and by how much?*

A scenario (data/remediation_scenario.json) lists a vendor's fixes in order:
changing DNS records, returning a questionnaire, providing a SOC 2 report.
Each fix is applied to a COPY of the data, in memory, and the whole pipeline is
run again: the technical checks, the questionnaire scoring, the risk scoring
and the review tracker. No file is changed.

Two things keep the comparison honest:

  - Time is held fixed. Every step is measured as of the same date, so only the
    fixes change the numbers, not other questionnaires expiring along the way.
  - Steps are CUMULATIVE. Step 3 includes steps 1 and 2. A separate "alone"
    column shows what each step would do by itself, so you can see where
    fixes interact.

Run it from the repo root:

    python -m src.remediation.scenario                    print the before/after report
    python -m src.remediation.scenario --out report.md    save it as Markdown
    python -m src.remediation.scenario --json report.json save the numbers
"""

import argparse
import json
import sys
from dataclasses import asdict, dataclass, field
from datetime import date
from pathlib import Path
from typing import Optional

from src.checks.dns_source import DEFAULT_SIMULATED_FILE, SimulatedDnsSource
from src.dashboard.data import Portfolio, find_score, find_tracker_row, load_portfolio, rating_counts, vendor_findings
from src.questionnaire.tracker import STATE_LABEL
from src.scoring.risk import MAX_CONTROL_REDUCTION, RATING_THRESHOLDS, assurance_gap

DEFAULT_SCENARIO = Path(__file__).resolve().parents[2] / "data" / "remediation_scenario.json"


# ---------------------------------------------------------------------------
# The scenario file
# ---------------------------------------------------------------------------

@dataclass(frozen=True)
class Step:
    id: str
    title: str
    description: str = ""
    dns: dict = field(default_factory=dict)          # DNS name -> list of TXT records
    questionnaire: Optional[dict] = None             # a full response entry for the vendor
    soc2: Optional[str] = None                       # a new has_soc2 value


@dataclass(frozen=True)
class Scenario:
    vendor_id: str
    steps: tuple


def load_scenario(path: Path = DEFAULT_SCENARIO) -> Scenario:
    """Read and check a scenario file. A mistake stops the program with a message that names it."""
    with open(path, encoding="utf-8") as f:
        doc = json.load(f)

    vendor_id = str(doc.get("vendor_id", "")).strip().upper()
    if not vendor_id:
        raise ValueError("scenario needs a vendor_id")
    raw_steps = doc.get("steps")
    if not raw_steps:
        raise ValueError("scenario needs at least one step")

    steps, seen = [], set()
    for number, raw in enumerate(raw_steps, start=1):
        step_id = str(raw.get("id", "")).strip()
        title = str(raw.get("title", "")).strip()
        if not step_id or not title:
            raise ValueError(f"step {number} needs an id and a title")
        if step_id in seen:
            raise ValueError(f"duplicate step id {step_id!r}")
        seen.add(step_id)

        dns = raw.get("dns") or {}
        for name, records in dns.items():
            if not isinstance(records, list) or not all(isinstance(r, str) for r in records):
                raise ValueError(f"step {step_id!r}: DNS records for {name!r} must be a list of text records")
        questionnaire = raw.get("questionnaire")
        if questionnaire is not None and not (questionnaire.get("submitted") and questionnaire.get("answers")):
            raise ValueError(f"step {step_id!r}: a questionnaire needs a submitted date and answers")
        soc2 = raw.get("soc2")
        if soc2 is not None:
            assurance_gap(soc2)                      # raises a clear error for an unrecognised value
        if not (dns or questionnaire or soc2):
            raise ValueError(f"step {step_id!r} changes nothing")
        steps.append(Step(step_id, title, raw.get("description", ""), dns, questionnaire, soc2))
    return Scenario(vendor_id, tuple(steps))


# ---------------------------------------------------------------------------
# Applying steps
# ---------------------------------------------------------------------------

@dataclass(frozen=True)
class State:
    """The three things a fix can change."""
    dns: dict
    responses: dict
    soc2: dict


def apply_step(state: State, vendor_id: str, step: Step) -> State:
    """Return a new State with one step applied. The old State is not changed."""
    dns = {**state.dns, **{name: list(records) for name, records in step.dns.items()}}
    responses = dict(state.responses)
    if step.questionnaire is not None:
        responses[vendor_id] = json.loads(json.dumps(step.questionnaire))      # a deep copy
    soc2 = dict(state.soc2)
    if step.soc2 is not None:
        soc2[vendor_id] = step.soc2
    return State(dns, responses, soc2)


def measure(state: State, as_of: date) -> Portfolio:
    """Run the whole pipeline on a State."""
    return load_portfolio(as_of, dns=SimulatedDnsSource(state.dns), responses=state.responses,
                          soc2_overrides=state.soc2)


# ---------------------------------------------------------------------------
# The report
# ---------------------------------------------------------------------------

@dataclass(frozen=True)
class FindingChange:
    rule_id: str
    title: str
    before: str
    after: str


@dataclass(frozen=True)
class StepResult:
    step: Step
    portfolio: Portfolio
    score: float
    rating: str
    change: float             # from the previous step
    total_change: float       # from the baseline
    alone_score: float        # this step applied to the baseline by itself
    review: str               # the vendor's review state after the step
    finding_changes: tuple


@dataclass(frozen=True)
class Report:
    vendor_id: str
    vendor_name: str
    as_of: date
    baseline: Portfolio
    steps: tuple
    inherent: float

    @property
    def final(self) -> Portfolio:
        return self.steps[-1].portfolio if self.steps else self.baseline

    @property
    def before_score(self) -> float:
        return find_score(self.baseline, self.vendor_id).residual_score

    @property
    def after_score(self) -> float:
        return find_score(self.final, self.vendor_id).residual_score

    @property
    def floor(self) -> float:
        return round(self.inherent * (1 - MAX_CONTROL_REDUCTION), 1)

    def other_vendors_unchanged(self) -> bool:
        """Did the fixes leave every OTHER vendor's score exactly as it was?"""
        def others(p):
            return {s.vendor_id: (s.residual_score, s.rating) for s in p.scores if s.vendor_id != self.vendor_id}
        return all(others(r.portfolio) == others(self.baseline) for r in self.steps)


def _finding_changes(before: Portfolio, after: Portfolio, vendor_id: str) -> tuple:
    """Findings whose status changed. A rule that was not tested before (for example, DMARC rules
    cannot be tested until a DMARC record exists) shows 'not tested' and only appears if it is a problem."""
    old = {f.rule_id: f for f in vendor_findings(before, vendor_id)}
    changes = []
    for f in vendor_findings(after, vendor_id):
        previous = old.get(f.rule_id)
        if previous is None:
            if f.status != "PASS":
                changes.append(FindingChange(f.rule_id, f.title, "not tested", f.status))
        elif previous.status != f.status:
            changes.append(FindingChange(f.rule_id, f.title, previous.status, f.status))
    return tuple(changes)


def cutoff_note(score: float, margin: float = 1.0) -> str:
    """A warning when a score sits just on one side of a rating cut-off, or '' when it does not."""
    for cutoff, rating in RATING_THRESHOLDS:
        if cutoff <= 0:
            continue
        if cutoff - margin <= score < cutoff:
            return (f"{score} is only {round(cutoff - score, 1)} below the {rating} cut-off ({cutoff:g}), "
                    f"so one weaker answer or finding would move the rating up.")
        if cutoff <= score < cutoff + margin:
            return (f"{score} is only {round(score - cutoff, 1)} above the {rating} cut-off ({cutoff:g}), "
                    f"so one fix would move the rating down.")
    return ""


def run_scenario(scenario: Scenario, as_of: Optional[date] = None) -> Report:
    """Apply every step in order and measure after each one."""
    base_state = State(SimulatedDnsSource.from_file(DEFAULT_SIMULATED_FILE).records(), None, {})
    baseline = load_portfolio(as_of)
    as_of = baseline.as_of
    base_state = State(base_state.dns, baseline.responses, {})
    vendor_id = scenario.vendor_id
    score = find_score(baseline, vendor_id)               # raises KeyError for an unknown vendor

    results, state, previous = [], base_state, baseline
    for step in scenario.steps:
        state = apply_step(state, vendor_id, step)
        now = measure(state, as_of)
        mine = find_score(now, vendor_id)
        alone = find_score(measure(apply_step(base_state, vendor_id, step), as_of), vendor_id)
        results.append(StepResult(
            step, now, mine.residual_score, mine.rating,
            round(mine.residual_score - find_score(previous, vendor_id).residual_score, 1),
            round(mine.residual_score - score.residual_score, 1),
            alone.residual_score,
            STATE_LABEL[find_tracker_row(now, vendor_id).state],
            _finding_changes(previous, now, vendor_id)))
        previous = now
    return Report(vendor_id, score.vendor_name, as_of, baseline, tuple(results), score.inherent_score)


# ---------------------------------------------------------------------------
# Printing
# ---------------------------------------------------------------------------

def _signed(x: float) -> str:
    return "-" if x == 0 else f"{x:+.1f}"


def to_markdown(report: Report) -> str:
    """The report as Markdown, for the repo or an email."""
    base = find_score(report.baseline, report.vendor_id)
    base_review = STATE_LABEL[find_tracker_row(report.baseline, report.vendor_id).state]
    lines = [
        f"# Remediation: {report.vendor_name} ({report.vendor_id})",
        f"*Simulated data. Everything is measured as of {report.as_of}, so only the fixes change the numbers.*",
        "",
        f"**{report.before_score} {base.rating} -> {report.after_score} {report.steps[-1].rating}** "
        f"after {len(report.steps)} fixes. Inherent risk stays at {report.inherent}.",
        "",
        "| Step | After this fix | Change | Rating | Alone | Review |",
        "|---|---|---|---|---|---|",
        f"| 0. Today | {report.before_score} | - | {base.rating} | - | {base_review} |",
    ]
    for n, r in enumerate(report.steps, start=1):
        lines.append(f"| {n}. {r.step.title} | {r.score} | {_signed(r.change)} | {r.rating} | "
                     f"{r.alone_score} | {r.review} |")
    lines += ["", "*Steps are cumulative. \"Alone\" is the score if only that step were applied to today's data, "
              "so steps that touch the same record (1 and 5) overlap.*",
              "", "**What each fix changed**", ""]
    for n, r in enumerate(report.steps, start=1):
        lines.append(f"{n}. {r.step.title}. {r.step.description}")
        for c in r.finding_changes:
            lines.append(f"   - {c.rule_id} {c.title}: {c.before} -> {c.after}")
    lines += ["", "**What did not change**", ""]
    lines.append(f"- Inherent risk is still {report.inherent}. A fix can earn control credit, but it cannot "
                 f"change what the vendor holds or how much the business depends on it.")
    lines.append(f"- The floor is {report.floor} (60% of inherent risk), so even perfect controls leave that much.")
    final = find_score(report.final, report.vendor_id)
    for d in final.drivers[:3]:
        lines.append(f"- Still open: {d.title} (-{d.reduction} points if fixed).")
    if not final.drivers:
        lines.append("- Nothing is left open.")
    note = cutoff_note(report.after_score)
    if note:
        lines.append(f"- Borderline: {note}")
    lines.append(f"- Other vendors' scores are {'unchanged' if report.other_vendors_unchanged() else 'CHANGED'}.")
    before, after = rating_counts(report.baseline.scores), rating_counts(report.final.scores)
    lines.append("- Portfolio ratings: " + ", ".join(f"{k} {before[k]}->{after[k]}" for k in before) + ".")
    return "\n".join(lines) + "\n"


def print_report(report: Report) -> None:
    base = find_score(report.baseline, report.vendor_id)
    print(f"Fix-and-remeasure: {report.vendor_name} ({report.vendor_id})")
    print(f"Everything is measured as of {report.as_of}, so only the fixes change the numbers.\n")
    print(f"{'Step':<48}{'Score':>7}{'Change':>8}  {'Rating':<10}{'Alone':>7}  Review")
    print("-" * 104)
    review = STATE_LABEL[find_tracker_row(report.baseline, report.vendor_id).state]
    print(f"{'0. Today':<48}{report.before_score:>7}{'-':>8}  {base.rating:<10}{'-':>7}  {review}")
    for n, r in enumerate(report.steps, start=1):
        print(f"{f'{n}. {r.step.title}':<48}{r.score:>7}{_signed(r.change):>8}  {r.rating:<10}{r.alone_score:>7}  {r.review}")
    print(f"\n{report.before_score} {base.rating} -> {report.after_score} {report.steps[-1].rating}.  "
          f"Floor (60% of inherent risk): {report.floor}.")

    print("\nWhat each fix changed:")
    for n, r in enumerate(report.steps, start=1):
        print(f"  {n}. {r.step.title}")
        for c in r.finding_changes:
            print(f"       {c.rule_id}  {c.before} -> {c.after}   {c.title}")
    final = find_score(report.final, report.vendor_id)
    print("\nStill open after all fixes:")
    for d in final.drivers[:3]:
        print(f"  -{d.reduction:<5} {d.title}")
    if not final.drivers:
        print("  nothing")
    note = cutoff_note(report.after_score)
    if note:
        print(f"\nBorderline: {note}")
    print(f"\nOther vendors' scores: {'unchanged' if report.other_vendors_unchanged() else 'CHANGED'}")
    before, after = rating_counts(report.baseline.scores), rating_counts(report.final.scores)
    print("Portfolio ratings:     " + "   ".join(f"{k} {before[k]} -> {after[k]}" for k in before))


def main(argv=None) -> int:
    parser = argparse.ArgumentParser(description="VendorLens fix-and-remeasure scenario.")
    parser.add_argument("--scenario", metavar="FILE", default=str(DEFAULT_SCENARIO), help="scenario file to use")
    parser.add_argument("--as-of", metavar="YYYY-MM-DD", type=date.fromisoformat,
                        help="measure as of this date (default: the date the sample data was built)")
    parser.add_argument("--out", metavar="FILE", help="save the report as Markdown")
    parser.add_argument("--json", metavar="FILE", help="save the numbers as JSON")
    args = parser.parse_args(argv)

    try:
        report = run_scenario(load_scenario(Path(args.scenario)), args.as_of)
    except (ValueError, KeyError, OSError) as error:
        print(f"Cannot run the scenario: {error}", file=sys.stderr)
        return 2

    if args.out:
        Path(args.out).write_text(to_markdown(report), encoding="utf-8")
        print(f"Saved {args.out}")
    if args.json:
        rows = [{"step": r.step.id, "title": r.step.title, "score": r.score, "rating": r.rating,
                 "change": r.change, "alone": r.alone_score, "review": r.review} for r in report.steps]
        Path(args.json).write_text(json.dumps(
            {"vendor_id": report.vendor_id, "as_of": str(report.as_of), "before": report.before_score,
             "after": report.after_score, "steps": rows}, indent=2) + "\n", encoding="utf-8")
        print(f"Saved {args.json}")
    if not (args.out or args.json):
        print("SIMULATED DATA: fictional vendors and invented fixes.\n")
        print_report(report)
    return 0


if __name__ == "__main__":
    sys.exit(main())
