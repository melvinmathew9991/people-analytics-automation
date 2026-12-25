# Phases — People Analytics & Automation Platform

The plan comes first; [the sprint log](#sprint-log) records what was delivered.

## Plan

Estimate: ~17.5 working days. One branch per sprint. Owner approves every merge.

| Sprint | Branch | Days | Delivers | Definition of done |
|---|---|---|---|---|
| 0 | `sprint-0-foundation` | 1 | Repo, pyproject, lock, CI (ruff, mypy, pytest, coverage), docs, `.env.example` | CI green on an empty package |
| 1 | `sprint-1-synthetic-hris` | 2.5 | Generator: org, jobs, locations, employees, monthly snapshots, comp, performance, requisitions/applications, LMS, survey; planted effects; `ground_truth.json`; system-shaped raw exports | Headcount identity holds every month; attrition ~13–15%/yr; seed reproducible; fake identifiers present |
| 2 | `sprint-2-pipeline-governance` | 2.5 | Ingestion with schema contract, pseudonymisation, protected split, DQ checks, reconciliation, DuckDB staging/conformed | One command builds the warehouse; PII test and DQ negative controls pass |
| 3 | `sprint-3-kpis-dashboards` | 2.5 | KPI catalogue + marts (star schema); Streamlit app (main dashboard) with suppression | Every KPI matches its fixture; dashboard numbers reconcile to SQL |
| 3b | `sprint-3b-powerbi` | 1.5 | Power BI star-schema model, ~8 DAX measures, 3 pages, `measures.md`, screenshots, recording | Every Power BI card matches the Streamlit and SQL value for the same filter |
| 4 | `sprint-4-attrition` | 2.5 | Attrition classifier, Cox TV, SHAP, leakage screen, fairness audit, team-level outputs | Beats baselines with CI; planted drivers recovered; leakage negative control fails as designed |
| 5 | `sprint-5-pay-equity-mobility` | 1.5 | Pay-equity regression, 5% flags, mobility and promotion analysis | Planted gap recovered within CI; flags correct |
| 6 | `sprint-6-forecast` | 1 | Headcount forecast per unit, rolling-origin, MASE | MASE < 1 at the stated horizon, or the honest negative result recorded |
| 7 | `sprint-7-automation-api` | 1.5 | Monthly GitHub Actions run, HRBP pack (HTML/PDF), alerts as issues; FastAPI on Cloud Run | Scheduled run produces the pack; API smoke test passes |
| 8 | `sprint-8-audit-docs` | 1 | Adversarial self-audit, MODEL_CARD, DPIA, DATA_CARD, README | Every claim in the README traced to a test or a results file |

## Cut-line (if time runs short, in this order)

1. Drop FastAPI (keep the scheduled pack and alerts).
2. Forecast at one org level only.
3. Power BI shrinks to one page (Executive overview) with its DAX measures.

Never cut: leakage screen, fairness audit, PII boundary, pay equity, baselines.

## Owner input points

- After Sprint 1: review planted effects and calibration targets.
- After Sprint 3: review dashboard layout.
- After Sprint 4: review fairness findings before anything is written up.

## Sprint log

Sprints 0–10 were done before the project was under version control, so there are no sprint branches or merge records for
them, and none have been recreated. They enter git as one baseline commit. From sprint 11 on, each sprint has
its own branch and the owner approves the merge.

| Sprint | Status | Delivered | Dropped or still open |
|---|---|---|---|
| 0 Foundation | Done | Package, CI, docs, `.env.example`. Strict types, coverage gate and lock file were completed in sprint 10 | CI has not run on GitHub yet |
| 1 Synthetic HRIS | Done | Generator with planted effects, `ground_truth.json`, system-shaped exports | — |
| 2 Pipeline and governance | Done | Schema contract, pseudonyms, protected split, 9 quality checks, DuckDB warehouse | — |
| 3 KPIs and dashboard | Done, reduced | 10 KPIs, star schema, Streamlit app, hiring-source quality | No Mobility & learning page; business-unit filter only |
| 3b Power BI | **Open** | CSV extracts, DAX measures, build guide | `.pbix`, screenshots, recording; measures not yet run in Power BI Desktop |
| 4 Attrition | Done | Classifier, baselines, hazard and Cox models, leakage screen, fairness audit | 3 of 10 driver effects fall outside their intervals; Cox proportional-hazards check not done |
| 5 Pay equity and mobility | Done, reduced | Adjusted gaps and 5% flags, promotion gap, internal fill rate, transfers | Time-to-promotion by group |
| 6 Forecast | Done | Rolling-origin test: beats seasonal naive, not drift | No forecast interval; ETS is published whichever model scores best |
| 7 Automation and API | Done, reduced | Monthly workflow, HTML pack, alerts, API, Dockerfile | Not deployed; Docker image not built; no PDF file; alerts use 12-month, not 3-month, attrition; no time-to-hire alert |
| 8 Audit and docs | Done | Self-audit, model card, DPIA, data cards, README | — |
| 9 Real data (added) | Done | OPM, Montgomery County and Marin County tracks; Real data tab | — |
| 10 Audit fixes and standards (added) | Done | Salary leak in the Power BI export closed; counts under 10 hidden; old results not reused after a failed run; team bands backtested; findings checked on seven seeds; strict types, 90% coverage gate, hash-checked lock | No saved model versions or drift monitoring |

One rule is only partly met: the attrition test is split by time, and intervals resample whole employees, but the
same person can be in both training and test (88% of test rows). In a one-off check, holding those people out of training
changed PR-AUC from 0.103 to 0.101 on the same rows.

### Next

- **Sprint 11, `sprint-11-powerbi`:** build and check the `.pbix`; screenshots.
- **Sprint 12, `sprint-12-release`:** first runs of both workflows, Docker image, deploy the dashboard and API.
- **Backlog:** forecast choice and intervals, model versions and drift monitoring, time-to-promotion, time-to-hire alert.
