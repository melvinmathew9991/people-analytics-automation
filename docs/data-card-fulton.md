# Data card: Fulton County, GA positions and separations

## Source

Fulton County Government, Georgia (USA), open data portal, https://sharefulton.fultoncountyga.gov. Downloaded 26 December 2026.

| File | Dataset | Rows used | Period |
|---|---|---|---|
| Established Positions per Week | [`99kf-rspa`](https://sharefulton.fultoncountyga.gov/d/99kf-rspa) | 1,310,739 | 247 weekly reports, 27 Sep 2021 – 21 Dec 2026 |
| Separations | [`pvp8-8nav`](https://sharefulton.fultoncountyga.gov/d/pvp8-8nav) | 4,049 of 30,955 | From September 2021 |
| Personnel Metrics by Month per Department | [`bx9e-srw3`](https://sharefulton.fultoncountyga.gov/d/bx9e-srw3) | 6,963 | January 2022 – December 2026 |

**Licence: Creative Commons Attribution 4.0 (CC BY 4.0)**, stated in the metadata of all three. Reuse needs attribution, given in every published summary.

**Privacy.** The files hold no names, but a separation row describes one person, and some titles and unit names point to a single office holder. Salary, hire
date, title and unit are therefore not downloaded. Rows stay in `data/raw/fulton/` (not in git); only aggregates are published. No attempt is made to identify
anyone. A post usually has one person in it, so no prediction is made per post.

## Definitions

`python -m pa fulton` (`src/pa/fulton.py`), about one minute with the download.

- **Post:** paid from the regular-salaries account (1000) and not marked temporary. The county uses the same rule: it leaves out time-limited posts.
- **Filled, vacant:** exactly one person, or nobody, in the first weekly report of the month. About 12 posts shared by several people count as neither, as in
  the county's figures.
- **Vacancy rate:** vacant ÷ (filled + vacant). The county's own `vacancy_rate` divides by filled posts only, so it is higher.
- **Exits:** separations of permanent staff, for any reason, as the county counts them.
- **Reason:** the county's overlapping action and reason texts, reduced to six plain groups. "Unclear" holds codes that give no reason, such as "outstanding
  balance", and a few entries that are not exits, such as declined offers.
- **Time to refill:** from the week a filled post turns vacant to the week it is filled again (Kaplan-Meier). Posts still vacant, or abolished while vacant,
  count as not refilled so far.
- **Department outlook:** resignations expected in the next six months, from a blend of the department's past year and the county rate. Shown only as lower,
  about the same or higher.

## Reconciliation with the county's own monthly figures

| Figure | Months compared | Exactly equal | Largest gap |
|---|---|---|---|
| Exits | 60 | 60 | 0 |
| Filled posts | 58 | 38 | 5.5% (September 2026); otherwise at most 3 posts |
| Vacant posts | 58 | 48 | 1.3% (7 posts) |

The run stops and publishes nothing if the typical (median) gap passes 1%.

## Data problems found and how they are handled

- **Seven broken reports, 10 August to 21 September 2026.** The pay account is blank for about 4,450 posts, nearly every filled one. Taken as they are, the county would seem to have almost
  no staff. The account is restored from the same post's nearest good report. Filled posts then run smoothly from 4,182 to 4,224.
- **The county's own September 2026 figure looks wrong.** It shows 4,443 filled posts, between 4,168 in August and 4,210 in October. This project has 4,197
  for the same week, and the difference is left visible above.
- **A sudden jump stops the run.** If filled posts change by more than 10% between two reports, nothing is published.
- **Missing weeks.** No report between 29 April and 16 July 2024. Vacancies that began in that gap are dated to its middle, so they can be wrong by up to 39
  days. Leaving them out does not change the median. The forecast test fills May and June 2024 with a straight line.
- **Permanent or temporary is blank before March 2023.** The pay account decides there.

## Limits

- **Recent exits may still be added.** The county's own figures have the same gap, so it cannot be measured here.
- **Time to refill is not time to hire.** It includes the decision to refill, and posts held empty on purpose are not marked as such.
- **Abolished posts** (625 of 6,093 vacancies) are treated as if they could still have been refilled, so the refilled shares apply to posts that stay open.
- **Intervals for time to refill are slightly too narrow:** the same post can appear more than once.
- **No gender, age or pay is used,** so nothing here tests fairness.
- One public employer: a check of the methods on real data, not a statement about other workforces.
