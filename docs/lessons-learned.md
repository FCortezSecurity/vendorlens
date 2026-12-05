# Lessons Learned

A running log of problems hit while building VendorLens and what was changed because of them. Newest phase first.

## Phase 3: Scoring

### A vendor with perfect controls can still be rated High

**What happened.** The first ranking put Skybridge Workspace (the email platform, inherent risk 100) second, with a High rating and "Biggest driver: none". It looked like a bug: how can a vendor with nothing wrong be a top risk?

**What it really was.** The model deliberately caps the credit for controls at 40%, so perfect controls leave 60% of inherent risk. A vendor that holds everything stays High because of what it *could* do, not because of anything it did wrong.

**The fix.** The code was correct and the output was misleading. The empty column now reads "no open findings (risk comes from impact)", and the methodology explains that the rating shows remaining exposure while the fix column shows what can be improved. For a vendor like this the right response is contingency planning (backups, an exit plan), not chasing the vendor.

**Takeaway.** A score that mixes two ideas, exposure and fixability, needs to show both, or readers will assume it is wrong.

### The ranking is robust, the "Critical" label is not

Keystone scored 71.0, one point above the Critical cut-off of 70. Re-running the model under 27 different combinations of assumptions showed Keystone **ranked first every time** but **rated Critical in only 18 of 27**. The documentation now says so. The cut-offs are judgment calls, and a result that sits next to one should be described as borderline rather than presented as certain.

### Tests that pass on the first run prove little

All 174 tests passed immediately, which proves nothing unless the tests can fail. Seven bugs were introduced into the scoring code by hand and the tests caught every one. That is the evidence that the test suite is checking the logic and not just agreeing with it.

## Phase 2: SPF and DMARC checks

### A DNS lookup that returns nothing can mean three different things

**What happened.** The first version of live mode treated "no records came back" as "this domain has no SPF or DMARC record". While testing in an environment whose DNS blocked lookups, a real, well-known domain came back as *"No SPF record published"* and *"No DMARC record published"*. Both were wrong. The network was refusing to answer, not the domain.

**Why it matters.** A vendor risk tool that invents failures is worse than no tool. A false "this vendor has no DMARC" could trigger a pointless escalation, or teach people to ignore the tool.

**The fix.**
- Live mode now checks that the domain exists at all before running anything. A domain that does not exist (a typo, or DNS being blocked) is reported as exactly that, with a non-zero exit code, and no SPF or DMARC findings are created.
- Real DNS failures such as timeouts produce an **ERROR** result, separate from PASS and FAIL.
- Tests cover each case using a fake resolver, so the behavior is checked without any network.

**Takeaway.** For every check, decide up front what "I could not tell" looks like, and keep it separate from "it is missing".

### Counting SPF lookups means following the includes

An SPF record that looks short can still be over the 10-lookup limit, because every `include:` brings in the lookups of the record it points to. A simple count of the top-level record would have missed the over-limit vendor in the sample data (it shows 6 at the top level and 14 once includes are followed). The check follows includes recursively, with loop protection so that two records that include each other cannot run forever. The remaining limit, hidden lookups from `a` and `mx`, is documented in [email-authentication-checks.md](email-authentication-checks.md).

### Passing domain names on the command line

A domain beginning with a dash, such as `-bad.com`, is read by the command-line parser as an option rather than a value, so it never reached the validator. The test now passes values as `--live=VALUE`. Domain names are validated before any lookup is made.
