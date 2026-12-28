# People Analytics & Automation

[![CI](https://github.com/melvinmathew9991/people-analytics-automation/actions/workflows/ci.yml/badge.svg)](https://github.com/melvinmathew9991/people-analytics-automation/actions/workflows/ci.yml)

How public employers hire, keep and pay people, from real public records: a dashboard, three models tested on later data, and a monthly pipeline that
turns HR system exports into KPIs, team attrition risk, pay-equity checks, forecasts, a report pack, alerts and Power BI extracts.

**[Open the live dashboard](https://people-analytics-automation.streamlit.app/)** · **[Read the case study](docs/case-study.md)**

Independent project by Melvin Mathew. Started 14 October 2026. Not affiliated with the organisations whose data it uses.

**About the data.** The findings come from six real public sources, all US government employers. The monthly pipeline itself runs on a simulated 7,700-person company,
because no employer publishes pay, managers, engagement, hiring and exits for the same people. That part is labelled as a product demo: it shows whether the methods
recover effects planted in the data, not how accurate they would be at a real company.

## Questions it answers

| HR question | Output |
|---|---|
| How many people do we have, how many leave, and how fast do we fill roles? | 10 KPIs, each with one definition |
| Which teams are likely to lose people in the next six months, and why? | Expected exits and main drivers per team, never per person |
| Are women paid less for the same work? | Raw and adjusted gap per job category, with the EU directive's 5% flag |
| Are promotions fair, and how much do we hire from inside? | Promotion gap, internal fill rate, transfers |
| Which hiring sources bring people who stay? | Funnel and retention by source |
| How many people will each unit have in six months? | Forecast tested against simple baselines |
| Can we trust the numbers? | 9 data-quality checks; a failure stops publication |

## Main results

**Real data**

| Data | Finding |
|---|---|
| US federal employee survey, 674,207 answers in 2024 | Half of those who rate senior leaders low are looking for another job, against 14% of those who rate them high. A model trained on 2023 answers and tested on 2024 has a PR-AUC of 0.50 against 0.22 for guessing |
| US federal job announcements, 323,914 in the latest settled year | 46% end with nobody selected. A model trained on earlier announcements predicts which ones end in a selection better than the number of applications alone: PR-AUC 0.73 against 0.66, and 0.57 for guessing (gain CI +0.05 to +0.10) |
| US federal workforce, about 2 million people | Quit rate falls from 18.8% in the first year of service to 1.0% after 20 years. On average, no model forecast headcount better than assuming no change |
| Montgomery County, MD, about 10,000 people a year | Women are paid 1.70% less in the same grade and department (2025, CI 0.89 to 2.51), but the gap disappears when division is used instead of department |
| Marin County, CA, 2017–2019 | The attrition model has twice the base rate's PR-AUC (0.092 against 0.046), but no clear gain over tenure alone |
| Fulton County, GA, about 4,200 filled posts | Half of vacated posts are refilled within 119 days. A department's past resignations help predict its next six months; no forecast beat assuming no change |

**Simulated company (product demo)**

| Check | Finding |
|---|---|
| Attrition model | The attrition model beats a tenure-only model: PR-AUC 0.103 against 0.090 (gain +0.013, CI +0.006 to +0.022). The base rate is 0.062 |
| Pay gaps | All three planted pay gaps are flagged on 11 of 17 simulated companies. One company had a false flag |

Full tables, intervals and checks are in [docs/results.md](docs/results.md).

**Limits to know before using it**

- Resignation predictions are modest. Even among the 10% of people rated most at risk, most do not leave.
- A "high" team band is a reason to look closer. On average the model overstates the risk of those teams by about 15%.
- Younger staff are flagged far more often than older staff, which is one reason no individual score is stored or shown.
- The real sources are different employers and dates, so they are never combined. Saying you may leave is not leaving, and the hiring data ends in 2023 and has no interviews or offers.

## How it works

```
HR exports ─► ingest ─► warehouse ─► quality checks ─► KPIs and models ─► dashboard, report pack,
              │         (DuckDB)     (stop on failure)                    alerts, Power BI, API
              └─ names and IDs removed here; gender and age kept in a separate restricted table
```

A GitHub Actions workflow is scheduled for the 2nd of each month. For a real employer, the simulated export step would
be replaced by the export from its HR system. See [docs/architecture.md](docs/architecture.md).

Built with Python, DuckDB (SQL), pandas, scikit-learn, LightGBM, statsmodels, lifelines, Streamlit, FastAPI and GitHub Actions.

## Skills shown

| Area | What to look at |
|---|---|
| Data engineering | Column contracts, DuckDB star schema, quality checks: `src/pa/ingest.py`, `sql/`, `src/pa/quality.py` |
| Machine learning | Time-based split, baselines, leakage screen, SHAP, survival models: `src/pa/models/` |
| Statistics | Pay-gap regression, bootstrap intervals, forecast backtests, checks on 17 seeds: [results](docs/results.md) |
| Responsible AI and privacy | Fairness audit, pseudonyms, small-group rules: [responsible AI](docs/responsible-ai.md), [data governance](docs/data-governance.md) |
| Software engineering | Strict types, 99% test coverage, security scans, CI on Windows and Linux, Docker, FastAPI: `tests/`, `scripts/`, `.github/workflows/` |
| Reporting | Streamlit dashboard, HTML report pack, DAX measures: `app/`, `src/pa/reports/`, `powerbi/` |
| Delivery | [Scope of work](docs/sow.md), [success metrics](docs/success-metrics.md), [sprint plan](docs/project-plan.md), [risk register](docs/risk-register.md) |

## Run it

You need git and any Python from 3.9 (on Ubuntu or Debian: `sudo apt install git python3-venv libgomp1`). One command, the same on Windows and Linux, sets everything up and runs the tests (about 5 to 10 minutes, mostly
downloads):

```bash
python scripts/setup.py                 # python3 on some Linux systems
```

It finds or downloads Python 3.13, installs the locked packages into `.venv`, creates `.env` with new random keys and turns on the commit checks. Then:

```bash
source .venv/bin/activate               # Windows: .venv\Scripts\activate (Git Bash: source .venv/Scripts/activate)
python -m pa run                        # full pipeline, 1 to 3 minutes
streamlit run app/streamlit_app.py      # dashboard
pytest                                  # 277 tests, about 2 minutes, no network needed
```

The pipeline and API read their keys from the environment. In Bash, load them with `set -a; . ./.env; set +a`. Without `PA_HMAC_KEY` a run uses a random
key, so its pseudonyms do not match those of other runs.

| Command | What it does |
|---|---|
| `python -m pa run --employees 1500` | Small run, about 30 seconds |
| `python -m pa run --through latest` | Covers every month up to the latest full one, as the monthly workflow does |
| `python -m pa verify` | Checks the published files against their manifest: which data, code, settings and model made them |
| `python -m pa rollback` | Publishes the results of the run before again; `--list` and `--to` choose another |
| `python -m pa purge` | Deletes raw exports, refused rows and saved runs that are past their time limit |
| `python -m pa stability` | Repeats the pipeline on seven seeds, about 5 minutes. With `--targets`: the ten seeds of the [success metrics](docs/success-metrics.md) |
| `python -m pa opm` | US federal workforce (about 3 GB and 1 hour the first time) |
| `python -m pa mcg` | Montgomery County pay equity (about 2 MB) |
| `python -m pa marin` | Marin County attrition (about 6 MB) |
| `python -m pa fulton` | Fulton County vacancies and separations (about 60 MB download, 3 MB kept, 1 minute) |
| `python -m pa fevs` | US federal employee survey: engagement and intention to leave (about 50 MB, 4 minutes) |
| `python -m pa usajobs` | US federal job announcements and their outcome (about 260 MB) |
| `uvicorn pa.api:app` | Team-level API. Set `PA_API_DOCS=1` to open its `/docs` page |
| `python scripts/load_test.py` | Load test of the API with 10 clients at once, about 15 seconds |
| `python scripts/check.py` | Every check CI runs: lint, types, secrets, dependencies, code, tests |
| `python scripts/check_image.py` | Builds the API image, tests every endpoint and runs the load test (needs Docker) |

The report pack opens from `data/outputs/reports/index.html`.

## Privacy

- Names, emails and raw IDs are removed when data is loaded.
- Gender and age are never model inputs. They are kept in a separate table, read only for the fairness,
  pay and promotion checks.
- Groups under 10 people, and counts of 1 to 9 people, are hidden in every published table, including counts that could be worked out from a
  rate and its base. A test searches every published file for them. [Data governance](docs/data-governance.md#5-suppression-rule) lists the limits.
- Person-level data stays on the machine that ran the pipeline. Only aggregates are in this repository.

## Status

State on 28 December 2026: [version 1.0.0](CHANGELOG.md) is released. The pipeline, API and real-data tracks are built, the dashboard is live, and the monthly run has passed on GitHub. CI also builds and tests
the API's Docker image, which is not deployed. All 13 audit findings are closed ([risk register](docs/risk-register.md)).

Still open: the Power BI report file, and the runbook followed by another person on their own computer. See the [project plan](docs/project-plan.md).

## Report a problem

Check [known errors and fixes](docs/runbook.md#4-when-something-fails), then open an issue: there are forms for errors, wrong figures and change
requests. Report security or privacy problems privately, as described in the [security policy](.github/SECURITY.md).

## Licence

The code and documents are under the [MIT licence](LICENSE), © 2026 Melvin Mathew. It does not cover the source data, which keeps the terms of its publisher: Marin County
ODbL 1.0, Fulton County CC BY 4.0, both with attribution; Montgomery County states none. All terms are in [data governance](docs/data-governance.md#1-sources-and-licences).

## Documents

| Document | Contents |
|---|---|
| [Project brief](docs/project-brief.md) | Problem, users, requirements, results so far |
| [Scope of work](docs/sow.md) · [Success metrics](docs/success-metrics.md) | Deliverables and acceptance criteria; targets fixed in advance |
| [Project plan](docs/project-plan.md) | Status, sprints, what is still open |
| [Results](docs/results.md) | All findings with intervals and limits |
| [Architecture](docs/architecture.md) · [Low-level design](docs/low-level-design.md) · [Design](docs/design.md) | How it is built; schemas and API; what each output shows |
| [Data governance](docs/data-governance.md) · [Security](docs/security.md) | Data inventory, suppression, retention, law; threats and controls |
| [Responsible AI](docs/responsible-ai.md) · [Risk register](docs/risk-register.md) | Fairness, permitted use, oversight; audit findings and risks |
| [Case study](docs/case-study.md) | The question, findings, what could be predicted, limits: two pages |
| [Runbook](docs/runbook.md) | Set-up, monthly run, checks, troubleshooting, rollback |
| [Handover guide](docs/handover.md) | What a new owner takes over, using real data, open items |
| [Model card](docs/model-card.md) · [DPIA](docs/dpia.md) | Attrition model use and limits; data protection assessment |
| Data cards: [simulated](docs/data-card-synthetic.md), [OPM](docs/data-card-opm.md), [Montgomery](docs/data-card-montgomery.md), [Marin](docs/data-card-marin.md), [Fulton](docs/data-card-fulton.md), [employee survey](docs/data-card-fevs.md), [job announcements](docs/data-card-usajobs.md) | Sources, licences, definitions, known problems |
| [Power BI guide](powerbi/README.md) · [Measures](powerbi/measures.md) | Building the Power BI report |
| [Contributing](CONTRIBUTING.md) · [Changelog](CHANGELOG.md) | Engineering standards; release history |
