# Data card: County of Marin, CA employee records (real-data attrition check)

## Source

County of Marin, California (USA), open data portal, https://data.marincounty.gov — two files:

| File | Dataset | Rows | Employees | Year-end snapshots |
|---|---|---|---|---|
| Employee Jobs and Attributes 2013-2020 | [`jd8p-5ykr`](https://data.marincounty.gov/d/jd8p-5ykr) | 18,034 | 3,639 | 2013–2020 |
| Employee Jobs and Attributes | [`w7aq-ay3z`](https://data.marincounty.gov/d/w7aq-ay3z) | 11,869 | 2,970 | 2022–2025, plus Nov 2026 |

One row per regular-hire employee per snapshot: masked employee number (the county's own masking),
hire, termination and (newer file) promotion dates, termination reason, department, job class,
management level, gender, ethnicity, age range. No names.

**Licence: Open Database License (ODbL) 1.0**, stated in both datasets' metadata. Reuse needs
attribution; a *database* derived from it and made public must carry the same licence. This project
keeps the rows in `data/raw/marin/` (gitignored) and publishes only aggregates (`data/outputs/marin/`).
No attempt is made to identify anyone or to link the records to another source.

## Method

`python -m pa marin` (`src/pa/marin.py`) uses the synthetic track's attrition method: same estimators and
hyperparameters (nothing tuned on this data), a time split, and the same model-selection rule. The model is chosen on the last training year (2016 and 2023), before any test figure exists;
until 28 December 2026 it was chosen on the test years. The choice, logistic regression, is the same.

- **Label:** voluntary exit, not retirement, in the 12 months after a year-end snapshot (the synthetic
  track uses six months; this data is yearly).
- **Split:** 2013–2020 trains on year-ends 2013–2016 and tests on 2017–2019; 2022–2026 trains on 2022–2023
  and tests on 2024. No training label window overlaps a test window.
- **Features:** tenure, department, job class, management level, plus hire origin and a pre-2013 hire flag
  (older file) or promotion in the last 12 months (newer file). Gender, ethnicity and age are used only
  in the fairness check, after scoring.
- **Suppression:** groups under 10 people, and observed results resting on under 10 exits, are blank.

## Data problems found and how they are handled

- **Future information in the older file.** 2,380 rows for people still employed already show their
  later termination date. Termination fields build the label and are then dropped.
- **2021 is almost missing.** The files have different codings and only 14 exits dated 2021, so they are
  modelled separately and no rate is given for the 2020 or 2021 year-ends.
- **Active after leaving.** In the newer file 180 rows are flagged active after a recorded exit with no later
  hire date. They are treated as having left.
- **Unknown outcomes.** 49 people in the older file (42 at year-end 2018) vanish with no exit record. They
  are excluded, not counted as stayers.
- **Tenure and the leakage screen.** Tenure alone passes the 0.35 Gini limit in the newer file (0.386). It was
  reviewed and allowed up to 0.50 for tenure only: exits fall steadily with tenure (7.1% in year one, 1.0%
  after ten), OPM shows the same shape, and first-recorded hire dates give 0.385.

## Limits

- **No pay, manager, engagement or performance data**, so this tests a smaller model than the synthetic one.
- **Hire dates before 2013 are masked** as 31 Dec 2012 in the older file, so tenure is a lower bound there.
- **Few exits:** 285 in the older test period, 43 in the newer one. Read the newer results as indicative.
- **Gender and age are increasingly blank** in the newer file (253 blank gender rows at year-end 2025, none in 2022).
- The older test period's last window is 2020, the first pandemic year.
- One public employer: a check of the method on real data, not a statement about other workforces.
