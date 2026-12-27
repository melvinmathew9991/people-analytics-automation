# Sprint 19 review: real data first

27 December 2026 · Branch `sprint-19-real-data`

**Goal:** a visitor sees findings from real data first. The dashboard used to open on the simulated company, with the real sources in the last tab.

| D16 | Result | Evidence |
|---|---|---|
| Survey scores match the published ones | All four within 0.5 points | [Data card](../data-card-fevs.md); the run stops at a difference over 1 point |
| New models tested on a later period | Survey: trained on 2023, tested on 2024. Hiring: trained to July 2022, tested on the year after | [Results](../results.md#real-data-us-federal-employee-survey) |
| Simulated company confined to one labelled tab | Product demo, with a notice above its inner tabs | `tests/test_app.py` |

## Found on the way

- **A flattering figure.** The first hiring model counted announcements nobody applied to. They always end without a selection, so "90% of the lowest tenth fail" was partly
  arithmetic. Without them it is 79%, against 43% of all, and that is what is published.
- **The leakage check stopped the survey model.** Six opinion topics are strong predictors on their own. They come from the same questionnaire as the question about
  leaving, not from later information. The limit was raised for those topics after review, and the result is described as an association, not a forecast.
- **Recent announcements look unsuccessful.** Outcomes are shown only for those closed at least 180 days before the data ends.
- **A test depended on the order of the tests** (run ID in the logs). Fixed.

## Choices

- **Sources are never combined.** They are different employers and dates.
- **DuckDB reads the spreadsheets,** so no new library was added.
- **The simulated company stays,** because no public source links pay, managers, engagement, hiring and exits for the same people, and the monthly pipeline needs such data.

## Limits

- Two of the six sources stop earlier than the others: the survey in 2024, the job announcements in December 2023.
- There is no commissioning client. The project says so in its [brief](../project-brief.md).
