# Success metrics

Set on 26 December 2026, before any retraining. A missed target is reported as missed; it is not adjusted afterwards.

**What was already known.** Results for seeds 42 and 1 to 6 existed when these targets were set, and informed them. The targets are therefore
tested on ten seeds that had not been run: **7 to 16**, at full size (7,700 starting employees). Do not run these seeds at full size before sprint 16
is ready to be measured. Small test runs on seed 7 (1,500 employees) do not count, because they simulate a different company.

## Business measures

| Measure | Target | How it is measured |
|---|---|---|
| Manual steps in a monthly run | 0 after the start command | Runbook followed on a clean machine |
| Time from export to report pack | Under 5 minutes | Run log |
| Metric definitions | One per KPI; dashboard, pack, API and Power BI agree | Reconciliation test; Power BI by hand |
| Wrong data published | None: a failed check or step publishes nothing | Failure tests |
| Handover | Another person completes a run from the runbook alone | Not measured yet. The author followed the [runbook](runbook.md) in a fresh copy; another person has not |

These measure the product. Effects on real attrition or pay cannot be measured without a real employer.

## Model measures (seeds 7 to 16)

| Area | Target | Known on 26 December, when the targets were set (seeds 42 and 1 to 6) |
|---|---|---|
| Attrition model | PR-AUC gain over tenure-only has a 95% interval above zero on at least 8 of 10 seeds | Seed 42: +0.013 (+0.006 to +0.021) |
| Team bands | High teams have a higher observed exit rate than normal teams on at least 9 of 10 seeds | 7 of 7 |
| Pay equity, false alarms | No unplanted category flagged on any seed | None on 7 seeds |
| Pay equity, recovery | Interval covers the planted gap in at least 90% of reported categories, all seeds together | Seed 42: 30 of 30 |
| Leakage | No unreviewed feature above 0.35 Gini; the planted leak is caught | Highest 0.21 |
| Forecast choice | The published model has the lowest mean backtest error for that run | Not met then: ETS was always published |
| Forecast intervals | 80% intervals contain 70% to 90% of actual values in the backtest | No intervals then |
| Fairness | Recall and flag-rate gaps by gender and age reported on every run. A gender recall gap whose interval excludes zero gets a written review | Excludes zero on 3 of 7 seeds |

Missing two of the three planted pay gaps on one seed would not break a target above, so the number of planted gaps found is reported next to them.

The age gap in who is flagged is large on every seed and is expected to stay. It has no pass mark; it is reported and limits how the
output may be used ([responsible AI](responsible-ai.md)).

## Outcome (sprint 16, 26 December 2026)

Seeds 7 to 16, full size, from `data/outputs/success_targets.json`. Six targets met, one missed, one reported without a pass mark.

| Area | Result | Met |
|---|---|---|
| Attrition model | 10 of 10 seeds | Yes |
| Team bands | 10 of 10 seeds | Yes |
| Pay equity, false alarms | Seed 15 flags Corporate level 6 | **No** |
| Pay equity, recovery | 290 of 300 categories (96.7%); 27 of 30 planted gaps flagged | Yes |
| Leakage | Highest 0.25; the planted leak is caught by a test | Yes |
| Forecast choice | 10 of 10 seeds, but true by design¹ | Yes¹ |
| Forecast intervals | 81.6% over all seeds; each seed between 72.1% and 85.8% | Yes |
| Fairness | Reported on every run; interval excludes zero on seeds 10, 12 and 16 | [Reviewed](reviews/sprint-16.md#gender-recall-gap-written-review) |

¹ The run published whichever method had the lowest error, so this target could not be missed and is no evidence of quality. Noted in the audit of
28 December 2026. Since then "no change" is published unless another method is clearly better, and the target is no longer checked.

These seeds are now used up as a fair test. A future change to the methods needs new ones.

## Real-data tracks

No accuracy target: these results are already published. They must reproduce exactly from the cached files, except for small counts that sprint 14 hides.

## Service and engineering measures

| Measure | Target | Measured 26 and 27 December 2026 |
|---|---|---|
| Full run | Under 5 minutes on a laptop | 51 seconds; about 3 minutes with other work on the same laptop |
| API latency, 95th percentile | Under 500 ms, local container, 10 clients at once | 31 ms on a laptop, 25 ms in CI ([load test](reviews/sprint-20.md#load-test)) |
| API availability | No target until it is hosted | Not deployed |
| Test coverage of `src/` | At least 90% | 98% |
| Dependency advisories with a fix available | 0 | 0 |
| Cost | $0 | $0 |
