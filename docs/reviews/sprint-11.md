# Sprint 11 review: Fulton County data

26 December 2026 · Branch `sprint-11-fulton-data`

**Goal:** the methods are tested on real vacancies and separations.

| Deliverable | Result | Evidence |
|---|---|---|
| D11 Totals reconcile to the county's own monthly metrics | Exits equal in all 60 months; filled posts within 3 of about 4,100 in 57 of 58 months, vacant posts within 7. The other month is an error in the county's figure | `data/outputs/fulton/fulton_summary.json` |
| D11 Data card written | Source, licence, definitions, problems and limits | [Data card](../data-card-fulton.md) |

## What the data shows

| Question | Answer |
|---|---|
| How long do posts stay empty? | Half are refilled within 119 days; 39% within 90 days, 89% within a year |
| Is it improving? | Vacancy rate fell from 21% (January 2022) to 11% (December 2026). Resignations fell from 15.1% to 9.3% a year |
| Why do people leave? | About two in three exits are resignations |
| Does a department's past predict its resignations? | Yes. Using it beats one county-wide rate, and blending the two beats either alone. The ranking is only moderate (correlation 0.47) |
| Can headcount be forecast six months ahead? | No method beat "no change", as in the federal data |

## Choices

- **No prediction per post.** A post usually has one person in it, so a post score would be a personal score.
- **The outlook is a band.** An expected number could be turned back into the count of past resignations.
- **Three simple methods, no machine learning.** With about 50 departments and seven half-years there is too little data to justify more.
- **Salary, hire date, title and unit are not downloaded.**

## Found on the way

- **Seven weekly reports are broken** (August and September 2026): the pay account is blank for almost every filled post. Before the repair, the median-based reconciliation
  still passed, turnover read 14.9% instead of 13.7%, and the forecast test was meaningless. The run now repairs such reports, and stops on any jump over 10%.
- **A weakness in the shared small-count rule.** When one small count is hidden, the rule hides the next smallest as well, but that can be a zero, and then the
  hidden cells still add up to under 10 people. Fulton uses a stricter rule. In a full-size simulated run it happens three times (KPI and Power BI tables);
  the federal and Marin tables are not affected. It was logged as A13 and [fixed afterwards](sprint-14.md#added-after-sprint-11-a-stricter-second-step).

## Limits

- The best of the three outlook methods was picked on the same seven half-years that measure it, so its lead is slightly flattering.
- The refill times, reasons and rates describe one county.
