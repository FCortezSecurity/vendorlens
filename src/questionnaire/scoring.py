"""Questionnaire scoring.

Each vendor answers a set of questions (data/questionnaire.csv). This module
turns the answers into one score from 0 to 1 and a "gap" (1 minus the score)
that the risk model in src/scoring/risk.py uses as its third evidence source.

The rubric:
  yes = full credit, partial = half credit, no = no credit.
  Each question has a weight (1 to 3) for how much the control matters.
  score = sum(weight x credit) / sum(weight), over the questions that apply.

Rules that stop the questionnaire from being gamed or misread:
  - Evidence beats claims. If a vendor claims a control that the Phase 2
    technical findings contradict, the claim earns no credit and is flagged.
    A check that could not run (ERROR) is not a contradiction.
  - "Not applicable" is only accepted on questions that allow it. Anywhere
    else it counts as "no", so a vendor cannot skip a hard question.
  - An unanswered question counts as "no".
  - Answers have a shelf life. A response older than the vendor's review
    interval is treated as no response at all.
  - Some questions are worded so that "no" is the good answer (Q15, "has a
    breach exposed customer data?"). The rubric handles that.
  - A typo in an answer is an error, not a silent guess.

Run it from the repo root:

    python -m src.questionnaire.scoring                 results for every vendor
    python -m src.questionnaire.scoring --explain V05   question-by-question detail
"""

import argparse
import csv
import json
import sys
from dataclasses import dataclass
from datetime import date, timedelta
from pathlib import Path
from typing import Optional

from src.scoring.tiering import DEFAULT_CSV, load_and_tier

from .policy import required_level, review_interval_days

DATA_DIR = Path(__file__).resolve().parents[2] / "data"
DEFAULT_QUESTIONS = DATA_DIR / "questionnaire.csv"
DEFAULT_RESPONSES = DATA_DIR / "questionnaire_responses.json"

ANSWERS = ("yes", "partial", "no", "na")
CREDIT = {"yes": 1.0, "partial": 0.5, "no": 0.0}
CREDIT_WHEN_NO_IS_GOOD = {"yes": 0.0, "partial": 0.5, "no": 1.0}


# ---------------------------------------------------------------------------
# The questions
# ---------------------------------------------------------------------------

@dataclass(frozen=True)
class Question:
    id: str
    section: str
    level: str            # "core" (asked of everyone) or "full" (asked of high-impact vendors)
    weight: int           # 1 to 3
    good_answer: str      # "yes" for most questions, "no" for Q15
    na_allowed: bool      # may a vendor answer "not applicable"?
    verify_with: tuple    # Phase 2 rule IDs that can confirm or contradict a "yes"
    title: str            # a few words, for tables and reports
    text: str
    why: str


def _yes_no(value: str, column: str) -> bool:
    value = value.strip().lower()
    if value not in ("yes", "no"):
        raise ValueError(f"{column} must be yes or no (got {value!r})")
    return value == "yes"


def load_questions(path: Path = DEFAULT_QUESTIONS) -> list:
    """Read and check the question list."""
    questions = []
    seen = set()
    with open(path, newline="", encoding="utf-8") as f:
        for row in csv.DictReader(f):
            q = Question(
                id=row["question_id"].strip(),
                section=row["section"].strip(),
                level=row["level"].strip().lower(),
                weight=int(row["weight"]),
                good_answer=row["good_answer"].strip().lower(),
                na_allowed=_yes_no(row["na_allowed"], "na_allowed"),
                verify_with=tuple(r.strip() for r in row["verify_with"].split(";") if r.strip()),
                title=row["short_title"].strip(),
                text=row["question"].strip(),
                why=row["why_it_matters"].strip(),
            )
            if q.id in seen:
                raise ValueError(f"Duplicate question ID {q.id}")
            if q.level not in ("core", "full"):
                raise ValueError(f"{q.id}: level must be core or full (got {q.level!r})")
            if q.weight not in (1, 2, 3):
                raise ValueError(f"{q.id}: weight must be 1, 2, or 3 (got {q.weight})")
            if q.good_answer not in ("yes", "no"):
                raise ValueError(f"{q.id}: good_answer must be yes or no (got {q.good_answer!r})")
            if not q.title:
                raise ValueError(f"{q.id}: short_title must not be empty")
            seen.add(q.id)
            questions.append(q)
    return questions


def questions_for(level: str, questions: list) -> list:
    """The questions a vendor must answer at this level ("full", "short", or "none")."""
    if level == "full":
        return list(questions)
    if level == "short":
        return [q for q in questions if q.level == "core"]
    return []


def load_responses(path: Path = DEFAULT_RESPONSES) -> tuple:
    """Read the response file. Returns (the date the data was built, responses by vendor ID)."""
    with open(path, encoding="utf-8") as f:
        doc = json.load(f)
    return date.fromisoformat(doc["_as_of"]), doc["vendors"]


# ---------------------------------------------------------------------------
# Results
# ---------------------------------------------------------------------------

@dataclass(frozen=True)
class QuestionResult:
    question_id: str
    section: str
    text: str
    answer: str                # yes, partial, no, na, or unanswered
    credit: Optional[float]    # 0 to 1, or None when the question is excluded
    weight: int
    mismatch: bool = False     # True when evidence contradicted the vendor's claim
    note: str = ""
    title: str = ""            # the question's short title


@dataclass(frozen=True)
class QuestionnaireResult:
    vendor_id: str
    tier: str
    level: str                 # full, short, or none
    status: str                # scored, no_response, expired, or not_required
    submitted: Optional[date] = None
    next_due: Optional[date] = None
    results: tuple = ()

    def _counted(self) -> list:
        return [r for r in self.results if r.credit is not None]

    @property
    def score(self) -> Optional[float]:
        """Weighted credit from 0 to 1, or None if the vendor was not scored."""
        counted = self._counted()
        total = sum(r.weight for r in counted)
        if self.status != "scored" or total == 0:
            return None
        return sum(r.weight * r.credit for r in counted) / total

    @property
    def gap(self) -> Optional[float]:
        """How much of the control evidence is missing: 0.0 is perfect, 1.0 is none.

        None means a questionnaire is not required for this vendor, so the
        source does not apply. A required questionnaire that is missing or
        expired is a gap of 1.0: no evidence, no credit.
        """
        if self.status == "not_required":
            return None
        score = self.score
        return 1.0 if score is None else 1.0 - score

    @property
    def mismatches(self) -> tuple:
        return tuple(r.question_id for r in self.results if r.mismatch)

    def gap_if_fixed(self, *question_ids: str) -> Optional[float]:
        """The gap this vendor would have if the named questions earned full credit."""
        counted = self._counted()
        total = sum(r.weight for r in counted)
        if self.status != "scored" or total == 0:
            return self.gap
        earned = sum(r.weight * r.credit for r in counted)
        for r in counted:
            if r.question_id in question_ids:
                earned += r.weight * (1.0 - r.credit)
        return 1.0 - earned / total


def _score_question(q: Question, raw, findings: list) -> QuestionResult:
    """Score one answer."""
    def result(answer, credit, note="", mismatch=False):
        return QuestionResult(q.id, q.section, q.text, answer, credit, q.weight, mismatch, note, q.title)

    answer = "unanswered" if raw is None or str(raw).strip() == "" else str(raw).strip().lower()
    if answer != "unanswered" and answer not in ANSWERS:
        raise ValueError(f"{q.id}: answer must be one of {list(ANSWERS)} (got {raw!r})")

    if answer == "unanswered":
        return result("unanswered", 0.0, "Not answered: counted as no")
    if answer == "na":
        if q.na_allowed:
            return result("na", None, "Not applicable: left out of the score")
        return result("na", 0.0, "N/A is not allowed for this question: counted as no")

    credit = (CREDIT_WHEN_NO_IS_GOOD if q.good_answer == "no" else CREDIT)[answer]

    # Evidence beats claims. A full-credit claim that the technical findings
    # contradict earns nothing, and is flagged for follow-up. Only a WARN or a
    # FAIL contradicts a claim: a check that could not run (ERROR) proves nothing.
    if q.verify_with and credit == 1.0:
        contradicted = [f for f in findings
                        if f.rule_id in q.verify_with and f.status in ("WARN", "FAIL")]
        if contradicted:
            titles = "; ".join(sorted({f.title for f in contradicted}))
            return result(answer, 0.0, f"Claimed yes, but the evidence shows: {titles}", mismatch=True)
    return result(answer, credit)


def score_response(vendor_id: str, tier: str, entry: Optional[dict], findings: list,
                   questions: list, as_of: date) -> QuestionnaireResult:
    """Score one vendor's questionnaire as of a given date."""
    level = required_level(tier)
    if level == "none":
        return QuestionnaireResult(vendor_id, tier, level, "not_required")

    entry = entry or {}
    if not entry.get("submitted"):
        return QuestionnaireResult(vendor_id, tier, level, "no_response")

    submitted = date.fromisoformat(entry["submitted"])
    next_due = submitted + timedelta(days=review_interval_days(tier))
    if as_of > next_due:
        # Evidence has a shelf life. Old answers are not treated as current ones.
        return QuestionnaireResult(vendor_id, tier, level, "expired", submitted, next_due)

    answers = entry.get("answers", {})
    unknown = sorted(set(answers) - {q.id for q in questions})
    if unknown:
        raise ValueError(f"{vendor_id}: answers for unknown questions {unknown}")

    results = tuple(_score_question(q, answers.get(q.id), findings) for q in questions_for(level, questions))
    return QuestionnaireResult(vendor_id, tier, level, "scored", submitted, next_due, results)


def score_all_questionnaires(findings: list, vendors_csv: Path = DEFAULT_CSV, responses: dict = None,
                             questions: list = None, as_of: date = None) -> dict:
    """Score every vendor. Returns {vendor_id: QuestionnaireResult}."""
    questions = questions if questions is not None else load_questions()
    if responses is None:
        file_date, responses = load_responses()
        as_of = as_of or file_date
    as_of = as_of or date.today()

    scored = {}
    for vendor in load_and_tier(vendors_csv):
        mine = [f for f in findings if f.vendor_id == vendor["vendor_id"]]
        scored[vendor["vendor_id"]] = score_response(
            vendor["vendor_id"], vendor["tier"], responses.get(vendor["vendor_id"]), mine, questions, as_of)
    return scored


# ---------------------------------------------------------------------------
# Printing and command line
# ---------------------------------------------------------------------------

STATUS_LABEL = {"scored": "Scored", "no_response": "No response", "expired": "Expired", "not_required": "Not required"}
LEVEL_LABEL = {"full": "Full", "short": "Short", "none": "-"}


def print_results(results: dict, vendors: list) -> None:
    print(f"{'ID':<5}{'Vendor':<28}{'Tier':<10}{'Asked':<7}{'Status':<14}{'Score':>6}  Notes")
    print("-" * 92)
    for v in vendors:
        r = results[v["vendor_id"]]
        score = f"{r.score:.0%}" if r.score is not None else "-"
        notes = []
        if r.mismatches:
            notes.append("claim contradicted by evidence: " + ", ".join(r.mismatches))
        if r.status == "expired":
            notes.append(f"expired {r.next_due}")
        print(f"{r.vendor_id:<5}{v['vendor_name']:<28}{r.tier:<10}{LEVEL_LABEL[r.level]:<7}"
              f"{STATUS_LABEL[r.status]:<14}{score:>6}  {'; '.join(notes)}")


def print_explanation(r: QuestionnaireResult, vendor_name: str) -> None:
    print(f"{r.vendor_id}  {vendor_name}  ({r.tier} tier, {LEVEL_LABEL[r.level].lower()} questionnaire)")
    if r.status != "scored":
        reasons = {
            "not_required": "No questionnaire is required for this tier.",
            "no_response": "No response received. No evidence, so no credit (gap 1.00).",
            "expired": f"The response expired on {r.next_due}. Expired answers are not counted (gap 1.00).",
        }
        print("\n" + reasons[r.status])
        return
    print(f"\nSubmitted {r.submitted}, valid until {r.next_due}")
    print(f"Score {r.score:.1%}  (gap {r.gap:.2f})\n")
    imperfect = [q for q in r.results if q.credit != 1.0]
    for q in imperfect:
        credit = "excluded" if q.credit is None else f"{q.credit:.1f}"
        print(f"  {q.question_id}  w{q.weight}  {q.answer:<11}credit {credit:<9}{q.title}")
        if q.note:
            print(f"        -> {q.note}")
    print(f"\n{len(r.results) - len(imperfect)} of {len(r.results)} questions earned full credit.")


def main(argv=None) -> int:
    parser = argparse.ArgumentParser(description="VendorLens questionnaire scoring.")
    parser.add_argument("--explain", metavar="ID", help="show question-by-question detail for one vendor")
    parser.add_argument("--as-of", metavar="YYYY-MM-DD", type=date.fromisoformat,
                        help="score as of this date (default: the date the sample data was built)")
    args = parser.parse_args(argv)

    # Imported here so the scoring functions do not need the checks runner.
    from src.checks.dns_source import DEFAULT_SIMULATED_FILE, SimulatedDnsSource
    from src.checks.runner import run_vendor_checks

    findings = run_vendor_checks(SimulatedDnsSource.from_file(DEFAULT_SIMULATED_FILE))
    results = score_all_questionnaires(findings, as_of=args.as_of)
    vendors = load_and_tier()
    vendors.sort(key=lambda v: (-v["score"], v["vendor_id"]))

    if args.explain:
        wanted = args.explain.strip().upper()
        vendor = next((v for v in vendors if v["vendor_id"] == wanted), None)
        if vendor is None:
            print(f"No vendor with ID {args.explain!r}.", file=sys.stderr)
            return 2
        print_explanation(results[wanted], vendor["vendor_name"])
    else:
        print("SIMULATED DATA: fictional vendors and invented answers.\n")
        print_results(results, vendors)
    return 0


if __name__ == "__main__":
    sys.exit(main())
