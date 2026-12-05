# Lessons Learned

A running log of problems hit while building VendorLens and what was changed because of them. New entries go at the top of each phase.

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
