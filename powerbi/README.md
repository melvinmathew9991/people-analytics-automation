# Power BI report: build guide

The pipeline exports a star schema to `data/powerbi/` as CSV. The report file (`.pbix`) has not been built yet.
This guide gives the model, pages and checks for building it in Power BI Desktop, which runs only on Windows.

Run `python -m pa run` first (or use the committed `data/powerbi/` extracts).

## 1. Load

Get Data → Text/CSV, load every file in `data/powerbi/`. In Power Query set:

- `month`, `month_end`, `as_of`: Date
- `suppressed`: True/False
- rates and money columns: Decimal number

## 2. Model (star schema)

| From (many) | To (one) | Key |
|---|---|---|
| fct_unit_month | dim_date | month |
| fct_unit_month | dim_org | org_unit |
| fct_unit_year | dim_date | month (last month of the 12-month period) |
| fct_unit_year | dim_org | org_unit |
| fct_team_risk | dim_org | org_unit |
| fct_pay_equity | dim_job | category → job_category |
| dim_org | dim_location | country |

All relationships single direction, dimension filters fact. `fct_kpi` and `fct_headcount_forecast`
(business-unit grain) and `fct_funnel` and `fct_source_quality` (company grain) stay disconnected. The
measures read company and business-unit rates from `fct_kpi`, so they match the other outputs exactly.

**Blank means hidden, not zero.** Counts of 1–9 people are blank, and where only one team in a business unit
would be blank, the next smallest is hidden too. So do not add up `fct_unit_year` counts to get a business-unit
or company total: use `fct_kpi`. There is no requisition table, because each filled requisition is one person's hire. Hide every key column on the fact side.

Add the measures in [measures.md](measures.md).

## 3. Pages

1. **Workforce overview**: cards for Headcount, Voluntary Attrition 12M (with LY), Regretted
   Attrition 12M; line of Voluntary Attrition 12M by month; matrix of Team Attrition by team and period;
   slicers for business unit and month.
2. **Talent acquisition**: funnel visual (applications → screened → interviewed → offered → hired)
   from `fct_funnel` (by year and source, company level); Internal Fill Rate, Median Days to Fill, Offer Acceptance, Cost per External
   Hire cards; `fct_source_quality` table (90-day and 1-year retention by source).
3. **Risk and equity**: team table from `fct_team_risk` with conditional formatting on `band`;
   bar chart of `adjusted_gap_pct` by category with a 5% constant line; Pay Categories Flagged card.

Every page carries a text box: "Synthetic data. No real organisation or person."

## 4. Check before sharing

- Voluntary Attrition 12M for the company in the latest month equals the `All` row of
  `voluntary_attrition_12m` in `fct_kpi.csv`.
- The headcount forecast is a flat line for every unit: the reference run publishes "no change". That is not an error.
- No visual shows a group or a count under 10 people (the extracts are already blank there).
- Save screenshots of the three pages to `powerbi/screenshots/` for the README.
