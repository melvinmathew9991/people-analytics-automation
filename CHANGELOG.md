# Changelog

Dates are the dates the work was committed. Versions follow [Semantic Versioning](https://semver.org).

## Unreleased

### Changed
- README shortened; detailed results moved to `docs/results.md`.
- Documents renamed to one style; engineering rules moved to `CONTRIBUTING.md`.
- `.gitignore` extended to cover secrets, editor files, logs and local notes.

### Added
- Handover guide and changelog.
- Delivery documents: scope of work, success metrics, low-level design, data governance, security, responsible AI and risk register.
- Sprint plan for the audit findings of 26 December 2026.
- Issue forms, pull request template, security policy, and shared editor and line-ending settings.

### Corrected
- The privacy statement: some small counts are still visible in the federal tables or can be worked out from a published rate.

## Baseline: 25 December 2026

First commit, package version 1.0.0 (not tagged). Work before this date was not under version control.

- Simulated HR data, ingestion with pseudonyms, DuckDB warehouse and 9 data-quality checks.
- KPI catalogue, attrition, survival, fairness, pay-equity, mobility and forecast analyses.
- Streamlit dashboard, HRBP report pack, alerts, Power BI extracts and team-level API.
- Real-data tracks: OPM federal workforce, Montgomery County pay, Marin County attrition.
- Continuous integration with strict types, a 90% coverage gate and hash-checked dependencies.
