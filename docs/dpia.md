# Data protection impact assessment

The monthly pipeline processes simulated data only. This assessment is written as if it ran on real employee data in
India and the EU, to show the controls it would need. The real-data tracks use public government records, some of them at
person level; their handling is described in the [OPM](data-card-opm.md), [Montgomery](data-card-montgomery.md),
[Marin](data-card-marin.md), [Fulton](data-card-fulton.md), [employee survey](data-card-fevs.md) and
[job announcement](data-card-usajobs.md) data cards. It is not legal
advice and would need review by the organisation's DPO and legal team.

## 1. Processing

| Item | Description |
|---|---|
| Purpose | Workforce reporting, team-level retention planning, pay-equity monitoring, hiring-process analytics |
| Data subjects | Employees, former employees, job applicants |
| Personal data | Job, org, pay, tenure, performance rating, training, survey score, hiring stage |
| Special / sensitive | Gender, age (birth year) — used only for fairness and pay-equity analysis |
| Legal basis (to be confirmed) | Legitimate interests for reporting; legal obligation for EU pay-transparency reporting; DPDP Act 2023 (India) notice and lawful-use requirements |
| Retention | Raw exports: 30 days at most. Supplied exports are deleted with `--delete-raw` or a scheduled `pa purge`, which must be set up before real data is used; cleaned data is overwritten by each run; run folders are kept 24 months and hold no person-level rows. The limits are proposals ([data governance](data-governance.md#6-retention-and-deletion)) |

## 2. Necessity and minimisation

- Direct identifiers (name, email, phone, national ID, date of birth) are dropped at ingestion.
- IDs are replaced with keyed HMAC-SHA256 pseudonyms; the key is held outside the code repository.
- Protected attributes are split into a restricted table and are never model features.
- Published outputs are aggregated; groups under 10 people and counts of 1 to 9 are suppressed. The rule and its limits are
  in [data governance](data-governance.md#5-suppression-rule).
- Attrition outputs are team-level only; no individual score is persisted or served.
- No candidate scoring; hiring analytics is process-level.

## 3. Risks and controls

| Risk | Likelihood | Impact | Control |
|---|---|---|---|
| Re-identification from small groups | Medium | High | Groups and counts of people under 10 hidden in every published table ([rule and limits](data-governance.md#5-suppression-rule)), plus a second cell where one blank could be worked out from the total; no table at one row per hire; cost per hire rounded, since agency fees reveal salary |
| Model used to target individuals | Medium | High | No individual scores stored or served; model card states prohibited uses |
| Unfair impact by gender or age | Medium | High | Fairness audit each run; recall, flag-rate and calibration gaps reported with CIs; age disparity documented |
| Proxy discrimination | Medium | Medium | Proxy check (gender AUC from features 0.57); protected attributes excluded |
| Data-quality errors drive wrong decisions | Medium | Medium | Schema contract, 9 DQ checks, reconciliation; a failed run publishes nothing, and the dashboard and API keep the previous checked results; `pa rollback` restores an earlier run |
| Leakage of key or raw data | Low | High | Key via environment/secret store; person-level folders gitignored; PII test in CI |
| Function creep (performance or redundancy use) | Low | High | Purpose limitation in model card; access via API key; change requires a new assessment |

## 4. Rights and transparency

- Employees are told what is analysed and why (privacy notice) and that no individual risk score
  is produced.
- Access requests: person-level data can be retrieved by re-deriving the pseudonym with the key.
- Works council / employee representative consultation where required (for example, Germany, the
  Netherlands) before go-live.

## 5. Residual risk

Medium, mainly from the age disparity in model flags and from small teams. Acceptable for
team-level planning with the controls above; not acceptable for any individual decision.
