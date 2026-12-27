# Model card: six-month voluntary attrition (team level)

This card covers the model of the monthly product, which runs on the simulated company. The models trained on real records are described in the
[Marin](data-card-marin.md), [employee survey](data-card-fevs.md) and [job announcement](data-card-usajobs.md) data cards, with results in [results](results.md).

## Purpose and use

Estimates, for each team, how many people are likely to leave voluntarily in the next six months
and which actionable factors push that up, so an HR business partner can prioritise team-level
conversations (pay review, promotion pipeline, manager support).

**Not for:** decisions about any individual (hiring, promotion, pay, performance, redundancy), or
ranking individuals. Individual scores exist only in memory during evaluation and are never stored,
shown or served.

## Data

Synthetic HRIS (see the [data card](data-card-synthetic.md)). Quarterly snapshots of active employees; label = voluntary exit
within six months after the snapshot month end. Snapshots whose six-month window runs past the end
of the data are excluded from training and evaluation.

**Features (15):** compa-ratio, tenure, months since promotion, manager changed in last 6 months,
latest engagement score and its age, last rating, courses completed in last 12 months, job level,
calendar month, job family, country, business unit, team, hire source.
**Never features:** gender, birth year / age.

## Evaluation design

- Time split: train on snapshots up to month 36, test from month 42 (six-month embargo so no test
  label window overlaps a training one). 94,354 train rows, 32,283 test rows.
- Baselines: base rate, tenure-only logistic, all-features logistic; candidate: LightGBM.
- Metrics: PR-AUC (primary; prevalence 6.2%), ROC-AUC, Brier, recall and precision in the top 10%
  (an assumed HR capacity). 95% CIs from 300 cluster-bootstrap resamples by employee.
- Selection rule, fixed before results: ship LightGBM only if its PR-AUC gain over the logistic
  model has a 95% CI above zero. It is applied to validation snapshots 30, 33 and 36, with both models fitted on
  snapshots 3 to 24. The test period plays no part in the choice.
- Leakage screen: training stops if any single feature has Gini > 0.35. Max observed 0.21
  (compa-ratio). A planted leaky feature is caught in tests.

## Results

| Model | PR-AUC | 95% CI | ROC-AUC | Brier | Recall top 10% | Precision top 10% |
|---|---|---|---|---|---|---|
| Base rate | 0.062 | – | 0.500 | 0.0580 | – | – |
| Tenure-only logistic | 0.090 | 0.082–0.098 | 0.608 | 0.0576 | 18.6% | 11.5% |
| All-features logistic | 0.103 | 0.095–0.114 | 0.640 | 0.0571 | 21.7% | 13.4% |
| LightGBM | 0.104 | 0.095–0.114 | 0.635 | 0.0573 | 20.7% | 12.8% |

Logistic − tenure-only PR-AUC: +0.013 (CI +0.006 to +0.022).
LightGBM − logistic PR-AUC on validation data: −0.014 to −0.001 → **logistic shipped**. On test data: −0.006 to +0.005.
Calibration (shipped logistic model, deciles): bottom decile predicted 2.0% vs observed 2.5%; top
decile 13.0% vs 13.5%.

Most influential features (mean absolute contribution to log-odds, shipped model): compa-ratio,
engagement, team, country, months since promotion, tenure. Team drivers shown to HR are limited to
actionable features (compa-ratio, months since promotion, manager change, engagement, tenure,
rating, training, level).

## Team bands (the published output)

Checked on two non-overlapping test snapshots (months 42 and 48; 48 teams, 96 team-periods).

| Band | Team-periods | Predicted exits | Observed exits | Predicted rate | Observed rate | Really ≥ 1.25× company rate |
|---|---|---|---|---|---|---|
| High | 15 | 253 | 220 | 8.0% | 6.9% | 20% |
| Watch | 13 | 132 | 149 | 7.1% | 8.0% | 38% |
| Normal | 68 | 582 | 646 | 5.3% | 5.8% | 21% |

High over normal: 1.19× (CI 1.04–1.43). Rank correlation of predicted and observed team rates 0.42 (CI
0.24–0.58); ranking by past exit rate gives 0.33. Pooled over seven seeds (`data/outputs/stability.json`):
high 7.7%, watch 7.3%, normal 5.0% observed; high teams' exits are over-predicted by 15%. On ten unseen seeds: high 8.0%, watch 6.5%,
normal 5.1%, over-predicted by 10%. The order is real, but
one team's band is weak evidence about that team.

## Fairness audit (test set, top-10% capacity)

| Group | n | Observed rate | Mean predicted | Calibration | Flag rate | Recall |
|---|---|---|---|---|---|---|
| Female | 13,459 | 6.8% | 6.2% | 0.91 | 11.5% | 22.1% |
| Male | 18,824 | 5.7% | 5.8% | 1.02 | 9.0% | 21.5% |
| Under 30 | 8,934 | 7.8% | 7.4% | 0.94 | 18.1% | 30.5% |
| 30–44 | 20,017 | 5.9% | 5.7% | 0.97 | 7.8% | 17.8% |
| 45+ | 3,332 | 3.7% | 4.0% | 1.09 | 1.4% | 10.6% |

Gaps with 95% CIs: gender recall +0.6 pts (−3.3 to +5.1); gender flag rate +2.5 pts (+1.5 to +3.5);
under-30 vs 45+ recall +20.0 pts (+11.7 to +27.9); flag rate +16.6 pts (+15.2 to +18.2).
Gender proxy check: the model's features predict gender with AUC 0.57.

**Reading:** on this seed recall is equal by gender within uncertainty, and women's exits are under-predicted. Over 17 seeds, women who leave are
flagged about 3 points more often than men who leave, clearly so on 6 (see the [written review](reviews/sprint-16.md#gender-recall-gap-written-review)).
For age, the disparity is large wherever it can be shown (recall gap +20 to +27 points): younger staff dominate any individual top-N list. Team-level
output reduces but does not remove this: teams with many young staff will look riskier. HRBPs should read the drivers, not just the band.

## Limitations

- Synthetic data: results show the method recovers planted structure, not real-world accuracy.
- Moderate discrimination (ROC-AUC 0.64) by design; real data may be better or worse.
- Engagement and pay effects are attenuated (≈0.7× of true size) by measurement noise and omitted
  heterogeneity; drivers are associations, not causal effects.
- Every run saves the final model and a manifest in `data/runs/`. `manifest.load_model` checks the file's hash before opening it.
- Retrain and re-audit at least quarterly; re-run the fairness audit before any change in use.
