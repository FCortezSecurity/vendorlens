# Fictional Firm Profile: Sandstone Harbor Realty Group

> **Everything in this project is fictional.** Sandstone Harbor Realty Group, its vendors, and all data in this repo are invented for a portfolio project. Any resemblance to real companies is coincidental. No real company information is used.

## Why this firm exists

VendorLens needs a realistic business to protect. A commercial real estate (CRE) firm is a good fit because it depends on many outside vendors and handles money, which makes vendor mistakes expensive.

## The business

| | |
|---|---|
| **Industry** | Commercial real estate: leasing, property management, and brokerage |
| **Size** | About 85 employees across 3 offices in Texas |
| **Portfolio** | About 40 managed commercial properties (office, retail, light industrial) |
| **IT team** | 1 IT manager and 1 IT and security intern. No dedicated security staff |
| **Devices** | Mostly macOS laptops. Microsoft-based email and collaboration |
| **Insurance** | Carries a cyber liability policy. The insurer requires proof of basic controls at renewal |

## What the firm protects

| Data | Where it lives | Why it matters |
|---|---|---|
| Tenant personal information (names, contacts, IDs) | Property management software, email | Privacy laws and breach notification duties |
| Lease documents and terms | E-signature platform, file storage | Confidential deal terms |
| Payment details and bank information | Payment processor, accounting software | Direct financial loss |
| **Wire instructions for closings** | Email, escrow partner | The most common target for fraud in CRE |

## Why vendor risk is a real problem here

- **Email wire fraud is the headline threat.** Attackers impersonate a vendor or escrow partner and ask the firm to send money to a new account. A vendor's weak email security makes that easier.
- **The firm has no staff to inspect vendors.** One IT manager cannot read 15 security reports, so the program has to be simple and automated.
- **The insurer asks about vendors.** Renewal questionnaires include questions about how the firm manages third parties.
- **A recent domain change** is a reminder that one vendor (the registrar) can quietly break email and the website for the whole company.

## What the firm had before this program

- A spreadsheet of vendors with no risk ratings
- No review schedule
- No record of which vendors have SOC 2 reports or similar evidence
- No owner assigned for each vendor relationship

## What VendorLens builds

| Phase | Result |
|---|---|
| 1 (this folder) | Vendor inventory, tiering rules, program policy |
| 2 | Automated technical checks (email security, TLS, headers) |
| 3 | Combined risk scoring |
| 4 | Questionnaires and review tracking |
| 5 | Dashboard and executive summary |
| 6 | Fix-and-remeasure demonstration |
| 7 | Polish, CI, release |
