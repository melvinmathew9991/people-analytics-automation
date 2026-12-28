# Sprint 20 review: handover

27 December 2026, updated 28 December · Branch `sprint-20-handover`, merged in pull requests #23 to #26 · Done

**Goal:** another team could take over.

| D15 | Result | Evidence |
|---|---|---|
| Runbook | Written. Followed in a fresh copy on Windows and in a new Ubuntu container (below); not yet by another person | [Runbook](../runbook.md) |
| Security scan | No new finding. Two known advisories, both without a fix and assessed | [Security](../security.md#6-scan-results-27-december-2026) |
| Load test | 95th percentile 25 ms in the container; target under 500 ms | Below |
| Full suite with the slow test | Passed | 276 tests in CI on Linux and, through setup, on Windows; the slow full-scale test on one laptop |
| Case study | Written from the published results | [Case study](../case-study.md) |
| Scope-of-work table with evidence | Evidence added for every finished deliverable; Power BI is open | [Scope of work](../sow.md#4-deliverables-and-acceptance-criteria) |
| Live dashboard after the merge | Every tab opens without errors at desktop and phone width; all 42 headline figures match a local run | Browser check, 28 December 2026 |
| Documents | All reviewed; out-of-date statements corrected | [Changelog](../../CHANGELOG.md) |
| Audit of 28 December | Five findings fixed, plus four smaller ones | Below |
| Version tag | `v1.0.0`, on commit `4964b82` | [Changelog](../../CHANGELOG.md) |

## Runbook on Linux

28 December 2026, new Ubuntu 24.04 container, ordinary user, commit `5596491`.

| Step | Result |
|---|---|
| Set-up | Stopped: `python3-venv` was missing, then `libgomp1`, which LightGBM needs. Both are now in the runbook. With them, 276 tests passed |
| Monthly run, `verify`, checks | Passed: 9 of 9 quality checks, 41 files intact |
| Payroll file cut short | The run failed with exit code 2 and the earlier results stayed; corrected, it passed |
| Run without `--skip-generate` over a changed export | Refused, nothing overwritten |
| Rollback, `purge`, scheduled clean-up command | Passed |
| Dashboard and API | Dashboard server up; five addresses answered as documented, 401 without a key; 95th percentile 26 ms |
| Reference run | Same values as the published results |

## Load test

Ten clients for 10 seconds, each asking for the next thing as soon as it has an answer.

| Where | Requests | Failed | Per second | Median | 95th percentile | Slowest |
|---|---|---|---|---|---|---|
| Container, [CI on `main`](https://github.com/melvinmathew9991/people-analytics-automation/actions/runs/52135894180) | 5,159 | 0 | 516 | 19 ms | 25 ms | 119 ms |
| Local server, one laptop | 5,545 | 0 | 555 | 17 ms | 24 ms | 140 ms |

Client and server ran on the same machine, so network time is not included.

## Audit of 28 December 2026

A full run with another secret key gave all 41 published files again, byte for byte. Nothing critical was found. Fixed since:

| Finding | Now |
|---|---|
| Supplied exports were compared with planted effects, and the API always said the data was synthetic | Left out; the API reads the manifest |
| A run could overwrite supplied exports, or delete them after success | It stops; it deletes them only on request |
| Drift was published although its lead over no change is within chance | No change, unless another method is clearly better |
| The target for the choice of forecast could not be missed | Marked as true by design |
| The job-announcement score was described as predicting failure | It predicts a selection, and the text says so |
| Marin's model was chosen on the test years | Chosen on the last training year; same model |
| Survey and job-announcement intervals used 100 resamples | 300 |
| Every resample was sorted again | Sorted once: a full run took 86 seconds instead of 202 on one laptop, with other work running both times |
| Two runs could use one folder | The second stops |

Not planned: splitting the dashboard into one file per tab with type checks. It works and is tested, and a split would only tidy the code.

## Still open

- Another person follows the runbook on their own computer (milestone M4).
- The Power BI report (sprint 13).

## Company forecast range

*This was the forecast before the audit. It is now 8,160, with a range of 48 people either way.*

The six-month company forecast is 8,206, with a range of only 8 people either way. This was checked because it looks too narrow.

It is right for this data: in 31 past six-month forecasts the largest error was 11 people, and the range held 84% of the time in the last 19. The simulator
refills every exit and adds steady growth, so the company total hardly varies, while transfers move people between units. A real employer
would vary far more. The dashboard and the [results](../results.md) now say so.
