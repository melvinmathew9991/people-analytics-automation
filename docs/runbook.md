# Runbook

How to set up, run, check and undo the monthly pipeline. Follow it from top to bottom the first time; no other document is needed.
Who owns what and what is still open is in the [handover guide](handover.md).

- [Set up](#1-set-up-once)
- [Monthly run](#2-monthly-run)
- [Check the results](#3-check-the-results)
- [When something fails](#4-when-something-fails)
- [Go back to an earlier run](#5-go-back-to-an-earlier-run)
- [Dashboard](#6-dashboard)
- [API](#7-api)
- [Keys](#8-keys)
- [Deletion on time](#9-deletion-on-time)

## 1. Set up, once

You need git, an internet connection and any Python from 3.9. On Ubuntu or Debian, first run `sudo apt install git python3-venv libgomp1`; the last two are often
missing, and setup or the model then fails. From an empty folder:

```bash
git clone https://github.com/melvinmathew9991/people-analytics-automation.git
cd people-analytics-automation
python scripts/setup.py        # python3 on some Linux systems
```

This takes about 5 to 10 minutes, longer on a slow connection, and ends with `Ready.` It installs Python 3.13 packages into `.venv`, creates `.env` with new random keys and runs the tests.
If this computer replaces an earlier one, copy the old `PA_HMAC_KEY` into `.env` before the first run.

**In every new terminal**, from the project folder, turn on the environment and load the keys. Nothing loads `.env` by itself.

```bash
# Linux
source .venv/bin/activate
set -a; . ./.env; set +a
```

```bash
# Windows, Git Bash
source .venv/Scripts/activate
set -a; . ./.env; set +a
```

```powershell
# Windows, PowerShell
.venv\Scripts\Activate.ps1
Get-Content .env | Where-Object { $_ -match '^\w+=' } | ForEach-Object { $n, $v = $_ -split '=', 2; Set-Item "env:$n" $v }
```

If PowerShell refuses to run the first line, run `Set-ExecutionPolicy -Scope Process RemoteSigned` and try again.

## 2. Monthly run

**When:** after payroll has closed, from the 2nd of the month.

### On GitHub

The workflow *Monthly people pack* starts by itself at 03:17 UTC on the 2nd. To start it by hand: Actions, Monthly people pack, Run workflow; or
`gh workflow run monthly.yml`. It takes about 3 minutes, opens one GitHub issue per alert unless the same one is already open, and keeps the report pack,
extracts and run folder as an artifact named `people-pack-<number>` for 90 days.

It needs the Actions secret `PA_HMAC_KEY`. It always runs on simulated data, and it does not change the repository or the live dashboard.

### On a computer

```bash
python -m pa run --through latest
```

It takes 1 to 3 minutes, depending on the computer, and covers October 2021 to the latest full month. Success is exit code 0 and a summary with `"quality_passed": true` and a `run_id`.
To see the exit code: `echo $?` in Bash, `$LASTEXITCODE` in PowerShell.

| Option | Use |
|---|---|
| none | Reproduces the published reference results, October 2021 to September 2026 |
| `--skip-generate` | **Needed with real exports.** Reads the files already in `data/raw/`. Without it, the run stops if they were not simulated here |
| `--keep-raw` | Keeps the simulated exports, which a successful run otherwise deletes |
| `--delete-raw` | Also deletes exports you supplied after a successful run. Without it they stay |
| `--skip-models` | Publishes without the model tables |
| `--create-issues` | Opens a GitHub issue per alert; needs the `gh` program, signed in |
| `--base <folder>` | Writes everything to another folder, for a trial that must not touch the published results. Give `verify` and `rollback` the same option |

A run publishes all of its results at the end, or none. Earlier months stay as they were, except hiring figures for the latest three months: an accepted
offer counts only once the person has joined.

## 3. Check the results

```bash
python -m pa verify
```

It must end with exit code 0 and an empty `changed` list: every published file is the one the run made. Then:

| Check | Where | Expected |
|---|---|---|
| Data quality | `data/outputs/dq_report.json` | `passed` is true, 9 of 9 checks |
| Headcount and attrition | Dashboard, Product demo, KPIs | In line with last month; explain any jump |
| Model against baseline | `data/outputs/attrition_metrics.json` | Chosen model above tenure-only |
| Fairness | Dashboard, Product demo, Checks | Read the gaps with their intervals |
| Drift | Dashboard, Product demo, Checks | No input above its limit; expected over observed exits between 0.8 and 1.25 |
| Alerts | `data/outputs/alerts.json` | Each one reviewed by the unit's HR business partner. About 9 on simulated data |
| Report pack | `data/outputs/reports/index.html` | Opens, and shows the right month |

Send the report pack only after these checks. If one fails and the cause is not clear, [go back](#5-go-back-to-an-earlier-run) first and look into it afterwards.

## 4. When something fails

After a failed run the previous results are still published and the raw exports stay for a rerun.

| Symptom | Cause and action |
|---|---|
| Exit code 2, "data-quality checks failed" | Open `data/failed_run/dq_report.json`, correct the source file, run again with `--skip-generate`. On GitHub the report is in the artifact `failed-run-<number>` |
| Exit code 2, "usage:" | An option is misspelt or not valid. Nothing ran |
| Exit code 2, "holds exports that were not simulated here" | Nothing was overwritten. Add `--skip-generate` to use them, or move them away to simulate |
| "another run is using" the folder | Wait until the other run or rollback has finished. The lock goes with it, also after a crash |
| Exit code 1 | A step failed; the log names it |
| "PA_HMAC_KEY not set" | The keys are not loaded. Repeat the last step of [Set up](#1-set-up-once), then run again: pseudonyms from this run match no other |
| "ensurepip is not available" or "libgomp.so.1: cannot open" | Linux system packages are missing. Run `sudo apt install python3-venv libgomp1`, then `python3 scripts/setup.py` again |
| "No module named pa" | The environment is off, or setup did not finish. Activate `.venv`, or run `python scripts/setup.py` again |
| Git Bash says "uname: command not found" | It was opened from a terminal where an environment was already active. Open Git Bash from the Start menu instead |
| "close programs that have files in it open" | Windows could not replace a results folder. Close Power BI, Excel or the dashboard, then run again |
| Run stops on a leakage error | One feature predicts exits too well. Check that it holds no information from after the snapshot date |
| `verify` lists files under `changed` | Someone edited a published file. Run again, or go back to an earlier run |
| Alert `input_drift` | An input changed against a year ago. Ask the owner of the source system. If it is an error, correct it and run again, or go back |
| Alert `model_calibration`, `model_ranking` or `predictions_missed` | The model fits less well. The model owner decides whether to change it. Stop using the team bands if the severity is high |
| Dashboard shows a data-quality error | Same cause as exit code 2. Do not use the figures until a run passes |
| Blank cells | Hidden because fewer than 10 people are involved. Blank does not mean zero |
| API returns 401 | The `X-API-Key` header is missing or is not the server's `PA_API_KEY` |
| API returns 503 | No published results were found, their quality report is missing, or no key is set. `/ready` names the failed check |
| API returns 429 | More than 120 requests a minute from one address. Raise `PA_RATE_LIMIT`, or set `FORWARDED_ALLOW_IPS` if the API is behind a proxy |
| API returns 500 | Search the log for the `X-Request-ID` of the response |

## 5. Go back to an earlier run

```bash
python -m pa rollback --list                              # runs that can be restored
python -m pa rollback --reason "wrong exchange rate"      # the run before the live one
python -m pa rollback --to 20261226T114211Z               # a certain run, also to go forward again
```

All files come back together or none do; `"changed": []` in the answer means they are intact. Each rollback is recorded in `data/runs/rollbacks.jsonl`.

Only runs in `data/runs/` on this computer can be restored, so a new copy of the project has none until its second run. Runs from before 27 December 2026
kept no copy. A GitHub run holds the same `runs` folder in its artifact.

## 6. Dashboard

**Live:** <https://people-analytics-automation.streamlit.app/>, on Streamlit Community Cloud. It shows the results committed to `main` and updates when `main`
changes. After a quiet period it sleeps: press the button on the page to wake it. Restart it and read its log from the owner's account at
<https://share.streamlit.io>.

**On this computer:** `streamlit run app/streamlit_app.py`, then open <http://localhost:8501>. Stop it with Ctrl+C.

**To change what the live page shows:** run `python -m pa run` and `python -m pa verify`, commit `data/outputs/` and `data/powerbi/` on a branch, and merge
by pull request. The documents quote the reference run, so do not commit a `--through latest` run without updating them. To undo it, revert the pull request.

## 7. API

Not deployed. To run it on this computer, with the keys loaded:

```bash
uvicorn pa.api:app             # http://127.0.0.1:8000, stop with Ctrl+C
```

| Address | Key needed | Healthy answer |
|---|---|---|
| `/health` | No | 200: the program is up |
| `/ready` | No | 200: a key is set and the results can be read |
| `/kpis` | Yes | 200 with the definition of each KPI |
| `/kpis/{business_unit}` | Yes | 200 with the latest figures; `All` is the whole company |
| `/attrition-risk/{business_unit}` | Yes | 200 with the team bands |

In Bash: `curl -H "X-API-Key: $PA_API_KEY" http://127.0.0.1:8000/kpis/All`. In PowerShell:
`Invoke-RestMethod http://127.0.0.1:8000/kpis/All -Headers @{ "X-API-Key" = $env:PA_API_KEY }`.

`python scripts/load_test.py` checks its speed, and `python scripts/check_image.py` builds and tests the container (needs Docker).

## 8. Keys

| Key | Where | To replace it |
|---|---|---|
| `PA_HMAC_KEY` | `.env`, and the GitHub Actions secret of the same name | Only if it leaked or on purpose: new pseudonyms will not match earlier ones. Change it in both places |
| `PA_API_KEY` | `.env` on the computer that runs the API | Change it, load it, restart the API, tell the API's users |

Make a new key with `python -c "import secrets; print(secrets.token_urlsafe(32))"`. Set the GitHub one with `gh secret set PA_HMAC_KEY`, which asks for the value.
Keep a copy of `PA_HMAC_KEY` in a password manager, never in the repository. What to do after a leak is in [security](security.md#5-access-and-secrets).

## 9. Deletion on time

`python -m pa purge --dry-run` lists what is past its limit without deleting it. Every run deletes simulated exports and refused rows over 30 days old and run folders over 24 months old, also when it fails. For exports you supplied it only
warns: **delete those yourself** with `pa purge`, or use `--delete-raw`. If months can pass without a run,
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
