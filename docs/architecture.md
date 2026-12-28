# Architecture

High-level design of the system as built. State as of 28 December 2026. Differences from the original design are in section 8,
and the parts around the model in section 9.
Schemas, API and errors are in the [low-level design](low-level-design.md).

## 1. System context and data flow

```
 HRIS · ATS · LMS · performance · survey · payroll          OPM · GSA · Montgomery, Marin, Fulton
        (simulated exports today)                                   (real public records)
                     │                                                         │
                     ▼                                                         ▼
        ┌──────────────────────────  People Analytics pipeline  ──────────────────────────┐
        │              monthly batch, started by GitHub Actions or by hand               │
        └──────┬──────────────┬───────────────┬────────────────┬────────────────┬────────┘
               ▼              ▼               ▼                ▼                ▼
           Dashboard     Report pack    GitHub issues   Power BI extracts      API
          HR leaders   HR partners     HRIS data owner   Reporting team   Other systems
```

```
 generator (seeded) ──► data/raw/*.csv, shaped like HRIS, ATS, LMS, performance, survey, payroll exports
                        ground_truth.json (every planted effect)
        │
        ▼
 ingest      schema contract → row-level issue report → HMAC pseudonyms → protected attributes split off
        │    ─────────── PII BOUNDARY: nothing below holds a name, e-mail, raw ID, gender or birth year ───────────
        ▼                                              data/restricted/protected.parquet (gender, birth year,
 warehouse   DuckDB: staging → conformed → marts         by pseudonym), read only by fairness, pay equity, mobility
        ▼
 quality     9 checks incl. payroll and ATS reconciliation ── any failure: alert, exit code 2, previous results kept
        ▼
 kpis · hiring · models (attrition, survival, fairness, pay equity, mobility, forecast)
        ▼
 suppress    small groups and counts are hidden before writing (rule: data-governance.md, section 5)
        ▼
 data/outputs/   → Streamlit · FastAPI · HRBP pack (HTML) · alerts → GitHub issues
 data/powerbi/   → CSV extracts for Power BI

 Real-data tracks (separate from the pipeline above, same methods, aggregates only):
   pa opm    OPM federal workforce files → counts by segment → own DuckDB warehouse → rates, forecast test
   pa mcg    Montgomery County salaries  → pay-equity method
   pa marin  Marin County employee rows  → attrition model, fairness check
   pa fulton Fulton County weekly posts  → vacancies, time to refill, exits, department outlook
   pa fevs   federal employee survey        → engagement, who is looking for another job
   pa usajobs federal job announcements     → applications, which announcements end in a selection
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
| `suppress.py` | Small-cell suppression, used by every published output |
| `publish.py` | Swaps a finished run into place; restores the previous results if anything fails |
| `models/attrition.py` | Quarterly snapshots, time split with embargo, baselines, model choice, team bands and their backtest |
| `models/survival.py` | Discrete-time hazard, Cox with time-varying covariates, Kaplan-Meier retention |
| `models/monitor.py` | Drift of inputs and model; earlier predictions against actual exits |
| `models/fairness.py` | Flag rate, recall and calibration by group with bootstrap intervals; proxy check |
| `models/leakage.py` | Single-feature Gini screen that stops the run |
| `models/pay_equity.py` | Raw and adjusted gap per job category; 5% flag |
| `models/mobility.py` | Promotion gap, internal fill rate, transfers |
| `models/forecast.py` | Naive, seasonal naive, drift and damped ETS; "no change" is published unless another one is clearly better, with 80% ranges |
| `lock.py` | Lets one run or rollback at a time use a data folder |
| `rollback.py`, `logs.py` | Publishes an earlier run again; JSON logs with a run or request ID |
| `reports/`, `alerts.py`, `powerbi.py`, `api.py` | HRBP pack, rule-based alerts, Power BI extracts, team-level API |
| `manifest.py`, `retention.py` | Run manifest, saved model, check of published files; deletion on time |
| `targets.py` | Success targets against ten seeds that were never used in development |
| `stability.py` | Re-runs the pipeline on several seeds and compares the findings |
| `opm/`, `mcg.py`, `marin.py`, `fulton.py`, `fevs.py`, `usajobs.py` | Real-data tracks |
| `download.py`, `models/holdout.py` | Large downloads that resume; training on one period and testing on a later one |
| `cli.py` | `pa run`, `opm`, `mcg`, `marin`, `fulton`, `fevs`, `usajobs`, `verify`, `rollback`, `purge`, `stability` |
| `app/streamlit_app.py` | Dashboard; reads `data/outputs/` only |

## 3. Workflows

| Workflow | Trigger | Steps |
|---|---|---|
| CI (`ci.yml`) | Pull request, push to `main`; scans also every Monday | Four jobs: lint, strict types and tests (failing under 90% coverage) · secret, dependency and code scans · setup from a fresh checkout on Windows and Linux · API image built, every endpoint tested and a load test |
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

| Part | Where | State |
|---|---|---|
| Dashboard | [Streamlit Community Cloud](https://people-analytics-automation.streamlit.app/) | Live since 27 December 2026. It reads the results committed to `main` and updates when `main` changes |
| Monthly run | GitHub Actions | First run passed on 27 December 2026, started by hand. Its results are kept as an artifact; they do not reach the live dashboard |
| API | Container image: 562 MB, non-root, no modelling libraries | Built and tested in CI, not deployed |

Operating steps are in the [runbook](runbook.md).

## 6. Tools considered and left out

- **Airflow** — one monthly batch job; a scheduled GitHub Action does it with nothing to host.
- **PySpark / Databricks** — ~8,000 employees × 60 monthly snapshots ≈ 480k rows; fits in memory in DuckDB.
- **Kubernetes, Kafka, microservices, ELK, AWS, ChromaDB** — no need at this size.

## 7. Testing strategy

- **Unit:** pseudonymisation, schema contract, suppression, leakage screen, bootstrap interval width, team-band
  backtest on known risk.
- **Integration:** one small end-to-end run; headcount identity; warehouse equals generator; all 10 KPIs
  recalculated from the raw exports without the warehouse; dashboard figures equal the published ones for every business unit; no identifier past the boundary; no small cell in the exports.
- **Offline:** downloads, GitHub issues and commands run against local fakes; real-data tracks on small made files.
- **Models:** driver explanations add up to the model's score, for logistic regression and LightGBM; the pipeline works if LightGBM is chosen.
- **Negative controls:** a leaky feature must fail the screen; each data-quality check must catch its own planted error and stop publication; a failed
  run must not serve or raise alerts on older results.
- **Recovery (slow marker, not run in CI):** planted pay and promotion gaps recovered at full scale.

## 8. Differences from the original design

| Plan | As built | Why |
|---|---|---|
| Synthetic data only | Six real public sources added; they lead the dashboard | Findings about real employers, and a test of the methods outside the data they were designed on |
| Pydantic schemas | Column contracts as dataclasses | Same checks, one less dependency, whole files at a time |
| `dim_protected` in the warehouse | Protected attributes never enter DuckDB | Keeps every mart free of protected data |
| `fct_application_stage`, `fct_comp_change`, `fct_training` | `fct_application`, `fct_requisition`, `mart_unit_month`, `mart_source_quality`; pay and training are columns on `fct_employee_month` | Fewer tables to reconcile |
| Sub-packages per module | Single modules; SQL in three ordered files | Small enough that one file per concern is clearer |
| HRBP pack as HTML and PDF | HTML only, with a print stylesheet | Browser print gives the PDF |
| FastAPI on Cloud Run | FastAPI and Dockerfile, not deployed | Open item |
| `.pbix` in the repository | CSV extracts, DAX measures and a build guide | Built by hand in Power BI Desktop; open item |
| Requisition table for Power BI | KPI and funnel tables only | A filled requisition is one person's hire, and its agency fee reveals the salary |

## 9. ML architecture

| Part | As built | Sprint |
|---|---|---|
| Data pipeline | Contracts, pseudonyms, quality gate, all-or-nothing publication, moving monthly window, deletion on time | 14, 16 |
| Feature store | None. Features are columns of `fct_employee_month`: one monthly batch model, no real-time features, one source for training and scoring | – |
| Embedding store | None: no text or language model | – |
| Training | Every run, settings in `config/settings.toml`; the model is chosen on validation data, separate from test data | 16 |
| Model registry | Saved model and JSON manifest per run in `data/runs/`, with hashes of data, model, settings and results | 16 |
| Serving | Batch: results are files, read by the dashboard and API | 15, 17 |
| Monitoring | Quality checks; drift of inputs, calibration and ranking on every run, with alerts | 18 |
| Feedback loop | Published predictions are compared with actual exits six months later, by risk band, because team counts are too small to show. The model owner decides on changes | 18 |
| Rollback | Every run keeps its published files and model; `pa rollback` restores them | 18 |

**Model versions: JSON manifest or MLflow?** The manifest was chosen. There is one model a month and one user, so a tracking server adds upkeep and
no answer the manifest lacks. MLflow becomes worthwhile with several models or people.

**Data versions: hashes or DVC?** Hashes were chosen. The main dataset is recreated from a seed, and the public files are cached with their versions. DVC becomes
worthwhile when raw data is stored remotely and shared.

## 10. Scaling up

The workload is about 480,000 employee-months, processed in 1 to 3 minutes on a laptop. Nothing below is needed at this size.

| If this happens | Then |
|---|---|
| 10 times the data | Same design; DuckDB and a larger machine. LightGBM and the bootstrap run on CPU cores; no GPU is needed |
| 100 times the data, or many companies | Partition by company and run them in parallel; move the warehouse to a shared database |
| Scores needed on demand | Load the saved model in the API; keep team-level output only |
| Many API users | Run several copies of the container behind a load balancer: it holds no state. Add a shared cache and shared rate limiting |
| Many dependent jobs | A scheduler such as Airflow, and a queue between steps |

**Cost.** Today $0: GitHub Actions and Streamlit Community Cloud free tiers. No paid estimate is given, because it would depend on a provider and a price list
that must be checked when needed.
