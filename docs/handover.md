# Handover guide

What a new owner takes over, what to do before real data is used, and what is still open. Every operating step is in the [runbook](runbook.md).

## What you take over

| Item | Where | First step |
|---|---|---|
| Code, results and documents | This repository | [Set up](runbook.md#1-set-up-once) and make one run |
| Monthly run | GitHub Actions, *Monthly people pack* | Check that the secret `PA_HMAC_KEY` is set and that the last run passed |
| Live dashboard | Streamlit Community Cloud, in the owner's account | Deploy it again from your own account, or be given access |
| Keys | `.env`, GitHub Actions secrets | Receive `PA_HMAC_KEY` over a safe channel; make a new `PA_API_KEY` |
| Alerts | GitHub issues labelled `people-analytics-alert` | Agree who reviews them each month |

## Using real company data

1. Review the [DPIA](dpia.md) with the data protection officer before loading any real record.
2. Make the repository private: alerts become GitHub issues that name teams.
3. Put files that match the column contracts in `src/pa/ingest.py` into `data/raw/` and run with `--skip-generate --delete-raw`. Without
   the first option the run stops; without the second the exports stay, so schedule [`pa purge`](runbook.md#9-deletion-on-time). Comparisons with planted effects are left out. The dashboard's
   *Product demo* tab still says the company is simulated and needs new wording. The GitHub workflow always simulates, so it needs changing first.
4. Recheck the model against its baselines and repeat the fairness audit. Results on simulated data do not carry over.
5. Use team bands to start a conversation, never to make a decision about a person.

## Open items

- Power BI report file: extracts, measures and a [build guide](../powerbi/README.md) are ready; the measures have not been run in Power BI Desktop.
- API: not deployed. The container image is built and tested in CI.
- Runbook: followed in a fresh copy on Windows and in a new Ubuntu 24.04 container, not on a clean Windows machine and not by another person.
- No time-to-promotion analysis or time-to-hire alert.
- Dashboard code: one file of about 1,470 lines, tested but outside the strict type check. Split it if it keeps growing.

Risks are in the [risk register](risk-register.md), and the order of work in the [project plan](project-plan.md).
