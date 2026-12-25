# Rules — People Analytics & Automation Platform

## 1. Honesty

1. The simulated company is synthetic, and every README, report and dashboard says so. Real public data is labelled as real and kept separate.
2. No metric without its baseline and a confidence interval.
3. Results on synthetic data are reported as recovery of planted effects, never as real-world accuracy. A finding is not written up from one seed alone: check it with `python -m pa stability`.
4. Never fabricate a number. If it wasn't measured, it isn't written.
5. Negative results and reversals stay in the docs with their numbers.
6. Real HRIS products are "modelled on", never "used".

## 2. Privacy and ethics (non-negotiable)

1. Nothing past the ingestion boundary holds a direct identifier. A test enforces it.
2. Employee IDs are keyed HMAC-SHA256 pseudonyms; the key comes from the environment and is never committed.
3. Protected attributes (gender, age band, nationality) live in one restricted table and are joined only in `pay_equity`, `fairness` and `mobility` (promotion gap).
4. Protected attributes are never model features. A test enforces it.
5. No individual flight-risk score leaves `models/`. Outputs are team-level, minimum 10 people.
6. Any output cell under 10 people is suppressed, in one shared function.
7. No automated decision about a person. Outputs support a human review.
8. No LLM anywhere in a decision path.
9. Real data: public records only. Rows stay in `data/raw/` (gitignored); aggregates are published; nothing is linked to other sources.

## 3. Modelling

1. Time-aware splits only: train on snapshots before the cut, evaluate after; group by employee.
2. No feature may use information from after its snapshot date.
3. Leakage screen: any single feature with Gini > 0.35 fails the build, unless a higher limit is justified in the code and the data card.
4. Every model ships with a baseline it must beat (base rate, tenure-only, seasonal naive, raw gap).
5. Seeds fixed and recorded; results reproducible from a clean clone.
6. PR-AUC and calibration over accuracy for attrition (imbalanced).

## 4. Data and SQL

1. Every bad row is reported with file, line and column; nothing is dropped silently.
2. One definition per KPI, in the catalogue, with a test.
3. SQL files are versioned and run in a fixed order; no ad-hoc table edits.

## 5. Code

1. Python 3.11+, type hints, `mypy --strict` on `src/`, enforced in CI.
2. `ruff check` and `ruff format` clean.
3. Coverage ≥ 90% on `src/`, enforced in CI.
4. Exceptions are specific and carry a safe message; no bare `except`.
5. Functions short and single-purpose; targeted edits referenced by path.
6. Dependencies pinned in a hash-checked lock file (`requirements*.lock`, Python 3.13).

## 6. Scope

1. Do not use or claim: AWS, Kafka, microservices, ELK, ChromaDB, Airflow, PySpark, Databricks, Kubernetes.
2. Do not add a tool to match a keyword.
3. Candidate success profiling is out of scope.

## 7. Git

1. One branch per sprint: `sprint-<n>-<name>`.
2. No merge to `main` without the owner's approval.
3. Conventional, professional commit messages. No AI or session references, no trailers.
4. Public repository, no licence file.
5. No secrets committed; `.env` gitignored; `.env.example` kept in sync.

## 8. Continuity

`Memory.md` is created when coding starts and records decisions, measurements and open items so work can resume without re-reading the codebase.
