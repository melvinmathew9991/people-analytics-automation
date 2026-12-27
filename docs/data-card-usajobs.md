# Data card: US federal job announcements

## Source

U.S. General Services Administration, [Federal Hiring Assessments and Selection Outcome Dataset](https://catalog.data.gov/dataset/federal-hiring-assessments-and-selection-outcome-dataset),
on data.gov. Downloaded 27 December 2026.

| File | Announcements opened |
|---|---|
| Fiscal years 2020 and 2021 | October 2019 to September 2021 |
| Fiscal years 2022 and 2023 | October 2021 to September 2023 |
| Fiscal year 2024, first quarter | October to December 2023 |

1,161,779 announcements of the 24 largest agencies, as of 31 December 2023. No newer release was found.

**Terms.** Published by the US government with public access. The source is named in every published summary.

**Privacy.** One row is a job announcement. There is nothing about applicants except their number, so no small-group rule is needed; agencies and occupations with under 100
announcements are left out because their figures would jump around.

## Definitions

`python -m pa usajobs` (`src/pa/usajobs.py`), about 260 MB to download, 16 MB kept. DuckDB fetches its spreadsheet reader the first time.

- **Someone selected:** the agency recorded at least one selection from the announcement. That is the hiring manager's choice from the list of candidates, **not an offer or a start date**.
- **Settled:** closed at least 180 days before the end of the data. Later announcements look unsuccessful only because they are recent: 42% have a selection in the last quarter,
  against 54% two quarters earlier. Outcomes are shown for settled ones only.
- **Latest year:** closed 5 July 2022 to 4 July 2023.
- **Who may apply:** the widest group named in the announcement.

## Rows left out

| Reason | Announcements |
|---|---|
| Closed after the date of the data | 13,796 |
| Number of applications missing | 2,037 |
| Closing date missing, before the opening date, or over a year later | 180 |
| **Used** | **1,145,766** |

## Limits

- **No selection does not always mean an empty job.** The same job is often announced twice, for the public and for federal employees, and filled through one of them.
- **No interviews and no offers,** so this is not a full hiring funnel, and nothing here says how long hiring took.
- **The model leaves out announcements without any application** (4% of the latest year). They cannot end in a selection, and counting them would flatter it.
- **Links are not causes.** Announcements with more applications succeed more often, but the kind of job differs too.
- Intervals draw whole bureaus, because announcements of one bureau are alike.
