# Email Authentication Checks (SPF and DMARC)

> The vendors and DNS records in this document are **simulated**. Every domain ends in `.example`, a name reserved for documentation that can never exist on the real internet. See [firm-profile.md](firm-profile.md).

## Why these checks come first

The firm's biggest vendor-related threat is **wire fraud by email**: an attacker sends a message that looks like it came from an escrow partner or vendor, asking the firm to pay a new bank account. Whether that fake message reaches the firm's inbox depends partly on how well the *vendor* has locked down its own domain.

Two public DNS records control that:

| Record | What it does, in plain language |
|---|---|
| **SPF** | The domain publishes a list of servers allowed to send its email. Receivers check the sender against the list. |
| **DMARC** | The domain tells receivers what to do with email that fakes it: deliver it (`p=none`), send it to spam (`p=quarantine`), or refuse it (`p=reject`). Only `reject` actually stops a spoofed message. |

Both can be read by anyone, without logging in to anything, using ordinary DNS lookups. That makes them ideal for checking vendors who will not hand over their internal security details.

## What is tested

Each check tests several rules and records one result for **every** rule, including the ones that pass, so there is evidence of what was tested.

### SPF

| Rule | Question | Result when it goes wrong |
|---|---|---|
| SPF-001 | Is an SPF record published? | FAIL (high) |
| SPF-002 | Is there exactly one? Two records break SPF completely. | FAIL (high) |
| SPF-003 | How does the record end? | `-all` pass, `~all` warn (low), `?all` or nothing fail (medium), `+all` fail (critical) |
| SPF-004 | Does it stay within the 10 DNS-lookup limit? Includes inside includes are followed and counted. | FAIL (medium) |
| SPF-005 | Does it avoid the discouraged `ptr` mechanism? | WARN (low) |
| SPF-006 | Does every `include:` point at a domain that has an SPF record? | FAIL (medium) |

### DMARC

| Rule | Question | Result when it goes wrong |
|---|---|---|
| DMARC-001 | Is a DMARC record published? | FAIL (high) |
| DMARC-002 | Is there exactly one? | FAIL (medium) |
| DMARC-003 | Is the policy enforcing, not just monitoring? | `none` warn (medium), missing or invalid fail (medium) |
| DMARC-004 | Does it apply to 100% of mail (`pct`)? Only tested when enforcing. | WARN (low) |
| DMARC-005 | Are reports requested (`rua`), so the owner can see abuse? | WARN (low) |
| DMARC-006 | Are subdomains left weaker than the main domain (`sp`)? Only tested when enforcing. | WARN (low) |

### Four possible results

| Status | Meaning |
|---|---|
| PASS | The rule is met |
| WARN | A weakness, but not a direct hole |
| FAIL | The control is missing or broken |
| ERROR | The check **could not run** (for example a DNS timeout). This is never treated as a pass or a fail. |

## Results for the sample vendors

Run it yourself:

```
python -m src.checks.runner
python -m src.checks.runner --details
```

| ID | Vendor | Tier | SPF | DMARC | Main issue |
|---|---|---|---|---|---|
| V02 | Skybridge Workspace | Critical | PASS | PASS | |
| V05 | PropertyPilot | Critical | PASS | WARN | `p=none` and no reporting address |
| V06 | RentFlow Payments | Critical | PASS | PASS | |
| V07 | Keystone Title & Escrow | Critical | **FAIL** | **FAIL** | `?all` in SPF and **no DMARC at all** |
| V09 | VaultCloud Backup | High | **FAIL** | PASS | SPF needs 14 lookups, limit is 10 |
| V10 | LedgerWorks Accounting | High | PASS | WARN | Subdomains left at `sp=none` |
| V03 | ShieldPoint Endpoint | High | PASS | WARN | Policy applies to only 50% of mail |
| V11 | SignSure | High | PASS | WARN | `p=none` (monitoring only) |
| V01 | NameAnchor Domains | High | PASS | WARN | `p=none` (monitoring only) |
| V04 | Lantern Cyber Insurance | Medium | WARN | PASS | `~all` soft fail |
| V12 | ClearLine Voice | Medium | WARN | **FAIL** | Uses `ptr`; no DMARC |
| V13 | GateWatch Security Systems | Medium | **FAIL** | **FAIL** | No SPF and no DMARC |
| V08 | PhishSafe Training | Low | PASS | PASS | |
| V15 | ShredRight Services | Low | PASS | PASS | Non-sending domain locked down with `v=spf1 -all` |
| V14 | SiteForge Hosting | Low | **FAIL** | PASS | `include:` points at a domain with no SPF record |

**Totals:** 154 rules tested: 139 PASS, 8 WARN, 7 FAIL, 0 ERROR.

### What the results say

- **The vendor that matters most for fraud is the worst.** Keystone handles closing funds and wire instructions (Critical tier) and fails both checks. That is the vendor to contact first.
- **Tier changes the priority.** GateWatch also has no SPF or DMARC, but it is Medium tier and holds no payment data, so it comes after Keystone.
- **Most Critical vendors are fine.** Skybridge and RentFlow pass everything, which is a reason to trust the checks rather than expect every vendor to fail.
- **A clean result is possible.** ShredRight publishes a locked-down record even though it barely sends email, which is the right practice.

## What a recruiter or auditor should know about the design

- **No network needed for the demo or the tests.** The checks read DNS answers from a "DNS source". The demo and every test use simulated records, so results are identical on every run. This is why `.example` domains are used.
- **"Could not check" is not "failed".** A timeout produces ERROR. A domain that does not exist at all is reported as such in live mode, not as "no SPF and no DMARC". Mixing these up would create false findings.
- **Every result carries a stable rule ID** (for example `DMARC-003`), so results can be compared over time and scored in Phase 3.

## Limits

- **Lookup count is a minimum.** The `a` and `mx` mechanisms can trigger extra hidden lookups that are not counted, so a record that shows 10 could really need more.
- **Records are read, not tested.** The checks do not send mail to prove it is accepted or rejected.
- **DKIM is not checked.** DKIM keys live under a "selector" name that is chosen by the sender and cannot be guessed reliably from outside.
- **DMARC is read at the exact domain given.** It does not fall back to a parent domain.
- **Simulated data is a model, not a measurement.** The simulated records show that the checks detect each problem; they do not describe any real company.

## Using live mode safely

```
python -m src.checks.runner --live yourdomain.com
```

Live mode sends ordinary public DNS TXT lookups, the same ones any mail server makes. Use it only on **domains you own** or on large, well-known public domains. It does not probe servers, open connections to the domain, or send email.

## Framework alignment

This supports ongoing monitoring of suppliers, as described in NIST CSF 2.0 (Supply Chain Risk Management, GV.SC) and CIS Controls v8 (Control 15, Service Provider Management). It is an independent portfolio project and not an official implementation of either framework.
