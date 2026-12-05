# Third-Party Risk Management Program Overview

**Organization:** Sandstone Harbor Realty Group (fictional, see [firm-profile.md](firm-profile.md))
**Version:** 0.1 (Phase 1 draft)
**Program owner:** IT Manager
**Executive sponsor:** Operations Director

> This is a sample policy written for a portfolio project. It is based on public frameworks, not on any real company's documents.

## 1. Purpose

Make sure the firm knows which outside vendors it depends on, how much risk each one brings, and that it checks the most important ones on a regular schedule.

## 2. Scope

**In scope:** Any outside company that stores, processes, or can reach company or tenant data, can access company systems, or is needed for business operations.

**Out of scope:** One-time purchases with no data or system access, such as office furniture.

## 3. Roles

| Role | Responsibility |
|---|---|
| **Program owner (IT Manager)** | Runs the program, keeps the inventory current, approves tiering |
| **Vendor owner** | The employee who manages the relationship; provides ratings, answers vendor questions, and escalates issues |
| **Controller** | Reviews vendors that handle money; confirms payment-change requests |
| **Executive sponsor (Operations Director)** | Approves exceptions and accepts risk on Critical vendors |
| **IT and security intern** | Runs automated checks, tracks reviews, prepares reports |

## 4. Vendor lifecycle

```
Intake -> Tier -> Assess -> Decide -> Monitor -> Reassess -> Offboard
```

1. **Intake.** Before signing, the vendor owner submits the vendor's category, data types, access, and criticality.
2. **Tier.** The program owner confirms the ratings. VendorLens calculates the tier (see [tiering-methodology.md](tiering-methodology.md)).
3. **Assess.** The depth of review depends on the tier (see section 5).
4. **Decide.** Approve, approve with conditions, or reject. Document the reason.
5. **Monitor.** Automated checks run between formal reviews.
6. **Reassess.** Reviews repeat on the schedule for the vendor's tier, or sooner after a trigger event.
7. **Offboard.** Remove access, retrieve or confirm deletion of data, and update the inventory.

## 5. Review requirements by tier

| Tier | Initial review | Reassessment | Between reviews |
|---|---|---|---|
| **Critical** | Full questionnaire, security report (SOC 2 or equivalent), technical checks, executive approval | Every 12 months | Quarterly technical checks |
| **High** | Full questionnaire, security report if available, technical checks | Every 12 months | Semi-annual technical checks |
| **Medium** | Short questionnaire, technical checks | Every 24 months | Annual technical checks |
| **Low** | Basic information check | Every 36 months or at contract renewal | None required |

## 6. Trigger events

Reassess a vendor sooner if any of these happen:
- The vendor reports a breach or security incident
- A technical check fails (for example, email authentication is removed)
- The vendor changes ownership or moves services to a new provider
- The firm gives the vendor access to new data or systems
- A vendor requests a change to payment or banking details

## 7. Payment-change control

Because wire fraud is the firm's top vendor-related threat:
- Any request to change a vendor's bank account or payment instructions must be **verified by phone using a number already on file**, never one from the request.
- The Controller approves the change and records who verified it.
- Requests that arrive by email alone are treated as suspicious until verified.

## 8. Exceptions

If a Critical or High vendor cannot meet the requirements (for example, it will not provide a security report), the vendor owner submits a written exception. The executive sponsor approves it, sets an expiry date, and records the risk accepted.

## 9. Records

The program keeps, for each vendor: the inventory record, the tier and its rating inputs, assessment results, decisions and exceptions, and the date of the last and next review.

## 10. Measuring the program

| Measure | Target |
|---|---|
| Vendors with an assigned owner | 100% |
| Critical and High vendors reviewed on schedule | 100% |
| Vendors with no review on record | 0 |
| Open high-severity findings older than 90 days | 0 |

## 11. Framework alignment

| Program element | Reference |
|---|---|
| Vendor inventory and ownership | NIST CSF 2.0 GV.SC, CIS Controls v8 15.1 (inventory of service providers) |
| Program policy (this document) | CIS Controls v8 15.2 (service provider management policy) |
| Risk-based tiering | CIS Controls v8 15.3 (classify service providers) |
| Contract and assessment requirements | NIST CSF 2.0 GV.SC, CIS Controls v8 15.4 and 15.5 |
| Ongoing monitoring | CIS Controls v8 15.6 (monitor service providers) |
| Offboarding | CIS Controls v8 15.7 (securely decommission service providers) |

*Reference numbers are given as a guide. Check them against the current published framework text before relying on them.*
