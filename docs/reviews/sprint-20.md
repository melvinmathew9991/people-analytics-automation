# Sprint 20 review: handover

27 December 2026, updated 28 December · Branch `sprint-20-handover`, merged in pull request #23 · In progress

**Goal:** another team could take over.

| D15 | Result | Evidence |
|---|---|---|
| Runbook | Written. Tried in a fresh copy on Windows; Linux and a clean machine still to do | [Runbook](../runbook.md) |
| Security scan | No new finding. Two known advisories, both without a fix and assessed | [Security](../security.md#6-scan-results-27-december-2026) |
| Load test | 95th percentile 25 ms in the container; target under 500 ms | Below |
| Full suite with the slow test | Passed | 271 tests in CI on Windows and Linux; the slow full-scale test on one laptop |
| Case study | Written from the published results | [Case study](../case-study.md) |
| Scope-of-work table with evidence | Evidence added for every finished deliverable; Power BI and the version tag are open | [Scope of work](../sow.md#4-deliverables-and-acceptance-criteria) |
| Live dashboard after the merge | Every tab opens without errors at desktop and phone width; all 42 headline figures match a local run | Browser check, 28 December 2026 |
| Documents | All reviewed; out-of-date statements corrected | [Changelog](../../CHANGELOG.md) |
| Version tag | Open | |

## Load test

Ten clients for 10 seconds, each asking for the next thing as soon as it has an answer.

| Where | Requests | Failed | Per second | Median | 95th percentile | Slowest |
|---|---|---|---|---|---|---|
| Container, [CI on `main`](https://github.com/melvinmathew9991/people-analytics-automation/actions/runs/52135894180) | 5,159 | 0 | 516 | 19 ms | 25 ms | 119 ms |
| Local server, one laptop | 5,545 | 0 | 555 | 17 ms | 24 ms | 140 ms |

Client and server ran on the same machine, so network time is not included.

## Company forecast range

The six-month company forecast is 8,206, with a range of only 8 people either way. This was checked because it looks too narrow.

It is right for this data: in 31 past six-month forecasts the largest error was 11 people, and the range held 84% of the time in the last 19. The simulator
refills every exit and adds steady growth, so the company total hardly varies, while transfers move people between units. A real employer
would vary far more. The dashboard and the [results](../results.md) now say so.
