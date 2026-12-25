# PRD — People Analytics & Automation Platform

Working repo name: `people-analytics-automation` · Owner: Melvin Mathew · Written 14 Oct 2026 · Updated 25 Dec 2026 with real-data tracks and delivery status

## 1. Problem

HR leadership at a global, multi-entity company (~8,000 employees, many countries) cannot get one trusted view of who is leaving, whether pay is equitable, and how many people each unit will need. Data sits in separate systems (core HRIS, ATS, LMS, performance, engagement survey). Monthly reporting is assembled by hand, metrics are defined differently by different teams, and new regulation (EU Pay Transparency Directive reports from June 2027, India DPDP compliance from May 2027, EU AI Act high-risk employment rules from December 2027) requires analysis that is explainable, bias-tested and privacy-safe.

## 2. Users

| User | Needs |
|---|---|
| CHRO / HR leadership | One-page executive view; trend and risk; a narrative they can take to the board |
| HR business partner | Team-level attrition risk drivers, KPIs for their units, a monthly pack without manual work |
| Compensation & benefits lead | Pay-gap report by job category, flagged gaps, explanations |
| TA lead | Funnel conversion, time-to-hire, cost-per-hire, source quality |
| HRIS specialist / data owner | Data-quality report, schema contract, what broke and where |
| Data protection officer | What data is used, why, how it's protected, what is never produced |

## 3. Goals

- G1. Automated pipeline from five simulated source systems to a governed warehouse, re-run monthly with no manual step.
- G2. Standard HR KPI catalogue with one definition per metric.
- G3. Time-aware attrition model (classifier + survival) with explanations, leakage screen and fairness audit; team-level outputs only.
- G4. Pay-equity framework meeting the EU directive's 5% unexplained-gap rule.
- G5. Internal mobility analysis.
- G6. Headcount forecast per org unit that beats a seasonal-naive baseline.
- G7. Streamlit dashboard as the main, public interface, plus a Power BI report on the same marts (star schema, DAX) for teams that report in Power BI.
- G8. Automated monthly HRBP report pack and threshold alerts.
- G9. Privacy by design: pseudonymisation, small-cell suppression, protected attributes isolated, DPIA-style document.
- G10. Honest reporting: every synthetic metric is "recovery of a planted effect", with a baseline and a confidence interval.
- G11. Test the methods on real public records where they exist, and report where they do worse (added after sprint 8).

## 4. Non-goals

- Candidate success profiling or any automated hiring/selection decision (EU AI Act high-risk use; no honest data).
- Individual-level flight-risk scores exposed to managers.
- Real Workday/iCIMS/SuccessFactors integration (export structures are modelled, not connected).
- Private or company employee data. Real-data tracks use public government records only and publish aggregates.
- Airflow, PySpark, Databricks, Kafka, AWS, ChromaDB, microservices, Tableau.
- An LLM in any decision path.

## 5. Functional requirements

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
| F19 | FastAPI team-level endpoints on Cloud Run (cut-line) | 7 |
| F20 | Self-audit, model card, DPIA, data card, README | 8 |
| F21 | Real-data tracks: OPM workforce, Montgomery County pay, Marin County attrition | 9 |
| F22 | Check of which findings hold on other seeds; backtest of the team bands | 10 |

Delivery status of each requirement is in [Phases.md](Phases.md).

## 6. Success measures and results

Results are for seed 42 unless stated; sources are in `data/outputs/`.

| Measure | Target | Result | Met |
|---|---|---|---|
| Pipeline from clean clone to marts | One command, no manual step | `python -m pa run` | Yes |
| Data-quality checks | Pass on clean data; each planted defect caught | 9 of 9 pass; all 6 defects caught | Yes |
| Planted attrition drivers | Right direction; within CI of planted values | 10 of 10 signs right; 7 of 10 within CI | Partly |
| Attrition model | Beats tenure-only on PR-AUC, CI excluding zero | +0.013 (CI +0.006 to +0.021) | Yes |
| Leakage screen | Passes; a leaky feature makes it fail | Highest Gini 0.21 against a limit of 0.35; negative control fails | Yes |
| Fairness | Recall and flag-rate gaps with CIs; no protected feature | Reported; age gap is large on every seed | Yes |
| Pay equity | Planted gap within CI; categories above 5% flagged | 30 of 30 within CI; all three flagged on 4 of 7 seeds | Partly |
| Forecast | MASE < 1 against seasonal naive | ETS has about half the error of seasonal naive (2.26 against 4.44 on the one-step naive scale), but does not beat drift | Yes |
| Privacy | No direct identifier in any output; no cell under 10 people | Tested | Yes |
| Tests / coverage | ≥ 90% of `src/`, CI green | 98%; CI steps pass locally, not yet run on GitHub | Partly |
| Cost | $0 | $0 | Yes |

## 7. Disclosure

The simulated company is synthetic: its metrics describe recovery of planted effects, not real-world performance. The
three real-data tracks use public government records and are reported separately. Real HRIS systems are modelled, not used.

## 8. Risks

- Synthetic data too clean → over-optimistic metrics. Mitigation: calibrated noise, confounding, leakage screen, results phrased as recovery.
- Power BI Desktop is Windows-only and "Publish to web" needs a work account. Mitigation: add the .pbix, screenshots and a short screen recording; Streamlit is the live demo.
- Scope creep. Mitigation: cut-line in Phases.md.
