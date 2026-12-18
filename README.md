# GreenCheck

GreenCheck is a group research project comparing corporate climate communication against reported U.S. greenhouse gas emissions during 2019–2023. It combines EPA GHGRP facility emissions, SEC EDGAR financial information, and ClimateBERT-classified statements from Form 10-K filings.

**Important:** Screening flags are indicators for further investigation; they are not proof of greenwashing. EPA US direct facility emissions and global corporate revenue cover different accounting boundaries.

## Setup

All commands below are run **from the repository root**.

```powershell
py -m venv .venv
.\.venv\Scripts\python.exe -m pip install -r requirements.txt
Copy-Item .env.example .env
```

Configure `.env` with `MONGO_URI=mongodb://localhost:27017/`, `MONGO_DB=greencheck`, and a SEC User-Agent with an actual contact email. Never commit `.env` or database dumps. Start MongoDB locally, for example `docker compose up -d`.

## Repository structure

- `scripts/` – all executable Python scripts for the group
- `src/greencheck/` – shared modules for SEC acquisition, database access and ClimateBERT
- `data/review/company_mapping_verified.csv` – group-approved EPA-to-SEC identities and reporting periods
- `data/samples/` – limited SEC example files
- Local-only directories for source downloads, outputs and backups are ignored by Git.

## EPA pipeline and experiment

```powershell
python scripts/pipeline.py --inspect
python scripts/pipeline.py
python scripts/validation.py
python scripts/analysis.py
python scripts/experiment.py
```

The EPA pipeline ingests raw spreadsheets, cleans facility and reported-parent ownership data, weights facility emissions according to parent ownership, and saves MongoDB snapshots using the `run_id` in root-level `run_summary.json`. Existing EPA scripts are retained unchanged. Their outputs are saved under `outputs/`.

## SEC financial pipeline and ClimateBERT pipeline

Sourav's SEC scripts download company data from the SEC EDGAR JSON API and store it in MongoDB:

```bash
cd scripts
python ingest_companies.py    # company list + 10-K filing index -> edgar_companies_raw
python ingest_revenue.py      # XBRL revenue facts               -> edgar_facts_raw
python clean_financials.py    # one revenue value per company-year -> financials
```

`clean_financials.py` keeps only annual 10-K values (`fp = FY`, period of 350–380 days), chooses the revenue concept per year (the ASC 606 change in 2018 made many companies switch concept), and keeps the latest filing when a year was restated. Results: 7,953 companies → 6,964 with XBRL facts → 43,971 company-year revenue records (4,107 companies; 15,883 in 2019–2023). Re-running a script is safe: records are upserted on `cik` (and `year`), so no duplicates are created.

Jiya's filing and claims scripts include `scripts/ingest_10k_filing.py`, `scripts/extract_10k_text.py` and `scripts/detect_claims.py`. They use modules in `src/greencheck/`. These pipelines store 10-K report text, extracted paragraphs and ClimateBERT classifications in MongoDB. SEC requests must respect the SEC's access policies (User-Agent with contact email, at most 10 requests per second).

## EPA–SEC company matching and verification

```powershell
python scripts/company_matching.py --sec-db greencheck
python scripts/company_identity_check.py
python scripts/verify_company_mapping.py
```

The matching experiment tests exact, normalised and fuzzy name matching. Candidate matches are not verified identities. The group-reviewed company crosswalk is stored in `data/review/company_mapping_verified.csv` and includes year-specific matches. `company_identity_check.py` collects supporting evidence; it does not automatically approve any candidate.

**Only when verification passes and `company_mapping` is empty:**

```powershell
python scripts/verify_company_mapping.py --write
```

The verifier refuses to overwrite an existing mapping collection. EPA company name variants can share a CIK and must be aggregated carefully, avoiding facility double counting and keeping separately registered parent/subsidiary entities distinct.

## Integrate, validate and analyse

These commands assume EPA and SEC financials are in `greencheck` and Jiya's filing/claims collections are restored to `jiya_import`.

```powershell
python scripts/integration.py --claims-db jiya_import
python scripts/integration.py --claims-db jiya_import --write
python scripts/integration_validation.py --claims-db jiya_import
python scripts/greencheck.py
python scripts/robustness_analysis.py
```

The first integration command is read-only and writes `integration_outputs/` CSV and summary files; `--write` stores a new version of `greencheck_integrated`. Do not repeat the write merely to reproduce an older analysis because every write generates a new `integration_id`. `integration_validation.py` validates the published snapshot and eligibility. GreenCheck and robustness scripts use saved CSV exports from that same validated snapshot and produce `greencheck_outputs/` and `robustness_outputs/`.

GreenCheck compares absolute facility-attributed emissions and revenue-adjusted emissions intensity across consecutive years. It studies environmental claim rates with Pearson/Spearman correlations, increase thresholds (0%, 5%, 10%, 20%) and both metrics' agreement. Robustness analysis tests outlier sensitivity, 28-company balanced-panel results, Cohen’s Kappa, Jaccard similarity, and specific net-zero/reduction-target signals. The analysis is exploratory and does **not** assess accuracy against verified greenwashing labels.

## Interactive company-year query

After running `integration.py --write`, GreenCheck can answer user-provided
company/year queries directly from the validated MongoDB integration snapshot:

```powershell
python scripts/query_greencheck.py
python scripts/query_greencheck.py --list
python scripts/query_greencheck.py --company "DUKE ENERGY" --year 2023
python scripts/query_greencheck.py --company "0000004904" --year 2022 --json
python -m unittest scripts/test_query_greencheck.py
```

The interactive mode asks for a company name (or SEC CIK) and optional year.
It returns reported US EPA facility emissions, SEC revenue, emissions intensity,
ClimateBERT environmental claim indicators and a year-on-year screening category
when the previous year is comparable. It handles unknown companies, missing
revenue, missing AI results, zero baselines, structural changes and unavailable
MongoDB. It does not infer a greenwashing label from an emissions increase.

Input: Company name/CIK and year. Output: matching integrated database record,
claim counts, emissions figures, optional trend, clear limitations. The result
retrieves previously computed ClimateBERT model labels; the interface does not
run new ClimateBERT inference at query time.

Requirements: MONGO_URI and MONGO_DB in the root .env, a published
integration_outputs/integration_summary.json, and the matching
MongoDB greencheck_integrated collection. Run from repository root.

## Restore the shared database

To run the app and tests without re-downloading everything, restore the team backup into the Docker MongoDB (macOS/Linux):

```bash
docker cp greencheck_final_backup.archive greencheck-mongo:/tmp/final.archive
docker exec greencheck-mongo mongorestore --archive=/tmp/final.archive --gzip --drop
docker cp claims.gz greencheck-mongo:/tmp/claims.gz
docker exec greencheck-mongo mongorestore --archive=/tmp/claims.gz --gzip
```

Backups are shared within the team and are not committed to Git. The backup was created with MongoDB 9.0 and restores into the `mongo:7` container without failures; use the same MongoDB version where possible.

## Streamlit app (say vs do)

```bash
streamlit run scripts/app.py
```

The app reads `greencheck_integrated`, the joined collection where SEC revenue, EPA emissions and ClimateBERT claims meet on `cik` and `year`. Choose a company to see:

- revenue, emissions and environmental claims for 2019–2023, side by side
- a year-by-year **say vs do check**, using `enrich_record` from `query_greencheck.py`: a year is flagged when the company made environmental claims while its emissions (and/or emissions per $1m revenue) rose by more than 5% compared with the previous year

The app is read-only and never changes the database. Flags are screening indicators, not proof of greenwashing.

## Whole-system tests

`scripts/test_whole_system.py` checks the real MongoDB data across all three sources (MongoDB must be running with the restored backup):

```bash
cd scripts
python -m pytest test_whole_system.py test_clean_financials.py -v
```

| Test | Checks |
|---|---|
| `test_integrated_not_empty` | the joined collection contains data |
| `test_year` | every year is between 2019 and 2023 |
| `test_no_duplicate_company_year` | each company-year appears only once |
| `test_missing_revenue_is_none` | companies without SEC revenue have revenue stored as missing, not guessed |

Finding: 3 mapped companies have no SEC XBRL revenue: Entergy Texas and Pacific Gas & Electric Co (utility subsidiaries that report under their parent) and APA Corp (new parent company from 2021). Their revenue is stored as `None`, so they are shown as `not_comparable` and never flagged.

`test_clean_financials.py` contains unit tests for the revenue cleaning (latest filing wins, entries without a start date are skipped) and checks that a clear error is shown when MongoDB is not running.


## Reproducibility and limitations

- Keep `run_summary.json`, integration summaries and validated snapshots aligned. Never sum processed rows across run identifiers.
- Direct reported US facility emissions are not complete corporate carbon footprints.
- Historical ownership, reporting boundaries, changes to legal entities, missing years, non-calendar revenue periods and classification uncertainty limit interpretability.
- The 100% outlier cutoff is a sensitivity analysis, not a rule for removing invalid records.
- The 21 high-priority flagged observations have not been independently verified as misleading claims.

## Lightweight checks

```powershell
python -m pytest scripts/test_pipeline.py scripts/test_clean_financials.py scripts/test_query_greencheck.py
python -m compileall -q scripts
```
