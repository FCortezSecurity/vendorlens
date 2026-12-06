# Fix and Remeasure: Does the Program Work?

> The vendors, DNS records, answers, and fixes in this document are **simulated**. See [firm-profile.md](firm-profile.md).

## Why this exists

A risk program that only ranks vendors tells you where the problems are. It does not tell you whether the program *works*: if a vendor does what you ask, does the number come down, and by how much? This demo answers that with the worst vendor in the portfolio.

Keystone Title & Escrow handles closing funds, so a fraudulent wire through its domain is the most expensive failure the firm can have. Today it is rated **Critical (74.9)**. The scenario gives it five realistic fixes, in the order a real vendor would make them, and re-runs the whole program after each one.

## Running it

```
python -m src.remediation.scenario                     print the report
python -m src.remediation.scenario --out report.md     save it as Markdown
python -m src.remediation.scenario --json report.json  save the numbers
```

The dashboard has the same thing on its **Remediation** tab.

## The five fixes

| # | Fix | What really happens |
|---|---|---|
| 1 | Publish a DMARC record, monitoring only (`p=none`) | The normal first step, because it breaks nothing |
| 2 | Change SPF from `?all` to `-all` | Mail from unlisted servers now fails |
| 3 | Return the security questionnaire | 25 answers: mostly yes, four partial, one real gap |
| 4 | Provide an independent SOC 2 report | The inventory entry changes from unknown to yes |
| 5 | Enforce DMARC (`p=quarantine`) | After weeks of reports show that legitimate mail passes |

The questionnaire answers are invented. Keystone honestly answers "partial" to the DMARC question, because enforcement is not finished when it responds.

## The result

| Step | Score after | Change | Rating | Review |
|---|---|---|---|---|
| 0. Today | 74.9 | - | Critical | Response overdue |
| 1. DMARC, monitoring only | 70.4 | -4.5 | Critical | Response overdue |
| 2. SPF `-all` | 66.6 | -3.8 | High | Response overdue |
| 3. Questionnaire returned | 55.1 | -11.5 | High | Current |
| 4. SOC 2 report | 51.3 | -3.8 | High | Current |
| 5. DMARC enforced | 49.4 | -1.9 | Medium | Current |

**74.9 Critical becomes 49.4 Medium.**

## How to read it

- **Every fix lowers the score, and the biggest single step is the questionnaire (-11.5).** Not because the answers are perfect, but because "no response" counted as no evidence at all. Showing evidence is worth more than most technical fixes.
- **The floor is 48.0.** Inherent risk is 80.0 and controls can remove at most 40% of it. Keystone is now 1.4 points above the best it could ever do. The program has taken nearly everything it can.
- **The rating is borderline.** 49.4 is 0.6 below the High cut-off of 50. One weaker answer would bring it back to High. The report says so instead of presenting "Medium" as certain.
- **Inherent risk did not change.** Keystone still handles closing funds. Fixing its controls does not make it less important, so it stays in the Critical *tier* and keeps its yearly review. That is the difference between tier and rating, and it is deliberate.

## Two details that make the numbers trustworthy

### Time is held fixed

Every step is measured as of the same date, 2026-12-04. If the scenario moved the date forward with each fix, other vendors' questionnaires would expire along the way, and the numbers would mix the effect of Keystone's fixes with the effect of the calendar. The report also checks that **every other vendor's score is exactly the same before and after**, which proves the change came from Keystone's fixes alone.

### Steps are cumulative, and a second column shows each one alone

Step 3 includes steps 1 and 2. The **Alone** column in the report shows the score if only that step were applied to today's data. The two differ where fixes overlap: enforcing DMARC alone also publishes the record, so it looks worth more on its own (68.5) than it adds on top of step 1 (-1.9).

## What the demo teaches about the model

### A fix can create a new finding

Before step 1, the ranking said that publishing a DMARC record was worth **-6.4** points. The real change was **-4.5**. The reason: until a DMARC record exists, the rules about its policy cannot be tested. Once the record is published at `p=none`, a new finding appears (DMARC-003, "monitoring only") and costs points. The estimate in the ranking assumes the finding becomes a pass and nothing else changes. Real fixes have side effects, and the report shows them as `not tested -> WARN`.

### Honesty is cheaper than overclaiming

The questionnaire step has a tested variant in which Keystone answers "yes" to the DMARC question while the policy is still `p=none`. The evidence contradicts the claim, the answer earns nothing, and the score ends up *higher* than with the honest "partial" (half credit). A vendor loses more by overclaiming than by describing a rollout in progress.

### Old answers go stale

After step 5, one of the biggest remaining items is still "DMARC enforced" (-0.4), because the questionnaire says "partial" and the DNS now enforces. The answer was true on the day it was given. The model does not ask again until the next review. A real program might trigger a short re-check when the technical evidence changes. This is listed as a limit below.

## How it works

```
data/remediation_scenario.json   the fixes, in order (DNS, questionnaire, SOC 2)
src/remediation/scenario.py      applies them to a copy of the data and re-runs everything
```

A scenario is checked when it loads: a missing vendor, a duplicate step, a step that changes nothing, an unrecognized SOC 2 value or a questionnaire with no answers all stop the program with a message that names the problem. Each step is applied to a **copy** of the data in memory, so no file changes and the sample results are never altered. It re-runs the same code as the rest of VendorLens: the technical checks, the questionnaire scoring, the risk scoring and the review tracker.

## Limits

- **One scenario, one vendor.** The file format allows any vendor, but only Keystone's story is included.
- **The fixes and answers are invented.** The demo shows how the model responds to improvements, not how any real vendor behaves.
- **Questionnaire answers are not re-asked.** Technical fixes after the questionnaire do not update the vendor's earlier answers.
- **Driver estimates are first-order.** The ranking's "-6.4" is what one finding is worth if it simply becomes a pass. Side effects such as a new warning are only visible by re-running, which this demo does.
- **A real program tracks time.** Here the date is held fixed on purpose. Real fixes take weeks, and questionnaires expire in the meantime.
