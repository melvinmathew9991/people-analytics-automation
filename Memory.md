# Memory

Working notes for continuing this project. Read this first; reference files by path.

## Owner rules (do not break)

- Never fabricate metrics. Every number in docs comes from `data/outputs/*`, produced by the `pa` commands.
- State that synthetic data limits what results prove.
- Every module justified by a requirement in docs/PRD.md and evidence, not a tool list.
- Commits: clean professional messages, no AI/session references or trailers. One branch per
  sprint; no merge without owner approval. Public repo, no license.
- Never use or claim AWS, Kafka, microservices, ELK, ChromaDB. Airflow, PySpark, Databricks,
  Kubernetes are NOT used (reasons in README).
- Team-level attrition only; no individual scores. No candidate success profiling.
- Dashboards: Streamlit (main/public; the "Real data" tab shows OPM, Montgomery and Marin aggregates) + Power BI (3 pages, DAX) on the same marts.

## State (as of last run)

- Pipeline complete: generator → ingest → warehouse → quality → kpis → hiring → models → powerbi → alerts → report.
- Tests: 72 fast (offline) + 1 slow; 98% coverage; ruff and `mypy --strict` clean. CI enforces all but the slow test.
- Sprints 0–10 are done and logged in docs/Phases.md; 3b (Power BI) is open. Next: sprint 11.
- Data sources: synthetic (`src/pa/generator.py`, seed 42) plus a real-data track on OPM Federal
  Workforce Data (`python -m pa opm`, `src/pa/opm/`, `sql/opm/`, `docs/DATA_CARD_OPM.md`), Oct 2021 – Oct 2026.
  Raw OPM files are aggregated and deleted on download; aggregates cached in `data/raw/opm/agg/` (gitignored).

## Key results (seed 42) — see README for the full table

- Attrition: logistic shipped (PR-AUC 0.103 vs LightGBM 0.102; gain CI −0.007..+0.005; base 0.062).
- Driver recovery: 10/10 signs right, 7/10 CIs cover planted; pay and engagement ≈0.7×; referral 0.41×.
- Fairness: age recall gap +20 pts (<30 vs 45+); women under-predicted (0.91) on seed 42 only; six other seeds over-predict.
  Gap intervals were 17–27% too narrow until 2026-12-25 (bootstrap ignored repeat draws); fixed in `fairness.gap_ci`.
- Pay equity: the 3 planted categories flagged (all three on 4 of 7 seeds, never a false flag); CI coverage 30/30.
- Team bands: high vs normal 1.19× on seed 42, 1.55× pooled over 7 seeds; high over-predicted 15%.
- Check any new claim with `python -m pa stability` (`src/pa/stability.py`) before writing it as a finding.
- Promotion gap −0.273 (CI −0.340..−0.206) vs planted −0.30.
- Forecast: no model MASE < 1; ETS beats naive in 2 of 6 units (honest negative result).

## Privacy rules in the exports

- No requisition-level export: agency fee = 500 + 15% of salary, so it gave away each hire's pay (removed 2026-12-25).
- Counts 1–9 blank, with a second blank where one could be worked out (`suppress_counts`); team exits by separate
  12-month periods only; cost per hire to the nearest 100 EUR.
- Failed data quality: only the DQ alert is raised, the API returns 503, the monthly workflow uses a fresh folder.

## Calibration choices

- `SimConfig.n_initial=7_700`, `Planted.base_monthly_logit=-4.95`, backfill 1.0× exits → ~13% voluntary attrition, headcount ~8,160 at end.
- Attrition split: train ≤ month 36, test ≥ 42, quarterly snapshots; selection rule fixed in code.
- Determinism: same-day job events resolve to the highest event_id (`int_job_state` in
  `sql/02_conformed.sql`); model input frames are ordered by pid, month. Two runs with the same seed
  and key give byte-identical model outputs.
- Pay equity: `rating_missing` control dropped when fewer than 2 people hold a value (leverage 1
  breaks HC3); falls back to HC1 if HC3 is still not finite (`se_type` column).

## OPM real-data results (Oct 2021 – Oct 2026) — see README

- Headcount 2.18M → peak 2.31M (Oct 2024) → 2.02M; 12m quit 4.2%, separations 11.0%; DRP peak 139k.
- Quit rate by service: <1 yr 18.8% down to 20+ 1.0%; supervisors 2.2% vs 4.6%.
- Forecast on real data: naive best (MASE 6.43); ETS beats naive in 4/17; 2025 policy shock dominates.
- OPM leaves occupational category 'NO DATA REPORTED' on most separations since mid-2024; filled from
  series code (662 series, all unambiguous); 40% filled, 1.2% unknown.

## Montgomery County pay equity (2019–2025) — see README

- `python -m pa mcg`, `src/pa/mcg.py`, `docs/DATA_CARD_MCG.md`; shares `pay_equity.gap_estimate` with the synthetic track.
- Pooled adjusted gap 1.4–2.0% every year (2025 1.70%, CI 0.89–2.51) but not robust: division control → −0.31%.
- By grade 2025: 49/100 reported; 8 point-estimate flags, only 3 grades with CI excluding zero (2.5 by chance).
- Lesson: the 5% point-estimate flag is noisy on small real grades; read with the `evidence` column.
- No licence stated on the datasets: publish aggregates only.

## Marin County attrition (real person-level data, 2013–2026) — see README

- `python -m pa marin`, `src/pa/marin.py`, `docs/DATA_CARD_MARIN.md`; ODbL 1.0, publish aggregates only.
- Reuses `attrition._logistic/_lgb/_metrics`; two files modelled separately (2021 exits are missing).
- Test 2017–2019: logistic PR-AUC 0.092 vs base 0.046, tenure-only 0.084; LightGBM worse. 2024: 43 exits, calibration 1.59×.
- Traps: future termination dates on active rows (older file); tenure has a reviewed 0.50 Gini limit (0.386 measured).

## Open items

- Build the `.pbix` in Power BI Desktop from `powerbi/README.md`; add screenshots; check the attrition measure against `fct_kpi.csv`.
- First GitHub runs of both workflows; build the Docker image; deploy the dashboard and API.
- Forecast choice and intervals; model versions and drift monitoring; time-to-promotion.
- Time-to-hire alert from Design.md not built.
