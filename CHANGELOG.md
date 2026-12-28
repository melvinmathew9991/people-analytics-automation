# Changelog

Dates are the dates the work was committed. Versions follow [Semantic Versioning](https://semver.org).

## Unreleased

### Changed
- Documents brought up to date with the release: status, run lock, exit codes and what happens to supplied exports.

### Fixed
- The results page gave the adjusted pay gap of Sales level 4 as 8.2%. It is 8.1%.

## 1.0.0: 28 December 2026

### Changed
- The headcount forecast assumes no change unless another method is clearly better. On the reference run it is now "no change" (before: drift).
- `pa run` never writes over exports it did not simulate, and deletes them only with `--delete-raw`. `--keep-raw` is for simulated exports.
- With supplied exports, comparisons with planted effects are left out, the report pack drops its "Synthetic data" banner and `/health` says `synthetic_data: false`.
- Bootstrap intervals sort the data once: the attrition step takes 4 seconds instead of 69. The survey and job-announcement intervals use 300 resamples instead of 100.
- Marin County: the model is chosen on the last training year, not on the test years. The choice is the same.
- The success target for the choice of forecast is marked as true by design.
- All documents reviewed and out-of-date statements corrected: what is deployed, sprint status, audit findings, alert rules and retention.
- The dashboard says why the simulated company's headcount range is so narrow.
- The handover guide covers ownership, real data and open items; its operating steps moved to the runbook.
- The dashboard opens on real data. The simulated company has one labelled tab, Product demo. Plain names, alerts grouped by type, one dark theme, and model statistics in sections that open on a click.
- The API's `/docs` page is closed unless `PA_API_DOCS=1`, and an address may send 120 requests a minute (`PA_RATE_LIMIT`).
- The API logs JSON, with one audit line per data request.
- Files past their time limit are deleted after a failed run too.
- The attrition model is chosen on validation snapshots; the test period only reports. The choice on the reference run is the same.
- The headcount forecast comes with 80% ranges, and the method is chosen by backtest.
- A successful run deletes the simulated exports. Nationality is no longer collected, and unexpected columns stop at ingestion.
- Payroll is simulated as a separate system with its own calendar and errors. The check now allows 0.5% or 3 people per legal entity.
- Run and model settings moved to `config/settings.toml`.
- README shortened; detailed results moved to `docs/results.md`.
- Documents renamed to one style; engineering rules moved to `CONTRIBUTING.md`.
- `.gitignore` extended to cover secrets, editor files, logs and local notes.

### Added
- MIT licence for the code and documents. The source data keeps its own terms.
- A lock: a second run or rollback in the same data folder stops at once.
- Runbook: set-up, monthly run, checks, troubleshooting, rollback, dashboard, API and keys.
- Case study built on the real-data findings.
- Monitoring on every run: drift of each model input, calibration and ranking of the model, and earlier predictions against actual exits. Alerts, a dashboard section and `monitoring.json`.
- `python -m pa rollback`: publishes the results of an earlier run again, all of them or none. Every run now keeps a copy of what it published.
- API: typed responses, `GET /ready`, security headers and a request ID on every response.
- `python -m pa --json-logs run`: one JSON object per log line, with the run ID.
- `python scripts/load_test.py`: load test with 10 clients at once, also run against the API image in CI.
- `python -m pa fevs`: engagement and intention to leave from the US federal employee survey, checked against the published scores, with a model tested on the next survey.
- `python -m pa usajobs`: US federal job announcements and their outcome, with a model tested on the following year.
- `python -m pa fulton`: real-data track on Fulton County, Georgia vacancies and separations, reconciled to the county's own figures, with a dashboard view.
- Handover guide and changelog.
- Delivery documents: scope of work, success metrics, low-level design, data governance, security, responsible AI and risk register.
- Sprint plan for the audit findings of 26 December 2026.
- Issue forms, pull request template, security policy, and shared editor and line-ending settings.
- `python -m pa run --through latest`: the monthly run now covers every month up to the latest full one. The default stays the seed 42 reference window.
- Tests that search every published file for small counts, and that fail each pipeline step in turn.
- Tests that recalculate every KPI from the raw exports, plant an error for every data-quality check, check that driver explanations add up, and open
  every business unit on the dashboard.

- A manifest and a saved model for every run, and `python -m pa verify` to check the published files against them.
- `python -m pa purge`: deletes raw exports, refused rows and saved runs past their time limit.
- `python -m pa stability --targets`: reports every success target on ten seeds that were never used in development.
- `python scripts/setup.py`: one command from a fresh checkout to passing tests, on Windows and Linux.
- `python scripts/check.py`: every check in one place, used by a new commit hook and by CI. CI also scans for secrets, risky packages and unsafe code.
- `python scripts/check_image.py`: builds the API image and tests every endpoint, in CI too.

### Fixed
- An API key with an accented letter gives 401. Before, it caused a server error.
- Hidden counts of a group now always add up to at least 10 people. Four figures of the reference run are newly blank.
- Changing the secret key no longer changes any published figure.
- `pa run --skip-models` in a new folder no longer fails while writing the report pack.
- A folder name with an apostrophe no longer breaks the pipeline. `pa opm` accepts only a real month for `--start` and `--end`.
- A run publishes all of its results or none. Before, a failure after the quality checks left new KPIs beside old model results.
- Counts of 1 to 9 people, and rates that reveal them, are hidden in the federal, county, hiring, promotion, retention and fairness outputs.
- A failed run writes its quality report to `data/failed_run/`, and the dashboard and API keep serving the previous results.
- Power BI tables are written in a fixed order, and team periods no longer shift when a month is added.

### Security
- The API image holds only what the API needs: 562 MB, down from 1.39 GB. Downloads must use HTTPS. GitHub Actions are pinned to commits.
- `pillow` 13.0.0 and `streamlit` 1.69.0. Two advisories without a fix are assessed in `docs/security.md`.

### Removed
- `opm_dept_month.parquet`: nothing used it, and it held most of the small counts.

## Baseline: 25 December 2026

First commit, already numbered 1.0.0 in the package but never tagged. Work before this date was not under version control.

- Simulated HR data, ingestion with pseudonyms, DuckDB warehouse and 9 data-quality checks.
- KPI catalogue, attrition, survival, fairness, pay-equity, mobility and forecast analyses.
- Streamlit dashboard, HRBP report pack, alerts, Power BI extracts and team-level API.
- Real-data tracks: OPM federal workforce, Montgomery County pay, Marin County attrition.
- Continuous integration with strict types, a 90% coverage gate and hash-checked dependencies.
