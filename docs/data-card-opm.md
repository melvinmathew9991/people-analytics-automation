# Data card: OPM Federal Workforce Data (real-data track)

## Source

U.S. Office of Personnel Management, **Federal Workforce Data (FWD)**, https://data.opm.gov —
record-level EHRI Status (monthly employment snapshot) and Dynamics (accessions, separations) files,
fetched through the public API (`/api/v1/files`, no authentication). OPM states the files contain no
personally identifiable information and that some fields are redacted for sensitive records under
its data release policy. Works of the US federal government are generally in the public domain
(17 U.S.C. §105). Read OPM's Data Release Policy page before any new use.

Attribution used in outputs: *Source: U.S. Office of Personnel Management, Federal Workforce Data
(https://data.opm.gov), EHRI Status and Dynamics record-level files, reduced to counts by this project.*

## How it is handled

- `python -m pa opm` downloads one file at a time, reduces it to counts by department ×
  occupational category × age bracket × length-of-service band × supervisory status, and **deletes the
  record-level file** (`--keep-raw` overrides; not recommended). Only aggregates are cached, in
  `data/raw/opm/agg/` (gitignored). Nothing record-level is committed or redistributed.
- Files are fetched once; re-runs download only missing months or newer versions. Requests are
  paced (1 s) and retried with back-off on 429/5xx.
- No attempt is made to link records to each other or to any outside source. The records carry no
  person ID, so individual histories cannot be built; all analysis is department- and segment-level.
- Published tables (`data/outputs/opm/`) suppress rates and flows whose population base is under 10.
  Headcounts of 1 to 9 and flows of 1 to 9 on a larger base are still shown; sprint 14 hides them.

## Definitions

- **Month**: the snapshot month for headcount; the processing month of the file for accessions and
  separations (a few actions are processed after their effective month).
- **Headcount**: all on-board employees in the snapshot, any work schedule.
- **Quit**: separation category SC. **Retirement**: SD, SE, SG. **RIF or termination**: SH, SJ
  (SJ includes expired temporary appointments). **Transfer out**: SA, SB (to another agency; excluded
  from separation rates). **DRP**: separations flagged with the Deferred Resignation Program indicator.
- **New hire**: accession categories AC, AD, AE. **Transfer in**: AA, AB.
- Rates: trailing-12-month count over average monthly headcount.

## What it cannot do

- No person ID: no individual tenure histories, survival models or individual-level attrition model.
- Gender, race, ethnicity and disability were removed from FWD in 2026, so the pay-equity and
  fairness analyses cannot be repeated on this data. Pay is redacted for a large share of records.
- No performance, engagement, training or recruiting-funnel data.
- US federal civil service only: a very different workforce from the simulated company (older, longer
  tenure, civil-service rules, and large 2025 policy-driven separations).
