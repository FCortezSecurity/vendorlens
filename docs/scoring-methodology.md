# Scoring Methodology

> The vendors, DNS records, answers, and results in this document are **simulated**. See [firm-profile.md](firm-profile.md).

## The question this answers

Phase 1 sorted vendors by how much damage they *could* do. Phases 2 and 4 gathered evidence about how well they protect themselves. Neither answers the question a manager actually asks: **"Which vendor should I worry about first, and why?"**

Scoring combines everything into one number per vendor, called **residual risk**: the risk that is left after giving the vendor credit for the controls it has shown.

## Tier versus rating

These are two different things and both are kept:

| | Tier (Phase 1) | Rating (Phase 3 onward) |
|---|---|---|
| Based on | Inherent risk: data, access, criticality | Residual risk: inherent risk after control credit |
| Answers | How closely do we **watch** this vendor? | How much exposure is **left** right now? |
| Changes when | The business relationship changes | The vendor fixes (or breaks) something |

## The model in three lines

```
control gap = weighted average of the gap from each evidence source that applies
              (0.0 = every control in place, 1.0 = none)

residual    = inherent x (1 - 0.4 x (1 - control gap))

rating      = Critical (70+), High (50+), Medium (30+), Low (below 30)
```

Two properties follow directly from the formula, and both are covered by tests:

- **No evidence, no credit.** With a control gap of 1.0, residual equals inherent. Controls can earn a reduction, never an increase.
- **Perfect controls still leave 60%.** With a gap of 0.0, residual is 60% of inherent. Vendors with excellent controls still get breached, so a high-impact vendor never drops to zero.

## Evidence sources

| Source | Weight | What it is | Where it comes from |
|---|---|---|---|
| Technical | 0.4 | What we can observe ourselves | Phase 2 SPF/DMARC checks |
| Questionnaire | 0.4 | What the vendor tells us, checked against evidence where possible | Phase 4, see [questionnaire.md](questionnaire.md) |
| Assurance | 0.2 | Whether an independent SOC 2 report exists | `has_soc2` in the inventory |

Technical evidence is weighted highest because we saw it ourselves. The questionnaire is just as detailed, but it is the vendor's own account. Assurance is a single yes/no/unknown entry, so it counts least.

**When a source does not apply, it is left out and the others are scaled up to fill the 1.0.** A Low-tier vendor needs no questionnaire; a paper-shredding service has no SOC 2 to show. These are not penalised. The remaining weights are re-normalised, so a vendor is judged on the evidence that applies to it.

### 1. Technical controls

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

### 2. Questionnaire

```
questionnaire gap = 1 - (weighted share of answers earning credit)
```

| Status | Gap |
|---|---|
| Scored | 1 minus the score |
| No response | 1.0 (no evidence, no credit) |
| Expired | 1.0 (a stale response is no better than none) |
| Not required (Low tier) | source left out |

A "yes" that the technical evidence contradicts earns nothing. Full rules are in [questionnaire.md](questionnaire.md).

### 3. Independent assurance

| Value | Gap | Why |
|---|---|---|
| yes | 0.0 | An independent report exists |
| unknown | 0.6 | We cannot tell, and an unverified vendor has not earned the credit |
| no | 1.0 | No independent report |
| not_applicable | *left out* | The source does not apply, so the remaining sources count in full |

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
| 4. Questionnaire gap | requested, never answered | **1.00** |
| 5. Assurance gap | SOC 2 status "unknown" | **0.60** |
| 6. Control gap | 0.4 x 0.80 + 0.4 x 1.00 + 0.2 x 0.60 | **0.84** |
| 7. Residual | 80.0 x (1 - 0.4 x (1 - 0.84)) = 80.0 x 0.936 | **74.9 (Critical)** |

Working out each fix on its own: get a questionnaire answered (up to -12.8), publish DMARC (-6.4), change `?all` to `-all` (-3.8), obtain a SOC 2 report (-3.8). Together they bring the score to its floor of 48.0 (60% of 80).

### "Best case" drivers

Most fixes are certain: publishing a DMARC record removes a FAIL. A missing questionnaire is different, because nobody knows what the vendor would answer. Its value of -12.8 assumes a **perfect** response, so it is marked "up to" in the output and `best_case` in the data. If Keystone answered perfectly it would fall from 74.9 to 62.1 (High). A real response would land somewhere in between.

## Results for the sample vendors

```
python -m src.scoring.risk
```

| # | ID | Vendor | Inherent | Residual | Rating | Questionnaire | Biggest driver |
|---|---|---|---|---|---|---|---|
| 1 | V07 | Keystone Title & Escrow | 80.0 | **74.9** | **Critical** | none | No response (up to -12.8) |
| 2 | V05 | PropertyPilot | 90.0 | 60.5 | High | 75% | DMARC `p=none` (-2.2) |
| 3 | V02 | Skybridge Workspace | 100.0 | 60.3 | High | 98% | Q17 tested restores (-0.3) |
| 4 | V06 | RentFlow Payments | 90.0 | 54.1 | High | 99% | Q11 data deleted at exit (-0.1) |
| 5 | V10 | LedgerWorks Accounting | 70.0 | 53.8 | High | expired | Expired (up to -11.2) |
| 6 | V09 | VaultCloud Backup | 70.0 | 45.7 | Medium | 97% | SPF lookups (-3.4) |
| 7 | V13 | GateWatch Security Systems | 43.3 | 41.0 | Medium | 33% | No SPF record (-3.5) |
| 8 | V03 | ShieldPoint Endpoint | 63.3 | 39.1 | Medium | 93% | DMARC pct 50 (-0.5) |
| 9 | V12 | ClearLine Voice | 43.3 | 38.8 | Medium | expired | Expired (up to -6.9) |
| 10 | V11 | SignSure | 56.7 | 38.5 | Medium | 65% | DMARC `p=none` (-1.4) |
| 11 | V01 | NameAnchor Domains | 50.0 | 34.7 | Medium | 86% | No SOC 2 (-2.4) |
| 12 | V04 | Lantern Cyber Insurance | 46.7 | 30.6 | Medium | 100% | No SOC 2 (-2.2) |
| 13 | V08 | PhishSafe Training | 33.3 | 20.0 | Low | n/a | Nothing open |
| 14 | V14 | SiteForge Hosting | 20.0 | 16.3 | Low | n/a | No SOC 2 (-2.7) |
| 15 | V15 | ShredRight Services | 26.7 | 16.0 | Low | n/a | Nothing open |

**Totals:** 1 Critical, 4 High, 7 Medium, 3 Low.

### Reading the table

- **Rating tells you how much exposure is left. The last column tells you what you can do about it.** Skybridge is rated High and has almost nothing to fix: it holds everything, so even perfect controls leave 60% of a 100-point inherent risk. The response is contingency planning (backups, an exit plan, monitoring), not chasing the vendor.
- **One vendor needs action now.** Keystone handles closing funds, has two email-security failures, no SOC 2 evidence, and has not answered a questionnaire in 80 days.
- **An expired questionnaire changes a rating.** In Phase 3, before the questionnaire existed, LedgerWorks scored 42.8 (Medium). It is now 53.8 (High) because its response lapsed on 2026-10-01 and an expired response counts as none. Nothing about the vendor's security changed; the firm's *knowledge* of it did. That is intended: stale evidence should not buy credit.
- **A claim can cost more than silence is worth.** PropertyPilot's "yes" to "Is DMARC enforced?" was contradicted by its `p=none` policy, so the answer earned nothing and the vendor is flagged.
- **Tier and rating can disagree.** GateWatch is a Medium-tier vendor that ranks above ShieldPoint, a High-tier vendor with fewer open issues, because its questionnaire score is 33%.

### Suggested response by rating

*(Part of the sample policy. A real firm would set its own.)*

| Rating | Suggested response |
|---|---|
| Critical | Notify the executive sponsor. Request a written remediation plan from the vendor and put compensating controls in place while it is open. |
| High | Vendor owner raises the open findings with the vendor. Fix them or document an exception. |
| Medium | Track the findings and review them at the next scheduled assessment. |
| Low | Accept. Revisit at contract renewal. |

## Design choices

- **Explainable on purpose.** Every score can be reproduced by hand from the tables above. `--explain` prints each step. A model nobody can explain to an auditor is not worth having.
- **The settings are in one place.** Weights, point values, the 40% cap, and the rating cut-offs are constants at the top of `src/scoring/risk.py`.
- **Missing evidence is never treated as good news.** No data gives no credit, an unknown SOC 2 status counts as 0.6, a check that could not run costs points, and a missing or expired questionnaire counts as a full gap.
- **Evidence beats claims.** Where a vendor's answer can be checked, the check wins.
- **"What if only this were fixed?"** is calculated for every finding and every imperfect answer by improving just that one and re-scoring. This ranks fixes by value and is the basis for the before-and-after measurement in Phase 6.

## How the results were checked

- **411 automated tests** cover each formula, the edge cases, the invariants below, the questionnaire and tracker rules, and the sample results.
- **Invariants:** no vendor scores above its inherent risk or below 60% of it; worse controls never lower a score; a worse questionnaire never lowers a score; fixes add up to the distance to the floor.
- **Deliberate bugs.** Bugs were introduced into the code by hand and each one made at least one test fail: seven in the scoring in Phase 3, then 13 more in the Phase 4 logic (for example, counting an ERROR as a contradiction, moving the 60-day and 30-day boundaries by one day, changing a source weight, and dropping the best-case flag). None survived.
- **Sensitivity.** The model was re-run under 36 combinations of assumptions (four ways of weighting the sources, three reduction caps of 0.3/0.4/0.5, and three technical gap caps of 30/50/70). **Keystone ranked first in all 36** and was rated Critical in 33. The three exceptions all combine the most generous reduction cap (50%) with the loosest technical cap (70), and Keystone then scores between 68.2 and 69.9, just under the cut-off. The ranking is robust. The label depends on where the line is drawn.

## Limits

- **Self-reported evidence.** Technical evidence covers email authentication only. The questionnaire is the vendor's own account, with one question (Q19) cross-checked. The SOC 2 value is a yes/no/unknown entry in the inventory, **not a verified report**.
- **Some double counting.** Q19 and the DMARC checks measure the same thing, so a weak DMARC policy is counted twice. The effect is small (for PropertyPilot, fixing Q19 is worth 0.9 of a 60.5 score) and is documented rather than hidden.
- **Driver estimates are first-order.** A driver's value assumes the finding becomes a pass and nothing else changes. Real fixes can create new findings: publishing a DMARC record was estimated at -6.4 points but measured at -4.5, because the new record starts out as a warning. See [remediation-demo.md](remediation-demo.md).
- **Best-case drivers are optimistic.** "Up to -12.8" assumes a perfect response.
- **The numbers are judgments, not statistics.** There is no loss data behind them. Scores rank vendors against each other inside one firm. They are not probabilities and should not be compared with another firm's scores. For dollar estimates, a method such as FAIR would be needed.
- **The technical gap has a ceiling.** Above 50 points everything counts as fully failed, so a vendor with many failures may see a smaller improvement from fixing one of them than expected.
- **Inherent ratings come from people.** The scoring is automated but the 1-4 ratings behind it are entered by the vendor owner. Poor ratings give poor results.
- **Simulated data.** The sample results show how the model behaves, not how any real company performs.
