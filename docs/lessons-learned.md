# Lessons Learned

A running log of problems hit while building VendorLens and what was changed because of them. Newest phase first.

## Phase 6: Fix and remeasure

### Hold time still, or the comparison is not fair

A natural design is to date each fix: DMARC on the 11th, the questionnaire on the 18th, and so on. But moving the date forward changes other things too. By mid-February another vendor's questionnaire has expired, and its score changes. The result would mix the effect of Keystone's fixes with the effect of the calendar. The scenario measures every step as of the same date, and a check confirms that every other vendor's score is identical before and after. If that check failed, the numbers could not be trusted.

### A fix has side effects the estimate does not show

The ranking said publishing a DMARC record was worth -6.4 points. Doing it moved the score by -4.5. Until a DMARC record exists, the rules about its policy cannot be tested. The new record starts at `p=none`, which is a warning, so a new finding appears and takes some of the credit back. The estimate in a ranking assumes a finding turns into a pass and nothing else changes. The report now lists every finding that changed, including ones that were "not tested" before, and the methodology says driver numbers are first-order.

### Say when a result is borderline

After all five fixes Keystone scores 49.4, and the High cut-off is 50. Printing "Critical to Medium" alone would be true and misleading, because one weaker answer reverses it. The report now adds a borderline note whenever a score is within one point of a cut-off. The same idea came up in Phase 3, where the sensitivity runs showed the ranking was solid and the label was not.

### The first run where no planted bug survived

17 bugs were introduced into the new code (dropping a copy, an off-by-one at a cut-off, skipping validation, hiding a change in another vendor's score) and the tests caught every one. In Phases 4 and 5 a bug survived the first run and led to a new test. Here, the tests were written with those cases in mind from the start, including the check that would notice if a fix changed an unrelated vendor.

### A stale answer is still counted

After DMARC is enforced, the questionnaire still says "partial" to the DMARC question, and it still shows as a small open item. The answer was true when it was given, and nothing triggers a re-ask. This is documented as a limit instead of patched, because the right fix is a process decision (re-check when the technical evidence changes), not a scoring one.

## Phase 5: Dashboard and executive summary

### A chart can be wrong without any error

**What happened.** The first version of the overview chart drew the lines but none of the dots. There was no error and all the tests passed. The cause was a data-reshaping step that listed the same column twice, so the chart quietly had nothing to plot for the dots. In the same chart, half of the vendor names were being hidden because the labels collided, and long names were cut off with "...".

**How it was found.** By opening the page in a browser and looking at it. No test of the numbers could have caught it, because the numbers were right and only the picture was wrong.

**The fix.** Reshape the data correctly, show every label, and add a legend. Every tab was then checked again by eye.

**Takeaway.** Tests prove the logic. Only looking proves the picture. Do both for anything people will read as a chart.

### A table that says nothing should be removed

An early idea was a table of "vendors whose rating differs from their tier". On the sample data it listed 7 of 15 vendors, all marked "lower". That is not insight: the tier cut-offs (80, 55, 35) and the rating cut-offs (70, 50, 30) are different scales, and controls always reduce risk, so most vendors move. The table was removed. A feature that is always true tells the reader nothing.

### "What if" has to re-run the model

Choosing several fixes at once cannot be done by adding up the single-fix numbers, because the technical gap has a ceiling and the sources are averaged. The dashboard scores the vendor again with the chosen items fixed. Tests confirm that one fix matches the number already shown in the ranking, that fixing more never raises a score, and that fixing everything reaches the floor of 60% of inherent risk for every vendor.

### Keep the drawing code thin

All the numbers live in `data.py`, and the Streamlit file only draws them. That made 40 tests possible without a browser, and it means the dashboard and the command-line tools cannot disagree. The summary reuses the same layer, so it is generated, not written by hand.

### Mutation testing found a gap, again

One of the 13 deliberate bugs survived: dropping the "renewal date is not in the past" condition. The sample data has no past renewal, so nothing exercised it. A test with a contract that renewed yesterday and one that renews today now covers the boundary.

## Phase 4: Questionnaire and review tracker

### A check that could not run is not a contradiction

**What happened.** The first version of the "evidence beats claims" rule treated any non-passing finding as proof that a vendor's "yes" was wrong. That included ERROR, which means the DNS lookup failed. A timeout would have marked an honest vendor as a liar.

**The fix.** Only WARN and FAIL contradict a claim. An ERROR leaves the claim standing. A test covers it, and one of the deliberately planted bugs (adding ERROR back into the rule) is caught by that test.

**Takeaway.** This is the Phase 2 lesson again: keep "I could not tell" separate from "it is wrong", in every new feature that touches evidence.

### Answers expire, and expiry can change a rating

LedgerWorks went from Medium (42.8) to High (53.8) when the questionnaire was added, with no change in its real security. Its response from October 2025 passed its one-year due date, and an expired response is treated as none. This looked odd at first. It is the intended result: the score reflects what the firm can currently *show*, not what was true a year ago. The documentation says so, and the tracker flags the expired response.

### A "fix" can be a guess

Fixing a DMARC record has a known payoff. Getting a missing questionnaire answered does not, because nobody knows what the vendor will say. The risk tool first showed "-12.8" as if it were certain. Those drivers are now marked `best_case`, printed as "up to -12.8", and explained in the methodology. Showing a best case as a fact would have been the kind of quiet overstatement that makes a risk score untrustworthy.

### The same weakness can be counted twice

The questionnaire asks about DMARC (Q19) and the technical checks measure DMARC. A vendor with a weak policy is penalized in both. Removing the question would lose a useful cross-check, so it stays, and the size of the overlap was measured instead: 3 of 51 questionnaire points, and 0.9 points on PropertyPilot's 60.5 score. It is listed under Limits in [scoring-methodology.md](scoring-methodology.md).

### Adding a source meant rewriting Phase 3's expectations

Adding the third evidence source changed 11 Phase 3 tests, because the right answers changed (Keystone moved from 71.0 to 74.9, the counts from 1/3/8/3 to 1/4/7/3). The tests were edited deliberately, one by one, to match numbers worked out by hand, not regenerated from the program's output. The sensitivity check was then re-run (36 combinations, Keystone first in all 36, Critical in 33).

## Phase 3: Scoring

> Numbers in this section are from Phase 3, before the questionnaire was added. See Phase 4 above for how they changed.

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
