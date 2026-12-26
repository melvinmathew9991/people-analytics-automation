# Sprint 14 review: critical fixes

26 December 2026 · Branch `sprint-14-critical-fixes`

**Goal:** results are safe to publish. All four critical audit findings (A1 to A4) are closed.

| Deliverable | Result | Evidence |
|---|---|---|
| D2 All-or-nothing publication | 12 pipeline steps failed in turn, 4 failures during the swap and 5 crash points: the previous results were complete and unchanged every time | `tests/test_publish.py` |
| D3 Small-count protection | No count of 1 to 9 people found, shown or derivable from a rate and its base | `tests/test_suppression.py` |
| D4 Clean dependencies | No advisory with an available fix; two without one are assessed | [Security](../security.md) |
| D5 New months | Windows of 60, 62 and 63 months run end to end; earlier staff, application and team-period rows are identical | `tests/test_window.py` |

## Before and after

| | Before | After |
|---|---|---|
| Seed 42 model results | Logistic PR-AUC 0.103 | Unchanged: every model figure matches to rounding |
| KPI cells shown | 3,647 | 3,631. The 16 hidden cells are internal fill rates |
| Federal KPI cells shown | 47,025 | 35,588. Mostly the smallest agencies; all segment rates and all but one federal total are still shown |
| Marin fairness cells for recall | 16 | 6. The gender gap for 2017–2019 is still shown |
| Known advisories | 44 | 2, neither with a fix |

No published value changed; cells were only hidden.

## Found on the way

- Adding a month would have changed the simulated history, because export details were drawn from one random stream. Later months now have their own.
- Team periods counted back from the latest month would have overlapped between releases, so one month could be worked out by subtraction. They now count from the first month.
- Hiring rates for the latest three months are revised when a month is added, because an accepted offer counts only once the person joins. This is expected.

## Not done

- The monthly workflow has not been run on GitHub: planned for sprint 18, after approval.
- Earlier versions of the federal and county tables stay in the git history. The figures come from data those employers already publish.
- Comparing two monthly releases can still show the change between them ([limits](../data-governance.md#5-suppression-rule)).
