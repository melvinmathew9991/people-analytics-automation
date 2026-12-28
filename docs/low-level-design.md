# Low-level design

How the system works in detail, as built on 28 December 2026. The overview is in
[architecture.md](architecture.md); screens and report content are in [design.md](design.md).

## 1. Pipeline steps

`python -m pa run` calls `cli.run()`, which runs these in order. Each step logs its name and time.

| Step | Code | Reads | Writes | Stops the run when |
|---|---|---|---|---|
| generate | `generator.generate` | `SimConfig`, `Planted` | `raw/*.csv`, `ground_truth.json` with a hash of each file | `raw/` holds exports that were not simulated here; nothing is overwritten |
| ingest | `ingest.run` | `raw/` | `clean/*.parquet`, `restricted/`, `ingest_report.json` | A file or column is missing, or an identifier gets through |
| warehouse | `warehouse.build` | `clean/`, `sql/*.sql` | `people.duckdb` | Any SQL file fails; the old warehouse is kept |
| quality | `quality.run` | warehouse, ingest report | `failed_run/dq_report.json`, copied to the outputs when it passes | Any of 9 checks fails |
| kpis | `kpis.run` | warehouse, `kpis.yaml` | `kpi_unit_month.parquet` | A KPI definition or query is wrong |
| hiring | `hiring.run` | warehouse | funnel and source-quality tables | – |
| models | `cli.run_models` | warehouse, protected table | attrition, fairness, survival, pay, mobility, forecast files | A feature passes the leakage limit |
| monitoring | `models.monitor.run` | snapshots, test scores, `data/runs/` | `monitoring.json` | A copy of earlier predictions was changed |
| powerbi | `powerbi.export` | warehouse, outputs | `powerbi/*.csv` | An output holds person-level rows |
| alerts | `alerts.run` | outputs | `alerts.json`, optional GitHub issues | – |
| report | `hrbp_pack.render` | outputs | `outputs/reports/*.html` | KPI table is missing |

From the KPI step on, results go to a staging folder, which replaces the live one only after the last step succeeds ([section 4](#4-published-files)).

## 2. Modules

Functions over classes; dataclasses hold settings and results.

| Type | Module | Purpose |
|---|---|---|
| `SimConfig`, `Planted`, `Country` | `config` | Simulation settings and planted effects |
| `Paths` | `cli` | Every data folder; `Paths.under(base)` redirects a whole run |
| `Col` | `ingest` | One column's type, nullability and check |
| `Simulator` | `generator` | Month-by-month company state |
| `AttritionResult` | `models.attrition` | Metrics, in-memory test scores, team risk, importance |
| `Alert` | `alerts` | Rule, severity, scope, message |
| `FileRef` | `opm.source` | One federal file and its version |
| `Period` | `marin` | One county file's columns, features and test start |

Shared by several tracks: `suppress.py`, `models/common.py` (snapshots, bootstrap), `models/leakage.py`, `models/holdout.py`, `pay_equity.gap_estimate`, `forecast.evaluate`.

## 3. Database schema

One DuckDB file, rebuilt every run. Row counts are for seed 42.

| Table | Rows | One row per | Main columns |
|---|---|---|---|
| `stg_*` (10 tables) | 6 to 196,055 | Source row | As in the cleaned files |
| `int_spine` | 482,474 | Worker and month employed | `pid`, month, hire and termination dates |
| `int_job_state` | 69,448 | Worker and change date | Organisation, job, pay, manager |
| `int_promotions`, `int_manager_changes` | 16,101; 3,438 | Event | `pid`, `effective_date` |
| `fct_employee_month` | 482,474 | Worker and month | Job, pay, compa-ratio, tenure, engagement, rating, training, entry and exit flags |
| `fct_requisition` | 8,103 | Requisition | Dates, status, cost, days to fill, applications |
| `fct_application` | 196,055 | Application | Source, stage reached, hired |
| `mart_unit_month` | 2,880 | Team and month | Headcount, hires, exits, averages |
| `mart_source_quality` | 6 | Hiring source | Retention and first rating |
| `dim_date`, `dim_org`, `dim_job`, `dim_location` | 60; 48; 30; 8 | Dimension value | Labels and hierarchy |

Every value in `fct_employee_month` is taken as of the month end, so no column sees the future. Protected attributes are never in this database.

Federal track, separate file `opm.duckdb`: `stg_opm_stock`, `stg_opm_flows`, `ref_opm_series_category`, `mart_opm_dept_month`, `mart_opm_segment_month`.

## 4. Published files

**Publication** (`publish.py`). After the quality step, everything is written to `data/.outputs.staging` and `data/.powerbi.staging`. When all steps have
succeeded, the live folders are renamed to `.previous` and the staging folders take their place. Any failure puts the previous folders back. A marker file
lets the next run repair a swap cut off by a crash. For a fraction of a second during the swap a reader may find no file, and the API answers 503. Files
from other commands (`opm/`, `mcg/`, `marin/`, `fulton/`, `fevs/`, `usajobs/`, `stability.json`, `success_targets.json`) and `.pbix`, `.pbit` and `.md` files are carried over; anything else placed by hand in
`data/outputs` or `data/powerbi` is removed. The real-data commands publish the same way into their own folders. GitHub issues are opened only after the swap.

| File in `data/outputs/` | One row per |
|---|---|
| `kpi_unit_month.parquet` | KPI, month, business unit: value, base to the nearest 10, suppressed |
| `attrition_team_risk.parquet` | Team: headcount, expected exits and rate, band, drivers |
| `pay_equity.parquet` | Job category: raw and adjusted gap, interval, status |
| `headcount_forecast.parquet`, `headcount_history.parquet` | Business unit and month |
| `funnel_by_source.parquet`, `source_quality.parquet`, `retention_by_source.parquet` | Hiring source |
| `fairness_groups.parquet`, `promotion_rates.parquet`, `survival_recovery.parquet`, `attrition_importance.parquet` | Group, cycle and gender, driver, feature |
| `monitoring.json` | Drift of each input, model check per test snapshot, earlier predictions against actual exits |
| `*.json` | Metrics, quality report, alerts, seed comparison |

**Rollback** (`rollback.py`). Each run keeps a copy of what it published in `data/runs/<run id>/published/`. `pa rollback` checks the copy against that run's
manifest, publishes it like a new run and adds a line to `data/runs/rollbacks.jsonl`. Results of the real-data commands stay as they are.

**Monitoring** (`models/monitor.py`). Limits are in `config/settings.toml`.

| Check | Compares | Alert |
|---|---|---|
| Inputs | Each model feature with the same month a year ago, by population stability index | `input_drift` above 0.10; 0.35 for time since promotion, which grows with the history |
| Calibration | Expected with observed exits on each test snapshot | `model_calibration` outside 0.8 to 1.25; high severity, stop using the bands, if two snapshots running are outside |
| Ranking | ROC-AUC of the latest test snapshot with the earlier ones | `model_ranking` when its 95% interval lies below them |
| Predictions | Team risk published at least six months ago with the exits since, by risk band | `predictions_missed` outside 0.8 to 1.25 |

**One at a time** (`lock.py`). A run or rollback holds a lock on `data/warehouse/run.lock`. The operating system releases it when the program ends, also after a crash.

## 5. API

Read-only. Data endpoints need the header `X-API-Key`. Every response is built from a typed model in `api.py`, so a field that is not declared there
cannot be served.

| Request | Response |
|---|---|
| `GET /health` (open) | `{"status": "ok", "data_quality_passed": true, "synthetic_data": true}`. `synthetic_data` comes from the manifest: false for supplied exports, null without a manifest |
| `GET /ready` (open) | `{"ready": true, "run_id", "checks": {"api_key_set", "kpis", "attrition_risk"}}`; 503 if a check is false |
| `GET /kpis` | Catalogue: `{"headcount": {"label", "definition", "unit", "better", "owner", "grain"}, …}` |
| `GET /kpis/{business_unit}` | `{"business_unit", "month", "kpis": [{"kpi", "value", "value_last_year", "change"}]}` |
| `GET /attrition-risk/{business_unit}` | `{"business_unit", "grain": "team", "teams": [{"org_unit", "headcount", "expected_exits_6m", "expected_rate_6m", "band", "top_drivers", "as_of"}]}` |

`business_unit` is a unit name or `All`. Hidden values are `null`. No endpoint returns a person.

| Status | Meaning |
|---|---|
| 401 | Key missing or wrong |
| 404 | Unknown business unit |
| 429 | Too many requests from one address in this minute; `Retry-After` gives the seconds to wait |
| 500 | Unexpected error. The body says no more; the log holds the detail under the request ID |
| 503 | No API key set on the server, the published results carry no passed quality report, or a file has not been produced |

`/health` says the process is up, so a host restarts the container when it fails. `/ready` says data requests will be answered, so a host sends
traffic only while it passes.

- **Rate limit.** 120 requests a minute from one address (`PA_RATE_LIMIT`), counted before the key is checked. The two probes are not limited. Counts are
  held in memory: each copy of the server counts alone. Behind a proxy, set uvicorn's `FORWARDED_ALLOW_IPS` to the proxy's address, or all callers share one limit.
- **Headers.** `X-Request-ID`, `Cache-Control: no-store`, `X-Content-Type-Options`, `Content-Security-Policy` and `Referrer-Policy` on every response.
- **Documentation page.** `/docs` and `/openapi.json` are closed unless `PA_API_DOCS=1`.

## 6. Configuration

| Setting | Where |
|---|---|
| Secrets and output folder | Environment: `PA_HMAC_KEY`, `PA_API_KEY`, `PA_OUTPUTS`, `PA_RATE_LIMIT`, `PA_API_DOCS` |
| Run options | Command line: `--base`, `--seed`, `--employees`, `--through`, `--skip-models` and others |
| Company structure, planted effects, minimum group size | `config.py` |
| KPI definitions | `kpis.yaml` |
| Model settings, split points, band limits, tolerances, alert thresholds, time limits | `config/settings.toml`, copied into every manifest. A minimum group size under 10 is refused. Split points move on by three months for every three months added after September 2026 |

Settings of the simulated company stay in `config.py`, because they describe the test data and not the product.

## 7. Errors and exit codes

Each module raises its own error type naming the file, table or KPI at fault, for example `IngestError`, `WarehouseError`, `KPIError`, `LeakageError`.

| Exit code | Meaning |
|---|---|
| 0 | Success |
| 1 | Unexpected failure, unreachable source, or another run is using the folder |
| 2 | Quality or leakage check stopped publication, or a run would have written over supplied exports. In `pa run` a leakage failure returns 1 |

Downloads retry with growing waits and are written to a temporary file first, so an interrupted download is never used.

## 8. Logging

Standard Python logging to the console: time, level, step and duration. No employee data is logged. `python -m pa --json-logs run`
writes one JSON object per line instead, with the run ID that is also in the manifest.

The API always logs JSON. Each data request, also a refused one, adds one audit line:

```json
{"time": "…", "level": "INFO", "logger": "pa.api", "message": "data request", "request_id": "…", "client": "10.0.0.5", "method": "GET",
 "route": "/kpis/{business_unit}", "business_unit": "Sales", "status": 200, "duration_ms": 7.1, "published_run": "20261226T114211Z"}
```

The key, the query and the path as typed are never logged, because a caller could put a name in them. A business unit is logged only once it is known to exist.
The logs go to the console; the host keeps them.
