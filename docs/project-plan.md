# Project plan

Owner: Melvin Mathew. The original plan comes first, then [the sprint log](#sprint-log) of what was delivered, then [what is next](#next).

## Original plan

Estimate: ~17.5 working days. One branch per sprint; the owner approves every merge.

| Sprint | Branch | Days | Delivers | Definition of done |
|---|---|---|---|---|
| 0 | `sprint-0-foundation` | 1 | Repo, pyproject, lock, CI (ruff, mypy, pytest, coverage), docs, `.env.example` | CI green on an empty package |
| 1 | `sprint-1-synthetic-hris` | 2.5 | Generator: org, jobs, locations, employees, monthly snapshots, comp, performance, requisitions/applications, LMS, survey; planted effects; `ground_truth.json`; system-shaped raw exports | Headcount identity holds every month; attrition ~13–15%/yr; seed reproducible; fake identifiers present |
| 2 | `sprint-2-pipeline-governance` | 2.5 | Ingestion with schema contract, pseudonymisation, protected split, DQ checks, reconciliation, DuckDB staging/conformed | One command builds the warehouse; PII test and DQ negative controls pass |
| 3 | `sprint-3-kpis-dashboards` | 2.5 | KPI catalogue + marts (star schema); Streamlit app (main dashboard) with suppression | Every KPI matches its fixture; dashboard numbers reconcile to SQL |
| 3b | `sprint-3b-powerbi` | 1.5 | Power BI star-schema model, ~8 DAX measures, 3 pages, `measures.md`, screenshots, recording | Every Power BI card matches the Streamlit and SQL value for the same filter |
| 4 | `sprint-4-attrition` | 2.5 | Attrition classifier, Cox TV, SHAP, leakage screen, fairness audit, team-level outputs | Beats baselines with CI; planted drivers recovered; leakage negative control fails as designed |
| 5 | `sprint-5-pay-equity-mobility` | 1.5 | Pay-equity regression, 5% flags, mobility and promotion analysis | Planted gap recovered within CI; flags correct |
| 6 | `sprint-6-forecast` | 1 | Headcount forecast per unit, rolling-origin, MASE | MASE < 1 at the stated horizon, or the shortfall recorded |
| 7 | `sprint-7-automation-api` | 1.5 | Monthly GitHub Actions run, HRBP pack (HTML/PDF), alerts as issues; FastAPI on Cloud Run | Scheduled run produces the pack; API smoke test passes |
| 8 | `sprint-8-audit-docs` | 1 | Results review, model card, DPIA, data card, README | Every claim in the README traced to a test or a results file |

## What to reduce first if time runs short

1. Drop FastAPI (keep the scheduled pack and alerts).
2. Forecast at one org level only.
3. Power BI shrinks to one page (Executive overview) with its DAX measures.

Always kept: leakage screen, fairness audit, PII boundary, pay equity, baselines.

## Review points

- After Sprint 1: review planted effects and calibration targets.
- After Sprint 3: review dashboard layout.
- After Sprint 4: review fairness findings before anything is written up.

## Sprint log

Sprints 0–10 were done before the project was under version control, so they have no branches or merge records. They
entered git as one baseline commit on 25 December 2026. From sprint 11 on, each sprint has its own branch.

| Sprint | Status | Delivered | Dropped or still open |
|---|---|---|---|
| 0 Foundation | Done | Package, CI, docs, `.env.example`. Strict types, coverage gate and lock file were completed in sprint 10 | — (first CI run on GitHub passed on 25 December 2026) |
| 1 Synthetic HRIS | Done | Generator with planted effects, `ground_truth.json`, system-shaped exports | — |
| 2 Pipeline and governance | Done | Schema contract, pseudonyms, protected split, 9 quality checks, DuckDB warehouse | — |
| 3 KPIs and dashboard | Done, reduced | 10 KPIs, star schema, Streamlit app, hiring-source quality | No Mobility & learning page; business-unit filter only |
| 3b Power BI | **Open** | CSV extracts, DAX measures, build guide | `.pbix`, screenshots, recording; measures not yet run in Power BI Desktop |
| 4 Attrition | Done | Classifier, baselines, hazard and Cox models, leakage screen, fairness audit | 3 of 10 driver effects fall outside their intervals; Cox proportional-hazards check not done |
| 5 Pay equity and mobility | Done, reduced | Adjusted gaps and 5% flags, promotion gap, internal fill rate, transfers | Time-to-promotion by group |
| 6 Forecast | Done | Rolling-origin test: beats seasonal naive, not drift | No forecast interval; ETS is published whichever model scores best |
| 7 Automation and API | Done, reduced | Monthly workflow, HTML pack, alerts, API, Dockerfile | Not deployed; Docker image not built; no PDF file; alerts use 12-month, not 3-month, attrition; no time-to-hire alert |
| 8 Audit and docs | Done | Results review, model card, DPIA, data cards, README | — |
| 9 Real data (added) | Done | OPM, Montgomery County and Marin County tracks; Real data tab | — |
| 10 Audit fixes and standards (added) | Done | Salary leak in the Power BI export closed; counts under 10 hidden; old results not reused after a failed run; team bands backtested; findings checked on seven seeds; strict types, 90% coverage gate, hash-checked lock | No saved model versions or drift monitoring |

One modelling point to know: the attrition test is split by time, and intervals resample whole employees, but the
same person can be in both training and test (88% of test rows). In a one-off check, holding those people out of training
changed PR-AUC from 0.103 to 0.101 on the same rows.

## Next

| Sprint | Branch | Delivers | Done when |
|---|---|---|---|
| 11 Fulton County data | `sprint-11-fulton-data` | A track on real weekly positions and separations: attrition by reason, vacancy rate, time to refill, department risk, headcount forecast | Totals reconcile to the county's own monthly metrics; models are compared with baselines; data card written |
| 12 Release | `sprint-12-release` | Documents revised (in progress); first monthly run, Docker image, deployment, version tag | Both workflows pass on GitHub; image builds; dashboard is reachable |
| 13 Power BI | `sprint-13-powerbi` | Report file and screenshots | Every card matches the SQL value for the same filter |

The document revision in sprint 12 was started before sprint 11.

**Backlog:** forecast choice and intervals, model versions and drift monitoring, time-to-promotion, time-to-hire alert.
