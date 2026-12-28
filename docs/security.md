# Security

Scope: the pipeline, dashboard, API, container and GitHub workflows. State as of 28 December 2026. This is a design review and a set of automated scans, not a
penetration test.

## 1. What needs protecting

| Asset | Where | Why it matters |
|---|---|---|
| Raw exports and rejected rows | `data/raw/`, `data/restricted/` | Hold names, emails and IDs (simulated today) |
| Protected attributes | `data/restricted/protected.parquet` | Gender, birth year |
| Pseudonym key `PA_HMAC_KEY` | Environment | With it, worker IDs can be matched to pseudonyms |
| API key `PA_API_KEY` | Environment | Gives access to all API data |
| Published results | `data/outputs/`, `data/powerbi/` | Could identify people if groups are too small, or mislead if wrong |

## 2. Trust boundaries

1. **Source files to ingestion.** Files are untrusted until they pass the column contract.
2. **Ingestion to warehouse.** No direct identifier may cross.
3. **Warehouse to published outputs.** Only aggregates may cross.
4. **API to caller.** A key is required for every data endpoint.
5. **Public data portals to the real-data tracks.** Responses are untrusted.

## 3. Threat model (STRIDE)

| Threat | Example here | Control today | Gap and sprint |
|---|---|---|---|
| Spoofing | Someone calls the API as a valid user | API key, compared in constant time | One shared key, no per-user identity (accepted; see section 5) |
| Tampering | A changed input or output file goes unnoticed | Contract and reconciliation checks; hashes of inputs, results and model in the manifest, checked by `pa verify` and before a rollback | The manifest is not signed: someone who can change the files can change it too |
| Repudiation | No record of who read what | Audit log: address, route, unit, status and published run for every data request | The shared key does not say which person asked |
| Information disclosure | A small count identifies someone | Suppression; identifiers removed at ingestion; simulated raw files deleted after a successful run | Supplied exports stay until `--delete-raw` or `pa purge` deletes them ([R13](risk-register.md#ongoing-risks)) |
| Denial of service | Flood of API requests | Rate limit per address | A flood from many addresses must be stopped by the host |
| Elevation of privilege | Code escapes the container | Non-root user, read-only endpoints | Operating-system packages in the image are not scanned |

## 4. OWASP Top 10 (2025)

| Risk | Position |
|---|---|
| A01 Broken access control | All data endpoints need the key. `/health` and `/ready` are open and hold no data |
| A02 Security misconfiguration | With no key set, the API refuses data requests. Security headers on every response; `/docs` is closed unless switched on |
| A03 Software supply chain failures | Versions and hashes are pinned. Packages are scanned on every pull request and every Monday; Actions are pinned to commits |
| A04 Cryptographic failures | Pseudonyms use HMAC-SHA256. HTTPS must come from the host; the container serves plain HTTP |
| A05 Injection | API inputs are matched against known business units and never reach SQL. SQL text is built only from project constants, paths and command options |
| A06 Insecure design | Aggregates only; no endpoint returns a person |
| A07 Authentication failures | Shared key with no expiry. Wrong keys count towards the rate limit |
| A08 Software or data integrity failures | A run publishes everything or nothing; the manifest holds a hash of every file |
| A09 Logging and alerting failures | JSON run logs and an API audit log. Quality failures and drift raise alerts. Nothing watches the API log until it is hosted |
| A10 Mishandling of exceptional conditions | Failed quality checks stop publication. So does a failure in any later step |

The OWASP Top 10 for LLM applications does not apply: the project uses no language model.

## 5. Access and secrets

- Secrets come from the environment; `.env` is ignored by git and `.env.example` holds placeholders only. On GitHub, use Actions secrets.
- Keep `PA_HMAC_KEY` stable and backed up. Changing it breaks the link to earlier pseudonyms, which is also how to cut that link on purpose.
- If a key leaks: replace it, restart the API, and treat pseudonyms made with a leaked `PA_HMAC_KEY` as identifiable.
- One API key is enough for a single internal consumer. Several consumers would need a key each or single sign-on.
- **Alerts become GitHub issues.** With real data the repository must be private, because issues name teams and their expected exit rates.

## 6. Scan results, 27 December 2026

| Scan | Result |
|---|---|
| Dependencies (`pip-audit`, both locks, repeated in sprint 20) | `pillow` 13.0.0 and `lightgbm` 4.7.0: 1 advisory each, neither with a fix. Assessed below. The API's own packages have none |
| Code (`bandit`, repeated in sprint 20) | 14 medium warnings reviewed. Fixed: paths are escaped, months are checked before they reach SQL, and downloads must use HTTPS. The rest are safe and carry a reason on the line. 7 low warnings about running fixed commands are switched off in `pyproject.toml` |
| Secrets (`detect-secrets`, repeated in sprint 20) | None found, and no key file was ever committed. Runs on every commit and pull request; GitHub also blocks pushes that hold a known key type |

**Advisories without a fix**

| Package | Advisory | Why it does not affect this project | Look again |
|---|---|---|---|
| `lightgbm` 4.7.0 | CVE-2026-92786: a crafted model file can write outside its memory during SHAP prediction | Each run trains its own model and saves it, but no command loads one. `load_model`, used only in tests, refuses a file whose hash is not in the run's manifest. The manifest is not signed, so open run folders from a trusted source only | Before any command loads a saved model |
| `pillow` 13.0.0 | CVE-2026-137940: a crafted image can crash an `ImageMath` division | Installed for Streamlit only. The project opens no image and never calls `ImageMath` | Each dependency scan |

## 7. Input validation

- Ingestion checks types, ranges, allowed values, keys and dates, and reports every bad row with file and line.
- Downloads are checked for required columns; Marin and Fulton County row counts are compared with the portal's own count.
- The API accepts one path parameter, matched against known values.
