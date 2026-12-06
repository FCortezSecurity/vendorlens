# Dashboard and Executive Summary

> The vendors, answers, and dates shown are **simulated**. See [firm-profile.md](firm-profile.md).

## Why a dashboard

The command-line tools answer questions one at a time. A manager does not want to run commands. They want to open one page, see which vendor is the problem, and understand why. The dashboard puts the whole program on one page, and the executive summary turns it into something that can be pasted into an email.

## Running it

```
pip install -r requirements-dashboard.txt
streamlit run src/dashboard/app.py
```

The page opens at http://localhost:8501. Everything runs on your own machine and reads the sample data in `data/`. Nothing is sent anywhere.

## The pages

| Tab | Question it answers | What is on it |
|---|---|---|
| **Overview** | Which vendors should we worry about first? | Counts at each rating, a chart of inherent versus residual risk for every vendor, and a sortable table with the biggest fix for each |
| **Vendor detail** | Why is this vendor rated this way, and what would change it? | The score, the three evidence sources with their gaps, review flags, a "what if we fixed something?" tool, the technical findings and the questionnaire answers |
| **Review tracker** | Who do we need to chase? | The review state of every vendor, and who needs attention and why |
| **Remediation** | If the worst vendor fixes things, does the score come down? | The five fixes applied one at a time, a chart of the score after each, and what did not change (see [remediation-demo.md](remediation-demo.md)) |
| **Executive summary** | What would I tell my manager? | A one-page brief with a download button |
| **How it works** | How is a score made? | The model in four steps |

The **report date** in the sidebar is the most useful control for a demo. Move it forward and reviews become overdue, questionnaires expire, and scores and ratings change.

### The overview chart

Each vendor has two dots joined by a line. The grey dot is inherent risk (what the vendor could cost the firm). The blue dot is residual risk (what is left after crediting its controls). A long line means the vendor has earned a lot of credit. A short line means it has earned little, which is the case for a vendor with weak or missing evidence. Dashed lines mark the rating cut-offs at 30, 50 and 70.

### What if we fixed something?

On the vendor page, pick any of the open items and the dashboard shows the new score and rating. For Keystone Title & Escrow, choosing all four items (the missing questionnaire, no DMARC record, the `?all` SPF rule and no SOC 2 report) takes the score from 74.9 to 48.0 and the rating from Critical to Medium.

Two details matter:

- **It re-runs the model.** Fixing several things at once is not always the sum of fixing each one alone, so the tool scores the vendor again with the chosen items fixed. It does not add up the numbers.
- **Some fixes are a best case.** Fixing the missing questionnaire assumes the vendor answers perfectly. Choosing it alone gives 62.1 (High), and the page says that part is a best case.

## The executive summary

```
python -m src.reporting.summary                     print it
python -m src.reporting.summary --out summary.md    save it as Markdown
python -m src.reporting.summary --as-of 2027-03-01  use a different date
```

It has six short sections:

1. **Bottom line.** How many vendors at each rating, and who needs action now.
2. **Act now.** For each Critical vendor: the biggest fixes with their numbers, where the score would land if everything were fixed, and the review status.
3. **Rated High.** One line each. A vendor with nothing worth fixing (its biggest fix is under 1 point) is told to plan for the exposure with backups, an exit plan and monitoring, instead of being chased.
4. **Follow-up.** Questionnaires not returned, reviews overdue or due soon, claims the evidence contradicts, and contracts renewing within 90 days.
5. **Decisions for the executive sponsor.** What someone senior needs to decide.
6. **How to read these numbers.** Three lines of limits, so nobody mistakes a score for a probability.

It fits on about one page. Nothing in it is typed by hand: every number and name is computed by the same code the rest of VendorLens uses, so the summary cannot disagree with the dashboard.

## How it is built

```
src/dashboard/data.py     all the numbers, in plain Python (no Streamlit)
src/dashboard/app.py      draws the pages
src/reporting/summary.py  the executive summary
```

The Streamlit file only draws. Everything it shows comes from `data.py`, which calls the same functions as the command-line tools. This has three benefits: the dashboard cannot show a number the command-line tools would not, the logic can be tested without a browser, and the summary and the dashboard share one source.

## How it was checked

- **Data layer and summary:** 40 tests cover the table, the rating counts, the what-if tool (including that fixing more never makes a score worse, and that fixing everything reaches the floor for every vendor) and every section of the summary.
- **The page itself:** 14 tests load the real Streamlit page and check that it runs without errors, that the counts are right, that choosing a vendor or fixes changes what is shown, and that moving the report date changes the tracker. These are skipped if Streamlit is not installed, so the core tests never depend on it.
- **Deliberate bugs:** 13 bugs were introduced into the new code by hand (for example, a flipped sign on the control credit, ignoring the best-case marker, and counting a contract that renewed yesterday). One survived at first: nothing tested a renewal date in the past. A test was added for it, and the bug is now caught.
- **Looked at in a browser.** Every tab was opened in a real browser. This found problems that no test would have, listed in [lessons-learned.md](lessons-learned.md).

## Limits

- **It reads the sample files.** There is no upload, login or database. A real program would connect it to a vendor inventory and a questionnaire portal.
- **One user, one machine.** It is a local tool, not a hosted service, and it has no access control.
- **The what-if tool is a planning aid.** It shows what the model would say if something were fixed, not whether the vendor will do it.
