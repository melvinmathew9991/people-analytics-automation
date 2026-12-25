# People Analytics & Automation

An end-to-end people analytics pipeline: raw HR system exports in, governed warehouse, KPIs,
attrition, pay-equity, mobility and headcount models, and automated monthly outputs (HRBP report
pack, alerts, Streamlit dashboard, Power BI extracts, team-level API).

> **Synthetic data.** There is no real employee data in this project. All data comes from the
> project's own seeded generator (`src/pa/generator.py`), which simulates a 7,700-person
> multinational over 60 months and writes system-shaped exports (Workday-style HRIS, iCIMS-style
> ATS, LMS, performance, engagement survey, payroll). The generator **plants known effects** and
> records them in `ground_truth.json`, so every model is graded on whether it recovers what was
> planted. That proves the methods and the pipeline work; it does **not** prove anything about real
> workforces, and real-world predictive accuracy is unknown until this runs on real data.
>
> **Real-data track.** `python -m pa opm` runs the KPI, attrition-rate and forecast parts on real,
> public US federal workforce data from OPM (see [Real data: US federal workforce](#real-data-us-federal-workforce-opm)
> and [docs/DATA_CARD_OPM.md](docs/DATA_CARD_OPM.md)). It has no person IDs and no gender, so it cannot
> test the individual attrition model, pay equity or fairness. `python -m pa mcg` runs the pay-equity
> method on real public salaries (Montgomery County, MD); see [Real data: pay equity](#real-data-pay-equity-at-montgomery-county-md).
> `python -m pa marin` runs the attrition model and fairness check on real, masked employee records
> (Marin County, CA); see [Real data: attrition](#real-data-attrition-at-marin-county-ca).

## The questions it answers

| HR question | Output | Where |
|---|---|---|
| How many people, how many leave, how fast do we fill roles? | KPI catalogue (10 KPIs, one definition each) | `src/pa/kpis.yaml`, dashboard, HRBP pack, Power BI |
| Which **teams** are likely to lose people in the next six months, and why? | Team-level expected exits and actionable drivers (no individual scores) | `models/attrition.py` |
| What drives exits, and when? | Discrete-time hazard and Cox time-varying models; retention curves by hire source | `models/survival.py` |
| Does the attrition model treat groups fairly? | Flag-rate, recall and calibration by gender and age band, with CIs; proxy check | `models/fairness.py` |
| Are women paid less for the same work? | Raw vs adjusted gap per job category; 5% flag (EU Pay Transparency Directive) | `models/pay_equity.py` |
| Are promotions fair, and how much do we hire from inside? | Promotion gap (logit), internal fill rate, transfers | `models/mobility.py` |
| How many people will each unit have in six months? | Damped ETS vs naive baselines, rolling-origin MASE | `models/forecast.py` |
| Which hiring sources bring people who stay? | Funnel conversion and 90-day / 1-year retention by source | `hiring.py` |
| Can HR trust the numbers? | Schema contract, 9 DQ checks incl. payroll and ATS reconciliation; run stops on failure | `ingest.py`, `quality.py` |

## Pipeline

```
generator ─► raw CSV exports + ground_truth.json
   ingest ─► schema contract · quarantine bad rows · HMAC pseudonyms · protected attributes split off
            ── PII boundary: nothing past here holds names, emails, raw IDs, gender or birth year ──
warehouse ─► DuckDB: staging → conformed (as-of monthly snapshots) → marts (star schema)
  quality ─► 9 checks + reconciliation ── any failure stops the run before publishing
     kpis ─► KPI catalogue (YAML + SQL), suppression of groups < 10
   models ─► attrition · survival · fairness · pay equity · mobility · forecast
  publish ─► HRBP pack (HTML) · alerts → GitHub issues · Power BI CSV extracts · Streamlit · FastAPI
```

The monthly GitHub Actions workflow runs the whole thing on a schedule. In a real deployment the
`generate` step is replaced by the HRIS/ATS export pull; everything after it is unchanged.

## Measured results (seed 42, full scale)

All numbers below are produced by `python -m pa run` and stored in `data/outputs/`.

**Data and governance**
- 14,281 workers, 482,474 employee-months, 196,055 applications. Warehouse reproduces the
  generator's monthly headcount, hires and exits exactly for all 60 months (test).
- All 9 DQ checks pass on clean data. With defects injected (`--defects`), the run fails five
  checks covering all six planted defects (duplicate worker, termination before hire,
  negative pay, out-of-range rating, orphan application, payroll mismatch) and publishes nothing.

**Attrition (6-month voluntary exit, test prevalence 6.2%)** — time split with a six-month embargo,
94k training and 32k test snapshot rows, 95% CIs by employee-cluster bootstrap.

| Model | PR-AUC (95% CI) | ROC-AUC | Recall in top 10% |
|---|---|---|---|
| Base rate | 0.062 | 0.500 | – |
| Tenure-only logistic | 0.090 (0.083–0.098) | 0.608 | 18.5% |
| All-features logistic (**shipped**) | 0.103 (0.095–0.114) | 0.640 | 21.7% |
| LightGBM | 0.102 (0.094–0.113) | 0.634 | 20.2% |

The shipped logistic model beats tenure-only by +0.013 PR-AUC (CI +0.006 to +0.021). LightGBM ties the logistic model (gain CI −0.007
to +0.005), so the selection rule ships the simpler logistic model. Predictability is moderate by
design: the generator includes unobserved individual and team effects and a noisy survey, as real
data would. Largest single-feature Gini 0.21 (leakage limit 0.35).

**Team risk bands** (the published output, checked on test snapshots 42 and 48): teams marked high lost 6.9% in six
months against 5.8% for normal teams (1.19×, CI 1.04–1.43), but only 20% of high teams really had an exit rate 1.25×
the company's, about the same as normal teams (21%). Predicted and observed team rates have a rank correlation of
0.42 (CI 0.24–0.58), against 0.33 for ranking teams by their own past exit rate. Across seven seeds the bands do
better: see [Which findings hold on other seeds](#which-findings-hold-on-other-seeds).

**Driver recovery** (discrete-time hazard vs planted log-odds): all 10 terms have the right sign;
the 95% CI covers the planted value for 7 of 10. Pay (0.70×) and engagement (0.69×) are attenuated,
the expected result of omitted individual heterogeneity and a noisy, lagged survey. The referral
first-year effect is recovered at 0.41× and its CI includes zero.

**Fairness** (top-10% capacity): gender recall gap +0.6 pts (CI −3.9 to +4.5), flag-rate gap
+2.5 pts (CI +1.3 to +3.7); women's exit rate is under-predicted on this seed
(calibration 0.91) but not on others. Age: under-30s
are flagged at 18.1% vs 1.4% for 45+, recall 30.5% vs 10.6%. Gender proxy AUC from model features:
0.56. See the self-audit below.

**Pay equity**: 30 job categories, none suppressed. Exactly the three planted categories are
flagged on this seed (Engineering L4 5.9%, Sales L3 8.2%, Sales L4 8.2% adjusted gap); no false flags; the 95%
CI covers the planted gap in 30 of 30 categories.

**Promotion gap**: women's log-odds −0.273 (CI −0.340 to −0.206) vs planted −0.30.

**Forecast** (6-month horizon, 19 origins × 6 units): mean MASE drift 2.25, damped ETS 2.26,
naive 2.35, seasonal naive 4.44. ETS beats naive in only 2 of 6 units. No model reaches MASE < 1:
an honest negative result — at this horizon, headcount is close to a random walk.

### Which findings hold on other seeds

`python -m pa stability` re-runs the full pipeline on seeds 42 and 1–6 (`data/outputs/stability.json`).

| Finding | Across the seven seeds |
|---|---|
| Logistic chosen over LightGBM | 7 of 7 |
| High-band teams lose more people than normal ones | 7 of 7, by 1.19× to 1.83×. Pooled: 7.7% vs 5.0% |
| High-band risk is overstated | Pooled: 2,090 exits predicted, 1,824 observed |
| Under-30s who leave are flagged more often than over-45s | 7 of 7 (recall gap +20 to +33 pts) |
| All ten driver signs right; promotion gap CI covers the planted value | 7 of 7 |
| All three planted pay gaps flagged | 4 of 7; the other three each miss one. No false flag on any seed |
| Women's exits under-predicted | Only on seed 42 (0.91); the others over-predict them (1.06–1.16) |
| Women who leave flagged more often than men who leave | CI above zero on 3 of 7; not on seed 42 |
| Best forecast model | Changes with the seed: drift 3, naive 3, damped ETS 1 |

## Real data: US federal workforce (OPM)

`python -m pa opm` runs the parts of the pipeline that public data can support on real records:
OPM's Federal Workforce Data, Oct 2021 – Oct 2026 (61 monthly snapshots of about 2 million
employees, plus every accession and separation). Each record-level file is reduced to counts and
deleted on download; only aggregates are kept. Details and definitions:
[docs/DATA_CARD_OPM.md](docs/DATA_CARD_OPM.md). All numbers below are in `data/outputs/opm/`.

**Data quality.** All blocking checks pass (every month present, every count parses, schema
contract). Headcount change reconciles to accessions minus separations with a median gap of 0.15% of
headcount; the worst month is Oct 2025 (4.1%), when Deferred Resignation Program exits effective at
the end of September were processed. Since mid-2024 OPM reports most separations with occupational
category "NO DATA REPORTED"; the pipeline fills it from the occupational series code (each of 662
series maps to exactly one category in the snapshots), covering 40% of separations, with 1.2% left
unknown. The Sep 2026 headcount in the warehouse equals the raw file (2,017,021).

**Workforce.** Headcount rose from 2.18M (Oct 2021) to a peak of 2.31M (Oct 2024), then fell to
2.02M (Oct 2026); the 12-month net change bottomed at −269k (Jan 2026). In the 12 months to Oct 2026:
quit rate 4.2%, retirement rate 4.6%, RIF or termination 1.5%, all separations except transfers
11.0% (peak 16.8% in the 12 months to Mar 2026); 188k new hires. Deferred Resignation Program exits
peaked at 139k in a trailing 12-month window (to Apr 2026).

**Who quits** (12 months to Oct 2026, quits over average headcount, groups under 10 suppressed):

| Length of service | <1 yr | 1–2 | 3–4 | 5–9 | 10–19 | 20+ |
|---|---|---|---|---|---|---|
| Quit rate | 18.8% | 8.8% | 5.8% | 4.4% | 2.3% | 1.0% |

Quits fall with age as well (under 20: 29.0%; 25–29: 9.3%; 60–64: 1.7%), and supervisors quit at half
the rate of non-supervisory staff (2.2% vs 4.6%). Every group's quit rate is lower than in the previous
12 months except the youngest. These are descriptive rates, not causal effects; service band and age
are as recorded at separation and on the snapshot.

**Forecast, re-run on real data.** The synthetic track's evaluation, unchanged, on 17 real series
(the 16 departments with at least 10,000 staff throughout, plus the total), 20 rolling origins,
6-month horizon: mean MASE naive 6.43, drift 6.82, damped ETS 7.13, seasonal naive 14.89. ETS beats
naive in 4 of 17 series. Errors peak for origins Aug–Oct 2025 (naive MASE 11–15), when policy-driven
exits hit, and drop to about 1.5–2 for 2026 origins. The synthetic finding holds and is stronger on
real data: no model forecasts headcount well at six months, and the main swings come from policy
decisions no time-series model can see. Workforce plans should use scenarios, not point forecasts.

**What the real data cannot test.** There is no person ID (so no individual attrition model, survival
model or fairness audit), no gender or race since 2026 (so no pay-equity or promotion-gap check), and
no performance, engagement or recruiting-funnel data. The federal civil service is also very unlike
the simulated company: its quit rate (4.2%) is a third of the simulated voluntary attrition (12.8%).

## Real data: pay equity at Montgomery County, MD

`python -m pa mcg` runs the synthetic track's pay-equity method, unchanged, on real public salaries:
Montgomery County, Maryland employees, 2019–2025 (about 10,000 a year, with gender, grade and
department; no names). Category = pay grade, the county's job-evaluation level; control =
department. Details and limits: [docs/DATA_CARD_MCG.md](docs/DATA_CARD_MCG.md). Numbers are in
`data/outputs/mcg/`.

**Organisation-wide** (grade and department fixed effects): women are paid 1.4–2.0% less than men in
the same grade and department in every year 2019–2025 (2025: 1.70%, CI 0.89–2.51); the raw gap is
2.4–5.4%. The adjusted gap is **not robust**: controlling for division instead of department removes it
(−0.31%, CI −1.11 to +0.50), and dropping pay under half the grade median (149 people, possibly part-time)
shrinks it to 1.25%. The data has no tenure or step, so a seniority difference cannot be ruled out.

**By grade (2025)**: 49 of 100 grades have at least 10 women and 10 men (9,782 of 10,610 staff). The 5%
point-estimate rule flags 8 grades (3 with women paid less, 5 with women paid more), but only 3 grades
have an interval excluding zero, against 2.5 expected by chance alone, and only one flagged grade (10:
women paid 6.0% more; raw gap 34%, a sign of part-time staff) is among them.

**What this teaches about the method.** On synthetic data the 5% rule raised no false flags, but missed a planted gap on 3 of 7 seeds.
On real data with small grades, the point estimate is noisy (median interval width 9 points), so a
5% flag alone would send most grades to a joint pay assessment on noise. The output now carries an
`evidence` column, and a flag should be read with its interval. Recovery check: lowering women's pay
by 6% in three real grades moves each adjusted gap by exactly 6.0 points.

## Real data: attrition at Marin County, CA

`python -m pa marin` runs the attrition method on real, person-level records: County of Marin, California
employees with masked IDs, hire and exit dates and exit reasons. Same estimators, hyperparameters and
selection rule as the synthetic track, nothing tuned; the label is a voluntary exit (not retirement) in the
next 12 months. The county's two files are modelled separately. Details, data problems and limits:
[docs/DATA_CARD_MARIN.md](docs/DATA_CARD_MARIN.md). Numbers are in `data/outputs/marin/`.

| Test period | Exits / rows | Model | PR-AUC (95% CI) | ROC-AUC | Exits caught in top 10% |
|---|---|---|---|---|---|
| Year-ends 2017–2019 | 285 / 6,234 (4.6%) | Base rate | 0.046 | 0.50 | – |
| | | Tenure only | 0.084 (0.072–0.100) | 0.69 | 19.6% |
| | | **Logistic, all features (chosen)** | 0.092 (0.077–0.117) | 0.67 | 26.0% |
| | | LightGBM | 0.078 (0.066–0.097) | 0.65 | 22.1% |
| Year-end 2024 | 43 / 2,206 (1.9%) | Base rate | 0.019 | 0.50 | – |
| | | Tenure only | 0.043 (0.029–0.065) | 0.73 | 27.9% |
| | | **Logistic, all features (chosen)** | 0.047 (0.029–0.077) | 0.73 | 27.9% |
| | | LightGBM | 0.034 (0.022–0.059) | 0.66 | 18.6% |

- **There is real signal, but it is modest.** The chosen model has about twice the base rate's PR-AUC in both
  periods. At a 10% cut, 12% of those flagged in 2017–2019 left (5% in 2024), so most flags are wrong.
- **Tenure does most of the work.** Adding every other feature gives no clear gain over tenure alone
  (2017–2019: +0.008, CI −0.007 to +0.028). LightGBM is worse than logistic there (CI −0.029 to −0.001).
- **Calibration holds until conditions change.** Predicted exits are 1.04× actual in 2017–2019, but 1.59× in
  2024, when voluntary exits fell to 1.95% from 3.53% two years earlier.
- **Fairness, 2017–2019.** Women who left were flagged far more often than men who left (recall 32% vs 13%,
  gap +19 points, CI +10 to +28). Risk is over-predicted 2.0× for people aged 55+ and under-predicted (0.79×)
  for those under 35. The 2024 recall gaps are too uncertain to read.
- **Departments:** expected and observed exit rates have a rank correlation of 0.57 in 2017–2019 and 0.27 in 2024.

## Self-audit: what the results do not show

1. **The complex model did not earn its place.** LightGBM tied a logistic regression. Shipping
   LightGBM would have added opacity for no measured gain.
2. **Age disparity in who gets flagged.** Tenure and first-year effects correlate with age, so a
   "top 10% at risk" list would almost never include people over 45 (recall 10.6% vs 30.5%). This is
   one reason outputs stay team-level and are framed as team conversations, not individual targeting.
3. **One seed is not enough for a fairness conclusion.** Seed 42 alone suggests women's exits are under-predicted
   and that recall is equal by gender. Six other seeds over-predict women's exits, and three show a clear recall
   gap. The model partly routes the planted pay gap through compa-ratio, so pay equity and attrition risk
   should be read together.
4. **Measurement error attenuates drivers.** Engagement is seen only through a quarterly survey with
   25% non-response; its effect is recovered at about 70% of its true size.
5. **Synthetic data proves recovery, not reality.** The generator and the models share assumptions
   (for example, a logistic hazard), which flatters recovery. On real records (Marin County) a smaller version of the
   attrition model finds modest signal, mostly from tenure.
6. **A high band is a prompt to look, not a finding.** High teams do lose more people on average, but the model
   overstates their risk by about 15%, and with about 125 people in a typical team chance moves the exit rate a lot.

## Run it

Use Python 3.13: the lock files hold every dependency with its hash, and CI installs the same ones. The code also runs on
3.11, where you should use `pip install -e ".[dev]"` instead of the `pip install` line below.

```bash
python -m venv .venv && source .venv/bin/activate
pip install --require-hashes -r requirements-dev.lock
cp .env.example .env            # set PA_HMAC_KEY and PA_API_KEY, then export them
export PYTHONPATH=src

python -m pa run                       # full pipeline, ~2 minutes
python -m pa run --employees 1500      # small run, ~30 seconds
python -m pa run --defects --base /tmp/pa-defects   # negative control: must fail DQ and exit with code 2
python -m pa stability                 # same pipeline on seven seeds, ~3 minutes

streamlit run app/streamlit_app.py     # dashboard
uvicorn pa.api:app                     # API: /health, /kpis/{unit}, /attrition-risk/{unit}
open data/outputs/reports/index.html   # HRBP pack (print to PDF from the browser)

python -m pa opm                       # real-data track: download OPM files (~3 GB, ~1 h first time) and analyse
python -m pa opm --skip-download       # re-analyse the cached aggregates, no network
python -m pa marin                     # real-data attrition: Marin County employee records (~6 MB download)
python -m pa mcg                       # real-data pay equity: Montgomery County salaries (~2 MB download)

pytest                                 # 72 fast tests, ~90 s, no network needed
pytest --cov=pa                        # same, with coverage (98%; fails under 90%)
mypy && ruff check src tests app       # strict types and lint, as in CI
pytest -m slow                         # full-scale recovery test, ~3 min
```

Power BI: the pipeline writes the star schema to `data/powerbi/`; build steps and DAX measures are
in [`powerbi/README.md`](powerbi/README.md) and [`powerbi/measures.md`](powerbi/measures.md).

## Tools, and what is deliberately not used

Python, SQL (DuckDB), pandas, scikit-learn, LightGBM, SHAP, statsmodels, lifelines, Streamlit,
Power BI (DAX), FastAPI, Jinja2, GitHub Actions, Docker.

- **Airflow — not used.** One monthly batch job; a scheduled GitHub Actions workflow runs it with
  nothing to host. Airflow would be justified with many interdependent jobs and SLAs.
- **PySpark — not used.** ~482k employee-months and ~196k applications fit in memory; DuckDB runs
  every query in seconds. Spark would add cluster overhead without benefit at this size.
- **Databricks — not used.** Same reason as PySpark, plus it needs a paid workspace.
- **Kubernetes — not used.** One small API container; it runs on any container host.

## Privacy and ethics

- Direct identifiers are dropped at ingestion; worker, manager and candidate IDs become keyed
  HMAC-SHA256 pseudonyms (`PA_HMAC_KEY`, never committed).
- Gender, birth year and nationality live only in `data/restricted/`, are never model features, and
  are joined only inside the fairness audit, pay-equity and promotion analyses.
- Groups smaller than 10 people, and counts of 1–9 people, are hidden in every output (`src/pa/suppress.py`). Rates
  need at least 10 people in the denominator. No export has one row per hire, and cost per hire is rounded, because an
  agency fee is a share of one person's salary.
- After a failed data-quality check, alerts are not rebuilt from older results and the API serves no data.
- Attrition outputs are team-level only. No individual score is stored, displayed or served.
- Hiring analysis is process-level (source quality); there is no candidate scoring.
- OPM data: each record-level file is reduced to counts and deleted as soon as it is downloaded;
  no record is kept, committed, linked to another record or to any outside source.

See [docs/DPIA.md](docs/DPIA.md), [docs/MODEL_CARD.md](docs/MODEL_CARD.md),
[docs/DATA_CARD.md](docs/DATA_CARD.md), [docs/DATA_CARD_OPM.md](docs/DATA_CARD_OPM.md), [docs/DATA_CARD_MCG.md](docs/DATA_CARD_MCG.md),
[docs/DATA_CARD_MARIN.md](docs/DATA_CARD_MARIN.md).

## Layout

```
src/pa/            generator, ingest, warehouse, quality, kpis(.yaml), hiring, suppress,
                   models/ (attrition, survival, fairness, leakage, pay_equity, mobility, forecast),
                   reports/ (HRBP pack), alerts, powerbi, api, cli, stability,
                   opm/ (real-data track: source download + aggregation, analyse),
                   mcg (real-data pay equity: Montgomery County salaries),
                   marin (real-data attrition: Marin County employee records)
sql/               01_staging.sql, 02_conformed.sql, 03_marts.sql; opm/ (real-data warehouse)
app/               Streamlit dashboard (synthetic company, plus a Real data tab)
powerbi/           build guide and DAX measures
requirements*.lock hash-checked installs, built from requirements*.txt with the command at the top of each file
tests/             unit and integration tests, negative controls
docs/              PRD, architecture, design, rules, phases and sprint log, model/data cards, DPIA
data/outputs/      published aggregated outputs (person-level data is gitignored)
.github/workflows/ ci.yml (lint, types, tests, coverage), monthly.yml (scheduled pipeline, alerts as issues)
```
