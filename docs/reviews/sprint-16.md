# Sprint 16 review: data and modelling

26 December 2026 · Branch `sprint-16-data-modelling`

**Goal:** results are repeatable, traceable and fairly measured.

| Deliverable | Result | Evidence |
|---|---|---|
| D8 Traceable, repeatable runs | Two secret keys give identical published files and the same saved model. Every run writes a manifest | `tests/test_traceability.py`, `data/outputs/manifest.json` |
| D9 Sound model selection | The model is chosen on snapshots 30 to 36 and reported on snapshots from 42. Scrambling every test outcome does not move the choice | `tests/test_traceability.py` |
| D10 Forecast with ranges | The best-tested method is published. 80% ranges held 81.6% of actual values on ten unseen seeds | `data/outputs/success_targets.json` |

Also done: raw exports are deleted after a successful run, refused rows at the next intake, saved runs after 24 months; payroll is simulated as a separate
system; nationality is no longer collected; settings are in `config/settings.toml`.

## Success targets: six met, one missed

The full table is in [success metrics](../success-metrics.md#outcome-sprint-16-26-december-2026).

**Missed: no false pay flag.** Seed 15 flags Corporate level 6 (25 women, 48 men): an adjusted gap of 6.5%, interval 3.4% to 9.5%, where 1% was planted.
It is the only false flag in 17 simulated companies, but the interval does not warn of it. With 30 categories per company, an occasional one is expected by
chance. A flag therefore starts a pay review; it does not prove a gap. The rule was not changed after the fact. A correction for testing many categories at
once would reduce false flags but miss more real gaps, and 6 of 17 companies already miss one.

## Published figures (seed 42), before and after

| Figure | Before | After |
|---|---|---|
| Shipped model, PR-AUC | 0.103 | 0.103 |
| Its gain over tenure-only | +0.013 (+0.006 to +0.021) | +0.013 (+0.006 to +0.022) |
| LightGBM, PR-AUC | 0.102 | 0.104 |
| Gender recall gap | +0.6 pts (−3.9 to +4.5) | +0.6 pts (−3.3 to +5.1) |
| Team bands, pay equity, promotion, hiring | | Unchanged |
| Published forecast method | Damped ETS | Drift |
| Three team engagement averages | 3.5 | 3.6. The old files came from an older database version that rounded 3.55 down |

The small shifts come from the new row order, which changes the random samples behind intervals and LightGBM. The federal, Montgomery and Marin results are identical.

## Gender recall gap: written review

Women who leave are flagged more often than men who leave on 14 of 17 seeds, by 3 points on average. The interval excludes zero on seeds 1, 2, 6, 10, 12 and 16,
where the gap is 5 to 6 points. This is a small but real tendency, not noise from one company.

- **Likely cause:** the simulation gives women lower pay in three categories and fewer promotions. Low pay and a long wait for promotion raise predicted risk.
  This has not been tested separately.
- **Effect:** no individual is scored or shown, so the gap reaches users only through teams with many women, which may look slightly riskier.
- **Decision:** acceptable for team-level use, with the drivers shown. It would not be acceptable for individual lists. Review again on real data before any use.

## Found on the way

- **A quality check was too strict.** The first attempt on seeds 7 to 16 stopped at seed 16: one long-serving employee's pay reached 1.62 times the range midpoint, above
  the limit of 1.6, and that stopped the whole company's run. The band is now 0.4 to 2.0. It affects no model, no result of that attempt had been saved or
  seen, and all ten seeds were run again.
- `pa run --skip-models` failed in a new folder while writing the report pack. Fixed.
- Columns nobody asked for passed through ingestion into the cleaned tables. Only listed columns pass now.
- The old payroll check compared the simulated HR system with a copy of itself. It now allows 0.5% or 3 people, because payroll has its own cut-off day and errors.

## Limits

- Forecast ranges are less reliable for small units and for five or six months ahead (seed 42: 61% held in the two weakest units).
- The order of rows and event numbers in `data/clean/` still follows the raw exports, so someone with both could match pseudonyms to people. That folder needs
  the same access limits as the raw data.
- `pa purge` must be scheduled to cover raw files left by failed runs: sprint 18.
