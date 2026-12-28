# Scope of work

People Analytics & Automation · Owner: Melvin Mathew · Version 1, 26 December 2026 · Status updated 28 December 2026

An independent project, run to client-delivery standards. No client commissioned it. It is designed for the target organisation in
the [project brief](project-brief.md), and has two parts: findings from six real public sources, and a monthly HR reporting
product shown on a simulated company.

## 1. Objective

Turn the working analytics pipeline into a product another team could install, run each month, check and maintain.

## 2. In scope

- Fixes for the gaps found in the audit of 26 December 2026 ([register](risk-register.md)).
- One-command setup on Windows and Linux, automated checks, and a tested container image.
- Traceable runs: input hashes, configuration, code version and saved model for every run.
- Monitoring, rollback and a runbook.
- Real-data tracks on Fulton County positions and separations, the federal employee survey and federal job announcements.
- A Power BI report file.

## 3. Out of scope

- Individual attrition scores, candidate scoring, or any automated decision about a person.
- Live connections to HR systems, and private employee data.
- Paid services. The budget is $0.
- Legal certification. Documents describe alignment with laws and list what a lawyer must confirm.
- Language models.

## 4. Deliverables and acceptance criteria

| ID | Deliverable | Accepted when | Sprint | Status | Evidence |
|---|---|---|---|---|---|
| D1 | Delivery documents | This set is reviewed and merged | 12 | Done | `docs/`, listed in the [README](../README.md) |
| D2 | All-or-nothing publication | A run forced to fail at any step leaves the previous results complete and unchanged | 14 | Done | [Review](reviews/sprint-14.md); `tests/test_publish.py` |
| D3 | Small-count protection | A test finds no count of 1 to 9 people, shown or derivable from a published rate and its base, in any output listed in [data governance](data-governance.md#5-suppression-rule) | 14 | Done | [Review](reviews/sprint-14.md); `tests/test_suppression.py` |
| D4 | Clean dependencies | The scan reports no advisory with an available fix; any other is assessed in [security](security.md) | 14 | Done | [Scan of 27 December](security.md#6-scan-results-27-december-2026) |
| D5 | Monthly run covers new months | A run in a later month adds that month; the seed 42 reference results are unchanged | 14 | Done | [Review](reviews/sprint-14.md); `tests/test_window.py` |
| D6 | One-command setup | A clean Windows and a clean Linux machine reach a passing test suite with one documented command | 15 | Done | [Review](reviews/sprint-15.md); CI job `setup` |
| D7 | Automated checks | CI runs lint, types, tests, dependency, secret and code scans, and builds and tests the image | 15 | Done | [Review](reviews/sprint-15.md); `.github/workflows/ci.yml` |
| D8 | Traceable, repeatable runs | Every run writes a manifest and saves its model; two runs with different secret keys give the same published figures | 16 | Done | [Review](reviews/sprint-16.md); `tests/test_traceability.py` |
| D9 | Sound model selection | Models are chosen on validation data and reported on untouched test data | 16 | Done | [Review](reviews/sprint-16.md); `tests/test_traceability.py` |
| D10 | Forecast with intervals | Meets the forecast target in [success metrics](success-metrics.md) | 16 | Done | [Review](reviews/sprint-16.md); `data/outputs/success_targets.json` |
| D11 | Fulton County track | Totals reconcile to the county's own monthly metrics; data card written | 11 | Done | [Review](reviews/sprint-11.md); [data card](data-card-fulton.md) |
| D12 | Power BI report | Every card equals the SQL value for the same filter | 13 | Open | None yet. Extracts, measures and [build guide](../powerbi/README.md) are ready |
| D13 | Hardened API | Typed responses, rate limit, audit log and readiness check are tested; meets the latency target | 17 | Done | [Review](reviews/sprint-17.md); `tests/test_api.py`; [load test](reviews/sprint-20.md#load-test) |
| D14 | Operations | The monthly workflow passes on GitHub; drift checks and rollback are demonstrated; dashboard is reachable | 18 | Done | [Review](reviews/sprint-18.md); [live dashboard](https://people-analytics-automation.streamlit.app/) |
| D16 | Real data first | Survey scores match the published ones; both new models are tested on a later period; the simulated company is confined to one labelled tab | 19 | Done | [Review](reviews/sprint-19.md); [data card](data-card-fevs.md); `tests/test_app.py` |
| D15 | Handover | Runbook, case study and this table completed with evidence; version tagged | 20 | Done | [Review](reviews/sprint-20.md); [runbook](runbook.md); [case study](case-study.md). [`v1.0.0`](https://github.com/melvinmathew9991/people-analytics-automation/tree/v1.0.0) |

## 5. Milestones

| Milestone | Sprints | Review question | Status |
|---|---|---|---|
| M1 Safe to publish | 12, 14 | Are the critical gaps closed? The repository becomes public here | Reached |
| M2 Repeatable | 15, 16 | Can someone else rebuild it and get the same results? | Reached |
| M3 Complete | 11, 13, 17 | Are all outputs built and tested? | Open: Power BI |
| M4 Handed over | 18, 19, 20 | Can another team run it from the runbook alone? | Open: another person has yet to follow the runbook |

## 6. Assumptions

- The owner reviews each pull request and builds the Power BI file by hand.
- Free tiers of GitHub Actions and Streamlit Community Cloud stay available.
- Public data sources keep their current layout and terms.

## 7. Change requests

1. Describe the change, the reason, and the deliverables it affects.
2. The owner accepts, defers to the backlog, or rejects it.
3. Accepted changes update this document, the [project plan](project-plan.md) and the changelog in the same pull request.
4. A success target can change only before the sprint that is measured against it starts, with the reason recorded.
