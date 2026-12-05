# Scoring Methodology

> The vendors, DNS records, and results in this document are **simulated**. See [firm-profile.md](firm-profile.md).

## The question this answers

Phase 1 sorted vendors by how much damage they *could* do. Phase 2 checked how well they protect themselves. Neither answers the question a manager actually asks: **"Which vendor should I worry about first, and why?"**

Scoring combines the two into one number per vendor, called **residual risk**: the risk that is left after giving the vendor credit for the controls it has shown.

## Tier versus rating

These are two different things and both are kept:

| | Tier (Phase 1) | Rating (Phase 3) |
|---|---|---|
| Based on | Inherent risk: data, access, criticality | Residual risk: inherent risk after control credit |
| Answers | How closely do we **watch** this vendor? | How much exposure is **left** right now? |
| Changes when | The business relationship changes | The vendor fixes (or breaks) something |

## The model in three lines

```
control gap = weighted average of the gap from each evidence source
              (0.0 = every control in place, 1.0 = none)

residual    = inherent x (1 - 0.4 x (1 - control gap))

rating      = Critical (70+), High (50+), Medium (30+), Low (below 30)
```

Two properties follow directly from the formula, and both are covered by tests:

- **No evidence, no credit.** With a control gap of 1.0, residual equals inherent. Controls can earn a reduction, never an increase.
- **Perfect controls still leave 60%.** With a gap of 0.0, residual is 60% of inherent. Vendors with excellent controls still get breached, so a high-impact vendor never drops to zero.

## Evidence sources

### 1. Technical controls (weight 0.6)

Every non-passing finding from the Phase 2 checks costs points:

| Severity | Points | A WARN counts as | An ERROR costs |
|---|---|---|---|
| low | 5 | half | 10 points (a fixed amount) |
| medium | 15 | half | |
| high | 25 | half | |
| critical | 40 | half | |

```
technical gap = total points / 50, never above 1.0
```

**Why 50:** it is the cost of the two most basic email controls both missing (no SPF record, 25 points, and no DMARC record, 25 points). A vendor with neither has failed this dimension completely.

### 2. Independent assurance (weight 0.4)

Taken from the `has_soc2` column of the vendor inventory:

| Value | Gap | Why |
|---|---|---|
| yes | 0.0 | An independent report exists |
| unknown | 0.6 | We cannot tell, and an unverified vendor has not earned the credit |
| no | 1.0 | No independent report |
| not_applicable | *left out* | The source does not apply (for example, a paper-shredding service), so the remaining source counts in full |

An unrecognized value raises an error instead of being guessed at, so a typo in the inventory cannot quietly give a vendor credit.

## Worked example: Keystone Title & Escrow (V07)

```
python -m src.scoring.risk --explain V07
```

| Step | Calculation | Result |
|---|---|---|
| 1. Inherent risk | from Phase 1 | **80.0** |
| 2. Technical points | DMARC-001 no record (FAIL high) 25 + SPF-003 `?all` (FAIL medium) 15 | **40 points** |
| 3. Technical gap | 40 / 50 | **0.80** |
| 4. Assurance gap | SOC 2 status "unknown" | **0.60** |
| 5. Control gap | 0.6 x 0.80 + 0.4 x 0.60 | **0.72** |
| 6. Residual | 80.0 x (1 - 0.4 x (1 - 0.72)) = 80.0 x 0.888 | **71.0 (Critical)** |

Fixing things one at a time, the model works out how many points each fix would remove: publish DMARC (-9.6), obtain a SOC 2 report (-7.7), change `?all` to `-all` (-5.8). Together they bring the score to its floor of 48.0 (60% of 80).

## Results for the sample vendors

```
python -m src.scoring.risk
```

| # | ID | Vendor | Inherent | Residual | Rating | Biggest fix |
|---|---|---|---|---|---|---|
| 1 | V07 | Keystone Title & Escrow | 80.0 | **71.0** | **Critical** | Publish DMARC (-9.6) |
| 2 | V02 | Skybridge Workspace | 100.0 | 60.0 | High | Nothing open |
| 3 | V05 | PropertyPilot | 90.0 | 58.3 | High | Move DMARC off `p=none` (-3.2) |
| 4 | V06 | RentFlow Payments | 90.0 | 54.0 | High | Nothing open |
| 5 | V09 | VaultCloud Backup | 70.0 | 47.0 | Medium | Cut SPF lookups (-5.0) |
| 6 | V13 | GateWatch Security Systems | 43.3 | 43.3 | Medium | Obtain SOC 2 report (-6.9) |
| 7 | V10 | LedgerWorks Accounting | 70.0 | 42.8 | Medium | Fix subdomain policy (-0.8) |
| 8 | V03 | ShieldPoint Endpoint | 63.3 | 38.7 | Medium | Raise DMARC pct to 100 (-0.8) |
| 9 | V01 | NameAnchor Domains | 50.0 | 36.6 | Medium | Obtain SOC 2 report (-4.8) |
| 10 | V11 | SignSure | 56.7 | 36.1 | Medium | Move DMARC off `p=none` (-2.0) |
| 11 | V12 | ClearLine Voice | 43.3 | 35.9 | Medium | Publish DMARC (-5.2) |
| 12 | V04 | Lantern Cyber Insurance | 46.7 | 33.1 | Medium | Obtain SOC 2 report (-4.5) |
| 13 | V08 | PhishSafe Training | 33.3 | 20.0 | Low | Nothing open |
| 14 | V14 | SiteForge Hosting | 20.0 | 16.6 | Low | Obtain SOC 2 report (-3.2) |
| 15 | V15 | ShredRight Services | 26.7 | 16.0 | Low | Nothing open |

**Totals:** 1 Critical, 3 High, 8 Medium, 3 Low.

### Reading the table

- **Rating tells you how much exposure is left. The last column tells you what you can do about it.** Skybridge is rated High and has nothing to fix: it holds everything, so even perfect controls leave 60% of a 100-point inherent risk. The response is not to chase the vendor, it is contingency planning: backups, an exit plan, and monitoring.
- **One vendor needs action now.** Keystone handles closing funds and has two open email-security failures and no SOC 2 evidence. Publishing DMARC alone is the single biggest improvement in the whole portfolio.
- **Tier and rating can disagree.** GateWatch is a Medium-tier vendor with weak controls and ranks above LedgerWorks, a High-tier vendor with almost nothing wrong. The same logic shows in V13's residual equal to its inherent: with no controls, none of the risk is reduced.

### Suggested response by rating

*(Part of the sample policy. A real firm would set its own.)*

| Rating | Suggested response |
|---|---|
| Critical | Notify the executive sponsor. Request a written remediation plan from the vendor and put compensating controls in place while it is open. |
| High | Vendor owner raises the open findings with the vendor. Fix them or document an exception. |
| Medium | Track the findings and review them at the next scheduled assessment. |
| Low | Accept. Revisit at contract renewal. |

## Design choices

- **Explainable on purpose.** Every score can be reproduced by hand from the table above. `--explain` prints each step. A model nobody can explain to an auditor is not worth having.
- **The settings are in one place.** Weights, point values, the 40% cap, and the rating cut-offs are constants at the top of `src/scoring/risk.py`. A different firm can change its risk appetite without touching any logic.
- **Missing evidence is never treated as good news.** No data gives no credit, an unknown SOC 2 status counts as 0.6, and a check that could not run costs points instead of passing.
- **"What if only this were fixed?"** is calculated for every finding by swapping it for a pass and re-scoring. This ranks fixes by value and is the basis for the before-and-after measurement in Phase 6.

## How the results were checked

- **174 automated tests** cover each formula, the edge cases, the invariants below, and the sample results.
- **Invariants:** no vendor scores above its inherent risk or below 60% of it; worse controls never lower a score; fixes add up to the distance to the floor.
- **Deliberate bugs.** Seven bugs were introduced into the scoring code by hand (for example, counting a WARN as a FAIL, treating an unknown SOC 2 status as clean, and letting residual exceed inherent). Each one made at least one test fail.
- **Sensitivity.** The model was re-run with 27 combinations of different assumptions (three weightings, three reduction caps, three gap caps). **Keystone ranked first in all 27.** It was rated Critical in 18 of 27, because its 71.0 sits close to the 70 cut-off. The ranking is robust. The label depends on where the line is drawn.

## Limits

- **Only two evidence sources so far.** Technical evidence covers email authentication only. The SOC 2 value is a yes/no/unknown entry in the inventory, **not a verified report**. Phase 4 adds questionnaire results.
- **The numbers are judgments, not statistics.** There is no loss data behind them. Scores rank vendors against each other inside one firm. They are not probabilities and should not be compared with another firm's scores. For dollar estimates, a method such as FAIR would be needed.
- **The technical gap has a ceiling.** Above 50 points everything counts as fully failed, so a vendor with many failures may see a smaller improvement from fixing one of them than expected.
- **Inherent ratings come from people.** The scoring is automated but the 1-4 ratings behind it are entered by the vendor owner. Poor ratings give poor results.
- **Simulated data.** The sample results show how the model behaves, not how any real company performs.
