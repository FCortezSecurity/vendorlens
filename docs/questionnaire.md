# Security Questionnaire and Review Tracker

> The vendors, answers, and dates in this document are **simulated**. See [firm-profile.md](firm-profile.md).

## Why a questionnaire

The Phase 2 checks measure what can be seen from outside: email authentication. They say nothing about whether a vendor enforces MFA, tests its backups, or has an incident plan. The only way to learn that is to ask. The questionnaire is the vendor's own account of its controls, and it becomes the second source of evidence in the risk score (see [scoring-methodology.md](scoring-methodology.md)).

Two problems come with asking, and the design answers both:

1. **A vendor's answers are claims, not facts.** Where we can check a claim, we do, and evidence wins.
2. **Answers go stale.** A response from three years ago says little about today, so every response has a shelf life.

## The questions

25 questions in 7 sections, each with a weight of 1 to 3 (3 = most important). Total weight is 51. Nine questions are **core**: the ones that matter most, asked of every vendor that gets a questionnaire. The core questions carry 21 of the 51 points.

| Section | Questions | Weight | Core |
|---|---|---|---|
| Governance | Q01-Q03 | 4 | Q01, Q03 |
| Access control | Q04-Q07 | 10 | Q04 |
| Data protection | Q08-Q11 | 8 | Q08, Q09 |
| Security operations | Q12-Q15 | 9 | Q14, Q15 |
| Business continuity | Q16-Q18 | 6 | Q16 |
| Email and payment fraud | Q19-Q22 | 11 | Q19 |
| Vendor management | Q23-Q25 | 3 | none |

The email and payment fraud section is weighted heaviest on purpose. For a real estate firm, the costliest vendor failure is not a stolen database but a fraudulent wire during a closing.

Each question lives in [`data/questionnaire.csv`](../data/questionnaire.csv) with its weight, the answer that counts as good, whether "not applicable" is allowed, which technical checks can verify it, and a one-line reason it matters. The file is validated when loaded: duplicate IDs, a bad weight, an unknown level, or a blank title stop the program with a message that names the problem.

## Who answers what

| Tier | Questionnaire | Valid for |
|---|---|---|
| Critical | Full (25 questions) | 1 year |
| High | Full (25 questions) | 1 year |
| Medium | Short (9 core questions) | 2 years |
| Low | None | n/a |

This matches the review schedule in [program-overview.md](program-overview.md). Medium vendors still get the heaviest-hitting questions, just fewer of them.

## Scoring a response

| Answer | Credit |
|---|---|
| yes | 1.0 |
| partial | 0.5 |
| no | 0.0 |
| na (allowed) | question left out of the score |
| na (not allowed) | 0.0, and the note says so |
| missing or blank | 0.0 |

```
score = sum(weight x credit) / sum(weight of the questions that count)
gap   = 1 - score
```

Details that matter:

- **One question is reversed.** Q15 asks whether a security breach exposed customer data in the last three years. Here "no" is the good answer, so the credit is flipped.
- **Only some questions may be N/A.** The payment questions (Q05, Q20, Q21) do not apply to every vendor. Everything else must be answered. An N/A on a question that does not allow it counts as a "no", otherwise a vendor could skip any question it disliked.
- **Unrecognised answers are errors.** "maybe" stops the program instead of being guessed at. So does an answer to a question that does not exist.
- **Missing is not good news.** An unanswered question earns nothing.

## Evidence beats claims

Some questions can be checked against the Phase 2 findings. Q19 ("Is DMARC enforced on your email domains?") is tied to the DMARC checks. If a vendor answers **yes** and the matching findings show a **WARN or FAIL**, the answer earns 0 and the result is flagged as a mismatch.

Rules, all covered by tests:

- Only a `yes` is checked. A `partial` or an honest `no` is not contradicted.
- Only WARN and FAIL contradict a claim. An **ERROR** (the check could not run, for example a DNS timeout) is *not* a contradiction: failing to look is not the same as finding something wrong.
- Questions with no technical check are taken at the vendor's word, which is why the score is labelled "the vendor's account".

**Sample case.** PropertyPilot (V05) answered "yes" to Q19, but its DMARC policy is `p=none`, which only monitors. Its Q19 credit drops from 1.0 to 0.0, and the tracker lists it under "needs attention".

```
python -m src.questionnaire.scoring --explain V05
```

## Shelf life

| Situation | Status | Credit in the risk score |
|---|---|---|
| Not required for this tier | `not_required` | the source is left out |
| Requested, no submission | `no_response` | none (gap 1.0) |
| Submitted, still valid | `scored` | the score |
| Submitted, past its due date | `expired` | none (gap 1.0) |

A response is valid **through** its due date and expires the day after. An expired response is treated exactly like no response, even if every answer was perfect, because the controls it describes can no longer be relied on.

## The review tracker

```
python -m src.questionnaire.tracker
python -m src.questionnaire.tracker --as-of 2027-03-01
```

The tracker answers "who do we need to chase?". It gives each vendor one state, ordered by urgency:

| State | Meaning |
|---|---|
| Response overdue | We asked and the vendor has not replied within 30 days |
| Review overdue | A completed review (or an expired one) is past its due date |
| Never assessed | Required, but never requested |
| Due soon | Due within 60 days |
| Awaiting response | Asked within the last 30 days |
| Current | Valid and not due soon |
| Not required | This tier needs no questionnaire |

Ties go to the higher tier. It also raises **flags**, which are the trigger events from the program policy:

- a **FAIL** of high or critical severity in the technical checks (reassess sooner)
- a questionnaire claim contradicted by the evidence
- an expired questionnaire
- a contract that renews within 90 days (reassess before renewing)

### Sample result (as of 2026-12-04)

| State | Vendors |
|---|---|
| Response overdue | 1 (Keystone Title & Escrow, 80 days since requested) |
| Review overdue | 2 (LedgerWorks 64 days late, ClearLine Voice 14 days late) |
| Due soon | 1 (RentFlow Payments, due in 47 days) |
| Current | 8 |
| Not required | 3 (the Low-tier vendors) |

Moving the date to 2027-03-01 shows how fast things slide: overdue reviews rise from 2 to 4 and due-soon from 1 to 2.

The most urgent vendor in the tracker, Keystone, is also the top risk in the ranking. That is the point of having both views: the score says how exposed the firm is, and the tracker says what to do on Monday.

## Limits

- **Self-reported.** Most answers cannot be verified from outside. The score measures what vendors say, adjusted where evidence exists, and should not be read as proof.
- **One verifiable question.** Only Q19 is tied to a technical check today. More could be, for example an MFA claim against a login-page check, but each needs its own evidence source.
- **Overlap with the technical source.** Q19 and the DMARC findings measure the same thing, so a weak DMARC policy is counted twice. The effect is small: for PropertyPilot, fixing Q19 is worth 0.9 points of a 60.5 score, and Q19 is 3 of 51 questionnaire points. It is accepted and documented rather than hidden.
- **Dates come from a file.** The sample responses are fixed in `questionnaire_responses.json` so results are repeatable. A real program would collect responses through a portal or a GRC tool.
