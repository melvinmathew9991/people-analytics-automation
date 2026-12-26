# Engineering standards

Melvin Mathew owns and maintains this project. These standards apply to every change.

## Reporting results

1. Every published figure comes from a file in `data/outputs/`, with its baseline. Model results also carry a confidence interval.
2. Results on simulated data are described as recovery of planted effects, not as real-world accuracy.
3. Check a finding on several seeds (`python -m pa stability`) before writing it up.
4. Findings that go against the method stay in the documents with their numbers.
5. Simulated exports are "modelled on" commercial HR systems. The project does not connect to any.

## Privacy

1. No direct identifier passes the ingestion step. A test enforces this.
2. Worker, manager and candidate IDs are keyed HMAC-SHA256 pseudonyms. The key comes from the environment and is never committed.
3. In the main pipeline, gender, birth year and nationality live in one restricted table, read only by the pay-equity,
   fairness and promotion analyses. They are never model features, and a test enforces this.
4. Attrition outputs are team-level. No individual score is stored, shown or served.
5. Groups under 10 people and counts of 1 to 9 people are hidden, using `src/pa/suppress.py`.
6. The pipeline makes no decision about a person, scores no candidate, and uses no language model.
7. Real data comes from public records only. Rows stay in `data/raw/` (ignored by git), only aggregates are published,
   and records are never linked to other sources.

## Modelling

1. Split by time: train on earlier snapshots, test on later ones. Intervals resample whole employees.
2. No feature uses information from after its snapshot date.
3. A single feature with Gini above 0.35 stops the run, unless a higher limit is justified in the code and the data card.
4. Every model is compared with a simple baseline.
5. Seeds are fixed and recorded.

## Data and SQL

1. Every bad row is reported. None is dropped silently.
2. Each KPI has one definition, in `src/pa/kpis.yaml`, and a test.
3. SQL files are versioned and run in a fixed order.

## Code checks

CI runs these on every pull request, except the slow test, which is run by hand before a release:

```bash
ruff check src tests app
ruff format --check src tests app
mypy
pytest --cov=pa          # fails under 90% coverage
pytest -m slow           # full-scale recovery test, about 3 minutes
```

Dependencies are pinned with hashes. To change one, edit `requirements.txt` or `requirements-dev.txt`, then rebuild both
lock files with the command at the top of each. Add a tool only when a requirement needs it.

## Git

1. One branch per sprint, named `sprint-<number>-<name>`, merged to `main` by pull request with the owner's approval.
2. Small commits, one change each, with a short message in the imperative ("Add vacancy rate to KPI catalogue").
3. Real dates only; published history is not backdated.
4. No secrets or person-level data. Keep `.env.example` in step with the settings the code reads.
5. Record changes that users will notice in `CHANGELOG.md`.
6. Use the issue forms and the pull request template. Label issues by area, and add `critical` when published results or privacy are affected.
