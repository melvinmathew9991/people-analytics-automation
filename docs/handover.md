# Handover guide

How to run the pipeline each month, what to check, and what is still open.

## Before the first run

1. Install as described in the [README](../README.md#run-it).
2. Set two secrets in `.env`: `PA_HMAC_KEY` and `PA_API_KEY`. Keep `PA_HMAC_KEY` the same between runs, or pseudonyms
   will no longer match earlier ones. Store it outside the repository.
3. For the scheduled run, add `PA_HMAC_KEY` as a GitHub Actions secret. It has not been set yet.

## Monthly run

The workflow `.github/workflows/monthly.yml` is scheduled for 03:17 UTC on the 2nd of each month and can also be started by
hand. It runs the pipeline, opens a GitHub issue for each alert, and uploads the report pack and extracts. On current data,
expect about 9 issues from the first run.

To run it locally: `python -m pa run --through latest`, which covers October 2021 to the latest full month. Without `--through` it reproduces the reference
results, October 2021 to September 2026.

A successful run deletes the raw exports and writes `data/outputs/manifest.json`. `python -m pa verify` shows which data, code and settings made the
published files, and fails if one has changed. After a failed run the raw exports stay for a rerun.

A run publishes all of its results at the end, or none. Earlier months stay as they were, except hiring figures for the latest three months: an accepted
offer counts only once the person has joined. With `--skip-models`, results are published without the model tables.

## Going back to an earlier run

```bash
python -m pa rollback --list                              # runs that can be restored
python -m pa rollback --reason "wrong exchange rate"      # the run before the live one
python -m pa rollback --to 20261226T114211Z               # a certain run, also to go forward again
```

All files come back together or none do, and `pa verify` then passes. Runs from before 27 December 2026 kept no copy and cannot be restored this way. On GitHub
each monthly run is an artifact, kept for 90 days, with the same `runs` folder inside.

## Deletion on time

Every run deletes raw exports and refused rows over 30 days old and run folders over 24 months old, also when it fails. If months can pass without a run,
schedule the same clean-up every day on the computer that holds the data. Replace the path with the project's:

```bash
# Linux, in crontab -e
0 6 * * * cd /path/to/project && PYTHONPATH=src .venv/bin/python -m pa purge
```

```powershell
# Windows
$run = New-ScheduledTaskAction -Execute "C:\path\to\project\.venv\Scripts\python.exe" -Argument "-m pa purge" -WorkingDirectory "C:\path\to\project\src"
Register-ScheduledTask -TaskName "People analytics purge" -Action $run -Trigger (New-ScheduledTaskTrigger -Daily -At 6am)
```

The GitHub run needs none: its computer is deleted afterwards.

## What to check

| Check | Where | Expected |
|---|---|---|
| Run finished | Exit code | 0. Code 2 means a data-quality check failed |
| Data quality | `data/outputs/dq_report.json` | `passed` is true, 9 of 9 checks |
| Headcount and attrition | Dashboard, Product demo, KPIs | In line with last month; explain any jump |
| Model against baseline | `data/outputs/attrition_metrics.json` | Chosen model above tenure-only |
| Fairness | Dashboard, Product demo, Checks | Read the gaps with their intervals |
| Drift | Dashboard, Product demo, Checks | No input above its limit; expected over observed exits between 0.8 and 1.25 |
| Alerts | `data/outputs/alerts.json` | Each one reviewed by the unit's HR business partner |

## When something fails

| Symptom | Cause and action |
|---|---|
| Alert `input_drift` | An input changed against a year ago. Ask the owner of the source system. If it is an error, correct it and run again, or roll back |
| Alert `model_calibration`, `model_ranking` or `predictions_missed` | The model fits less well. The model owner decides whether to change it. Stop using the team bands if the severity is high |
| Exit code 2 | A quality check failed. The previous results are still published. Open `data/failed_run/dq_report.json`, correct the source file, run again |
| Exit code 1 | A step failed; the log names it. The previous results are still published |
| "close programs that have files in it open" | Windows could not replace a results folder. Close Power BI, Excel or the dashboard, then run again |
| API returns 503 | No published results were found, or their quality report is missing. Run the pipeline |
| API returns 503 on `/ready` only | The body names the failed check: no key set, or a results file missing or unreadable |
| API returns 429 | More than 120 requests a minute from one address. Raise `PA_RATE_LIMIT`, or set `FORWARDED_ALLOW_IPS` if the API is behind a proxy |
| API returns 500 | Search the log for the `X-Request-ID` of the response |
| Dashboard shows a data-quality error | Same cause. Do not use the figures until a run passes |
| Run stops on a leakage error | One feature predicts exits too well. Check that it holds no information from after the snapshot date |
| Blank cells | Hidden because fewer than 10 people are involved. Blank does not mean zero |

## Using real company data

1. Replace the simulated export with files that match the column contracts in `src/pa/ingest.py`.
2. Review the [DPIA](dpia.md) with the data protection officer before loading any real record.
3. Recheck the model against its baselines and repeat the fairness audit. Results on simulated data do not carry over.
4. Use team bands to start a conversation, never to make a decision about a person.

## Open items

- Power BI report file: extracts, measures and a [build guide](../powerbi/README.md) are ready; the measures have not been run in Power BI Desktop.
- API: not yet deployed. The dashboard runs on Streamlit Community Cloud and updates when `main` changes.
- With real data the repository must be private, because alerts become GitHub issues that name teams.
- No time-to-promotion analysis or time-to-hire alert.

Open findings are in the [risk register](risk-register.md), and the order of work in the [project plan](project-plan.md).
