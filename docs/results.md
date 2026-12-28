# Results

Full results behind the summary in the [README](../README.md). Every figure comes from a file in `data/outputs/`.
Real data comes first; the simulated company behind the product demo is last.

- [US federal workforce](#real-data-us-federal-workforce-opm)
- [Montgomery County pay equity](#real-data-pay-equity-at-montgomery-county-md)
- [Marin County attrition](#real-data-attrition-at-marin-county-ca)
- [Fulton County vacancies and exits](#real-data-vacancies-and-exits-at-fulton-county-ga)
- [US federal employee survey](#real-data-us-federal-employee-survey)
- [US federal job announcements](#real-data-us-federal-job-announcements)
- [Simulated company](#simulated-company-seed-42-full-scale)
- [Limitations of the results](#limitations-of-the-results)

## Real data: US federal workforce (OPM)

`python -m pa opm` runs the parts of the pipeline that public data can support on real records:
OPM's Federal Workforce Data, Oct 2021 – Oct 2026 (61 monthly snapshots of about 2 million
employees, plus every accession and separation). Each record-level file is reduced to counts and
deleted on download; only aggregates are kept. Details and definitions:
[data-card-opm.md](data-card-opm.md). All numbers below are in `data/outputs/opm/`.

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
department. Details and limits: [data-card-montgomery.md](data-card-montgomery.md). Numbers are in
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

**Implication for the method.** On synthetic data the 5% rule raised one false flag on 17 seeds, and missed a planted gap on 6 of them.
On real data with small grades, the point estimate is noisy (median interval width 9 points), so a
5% flag alone would send most grades to a joint pay assessment on noise. The output now carries an
`evidence` column, and a flag should be read with its interval. Recovery check: lowering women's pay
by 6% in three real grades moves each adjusted gap by exactly 6.0 points.

## Real data: attrition at Marin County, CA

`python -m pa marin` runs the attrition method on real, person-level records: County of Marin, California
employees with masked IDs, hire and exit dates and exit reasons. Same estimators, hyperparameters and
selection rule as the synthetic track, nothing tuned; the model is chosen on the last training year; the label is a voluntary exit (not retirement) in the
next 12 months. The county's two files are modelled separately. Details, data problems and limits:
[data-card-marin.md](data-card-marin.md). Numbers are in `data/outputs/marin/`.

| Test period | Exits / rows | Model | PR-AUC (95% CI) | ROC-AUC | Exits caught in top 10% |
|---|---|---|---|---|---|
| Year-ends 2017–2019 | 285 / 6,234 (4.6%) | Base rate | 0.046 | 0.50 | – |
| | | Tenure only | 0.084 (0.072–0.100) | 0.69 | 19.6% |
| | | **Logistic, all features (chosen)** | 0.092 (0.077–0.117) | 0.67 | 26.0% |
| | | LightGBM | 0.078 (0.066–0.097) | 0.65 | 22.1% |
| Year-end 2024 | 43 / 2,206 (1.9%) | Base rate | 0.019 | 0.50 | – |
| | | Tenure only | 0.043 (0.029–0.065) | 0.73 | 27.9% |
| | | **Logistic, all features (chosen)** | 0.047 (0.029–0.077) | 0.73 | 27.9% |
| | | LightGBM | 0.034 (0.022–0.059) | 0.66 | hidden (under 10 people) |

- **There is real signal, but it is modest.** The chosen model has about twice the base rate's PR-AUC in both
  periods. At a 10% cut, 12% of those flagged in 2017–2019 left (5% in 2024), so most flags are wrong.
- **Tenure does most of the work.** Adding every other feature gives no clear gain over tenure alone
  (2017–2019: +0.008, CI −0.007 to +0.028). LightGBM is worse than logistic there (CI −0.029 to −0.001).
- **Calibration holds until conditions change.** Predicted exits are 1.04× actual in 2017–2019, but 1.59× in
  2024, when voluntary exits fell to 1.95% from 3.53% two years earlier.
- **Fairness, 2017–2019.** Women who left were flagged far more often than men who left (recall 32% vs 13%,
  gap +19 points, CI +10 to +28). Risk is over-predicted 2.0× for people aged 55+ and under-predicted (0.79×)
  for those under 35. The 2024 recall gaps rest on too few people to publish.
- **Departments:** expected and observed exit rates have a rank correlation of 0.57 in 2017–2019 and 0.27 in 2024.

## Real data: vacancies and exits at Fulton County, GA

`python -m pa fulton` follows every regular post of Fulton County, Georgia through 247 weekly reports (September 2021 to December 2026) and every exit with
its reason. Exits equal the county's own monthly count in all 60 months. Definitions, broken reports and limits: [data-card-fulton.md](data-card-fulton.md).
Numbers are in `data/outputs/fulton/`.

| Measure | Result |
|---|---|
| Filled and vacant posts, December 2026 | 4,248 and 505: 10.6% vacant, down from 21.3% in January 2022 |
| Turnover, 12 months to November 2026 | 13.7%, of which resignations 9.1% |
| Resignations a year | 15.1% in 2022, 11.4%, 10.8%, 9.9%, then 9.3% in 2026 (11 months, scaled to a year) |
| Vacated posts refilled within 90, 180, 365 days | 39% (CI 38–40), 68% (67–70), 89% (88–90); median 119 days |

**Does a department's past predict its resignations?** Three methods, each using earlier months only, tested on seven separate half-years:

| Method | Error score (Poisson deviance, lower is better) | Average miss | Rank correlation |
|---|---|---|---|
| Same rate for every department | 3.02 | 2.5 resignations | – |
| The department's own past year | 1.83 | 2.1 | 0.46 |
| **A blend of the two (used)** | 1.64 | 2.1 | 0.47 |

- **The past helps.** The blend beats one county rate (−1.37, CI −3.38 to −0.21) and the department's own past alone (−0.19, CI −0.28 to −0.10). The average
  miss is hardly better than with the past alone, and the ranking of departments is only moderate.
- **All three expect too many exits:** 1,622 against 1,468 for the blend, because resignations kept falling.
- **Headcount: no method beat "no change"** over six months (average error 1.60 against 1.62 for drift, 1.67 for damped ETS), on the county and its 11 larger
  departments. This matches the federal result. The 80% ranges held 81.9% of actual values.

## Real data: US federal employee survey

`python -m pa fevs` measures engagement the official way and checks it against OPM's published scores. Definitions and limits: [data-card-fevs.md](data-card-fevs.md).
Numbers are in `data/outputs/fevs/`.

| Weighted share | 2023 | 2024 |
|---|---|---|
| Engagement | 71.7% | 73.0% |
| Satisfaction | 63.8% | 65.4% |
| Looking for another job within a year | 25.0% | 24.4% |
| of which outside the federal government | 4.5% | 4.1% |

**What goes with looking for another job** (2024, share looking among people who rate the topic low and high):

| Topic | Rated low | Rated high |
|---|---|---|
| Senior leaders | 50.2% | 13.7% |
| Direct supervisor | 54.5% | 18.5% |
| Pay | 42.2% | 16.1% |
| Workload | 40.0% | 18.2% |

**Can the answers show who is looking?** Trained on 584,923 answers from 2023, tested on 632,298 from 2024:

| Model | PR-AUC | ROC-AUC |
|---|---|---|
| Guessing | 0.219 | 0.500 |
| Time in government only | 0.246 | 0.566 |
| Logistic regression, all inputs | 0.485 | 0.770 |
| **LightGBM (used)** | 0.501 | 0.782 |

- Of the 10% ranked highest, 60% were looking, against 22% of everyone. Predicted over actual is 0.99.
- **Fairness.** The model never sees gender, age or race. It expects somewhat too few people under 40 (0.93) and too few Black employees (0.92) to be looking, and
  somewhat too many Asian employees (1.10).
- This describes who is looking at the time of the survey. It is not a forecast of who leaves.

## Real data: US federal job announcements

`python -m pa usajobs` follows 1,145,766 announcements to their outcome. Definitions and limits: [data-card-usajobs.md](data-card-usajobs.md). Numbers are in
`data/outputs/usajobs/`.

| Closed 5 July 2022 to 4 July 2023 | Result |
|---|---|
| Announcements | 323,914 |
| Typical (median) applications, days open | 13, 14 |
| At least one selection | 54.5% |
| With 1 to 4, 10 to 24, 50 to 99 applications | 35%, 62%, 70% |

The share fell from about 60% in 2020 to 54% in the second quarter of 2023, while typical applications fell from 23 to 13.

**Can we tell which announcements will end in a selection?** Scores measure predicting a selection, not a failure. Trained on 644,479 announcements up to 4 July 2022, tested on 311,229 of the year after, all with at least one application:

| Model | PR-AUC | ROC-AUC |
|---|---|---|
| Guessing | 0.567 | 0.500 |
| Number of applications only | 0.661 | 0.642 |
| Logistic regression, all inputs | 0.692 | 0.666 |
| **LightGBM (used)** | 0.726 | 0.701 |

- The gain over the number of applications alone is 0.051 to 0.099 (95% range, drawing whole bureaus).
- Of the 10% ranked least likely to succeed, 79% ended with nobody selected, against 43% of all. Predicted over actual is 0.97.

## Simulated company (seed 42, full scale)

Produced by `python -m pa run` and stored in `data/outputs/`. The data is synthetic, so these figures show whether the
methods recover effects that were planted in it. They do not measure accuracy on a real workforce.

**Data and governance**
- 14,281 workers, 482,474 employee-months, 196,055 applications. Warehouse reproduces the
  generator's monthly headcount, hires and exits exactly for all 60 months (test).
- `data/outputs/manifest.json` names the code, settings, input hashes, saved model and output hashes behind these figures. Two runs with
  different secret keys give identical files (test).
- All 9 DQ checks pass on clean data. With defects injected (`--defects`), the run fails five
  checks covering all six planted defects (duplicate worker, termination before hire,
  negative pay, out-of-range rating, orphan application, payroll mismatch) and publishes nothing.

**Attrition (6-month voluntary exit, test prevalence 6.2%)** — time split with a six-month embargo,
94k training and 32k test snapshot rows, 95% CIs by employee-cluster bootstrap.

| Model | PR-AUC (95% CI) | ROC-AUC | Recall in top 10% |
|---|---|---|---|
| Base rate | 0.062 | 0.500 | – |
| Tenure-only logistic | 0.090 (0.082–0.098) | 0.608 | 18.6% |
| All-features logistic (**shipped**) | 0.103 (0.095–0.114) | 0.640 | 21.7% |
| LightGBM | 0.104 (0.095–0.114) | 0.635 | 20.7% |

The shipped logistic model beats tenure-only by +0.013 PR-AUC (CI +0.006 to +0.022). The model was chosen
on validation snapshots 30 to 36, before any test figure was computed: LightGBM did worse there (0.097 against 0.104, gain CI −0.014
to −0.001), so the simpler logistic model ships. On the test data the two tie (gain CI −0.006 to +0.005). Predictability is moderate by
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

**Fairness** (top-10% capacity): gender recall gap +0.6 pts (CI −3.3 to +5.1), flag-rate gap
+2.5 pts (CI +1.5 to +3.5); women's exit rate is under-predicted on this seed
(calibration 0.91) but not on others. Age: under-30s
are flagged at 18.1% vs 1.4% for 45+, recall 30.5% vs 10.6%. Gender proxy AUC from model features:
0.57. See [Limitations of the results](#limitations-of-the-results).

**Pay equity**: 30 job categories, none suppressed. Exactly the three planted categories are
flagged on this seed (Engineering L4 5.9%, Sales L3 8.2%, Sales L4 8.2% adjusted gap); no false flags; the 95%
CI covers the planted gap in 30 of 30 categories.

**Promotion gap**: women's log-odds −0.273 (CI −0.340 to −0.206) vs planted −0.30.

**Forecast** (6-month horizon, 19 origins × 6 units): mean MASE drift 2.25, damped ETS 2.26,
naive ("no change") 2.35, seasonal naive 4.44. Drift's lead over no change is within chance (−0.10, CI −0.29 to +0.03, drawing blocks of six months) and it
does worse in 4 of 6 units, so no change is published: another method is used only when it is clearly better. No model reaches MASE < 1:
at this horizon, headcount is close to a random walk. The 80% ranges held 75.1% of the actual values in the backtest, less well six
months ahead (69%) and in Technology (65%), People (66%) and Language Services (68%). The company range held 83%. It is narrow, 48 people either way at six months, because
the simulator refills every exit; a real employer would vary far more.

### Which findings hold on other seeds

`python -m pa stability` re-runs the full pipeline on seeds 42 and 1–6, which were used during development (`data/outputs/stability.json`).
`python -m pa stability --targets` does the same on seeds 7–16, kept unseen until the methods were final (`data/outputs/success_targets.json`).

| Finding | Seeds 42, 1–6 | Seeds 7–16 (unseen) |
|---|---|---|
| Logistic chosen over LightGBM | 7 of 7 | 10 of 10 |
| Beats tenure-only, interval above zero | 7 of 7 | 10 of 10 |
| High-band teams lose more people than normal ones | 7 of 7, by 1.19× to 1.83×. Pooled: 7.7% vs 5.0% | 10 of 10, by 1.36× to 1.93×. Pooled: 8.0% vs 5.1% |
| High-band risk is overstated | 2,090 exits predicted, 1,824 observed | 2,604 predicted, 2,360 observed |
| All ten driver signs right; promotion gap CI covers the planted value | 7 of 7 | 10 of 10 |
| All three planted pay gaps flagged | 4 of 7; the others each miss one | 7 of 10; the others each miss one |
| Pay category flagged without a planted gap | None | One, on seed 15 |
| 80% forecast ranges hold the actual value | 83%, 72% to 91% by seed | 82%, 72% to 86% by seed¹ |
| Lowest forecast error | Drift 3, no change 3, damped ETS 1 | Drift 8, damped ETS 2 |
| Forecast published | No change 5, drift 1, damped ETS 1 | Lowest error¹ |
| Women who leave flagged more often than men who leave | CI above zero on 3 of 7 | CI above zero on 3 of 10 |
| Women's exits, predicted over observed | 0.91 on seed 42, 1.06 to 1.16 on the others | 0.99 to 1.14 |

¹ Recorded on 26 December 2026, when the method with the lowest error was published. The rule changed on 28 December and these seeds were not run again,
because they are used up as a fair test.

The recall gap between under-30s and over-45s is hidden on 14 of the 17 seeds, because fewer than 10 people are behind one of the figures. Where it is
shown, it is +20 to +27 points.

## Limitations of the results

1. **For resignations, LightGBM gave no measurable gain over logistic regression**, so the simpler, easier-to-explain model is used.
2. **Age disparity in who gets flagged.** Tenure and first-year effects correlate with age, so a
   "top 10% at risk" list would almost never include people over 45 (recall 10.6% vs 30.5%). This is
   one reason outputs stay team-level and are framed as team conversations, not individual targeting.
3. **One seed is not enough for a fairness conclusion.** Seed 42 alone suggests women's exits are under-predicted
   and that recall is equal by gender. Of 16 other seeds, 15 over-predict women's exits and six show a clear recall
   gap. The model partly routes the planted pay gap through compa-ratio, so pay equity and attrition risk
   should be read together.
4. **Measurement error attenuates drivers.** Engagement is seen only through a quarterly survey with
   25% non-response; its effect is recovered at about 70% of its true size.
5. **Synthetic results show recovery only.** The generator and the models share assumptions
   (for example, a logistic hazard), which flatters recovery. On real records (Marin County) a smaller version of the
   attrition model finds modest signal, mostly from tenure.
6. **A high band is a prompt to look, not a finding.** High teams do lose more people on average, but the model
   overstates their risk by about 15%, and with about 125 people in a typical team chance moves the exit rate a lot.
