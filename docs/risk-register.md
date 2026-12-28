# Risk register

Reviewed at the end of every sprint, last on 28 December 2026. The owner of every risk is Melvin Mathew; the "role" column shows who would own it in a real organisation.
Severity combines likelihood and impact.

## Audit findings of 26 December 2026

All 13 are closed.

| ID | Finding | Severity | Role | Action | Sprint |
|---|---|---|---|---|---|
| A1 | A run that fails after the quality checks leaves new KPIs beside old model results, and the API reports healthy. Reproduced | Critical | Data engineer | Closed: staged publication, tested by failing every step | 14 |
| A2 | Counts of 1 to 9 appear in the federal tables, and 8 internal-hiring counts can be worked out from a published rate and its base | Critical | Data protection officer | Closed: rule extended, every published file searched by a test | 14 |
| A3 | `pillow` has 43 known advisories and `lightgbm` one | Critical | Security | Closed: `pillow` 13.0.0; two advisories without a fix assessed in [security](security.md) | 14 |
| A4 | The monthly run always simulates October 2021 to September 2026 | Critical | Data engineer | Closed: `--through latest`; the reference run is unchanged | 14 |
| A5 | Changing the secret key slightly changes model results (LightGBM PR-AUC 0.1026 or 0.1028) | High | Data scientist | Closed: rows follow a fixed order without the key; two keys give identical files, tested | 16 |
| A6 | The model is chosen and reported on the same test data | High | Data scientist | Closed: chosen on validation snapshots 30 to 36, reported on test snapshots from 42 | 16 |
| A7 | No saved models, run history, drift checks or rollback | High | ML engineer | Closed: manifest, saved models and `pa verify` in 16; drift checks, comparison with actual exits and `pa rollback` in 18 | 16, 18 |
| A8 | No rate limit or audit log on the API | High | Security | Closed: 120 requests a minute per address, and an audit line for every data request; both tested | 17 |
| A9 | Raw files and rejected rows keep identifiers with no deletion rule | High | Data protection officer | Closed: simulated raw files go after a successful run, refused rows at the next intake; `pa purge` for the rest. Supplied exports: see R13 | 16 |
| A10 | Simulated payroll is derived from the same worker table it is checked against | Medium | Data engineer | Closed: payroll has its own calendar and errors; the check allows 0.5% or 3 people | 16 |
| A11 | Local Python (3.11) differs from the locked version (3.13) | Medium | ML engineer | Closed: `scripts/setup.py` installs 3.13; seed 42 metrics match within 0.00002 | 15 |
| A12 | The API image is 1.39 GB and carries every modelling library | Low | ML engineer | Closed: 562 MB, without modelling libraries; built and tested in CI | 15 |
| A13 | When a second small count is hidden, it can be a zero, so the hidden cells of a group can still add up to under 10 people. Three cases in a full-size simulated run (KPI and Power BI tables); none in the real-data tables. Found in sprint 11 | Medium | Data protection officer | Closed: counts are hidden until the hidden ones add up to at least 10, tested on random tables and on a full run. Four published seed 42 figures are now blank | After 11 |

## Ongoing risks

| ID | Type | Risk | Likelihood | Impact | Mitigation |
|---|---|---|---|---|---|
| R1 | Technical | Moving the monthly window breaks the gap between training and test periods | Low | High | Split dates follow the window; the gap is tested for windows of 60 to 99 months |
| R2 | Technical | A new `pillow` or `lightgbm` advisory, or use of a feature they affect | Medium | Medium | Assessment in [security](security.md); scan on every pull request and every Monday |
| R3 | Data | A public source changes layout or terms | Medium | Medium | Column checks stop the run; cached files; terms checked before each new use |
| R4 | Data | Simulated data makes the methods look better than they are | High | Medium | Dashboard and README lead with real data; simulated results described as recovery |
| R5 | Security | A key is exposed | Low | High | Keys only in the environment; secret scan; replacement steps in [security](security.md#5-access-and-secrets) |
| R6 | Security | Alerts about real teams are posted to a public repository | Low | High | Private repository required for real data; stated in the [handover guide](handover.md#using-real-company-data) |
| R7 | Delivery | One person does all the work and all the reviews | High | Medium | Small sprints; automated checks; written review notes |
| R8 | Delivery | Free hosting limits rule out the API | Medium | Low | The tested container image is the deliverable |
| R9 | Delivery | Scope grows | Medium | Medium | Change process in the [scope of work](sow.md#7-change-requests) |
| R10 | Compliance | The output is used against an individual | Low | High | No individual scores exist; prohibited uses stated; human oversight |
| R11 | Compliance | Documents are read as legal advice or certification | Medium | High | "Designed to align with" wording; list of points for a lawyer |
| R12 | Compliance | Montgomery County data has no stated licence | Low | Medium | Aggregates only; attribution; check terms before wider reuse |
| R13 | Data | Supplied exports with names and IDs stay in `data/raw/` too long, because a run no longer deletes them unasked | Medium | High | `--delete-raw`; scheduled `pa purge`; a warning on every run after 30 days. The earlier risk, simulated files written over real exports, is closed: the run stops |
