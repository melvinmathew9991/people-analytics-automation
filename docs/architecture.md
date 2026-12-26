# Architecture

Describes the system as built. Differences from the original design are in section 8.

## 1. Data flow

```
 generator (seeded) ──► data/raw/*.csv, shaped like HRIS, ATS, LMS, performance, survey, payroll exports
                        ground_truth.json (every planted effect)
        │
        ▼
 ingest      schema contract → row-level issue report → HMAC pseudonyms → protected attributes split off
        │    ─────────── PII BOUNDARY: nothing below holds a name, e-mail, raw ID, gender or birth year ───────────
        ▼                                              data/restricted/protected.parquet (gender, birth year,
 warehouse   DuckDB: staging → conformed → marts         nationality), read only by fairness, pay equity, mobility
        ▼
 quality     9 checks incl. payroll and ATS reconciliation ── any failure: alert, exit code 2, nothing published
        ▼
 kpis · hiring · models (attrition, survival, fairness, pay equity, mobility, forecast)
        ▼
 suppress    groups and counts of people under 10 are hidden before anything is written
        ▼
 data/outputs/   → Streamlit · FastAPI · HRBP pack (HTML) · alerts → GitHub issues
 data/powerbi/   → CSV extracts for Power BI

 Real-data tracks (separate from the pipeline above, same methods, aggregates only):
   pa opm    OPM federal workforce files → counts by segment → own DuckDB warehouse → rates, forecast test
   pa mcg    Montgomery County salaries  → pay-equity method
   pa marin  Marin County employee rows  → attrition model, fairness check
```

## 2. Components

All code is in `src/pa/`.

| Module | Responsibility |
|---|---|
| `generator.py` | Seeded simulation of employees, org, jobs, pay, performance, hiring, training, surveys; raw exports and `ground_truth.json` |
| `ingest.py` | Column contracts per source file; reports every bad row; pseudonymisation; protected-attribute split |
| `warehouse.py`, `sql/` | Versioned SQL files run in order; a failed build never replaces a good warehouse |
| `quality.py` | Data-quality checks and reconciliation; writes `dq_report.json` |
| `kpis.py`, `kpis.yaml` | KPI catalogue: one definition, unit, owner and SQL per KPI |
| `hiring.py` | Funnel and hiring-source quality |
| `suppress.py` | Small-cell suppression, used by every output |
| `models/attrition.py` | Quarterly snapshots, time split with embargo, baselines, model choice, team bands and their backtest |
| `models/survival.py` | Discrete-time hazard, Cox with time-varying covariates, Kaplan-Meier retention |
| `models/fairness.py` | Flag rate, recall and calibration by group with bootstrap intervals; proxy check |
| `models/leakage.py` | Single-feature Gini screen that stops the run |
| `models/pay_equity.py` | Raw and adjusted gap per job category; 5% flag |
| `models/mobility.py` | Promotion gap, internal fill rate, transfers |
| `models/forecast.py` | Damped ETS against naive, seasonal naive and drift; rolling-origin MASE |
| `reports/`, `alerts.py`, `powerbi.py`, `api.py` | HRBP pack, rule-based alerts, Power BI extracts, team-level API |
| `stability.py` | Re-runs the pipeline on several seeds and compares the findings |
| `opm/`, `mcg.py`, `marin.py` | Real-data tracks |
| `cli.py` | `pa run`, `opm`, `mcg`, `marin`, `stability` |
| `app/streamlit_app.py` | Dashboard; reads `data/outputs/` only |

## 3. Workflows

| Workflow | Trigger | Steps |
|---|---|---|
| CI (`ci.yml`) | Pull request, push to `main` | Hash-checked install → ruff lint and format → mypy strict → fast tests, failing under 90% coverage |
| Monthly pack (`monthly.yml`) | 2nd of each month, or by hand | Full pipeline in a fresh folder → alerts as issues → HRBP pack and extracts uploaded; on failure only the data-quality report |

## 4. Tools and why

| Tool | Why | Rejected alternative |
|---|---|---|
| DuckDB | Real SQL warehouse in one file, free, fast for ~500k rows | Postgres (needs a server for no gain here) |
| Plain versioned SQL + runner | Transparent, testable, no new dependency | dbt (fine later; not needed here) |
| LightGBM, scikit-learn | Strong tabular models and baselines | Deep learning (no benefit on tabular HR data) |
| lifelines | Cox with time-varying covariates | — |
| statsmodels | OLS with robust standard errors for pay equity | — |
| SHAP | Per-feature contributions for the tree model | — |
| Power BI Desktop | Common in HR reporting teams; free on Windows | Tableau |
| Streamlit | Free public demo from Python | — |
| FastAPI, Docker | Small read-only API; runs on any container host | — |
| GitHub Actions (cron) | Scheduling at $0; runs the monthly cycle | Airflow (section 6) |

## 5. Deployment

Nothing is deployed yet. The API has a Dockerfile, and the dashboard needs only `data/outputs/`, so it can run
on Streamlit Community Cloud. Neither has been tested in its host. The CI workflow passes on GitHub;
the monthly workflow has not run there yet.

## 6. Tools considered and left out

- **Airflow** — one monthly batch job; a scheduled GitHub Action does it with nothing to host.
- **PySpark / Databricks** — ~8,000 employees × 60 monthly snapshots ≈ 480k rows; fits in memory in DuckDB.
- **Kubernetes, Kafka, microservices, ELK, AWS, ChromaDB** — no need at this size.

## 7. Testing strategy

- **Unit:** pseudonymisation, schema contract, suppression, leakage screen, bootstrap interval width, team-band
  backtest on known risk.
- **Integration:** one small end-to-end run; headcount identity; warehouse equals generator; KPIs against an
  independent calculation; no identifier past the boundary; no small cell in the exports.
- **Offline:** downloads, GitHub issues and commands run against local fakes; real-data tracks on small made files.
- **Negative controls:** a leaky feature must fail the screen; planted data defects must stop publication; a failed
  run must not serve or raise alerts on older results.
- **Recovery (slow marker, not run in CI):** planted pay and promotion gaps recovered at full scale.

## 8. Differences from the original design

| Plan | As built | Why |
|---|---|---|
| Synthetic data only | Three real public datasets added | Tests the methods outside the data they were designed on |
| Pydantic schemas | Column contracts as dataclasses | Same checks, one less dependency, whole files at a time |
| `dim_protected` in the warehouse | Protected attributes never enter DuckDB | Keeps every mart free of protected data |
| `fct_application_stage`, `fct_comp_change`, `fct_training` | `fct_application`, `fct_requisition`, `mart_unit_month`, `mart_source_quality`; pay and training are columns on `fct_employee_month` | Fewer tables to reconcile |
| Sub-packages per module | Single modules; SQL in three ordered files | Small enough that one file per concern is clearer |
| HRBP pack as HTML and PDF | HTML only, with a print stylesheet | Browser print gives the PDF |
| FastAPI on Cloud Run | FastAPI and Dockerfile, not deployed | Open item |
| `.pbix` in the repository | CSV extracts, DAX measures and a build guide | Built by hand in Power BI Desktop; open item |
| Requisition table for Power BI | KPI and funnel tables only | A filled requisition is one person's hire, and its agency fee reveals the salary |
