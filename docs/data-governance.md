# Data governance

What data the project holds, why, who may use it and when it is deleted. The [DPIA](dpia.md) covers risks to people, and the data cards cover each source.
This describes a design. It is not legal advice.

## 1. Sources and licences

| Source | Content | Terms | Data card |
|---|---|---|---|
| Simulated HR exports | Made-up workers, applicants, pay, surveys | Created by this project | [Synthetic](data-card-synthetic.md) |
| US OPM Federal Workforce Data | Record-level federal workforce files, no person ID | US government work, generally public domain | [OPM](data-card-opm.md) |
| Montgomery County, MD salaries | Pay, grade, gender; no names | No licence stated; aggregates only | [Montgomery](data-card-montgomery.md) |
| Marin County, CA employee records | Masked ID, dates, exit reason, gender, ethnicity, age range | ODbL 1.0, attribution required | [Marin](data-card-marin.md) |
| Fulton County, GA positions and separations | Posts by week; exit date, reason, department; no names, pay or titles | CC BY 4.0, attribution required | [Fulton](data-card-fulton.md) |
| US federal employee survey | Anonymous answers, agency, broad personal groups | US government work, public domain | [Survey](data-card-fevs.md) |
| US federal job announcements | Announcements, number of applications, outcome; nothing about applicants | US government, public access | [Announcements](data-card-usajobs.md) |

## 2. Inventory and classification

Classes: **public**, **internal**, **personal**, **sensitive**. The class is the one that would apply with real employees.

| Data | Location | Class | In git |
|---|---|---|---|
| Raw exports: names, emails, phone, national ID, birth date | `data/raw/*.csv` | Sensitive | No |
| Rejected rows, still with identifiers | `data/restricted/quarantine_*` | Sensitive | No |
| Gender, birth year by pseudonym | `data/restricted/protected.parquet` | Sensitive | No |
| Cleaned tables and warehouse, by pseudonym | `data/clean/`, `data/warehouse/` | Personal | No |
| Marin, Montgomery and Fulton County rows | `data/raw/marin/`, `data/raw/mcg/`, `data/raw/fulton/` | Personal (published by the counties) | No |
| Federal employee survey answers, anonymous | `data/raw/fevs/` | Internal | No |
| Federal job announcements | `data/raw/usajobs/` | Public | No |
| Federal counts by segment | `data/raw/opm/agg/` | Internal | No |
| Published aggregates | `data/outputs/`, `data/powerbi/` | Internal; public here because simulated or already public | Yes |

Pseudonymised data is still personal data: whoever holds the key can match a known ID to its pseudonym.

## 3. Purpose and lawful basis

| Purpose | Data used | Basis to confirm with a lawyer |
|---|---|---|
| Workforce reporting | Job, organisation, dates | India DPDP Act 2023: employment purposes (section 7(i)) or consent. GDPR: legitimate interests |
| Team attrition risk | The above, plus pay, rating, survey, training | As above. Survey answers need a clear notice, because staff may expect them to be anonymous |
| Pay equity | Pay, gender, job, country | GDPR: legal obligation where pay-transparency law applies |
| Fairness checks | Gender, birth year | Confirm separately. Nationality is no longer collected: no analysis used it |

Data collected for one purpose is not reused for another without a new assessment.

## 4. Minimisation and pseudonyms

- Direct identifiers are dropped at ingestion, and a check fails the run if one gets through.
- Worker, manager and candidate IDs become keyed HMAC-SHA256 pseudonyms. The key is kept outside the repository.
- Protected attributes never enter the warehouse.
- Federal files are reduced to counts and the original deleted on download.

## 5. Suppression rule

**Rule:** no published output shows a group of under 10 people or a count of 1 to 9 people, or lets one be worked out from a published rate and its base, or
from a total and the other groups. Zero is shown. The code is in `src/pa/suppress.py`.

| Output | What is done |
|---|---|
| Team, business-unit and Power BI tables | Small counts and groups hidden. More are hidden until the hidden ones of a group add up to at least 10 |
| KPI table | As above, and rates that give away a small count are hidden. The base is rounded to the nearest 10 |
| Hiring, promotion and retention tables | Rates resting on 1 to 9 people, on either side of the rate, are hidden |
| Fulton County tables | Same rule for exit counts. The department outlook is a band, given from 50 filled posts |
| Fairness tables and model metrics | Figures resting on 1 to 9 exits or flags are hidden, and so is a gap that uses one |
| Federal tables | Same rule for headcount, joiners, leavers and their rates. The department-by-month table is no longer published: nothing used it, and most of the small counts were there |
| Employee survey tables | Agencies and groups under 10 answers, and shares resting on 1 to 9 people, are hidden |
| County tables and quality records | Same rule |

`tests/test_suppression.py` searches every published file for small counts, on the committed results and on a 1,500-person company.

**Limits**

- Comparing two monthly releases can show the change between them, for example one month's leavers in a 12-month rate. Do not publish successive
  releases about real staff outside the authorised group without a review.
- Expected exits per team can be under 10. They are model estimates, not counts of people who left.
- Copies of the earlier federal and county tables remain in the git history. They come from data those employers already publish.

## 6. Retention and deletion

| Data | Proposed limit | Status |
|---|---|---|
| Raw exports | Delete after a successful run, 30 days at most | Simulated: a successful run deletes them (`--keep-raw` turns this off). Supplied: deleted only on request, with `--delete-raw` or `pa purge`; a run warns when they pass 30 days |
| Rejected rows | Delete once corrected, 30 days at most | Built: the next intake replaces them; `pa purge` applies the 30 days |
| Cleaned tables, warehouse, protected table | Current run and the one before | Overwritten each run; no history kept |
| Run folders: model, manifest, copy of the published files | 24 months; they hold no person-level rows | Built: every run and `pa purge` delete older ones |
| Published aggregates | Per HR policy | In git history |

The time limits are proposals for the target organisation. It would replace them with its own HR retention policy.

## 7. Access

| Role | Raw and restricted | Warehouse | Published |
|---|---|---|---|
| Pipeline service account | Read, write | Read, write | Write |
| HRIS data owner | Read | Read | Read |
| Pay-equity and fairness analyst | Protected table only | Read | Read |
| HR business partner, leadership | None | None | Read |
| Data protection officer | On request, logged | On request, logged | Read |

Locally this is one user's folder permissions. A real deployment needs separate storage and accounts for each role.

The API audit log holds the network address of each caller, which can be personal data of the person asking. It is needed to see who read what. The API
writes it to the console only, so whoever hosts it must set who can read it and when it is deleted.

## 8. Lineage

```
data/raw/*.csv ─► ingest.py ─► data/clean/*.parquet ─► sql/01–03 ─► people.duckdb ─► kpis, hiring, models ─► data/outputs/
                     │                                                                                        │
                     └─► data/restricted/ ─► fairness, pay equity, promotion ────────────────────────────────►┘
data/outputs/ + warehouse ─► data/powerbi/        data/outputs/ ─► dashboard, API, report pack, alerts
```

Each run also writes a manifest: input hashes, code commit, settings, package versions, model file and output hashes. `pa verify` compares the
published files with it. After a failed run the raw exports stay for a rerun. Every run, also a failed one, deletes
files past their limit, except exports that were supplied: for those it warns. If runs stop altogether, a scheduled `pa purge` does it ([runbook](runbook.md#9-deletion-on-time)).

## 9. Rights of the people in the data

| Right | How it would work |
|---|---|
| Notice | Privacy notice says what is analysed and that no individual score is produced |
| Access | Recreate the person's pseudonym with the key and extract their rows |
| Correction | Correct the source system; the next run rebuilds everything |
| Erasure | Delete in the source system and rerun; published aggregates stay |
| Complaint | Through the organisation's data protection officer |

## 10. Alignment with law

**India, DPDP Act 2023.** Designed to align with notice, purpose limits, minimisation, security safeguards, erasure and the rights above.
**GDPR.** Covered as a design scenario, because the target organisation has EU staff. No EU personal data is processed here.

For a lawyer to confirm before any real use:

1. The lawful basis for each purpose, including consent for survey data.
2. Whether the organisation is a Significant Data Fiduciary under the DPDP Act.
3. Transfers of staff data between countries.
4. Works council consultation in Germany and the Netherlands.
5. Retention periods in each country.
6. Whether published aggregates are truly anonymous.
