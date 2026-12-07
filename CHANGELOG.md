# Changelog

All data in this project is simulated. See [docs/firm-profile.md](docs/firm-profile.md).

## 1.0.0

First complete version.

- **Tiering.** Inherent risk from data sensitivity, access and business criticality; four tiers.
- **Technical checks.** SPF and DMARC against simulated or live DNS. A failed lookup is an ERROR, never a finding.
- **Questionnaire.** 25 weighted questions; claims checked against evidence; answers expire after 1 or 2 years.
- **Residual-risk scoring.** Three evidence sources, a 60% floor, explainable step by step.
- **Review tracker.** Overdue, due soon, expired and renewing-soon flags.
- **Dashboard and executive summary.** Streamlit, bound to 127.0.0.1.
- **Fix-and-remeasure demo.** Five fixes re-scored one at a time (74.9 Critical to 49.4 Medium), with an unchanged-other-vendors check.
- **411 tests**, CI on Python 3.12 to 3.14, and a Dockerfile.
