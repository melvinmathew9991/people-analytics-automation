# Data card: Montgomery County, MD employee salaries (real-data pay-equity check)

## Source

Montgomery County, Maryland (USA), open data portal, https://data.montgomerycountymd.gov —
"Employee Salaries - YYYY" datasets, 2019–2025 (discovered through the portal's catalog API). One row
per active, permanent county employee: department, division, gender, base salary, overtime and
longevity pay, grade. No names or IDs.

**Licence: none stated** on the datasets. County employee salaries are public records in Maryland, so
this project uses them for analysis only, caches the yearly CSVs in `data/raw/mcg/` (gitignored), and
publishes only aggregates (`data/outputs/mcg/`). Check the portal's terms of use before republishing
anything derived from it.

Attribution used in outputs: *Source: Montgomery County, Maryland, open data portal
(https://data.montgomerycountymd.gov), Employee Salaries datasets; analysed and aggregated by this project.*

## Method

The synthetic track's pay-equity function (`pa.models.pay_equity.gap_estimate`), unchanged:

- Category = **pay grade**, the county's own job-evaluation level (the "work of equal value" unit).
- Within each grade: OLS of log base salary on female + department, HC3 robust 95% intervals
  (HC1 fallback); people alone in their department within a grade are left out (they carry no
  information on the gap and would break HC3). Gap = 1 − exp(coefficient); positive = women paid less.
- 5% flag on the point estimate, as in the synthetic track and the EU Pay Transparency Directive's
  trigger; `evidence` says whether the interval excludes zero. Grades with fewer than 10 women or
  10 men are suppressed.
- Organisation-wide gap per year: log pay on female + grade + department fixed effects.

## Limits

- **No tenure, step, hours or FTE.** Base salary within a grade rises with steps (seniority), so part
  of any gap may be a tenure difference; part-time staff look underpaid. A sensitivity drops pay under
  half the grade median.
- **Binary gender field** (F/M) as published.
- Base salary only: overtime and longevity pay are left out.
- One public employer: a check of the method on real data, not a statement about pay equity in
  general or a legal assessment of the county.
