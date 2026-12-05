# Tiering Methodology

This explains how VendorLens decides which vendors matter most. The goal is a score that anyone can trace, so no number should be a mystery.

## The idea in one paragraph

Not every vendor deserves the same attention. A company that shreds old paper is not the same risk as the company that holds every tenant record. **Tiering** sorts vendors into four groups so the firm spends its limited time on the ones that could hurt it most. This is called **inherent risk**: the risk a vendor brings *before* we check how well it protects itself.

## The three factors

Each vendor gets a rating from 1 to 4 on each factor.

### 1. Data sensitivity (weight 40%)
What is the worst data this vendor could lose or leak?

| Rating | Meaning | Example |
|---|---|---|
| 1 | Public or no business data | Marketing website host |
| 2 | Internal data, low harm if exposed | Phone call logs |
| 3 | Confidential business data | Signed leases |
| 4 | Regulated or highly sensitive data (personal, payment, banking) | Tenant records, wire instructions |

### 2. Access level (weight 30%)
How deeply is this vendor connected to our systems?

| Rating | Meaning | Example |
|---|---|---|
| 1 | No system access | Shredding service |
| 2 | Limited access to one system or data feed | Accounting software |
| 3 | Broad access or integration with several systems | Registrar with control of DNS |
| 4 | Privileged or administrator-level access | Endpoint agents, email platform |

### 3. Business criticality (weight 30%)
If this vendor went offline for a week, what happens?

| Rating | Meaning | Example |
|---|---|---|
| 1 | Barely noticed | Shredding service |
| 2 | Inconvenient | Security awareness platform |
| 3 | Important work slows or stops | Backups, e-signature |
| 4 | Business cannot operate | Email, property management, payments |

## The formula

```
weighted = 0.40 x data + 0.30 x access + 0.30 x criticality     (a number from 1.0 to 4.0)
score    = (weighted - 1) / 3 x 100                              (a number from 0 to 100)
```

**Worked example, RentFlow Payments** (data 4, access 3, criticality 4):
- weighted = 0.40x4 + 0.30x3 + 0.30x4 = 1.6 + 0.9 + 1.2 = 3.7
- score = (3.7 - 1) / 3 x 100 = **90.0**

## Tiers

| Tier | Score | What it means |
|---|---|---|
| **Critical** | 80 and above | Losing this vendor or its data would seriously hurt the business |
| **High** | 55 to 79.9 | Significant exposure; needs close attention |
| **Medium** | 35 to 54.9 | Moderate exposure |
| **Low** | Below 35 | Limited exposure |

## The floor rule

Some vendors have a kind of power that a score can understate. If a vendor **can change our DNS records, email routing, or payment instructions**, it is placed in **High at minimum**, whatever its score is.

**Why:** The registrar holds no tenant data, so it scores only 50 (Medium). But an attacker who takes over the registrar account can redirect all company email and intercept wire instructions. The floor rule captures that.

## Results for the sample firm

| ID | Vendor | Score | Tier | Note |
|---|---|---|---|---|
| V02 | Skybridge Workspace | 100.0 | Critical | |
| V05 | PropertyPilot | 90.0 | Critical | |
| V06 | RentFlow Payments | 90.0 | Critical | |
| V07 | Keystone Title & Escrow | 80.0 | Critical | Exactly on the boundary |
| V09 | VaultCloud Backup | 70.0 | High | |
| V10 | LedgerWorks Accounting | 70.0 | High | |
| V03 | ShieldPoint Endpoint | 63.3 | High | |
| V11 | SignSure | 56.7 | High | |
| V01 | NameAnchor Domains | 50.0 | High | Raised from Medium by the floor rule |
| V04 | Lantern Cyber Insurance | 46.7 | Medium | |
| V12 | ClearLine Voice | 43.3 | Medium | |
| V13 | GateWatch Security Systems | 43.3 | Medium | |
| V08 | PhishSafe Training | 33.3 | Low | |
| V15 | ShredRight Services | 26.7 | Low | |
| V14 | SiteForge Hosting | 20.0 | Low | |

**Totals:** 4 Critical, 5 High, 3 Medium, 3 Low.

Reproduce this table yourself:
```
python -m src.scoring.tiering
```

## Design choices and limits

- **Simple on purpose.** Three factors and fixed weights are easy to explain to a manager or an auditor. A more complex model would look impressive but be harder to defend.
- **The weights are a judgment call.** Data sensitivity is weighted highest because data exposure is what triggers legal and notification duties. A real firm should tune weights to its own priorities, and the weights live in one place in the code (`WEIGHTS`) so they are easy to change.
- **Ratings are assigned by people.** The scoring is automated, but the 1-4 ratings come from the vendor owner and the IT manager. Bad ratings give bad tiers.
- **Inherent risk is not the whole picture.** A Critical vendor with excellent security is a smaller concern than a Medium vendor with none. Phases 2 to 4 add technical findings and questionnaire results to cover that.

## Framework references

This approach follows supplier-risk ideas in NIST CSF 2.0 (the Supply Chain Risk Management category, GV.SC) and CIS Controls v8 (Control 15, Service Provider Management). It is an independent portfolio project and is not an official implementation of either framework.
