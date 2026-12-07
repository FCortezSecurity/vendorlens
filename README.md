# VendorLens

[![CI](https://github.com/FCortezSecurity/vendorlens/actions/workflows/ci.yml/badge.svg)](https://github.com/FCortezSecurity/vendorlens/actions/workflows/ci.yml)
![Python](https://img.shields.io/badge/python-3.12%20%7C%203.13%20%7C%203.14-blue)
![Tests](https://img.shields.io/badge/tests-411%20passing-brightgreen)

**A third-party risk management (TPRM) program for a small firm, with the tooling to run it.**

VendorLens answers the question a manager actually asks: *"Which vendor should I worry about first, and why?"* It keeps an inventory of vendors, tiers them by how much damage they could do, checks what it can see from outside, asks the vendor what it can't, combines the evidence into one explainable score, tracks who needs chasing, and shows the result in a dashboard and a one-page executive brief.

> **Everything here is simulated.** The firm (Sandstone Harbor Realty Group, a fictional commercial real estate company), its 15 vendors, their DNS records and their questionnaire answers are invented. See [the firm profile](docs/firm-profile.md).

[![Vendor ranking by residual risk](docs/images/ranking.png)](docs/images/ranking.png)

## What it does

| Question | What answers it | Docs |
|---|---|---|
| How much could each vendor hurt us? | **Tiering**: inherent risk from data sensitivity, access and business criticality | [tiering-methodology.md](docs/tiering-methodology.md) |
| What can we verify ourselves? | **Email-authentication checks**: SPF and DMARC, simulated or live DNS | [email-authentication-checks.md](docs/email-authentication-checks.md) |
| What does the vendor say, and is it true? | **Questionnaire**: 25 weighted questions, with claims checked against evidence | [questionnaire.md](docs/questionnaire.md) |
| Which vendor first, and why? | **Residual-risk score** that anyone can reproduce by hand | [scoring-methodology.md](docs/scoring-methodology.md) |
| Who do we need to chase? | **Review tracker**: overdue, due soon, expired, contracts renewing | [questionnaire.md](docs/questionnaire.md) |
| What would I tell my manager? | **Dashboard and executive summary** | [dashboard.md](docs/dashboard.md) |
| If a vendor fixes things, does the score move? | **Fix-and-remeasure demo** with every step re-scored | [remediation-demo.md](docs/remediation-demo.md) |

The written program (roles, lifecycle, review schedule, exceptions) is in [program-overview.md](docs/program-overview.md). The code exists to run that program, not the other way round.

## How it fits together

```mermaid
flowchart LR
    subgraph IN["Inputs (data/)"]
        V["Vendor inventory"]
        D["DNS records<br/>simulated or live"]
        Q["Questionnaire answers"]
        S["SOC 2 status<br/>yes / no / unknown"]
        F["Fix scenario"]
    end

    T["<b>src/scoring</b> tiering<br/>Inherent risk from data sensitivity,<br/>access and business criticality"]
    C["<b>src/checks</b><br/>SPF and DMARC rules"]
    QS["<b>src/questionnaire</b><br/>25 weighted questions<br/>claims checked against evidence<br/>answers expire"]
    TR["Review tracker<br/>overdue, due soon,<br/>expired, renewing"]

    subgraph RISK["src/scoring: residual risk"]
        G["Control gap<br/>0.4 technical, 0.4 questionnaire, 0.2 SOC 2"]
        R["Residual = inherent x (1 - 0.4 x (1 - gap))<br/>never below 60% of inherent"]
        RT["Rating<br/>Critical 70+, High 50+, Medium 30+, Low"]
        G --> R --> RT
    end

    subgraph OUT["Outputs"]
        REM["<b>src/remediation</b><br/>Fix-and-remeasure"]
        RPT["<b>src/reporting</b><br/>Executive summary"]
        DASH["<b>src/dashboard</b><br/>Streamlit, 6 tabs"]
    end

    V --> T --> R
    D --> C --> G
    C -. "evidence contradicts claims (Q19)" .-> QS
    Q --> QS --> G
    QS --> TR
    S --> G
    F --> REM
    RT --> REM
    RT --> RPT
    RT --> DASH
    TR --> RPT
    TR --> DASH
    REM --> DASH
```

*Each box is a module in `src/`. **Tier** is inherent risk, before controls. **Rating** is residual risk, after controls. They differ by design, so the tier counts (4 / 5 / 3 / 3) and the rating counts (1 / 4 / 7 / 3) are both correct.*

## Quick start

You need Python 3.12 or newer. These are PowerShell commands; on macOS or Linux, activate with `source .venv/bin/activate`.

```powershell
git clone https://github.com/FCortezSecurity/vendorlens.git
cd vendorlens
python -m venv .venv
.venv\Scripts\Activate.ps1
pip install -r requirements-dashboard.txt
python -m pytest -q
```

The last line should end with `411 passed`.

Then try it:

```powershell
python -m src.scoring.risk                      # ranked vendors with residual risk
python -m src.scoring.risk --explain V07        # every step of one score
python -m src.checks.runner                     # SPF and DMARC findings (simulated DNS)
python -m src.questionnaire.tracker             # who needs chasing today
python -m src.remediation.scenario              # fix-and-remeasure for the top vendor
python -m src.reporting.summary                 # executive summary
streamlit run src/dashboard/app.py              # the dashboard, at http://127.0.0.1:8501
```

With Docker instead: `docker build -t vendorlens .` then `docker run --rm -p 127.0.0.1:8501:8501 vendorlens`.

## The result on the sample data

```
Critical 1   High 4   Medium 7   Low 3
```

One vendor needs action now: **Keystone Title & Escrow**. It handles closing funds, has two email-security failures, no SOC 2 evidence, and has not answered a questionnaire in 80 days.

| # | Vendor | Inherent | Residual | Rating |
|---|---|---|---|---|
| 1 | Keystone Title & Escrow | 80.0 | 74.9 | **Critical** |
| 2 | PropertyPilot | 90.0 | 60.5 | High |
| 3 | Skybridge Workspace | 100.0 | 60.3 | High |
| 4 | RentFlow Payments | 90.0 | 54.1 | High |
| 5 | LedgerWorks Accounting | 70.0 | 53.8 | High |

The full table is in [scoring-methodology.md](docs/scoring-methodology.md).

### How a score is made

```
control gap = weighted average of the gap from each evidence source that applies
              (technical 0.4, questionnaire 0.4, SOC 2 assurance 0.2)

residual    = inherent x (1 - 0.4 x (1 - control gap))

rating      = Critical (70+), High (50+), Medium (30+), Low (below 30)
```

Two properties are covered by tests: with no evidence, residual equals inherent (**no evidence, no credit**), and with perfect controls it still leaves 60% of inherent risk (**even good vendors get breached**). The 60% floor is a design choice in this model, not a universal rule.

[![Every step of one vendor's score](docs/images/explain-keystone.png)](docs/images/explain-keystone.png)

## Design decisions worth reading about

These are the choices that make the numbers trustworthy. Each is explained, with the evidence, in [lessons-learned.md](docs/lessons-learned.md).

- **Evidence beats claims.** PropertyPilot answered "yes" to "Is DMARC enforced?" but publishes `p=none`. The answer earns nothing and the vendor is flagged.

  [![A vendor claim contradicted by technical evidence](docs/images/claim-contradicted.png)](docs/images/claim-contradicted.png)

- **"I could not tell" is not "it is wrong."** A DNS timeout is an ERROR, kept separate from FAIL. It never contradicts a vendor's claim and never invents a finding.
- **Answers expire.** An expired questionnaire counts as none. LedgerWorks moved from Medium to High with no change in its security, because the firm's *knowledge* of it lapsed.
- **Missing evidence is never good news.** No data gives no credit; an unknown SOC 2 status counts as 0.6; a missing questionnaire is a full gap.
- **Best cases are labelled.** "Up to -12.8" assumes a perfect questionnaire. It is shown as a best case, not a promise.
- **Borderline results are flagged.** Sensitivity runs showed Keystone ranked first in all 36 combinations of assumptions but rated Critical in only 33. The label depends on where the line is drawn, and the docs say so.
- **The what-if re-runs the model.** Fixing everything reaches the floor, but partial fixes don't simply add up, because the sources are averaged and the technical gap has a ceiling.

## More command-line output

<details>
<summary>Tiering, email checks, a high-impact vendor, and the review tracker</summary>

[![Vendor tiers](docs/images/tiering.png)](docs/images/tiering.png)

[![SPF and DMARC findings](docs/images/email-checks.png)](docs/images/email-checks.png)

[![Skybridge: perfect controls still leave a High rating](docs/images/explain-skybridge.png)](docs/images/explain-skybridge.png)

[![Review tracker](docs/images/tracker.png)](docs/images/tracker.png)

</details>

## The dashboard

Six tabs: overview, vendor detail, review tracker, remediation, executive summary, and how it works. The screenshots below show the main ones. It reads the sample data, runs on your machine, and binds to `127.0.0.1` only. Click any screenshot for the full-size image.

[![Overview: inherent versus residual risk](docs/images/dashboard-overview.png)](docs/images/dashboard-overview.png)

[![Vendor detail with the what-if tool](docs/images/dashboard-vendor.png)](docs/images/dashboard-vendor.png)

*In this what-if, all four open findings are fixed at once, including a perfect questionnaire, so the score falls to the 48.0 floor (60% of inherent risk). The step-by-step demo further down stops at 49.4 because it leaves a few small items open.*

[![Review tracker](docs/images/dashboard-tracker.png)](docs/images/dashboard-tracker.png)

[![Executive summary](docs/images/executive-summary.png)](docs/images/executive-summary.png)

## Fix and remeasure

Five simulated fixes are applied to Keystone one at a time, and the whole program is re-run after each. Time is held fixed, so only the fixes move the numbers, and a check confirms all 14 other vendors' scores are identical before and after.

| Step | Score | Rating |
|---|---|---|
| Today | 74.9 | Critical |
| 1. Publish a DMARC record (monitoring) | 70.4 | Critical |
| 2. Change SPF from `?all` to `-all` | 66.6 | High |
| 3. Return the questionnaire | 55.1 | High |
| 4. Provide a SOC 2 report | 51.3 | High |
| 5. Enforce DMARC | 49.4 | Medium |

Two honest details: publishing DMARC was *estimated* at -6.4 points but *measured* at -4.5, because the new record starts as a warning; and 49.4 is only 0.6 below the High cut-off, so the report calls the result borderline instead of presenting "Medium" as certain.

[![Fix-and-remeasure report](docs/images/remediation-report.png)](docs/images/remediation-report.png)

[![Remediation tab](docs/images/dashboard-remediation.png)](docs/images/dashboard-remediation.png)

## How it was tested

- **411 automated tests** (pytest) cover each formula, the edge cases, the questionnaire and tracker rules, the dashboard's data layer, and the sample results. The dashboard pages are exercised with Streamlit's `AppTest`.
- **Invariants:** no vendor scores above its inherent risk or below 60% of it; worse controls never lower a score; fixing everything reaches the floor; fixing one vendor never changes another.
- **Planted bugs.** Bugs were introduced into the code by hand (an off-by-one at a cut-off, counting an ERROR as a contradiction, skipping validation) and each one made at least one test fail. Where a bug survived the first run, a test was added.
- **Looked at, not just tested.** Charts were opened in a real browser, because a chart can be wrong with every test green.
- **CI** runs the tests on Python 3.12, 3.13 and 3.14 for every push.

[![Tests passing](docs/images/tests-passing.png)](docs/images/tests-passing.png)

## Limits

This is a portfolio project, and it says what it is not:

- The data is simulated, so the results show how the model behaves, not how any real company performs.
- Technical evidence covers email authentication only (SPF and DMARC). The questionnaire is the vendor's own account, with one question cross-checked. The SOC 2 value is a yes/no/unknown entry, **not a verified report**.
- Scores rank vendors against each other inside one firm. They are judgments, not probabilities, and are not backed by loss data. For dollar estimates a method such as FAIR would be needed.
- Q19 and the DMARC checks measure the same thing, so a weak policy is counted twice. The effect is small (0.9 points on PropertyPilot's 60.5) and documented.

The full list is in [scoring-methodology.md](docs/scoring-methodology.md#limits).

## Project layout

```
data/               sample vendors, DNS records, questionnaire, answers, remediation scenario
docs/               the program and methodology documents, and docs/images
src/scoring/        tiering (inherent risk) and residual-risk scoring
src/checks/         SPF and DMARC checks, simulated and live DNS
src/questionnaire/  questions, scoring, shelf life, review tracker
src/remediation/    fix-and-remeasure scenario
src/reporting/      executive summary
src/dashboard/      Streamlit dashboard (data layer and page)
tests/              411 tests
```

## Frameworks

The program follows supplier-risk ideas in NIST CSF 2.0 (Supply Chain Risk Management, GV.SC) and CIS Controls v8 (Control 15, Service Provider Management). [program-overview.md](docs/program-overview.md) maps each part of the program to the matching control. This is an independent portfolio project, not an official implementation of either framework, and claims no certification.

## About

Built by Fernando Cortez Jr. ([FCortezSecurity](https://github.com/FCortezSecurity)) as a GRC portfolio project, with Claude as a pair-programming partner. Security+ and PenTest+.
