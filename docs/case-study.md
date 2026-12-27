# Case study: what public records say about keeping, hiring and paying people

Melvin Mathew · December 2026 · [Live dashboard](https://people-analytics-automation.streamlit.app/) · [Full results](results.md)

## In short

- **Question.** HR teams are asked who will leave, why jobs stay empty and whether pay is fair. How much of that can data really answer?
- **Approach.** Six public sources on US federal and county employees, with every model tested on a later period than it was trained on.
- **Answer.** Data is good at showing where to look: new starters, trust in senior leaders, job ads with few applicants. It is poor at naming who
  will resign or how many people there will be in six months.
- **Product.** A monthly pipeline that turns HR exports into checked figures, a dashboard, a report pack and alerts.

This is an independent project. No organisation commissioned it, and it is not affiliated with those whose data it uses.

## The data

| Source | Covers | Used for |
|---|---|---|
| US federal workforce (OPM) | About 2 million employees, monthly, October 2021 to October 2026 | Headcount, quits, retirements |
| US federal employee survey | 674,207 answers in 2024, and the 2023 survey | Engagement, intention to leave |
| US federal job announcements | 1,145,766 announcements | Applications, whether anyone was selected |
| Marin County, California | Employee records with masked IDs | Predicting resignations |
| Montgomery County, Maryland | About 10,000 salaries a year, 2019 to 2025 | Pay gap between women and men |
| Fulton County, Georgia | Every regular post in 247 weekly reports | Vacancies, time to refill, resignations |

They are different employers and dates, so they are never combined.

## What the data shows

**1. The first years matter most.** In the federal workforce the yearly quit rate is 18.8% in the first year of service, 8.8% at 1 to 2 years and 1.0% after
20 years.

**2. Trust in leaders goes with staying.** Half (50%) of federal employees who rate senior leaders low are looking for another job, against 14% of those who rate
them high. For the direct supervisor it is 54.5% against 18.5%, and for pay 42% against 16%. This is a link, not proof of cause.

**3. Almost half of job ads end with nobody selected.** That is 46% of the 323,914 federal announcements closed in the year to July 2023. With 1 to 4 applications, 35%
led to a selection; with 50 to 99, 70% did.

**4. Empty posts stay empty for months.** At Fulton County half of vacated posts were refilled within 119 days, and 89% within a year.

**5. A pay gap can depend on the comparison.** At Montgomery County women earned 1.7% less than men in the same grade and department in 2025 (95% range 0.9% to 2.5%).
Comparing within the same division instead, the gap disappears. The data has no length of service, so neither figure settles the question.

## What could be predicted

Each model is compared with the simplest rule that could replace it. Scores are PR-AUC: higher is better, and guessing scores the share of
people or announcements with the outcome. Job ads without any applicant are left out here, because they always fail.

| Question | Guessing | Simple rule | Model | Verdict |
|---|---|---|---|---|
| Who is looking for another job? (survey, 2024) | 0.22 | 0.25, time in government | 0.50 | Useful for groups. It describes the day of the survey, not who will leave |
| Which job ads will lead to a selection? (year to July 2023) | 0.57 | 0.66, number of applications | 0.73 | Useful. Of the tenth rated least likely, 79% ended with nobody selected |
| Who will resign within a year? (Marin County, 2017 to 2019) | 0.05 | 0.08, length of service | 0.09 | Not good enough. No clear gain over length of service, and 88% of those flagged did not resign |
| How many people in six months? (federal and Fulton County) | – | "No change" | – | No method beat "no change" on average |

The resignation model also flagged women who left far more often than men who left (32% against 13%). That and its weak accuracy support the product's rule: it
reports on teams, never on people.

## What an HR team could do with this

1. **Start with new starters.** Track quits in the first two years separately; a company-wide average hides them.
2. **Watch job ads with few applicants** while they are still open, when they can still be extended or rewritten.
3. **Read a pay gap with its range** and with more than one comparison before acting on it.
4. **Plan headcount with scenarios.** The largest federal swing, in 2025, came from policy decisions that no trend could show.
5. **Do not buy or build a "flight risk" list of names** on basic HR records alone. Ask what it adds to length of service.

## The monthly product

No employer publishes pay, managers, engagement, hiring and exits for the same people. The monthly pipeline therefore runs on a **simulated company**, shown in
one labelled tab of the dashboard. It shows that the methods find effects planted in the data, not how accurate they would be at a real employer.

- **Checked:** nine data checks; if one fails, nothing is published and last month's figures stay.
- **Private:** names and IDs are removed on loading, groups under 10 people are hidden, and results are per team.
- **Watched:** alerts when data or the model drifts, and one command to go back to an earlier month.
- **Tested:** 272 automated tests. The method was also run on ten simulated companies it had not seen: the model beat length of service on all ten.
  All three planted pay gaps were found on seven; the other three each missed one,
  and one company had a false flag.

Built with Python, SQL (DuckDB), scikit-learn, LightGBM, Streamlit, FastAPI and GitHub Actions.

## Two mistakes worth sharing

- **A result that was too good.** Of the ads the first hiring model rated least likely to succeed, 90% failed. But it was counting ads with no applicants, which always fail.
  Without them the figure is 79%, against 43% of all ads that had applicants, and that is what is published.
- **A rule that was too simple.** A 5% pay-gap flag, as used in the EU directive, picked out 8 of 49 grades at Montgomery County. Only one of those had a range that excluded zero.
  Every flag now comes with the strength of its evidence.

## Limits

- All six sources are US government employers. Private companies may differ.
- The survey ends in 2024 and the job announcements in December 2023, with no data on interviews or offers.
- Saying you are looking for a job is not leaving, and none of these findings proves a cause.
- The Power BI report is not built yet, and the API is tested but not deployed.
