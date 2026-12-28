# Project brief

People Analytics & Automation · Owner: Melvin Mathew · Written 14 October 2026 · Updated 28 December 2026

This is an independent project with no commissioning client. It has two parts:

- **Findings from real data.** Six public sources on US federal and county employees: workforce, attrition, engagement, hiring, vacancies and pay equity.
- **A monthly HR reporting product,** designed for the target organisation below. It runs on a simulated company of that kind, because no employer publishes pay,
  managers, engagement, hiring and exits for the same people.

## 1. Target organisation and problem (monthly product)

A language-services company with about 8,000 employees, six business units (Language Services, Technology, Sales, Operations, Finance, People) and staff in eight
countries: India, the UK, Germany, the US, Poland, Spain, the Netherlands and Singapore.

HR leadership at a global company of about 8,000 people cannot get one trusted view of who is leaving, whether pay is
equitable, and how many people each unit will need. Data sits in separate systems, monthly reports are assembled by hand, and
teams define the same metric differently. New rules (EU Pay Transparency Directive reports from June 2027, India DPDP
compliance from May 2027, EU AI Act employment rules from December 2027) call for analysis that is explainable, tested for bias and
careful with personal data.

## 2. Users

| User | Needs |
|---|---|
| CHRO / HR leadership | One-page executive view; trend and risk; a narrative they can take to the board |
| HR business partner | Team-level attrition risk drivers, KPIs for their units, a monthly pack without manual work |
| Compensation & benefits lead | Pay-gap report by job category, flagged gaps, explanations |
| TA lead | Funnel conversion, time-to-hire, cost-per-hire, source quality |
| HRIS specialist / data owner | Data-quality report, schema contract, what broke and where |
| Data protection officer | What data is used, why, how it's protected, what is never produced |

## 3. Scope and deliverables

| Deliverable | Where | Status |
|---|---|---|
| Findings and models on six real public sources | Dashboard, [Results](results.md) | Delivered |
| Automated pipeline from HR exports to a checked warehouse | `python -m pa run` | Delivered |
| KPI catalogue with one definition per metric | `src/pa/kpis.yaml` | Delivered |
| Team-level attrition model with drivers, leakage screen and fairness audit | [Model card](model-card.md) | Delivered |
| Pay-equity check against the EU directive's 5% rule | Dashboard, report pack | Delivered |
| Promotion, internal hiring and transfer analysis | Dashboard | Delivered, without time-to-promotion |
| Headcount forecast per business unit | Dashboard | Delivered |
| Dashboard, monthly report pack, alerts and API | `app/`, `src/pa/` | Built; [dashboard live](https://people-analytics-automation.streamlit.app/), API not deployed |
| Power BI report | [Build guide](../powerbi/README.md) | Extracts and measures ready; report file open |
| Case study on the real-data findings | [Case study](case-study.md) | Delivered |
| Data protection assessment, model and data cards, runbook, handover guide | `docs/` | Delivered |

## 4. Out of scope

- Scoring candidates, or any automated decision about a person.
- Individual attrition scores shown to managers.
- Live connections to Workday, iCIMS or SuccessFactors. Their export layouts are modelled, not connected.
- Private employee data. Real-data tracks use public government records and publish aggregates only.
- Language models in any decision.

## 5. Acceptance criteria and results

These were the criteria for sprints 0 to 10. Later work is accepted against the [scope of work](sow.md) and [success metrics](success-metrics.md).
Results are for the simulated company (seed 42) unless stated; sources are in `data/outputs/`.

| Measure | Target | Result | Met |
|---|---|---|---|
| Pipeline from clean clone to marts | One command, no manual step | `python -m pa run` | Yes |
| Data-quality checks | Pass on clean data; each planted defect caught | 9 of 9 pass; all 6 defects caught | Yes |
| Planted attrition drivers | Right direction; within CI of planted values | 10 of 10 signs right; 7 of 10 within CI | Partly |
| Attrition model | Beats tenure-only on PR-AUC, CI excluding zero | +0.013 (CI +0.006 to +0.022) | Yes |
| Leakage screen | Passes; a leaky feature makes it fail | Highest Gini 0.21 against a limit of 0.35; negative control fails | Yes |
| Fairness | Recall and flag-rate gaps with CIs; no protected feature | Reported; age gap is large on every seed | Yes |
| Pay equity | Planted gap within CI; categories above 5% flagged | 30 of 30 within CI; all three flagged on 11 of 17 seeds; one false flag | Partly |
| Forecast | MASE < 1 against seasonal naive | The published method (no change on seed 42) has about half the error of seasonal naive: 2.35 against 4.44 on the one-step naive scale | Yes |
| Privacy | No direct identifier in any output; no cell under 10 people | Tested on every published file | Yes |
| Tests / coverage | ≥ 90% of `src/`, CI green | 98%; CI passes on GitHub | Yes |
| Cost | $0 | $0 | Yes |

## 6. Assumptions and risks

| Assumption or risk | Response |
|---|---|
| Simulated data may be too clean and flatter the models | Noise and hidden effects in the generator; the same methods run on real records; results described as recovery |
| Real public data lacks some HR fields | Each track states what it cannot test; no missing field is filled with invented data |
| Power BI Desktop runs only on Windows, and publishing to the web needs a work account | The Streamlit dashboard is the main interface |
| Scope growth | Work is planned by sprint in the [project plan](project-plan.md), with a backlog |

## 7. Functional requirements

| ID | Requirement | Sprint |
|---|---|---|
| F1 | Seeded generator producing ~8,000 employees over 5 years with monthly snapshots, job history, comp history, performance, requisitions/applications, LMS completions, survey responses | 1 |
| F2 | Ground-truth manifest of every planted effect (attrition drivers and sizes, pay gap by category, promotion gap, seasonality) | 1 |
| F3 | Raw exports shaped like the source systems (Workday-style worker/position/org, iCIMS-style requisition/application/stage) | 1 |
| F4 | Ingestion with schema contract; every bad row reported, never silently dropped | 2 |
| F5 | Pseudonymisation boundary: direct identifiers removed, keyed HMAC IDs, protected attributes in a restricted table | 2 |
| F6 | Data-quality checks: completeness, uniqueness, referential integrity, valid ranges, cross-system reconciliation (HRIS headcount vs payroll-shaped totals; ATS hires vs HRIS new joiners) | 2 |
| F7 | DuckDB warehouse: staging → conformed → marts (star schema) | 2–3 |
| F8 | KPI catalogue with SQL definitions and tests | 3 |
| F9 | Streamlit app (main dashboard) over the marts, small-cell suppression enforced | 3 |
| F10 | Power BI report: star-schema model, ~8 DAX measures, 3 pages; reconciles to Streamlit and SQL | 3b |
| F10a | Hiring-source quality: retention and first-review performance of hires by source (replaces candidate success profiling) | 3 |
| F11 | Attrition classifier and Cox survival model, time-aware split, SHAP, baselines | 4 |
| F12 | Leakage screen: build fails if any single feature reaches Gini > 0.35 | 4 |
| F13 | Fairness audit across gender and age band; proxy check | 4 |
| F14 | Pay-equity module: raw and adjusted gap per job category, 5% flag, explanation table | 5 |
| F15 | Mobility module: transition and promotion rates, time-to-promotion by group | 5 |
| F16 | Headcount forecast per org unit vs seasonal naive, rolling-origin | 6 |
| F17 | Monthly HRBP report pack (HTML + PDF) rendered automatically | 7 |
| F18 | Threshold alerts (e.g. a unit's 3-month attrition above its band) raised as GitHub issues | 7 |
| F19 | FastAPI team-level endpoints on Cloud Run (optional) | 7 |
| F20 | Results review, model card, DPIA, data card, README | 8 |
| F21 | Real-data tracks: OPM workforce, Montgomery County pay, Marin County attrition | 9 |
| F22 | Check of which findings hold on other seeds; backtest of the team bands | 10 |
| F23 | Real-data track: Fulton County positions and separations | 11 |
| F24 | Real-data tracks: federal employee survey and job announcements; dashboard led by real data | 19 |

Status by sprint is in the [project plan](project-plan.md).

## 8. Main use cases

| ID | As a… | I want to… | So that… |
|---|---|---|---|
| U1 | HR leader | see headcount, attrition and pay gaps on one page | I can brief the board from one set of numbers |
| U2 | HR business partner | see which teams may lose people and why | I can plan conversations before people leave |
| U3 | Compensation lead | see which job categories have a gap, and how certain it is | I know where a proper pay review is needed |
| U4 | TA lead | compare hiring sources by cost and retention | I can move budget to sources that work |
| U5 | HRIS data owner | see exactly which rows failed and why | I can correct them in the source system |
| U6 | Data protection officer | see what is held, where and for how long | I can approve or stop the processing |

## 9. Non-functional requirements

| Area | Requirement |
|---|---|
| Speed | Full monthly run under 5 minutes; API 95th percentile under 500 ms in a local container |
| Availability | Monthly batch: a failed run can be repeated the same day, and the previous results stay available. No uptime promise on free hosting |
| Cost | $0 |
| Privacy | The rules in [data governance](data-governance.md); team level only |
| Security | The controls in [security](security.md) |
| Reproducibility | Same data, settings and version give the same published figures |
| Portability | Windows and Linux; Python 3.13; container for the API |
| Maintainability | Strict types, at least 90% test coverage, one definition per KPI |

## 10. Constraints

One person, part time. Free tools only. Real public records, and simulated data for the monthly product. The Power BI file must be built by hand on Windows.
