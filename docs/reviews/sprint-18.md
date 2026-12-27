# Sprint 18 review: operations

27 December 2026 · Branch `sprint-18-operations`

**Goal:** it runs, is watched and can be undone.

| D14 | Result | Evidence |
|---|---|---|
| Drift checks demonstrated | Four planted changes to the inputs and three kinds of worse model each raise the right alert; a normal run raises none | `tests/test_operations.py` |
| Predictions compared with actual exits | A run six months later finds the earlier predictions and compares them | Same; full-size result below |
| Rollback demonstrated | Every file is back, by hash, and forward again. A damaged copy is refused and changes nothing | Same; repeated at full size |
| Monthly workflow passes on GitHub | Passed on 27 December 2026: months to November 2026, 9 of 9 data checks, no drift, 9 issues opened | [run 52118530435](https://github.com/melvinmathew9991/people-analytics-automation/actions/runs/52118530435) |
| Dashboard is reachable | [Live](https://people-analytics-automation.streamlit.app/) since 27 December 2026, no login needed. Every tab opened without errors at desktop and phone width; all 42 headline figures match a local run | Browser check, 27 December 2026 |

## How the limits were chosen

**Inputs.** Comparing with the training period would raise an alert every month: time since promotion and hiring source change simply because the simulated
history gets longer. So each input is compared with the same month a year ago. Highest stability index in any month from October 2024, seed 42 and seeds 1 to 3:

| | Index |
|---|---|
| Time since promotion | 0.20 to 0.23 |
| Any other input | at most 0.04 |
| Planted: pay ratio down 5% | 0.14 |
| Planted: one in five ratings missing | 0.18 to 0.22 |
| Planted: engagement down 0.3 | 0.17 to 0.24 |
| Planted: engagement down 0.15 | 0.01 to 0.05, **not noticed** |

The limit is 0.10, and 0.35 for time since promotion. Seeds 4 to 6 were then run for the first time: no alert.

**Calibration.** The range 0.8 to 1.25 was already set in [responsible AI](../responsible-ai.md). Seeds 42 and 4 to 6 stay between 0.94 and 1.19.

## Predictions against actual exits

Seed 42, team risk made for September 2026, exits simulated to March 2027. This is a trial on simulated months that have not happened yet, and is not published.

| Band | Teams | Expected exits | Actual exits |
|---|---|---|---|
| High | 7 | 92 | 82 |
| Watch | 7 | 111 | 100 |
| Normal | 34 | 313 | 287 |
| All | 48 | 516 | 469 (ratio 1.10, allowed 0.8 to 1.25) |

Three of 48 teams landed outside the range chance allows; two or three are expected.

## Published figures

No change: with the new code, all 40 published files of the reference run are identical. `monitoring.json` is new.
The reference run was published again on 27 December 2026 to include it.

## Choices

- **Results per risk band, not per team.** A team loses fewer than 10 people in six months nearly always, so its count must stay hidden.
- **A copy of the published files in each run folder,** under 1 MB a run. Going back needs no new run and no git.
- **Clean-up after failed runs too,** so raw files past 30 days no longer wait for a run that succeeds.

## Limits

- The input check sees sudden change, not slow change over years, and misses small shifts such as engagement down 0.15. That one has its own KPI alert.
- On GitHub each run starts on a new computer. It can only compare the reference run's predictions, from March 2027. A host that keeps `data/runs/` compares every month.
- Runs from before this sprint kept no copy and cannot be restored.
- A daily `pa purge` is described in the [handover guide](../handover.md#deletion-on-time) but not set up on any computer.
