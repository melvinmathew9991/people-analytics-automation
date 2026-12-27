# Design

Sections 2–6 are the original design. Section 7 says what was built and what was left out.

## 1. Principles

- Answer the HR question first, then show the chart.
- Every number carries its definition (help text in Streamlit, tooltip in Power BI, footnote in the pack).
- Team-level only; any cell under 10 people shows "suppressed (n < 10)".
- A synthetic-data notice on every page that shows the simulated company.
- One colour meaning per colour: neutral blue for values, amber for "watch", red only for a breached threshold. Never colour by gender.

## 2. Streamlit app (main dashboard, public demo)

Built in Python over the warehouse marts. Reads committed demo marts only. Suppression is applied before outputs are written.

| Page | Content |
|---|---|
| Executive overview | Headcount, hires, exits, annualised attrition, regretted attrition, open reqs; 12-month trend; top 5 units by attrition vs band |
| Attrition & retention | Attrition by unit, tenure band, level; survival curves by tenure cohort; top drivers (SHAP summary at team level); units above band |
| Talent acquisition | Funnel by stage, conversion, time-to-hire, cost-per-hire, offer acceptance, hiring-source quality (90-day and 1-year retention, first-review performance of hires by source) |
| Pay equity | Raw vs adjusted gap by job category; categories ≥ 5% flagged; explanation table |
| Mobility & learning | Internal fill rate, promotion rate, time-to-promotion, training completion |
| Workforce plan | Forecast headcount per unit with interval vs plan |
| Data quality | DQ check status, reconciliation results, last refresh |

Filters: date, region, legal entity, org unit, job family. No employee-level filter.

## 3. Power BI report (secondary layer on the same marts)

For teams that report in Power BI. It reads the same mart tables as Streamlit, so the numbers must reconcile.

**Model:** star schema — `fct_employee_month`, `fct_application_stage`, `fct_comp_change` with `dim_date`, `dim_org`, `dim_job`, `dim_location`. `dim_protected` is a separate, restricted table related only to the Pay Equity page. Relationships single-direction, one-to-many from dimensions to facts; a marked date table.

**Pages**

| Page | Content |
|---|---|
| Executive overview | KPI cards, 12-month trend, units vs attrition band |
| Attrition | Attrition by unit, tenure band and level; units above band |
| Pay equity | Raw vs adjusted gap by job category; ≥ 5% flag |

**DAX measures (about 8)**

| Measure | Purpose |
|---|---|
| Headcount | Active employees at period end |
| Exits | Leavers in period |
| Attrition % (rolling 12m) | Exits over 12 months ÷ average headcount, using time intelligence |
| Regretted Attrition % | Same, filtered to regretted exits |
| Time to Hire (median) | Median days, requisition open to offer accepted |
| Cost per Hire | Total hiring cost ÷ hires |
| Raw Gap % | Mean pay difference by gender within category |
| Adjusted Gap Flag | Imported adjusted gap from the pay-equity mart, flag ≥ 5% |

Deliverables in `powerbi/`: the `.pbix`, `measures.md` (every DAX measure with its definition), a model-view screenshot, page screenshots and a short screen recording. "Publish to web" needs a work or school account, so the live demo stays on Streamlit.

## 4. Monthly HRBP report pack

One pack per business unit, HTML and PDF, 3–4 pages:

1. Headline: three sentences (what changed, why it matters, what to look at).
2. KPI table vs last month and last year, with bands.
3. Attrition: unit trend, drivers at team level, any alert raised.
4. Hiring: open reqs, time-to-hire, funnel bottleneck.
5. Notes: definitions, data freshness, synthetic-data statement.

## 5. Alerts

Rule-based, raised as GitHub issues by the monthly run: unit 3-month attrition above its band; time-to-hire above threshold; any DQ check failing; pay-equity category newly above 5%. Each issue states the rule, the value, the threshold and the unit, with no individual data.

## 6. API

Requests, responses and status codes are in the [low-level design](low-level-design.md#5-api).

## 7. As built

- Not built from the design above: a Mobility & learning page (internal fill rate and the promotion gap are in
  the product demo); filters other than business unit; the pack's written headline and PDF file.
- Streamlit opens on real data: Overview, Workforce, Attrition, Engagement, Hiring (announcements and vacancies), Pay equity, and Sources and checks. Each page names its
  source. The simulated company has one tab, Product demo, with a notice above its inner tabs (KPIs, Attrition, Hiring, Pay equity, Workforce plan, Checks) and the
  business-unit filter; no person-level filter exists. Model statistics sit in sections "for analysts" that open on a click. Suppression is applied before outputs are
  written (`src/pa/suppress.py`), so the app shows only what those files hold (rule: [data governance](data-governance.md#5-suppression-rule)).
- The HRBP pack is one HTML page per business unit plus a company page: KPI tiles with year-on-year
  change and 24-month sparklines, alerts, team attrition outlook, headcount forecast, pay-equity
  flags. Print to PDF from the browser.
- Power BI reads aggregated CSV extracts (`data/powerbi/`): team headcount by month, team exits by 12-month
  period, and business-unit rates from the KPI table; the pay-equity page uses the aggregated
  pay-equity table, not a protected-attribute dimension. Measures: `powerbi/measures.md`. The report file itself is not built yet.
- Alerts implemented: data-quality failure, rolling attrition up ≥ 2 pts year on year, engagement
  down ≥ 0.15, team in the "high" band, pay category ≥ 5% adjusted gap, a drifting input, weaker calibration or ranking of the model,
  and earlier predictions that missed. Time-to-hire alert not built.
