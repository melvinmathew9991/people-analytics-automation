# Project plan

Owner: Melvin Mathew. The original plan comes first, then [the sprint log](#sprint-log) of what was
delivered, then [sprints 11 to 20](#sprints-11-to-20) in detail.
Acceptance criteria are in the [scope of work](sow.md).

**State on 28 December 2026.** Version `v1.0.0` is released. Sprints 0 to 12 and 14 to 20 are done. Still open:

1. The Power BI report file (sprint 13).
2. The runbook followed by another person on their own computer (milestone M4).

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

The last column shows what was missing when the sprint ended. Later sprints closed several of these gaps: forecast ranges and choice of method,
saved models (16), drift checks and the live dashboard (18).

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
| 7 Automation and API | Done, reduced | Monthly workflow, HTML pack, alerts, API, Dockerfile | Not deployed; no PDF file; alerts use 12-month, not 3-month, attrition; no time-to-hire alert |
| 8 Audit and docs | Done | Results review, model card, DPIA, data cards, README | — |
| 9 Real data (added) | Done | OPM, Montgomery County and Marin County tracks; Real data tab | — |
| 10 Audit fixes and standards (added) | Done | Salary leak in the Power BI export closed; most counts under 10 hidden (exceptions found in the December audit); old results not reused after a failed run; team bands backtested; findings checked on seven seeds; strict types, 90% coverage gate, hash-checked lock | No saved model versions or drift monitoring |
| 11 Fulton County data | Done | Vacancies, time to refill, exits and department outlook | — |
| 12 Delivery documents | Done | Scope of work, success metrics, designs, governance, security, risk register | — |
| 13 Power BI | **Open** | — | The report file, screenshots |
| 14 Critical fixes | Done | All-or-nothing publication, small-count rule, clean dependencies, moving monthly window | — |
| 15 Foundations | Done | One-command setup, scans, smaller tested API image | — |
| 16 Data and modelling | Done | Manifests, saved models, model choice on validation data, forecast ranges, ten unseen seeds | One of seven targets missed: a false pay flag on seed 15 |
| 17 Serving | Done | Typed API, rate limit, audit log, readiness check | API not deployed |
| 18 Operations | Done | Drift checks, rollback, first monthly run on GitHub, live dashboard | — |
| 19 Real data first | Done | Employee survey and job announcements; dashboard led by real data | — |
| 20 Handover | Done | Runbook, case study, final scans and load test, evidence per deliverable, runbook on Linux, licence, version `v1.0.0` | Runbook followed by another person |

One modelling point to know: the attrition test is split by time, and intervals resample whole employees, but the
same person can be in both training and test (88% of test rows). In a one-off check, holding those people out of training
changed PR-AUC from 0.103 to 0.101 on the same rows.

## Sprints 11 to 20

The order follows the audit of 26 December 2026: critical fixes first, then foundations. Sprints 11 and 13 keep their original numbers but come later, so that
they build on the fixed base. Each sprint lasts two weeks or less, has one branch and one pull request, and ends with a review note in `docs/reviews/`.

**Every sprint is done only when** its acceptance criteria are met, all tests pass in CI, coverage is at least 90%, the security scans are clean or assessed,
documents and changelog are updated, and the owner has approved the pull request.

### Sprint 12: Delivery documents

**Status:** done.

Audit, scope of work, success metrics, designs, governance, security, responsible AI and risk register. The first monthly run, deployment and version tag, once
planned here, moved to sprints 18 and 20.

### Sprint 14: Critical fixes

**Status:** done; more tests added afterwards. See the [review note](reviews/sprint-14.md).

Branch `sprint-14-critical-fixes`. **Goal:** Results are safe to publish.

- **User stories:** As an HR leader, I never see new and old results mixed. As a data protection officer, I know no small count can be read or worked out. As a data owner, I get a new month each month.
- **Tasks:**
  - Write each run to a staging folder and swap it in at the end
  - Hide small counts in the federal, promotion, retention, fairness and county outputs, and in rates that reveal them
  - Upgrade `pillow`; assess the `lightgbm` advisory
  - Move the monthly window to the latest full month, with split dates that follow it; keep seed 42 as a fixed reference
  - Record before-and-after figures in `results.md`
- **Done when:** Deliverables D2 to D5 are met. The repository is made public after the owner confirms.
- **Test plan:** Force a failure at every step; search every output for shown and derivable small counts; check the training and test gap for several months; dependency scan.
- **Demo:** Break a run on purpose and show the previous results still being served.

### Sprint 15: Foundations

**Status:** done. See the [review note](reviews/sprint-15.md).

Branch `sprint-15-foundations`. **Goal:** Anyone can install it, and every change is checked.

- **User stories:** As a new engineer, I am running tests after one command. As the owner, I am told about a risky package or a leaked key before merging.
- **Tasks:**
  - One setup script for Windows and Linux on Python 3.13
  - Commit hook: lint, format, types, secret scan
  - CI: dependency, secret and code scans; Actions pinned to commits
  - Smaller API image, built and tested in CI
  - Fix or justify each code-scan warning
- **Done when:** Deliverables D6 and D7 are met.
- **Test plan:** Setup on a clean Windows and Linux runner; container test of every endpoint; a planted fake key must be caught.
- **Demo:** Clean checkout to passing tests.

### Sprint 16: Data and modelling

**Status:** done. See the [review note](reviews/sprint-16.md).

Branch `sprint-16-data-modelling`. **Goal:** Results are repeatable, traceable and fairly measured.

- **User stories:** As a data scientist, I can tell which data, code and settings produced a figure. As a data protection officer, I know raw data is deleted on time.
- **Tasks:**
  - Order rows independently of the secret key
  - Add validation data for model choice
  - Run manifest and saved models
  - Publish the best-tested forecast, with intervals
  - Retention and deletion of raw and rejected rows
  - Payroll simulated separately; remove or justify nationality
  - Move settings to `config/`
  - Run seeds 7 to 16 and report against the targets
- **Done when:** Deliverables D8 to D10 are met, and every target is reported as met or missed.
- **Test plan:** Two keys give the same figures; reload a saved model and match its output; deletion test; regression against the reference run; fairness and leakage.
- **Demo:** Trace one dashboard figure back to its inputs.

### Sprint 11: Fulton County data

**Status:** done. See the [review note](reviews/sprint-11.md).

Branch `sprint-11-fulton-data`. **Goal:** The methods are tested on real vacancies and separations.

- **User stories:** As an HR leader, I see how long real positions stay empty and why people leave.
- **Tasks:**
  - Check the terms of use, then load weekly positions and separations
  - Attrition by reason, vacancy rate, time to refill, department risk, headcount forecast
  - Data card, dashboard view
- **Done when:** Deliverable D11 is met; models are compared with baselines.
- **Test plan:** Column checks; hand-worked examples; reconciliation; suppression.
- **Demo:** The new dashboard view.

### Sprint 13: Power BI

**Status:** open. The extracts, measures and [build guide](../powerbi/README.md) are ready.

Branch `sprint-13-powerbi`. **Goal:** The same numbers are available in Power BI.

- **User stories:** As a reporting team, I can use the results in the tool we already have.
- **Tasks:**
  - Owner builds the file from the guide
  - Correct any measure that fails
  - Screenshots
- **Done when:** Deliverable D12 is met.
- **Test plan:** Compare every card with the SQL value; the rest is not applicable, as no Python changes are planned.
- **Demo:** Walk through the three pages.

### Sprint 17: Serving

**Status:** done. See the [review note](reviews/sprint-17.md).

Branch `sprint-17-serving`. **Goal:** The API is ready for another system to rely on.

- **User stories:** As an integrating system, I get typed responses and clear errors. As a security lead, I can see who asked for what and when.
- **Tasks:**
  - Typed response models
  - Rate limit
  - JSON logs with a run or request ID; audit log
  - `/ready`, security headers, `/docs` closed in production
- **Done when:** Deliverable D13 is met.
- **Test plan:** Contract, error, key and rate-limit tests; load test with 10 clients; no personal data in logs.
- **Demo:** Load test report and an audit log extract.

### Sprint 18: Operations

**Status:** done. See the [review note](reviews/sprint-18.md).

Branch `sprint-18-operations`. **Goal:** It runs, is watched and can be undone.

- **User stories:** As a data owner, I am told when data or the model drifts. As an operator, I can restore last month's results.
- **Tasks:**
  - First monthly run on GitHub
  - Drift checks on inputs, calibration and performance
  - Compare predicted with actual exits after six months
  - Rollback command
  - Deploy the dashboard
- **Done when:** Deliverable D14 is met. The owner approves each public step first.
- **Test plan:** Planted drift must raise an alert; roll back and compare hashes; check the deployed page.
- **Demo:** Live dashboard and a rollback.

### Sprint 19: Real data first

**Status:** done. See the [review note](reviews/sprint-19.md).

Branch `sprint-19-real-data`. **Goal:** A visitor sees findings from real data first.

- **User stories:** As a visitor, I see at once what is real. As an HR analyst, I can study engagement and hiring on real records.
- **Tasks:**
  - Federal employee survey: engagement, intention to leave, a model tested on the next survey
  - Federal job announcements: applications, outcomes, a model tested on the next year
  - Dashboard led by real data, the simulated company in one labelled tab
- **Done when:** Deliverable D16 is met.
- **Test plan:** Scores against the published ones; hand-worked examples; every page choice; phone and desktop screenshots.
- **Demo:** Overview, Engagement and Hiring tabs.

### Sprint 20: Handover

**Status:** done, apart from one check. The [runbook](runbook.md) is written. Set-up, a monthly run, a failed run, checks, rollback, dashboard and API were tried in a fresh copy on Windows and in a new Ubuntu container; another person has yet to follow it. The final
security scan and load test passed. An audit on 28 December led to nine fixes. Merged in pull requests #23 to #26 and
tagged `v1.0.0` on 28 December 2026. See the [review note](reviews/sprint-20.md).

Branch `sprint-20-handover`. **Goal:** Another team could take over.

- **User stories:** As an operator, I can complete a run from the runbook alone.
- **Tasks:**
  - Runbook
  - Final security scan and load test
  - Case study built on the real-data findings, with a note on the simulated product demo
  - Complete the scope-of-work table with evidence
  - Version tag
- **Done when:** Deliverable D15 is met.
- **Test plan:** Full suite including the slow test; runbook followed on a clean machine.
- **Demo:** Final walkthrough.

**Backlog:** time-to-promotion, time-to-hire alert, a Mobility & learning page, more dashboard filters, deploying the API.

**Not planned:** splitting the dashboard into several files with type checks, and removing repeated code in `cli.py`. Both only tidy working, tested code. They become worthwhile if the
dashboard keeps growing or someone else takes over the code.
