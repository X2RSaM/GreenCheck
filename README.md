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

Sourav's SEC scripts include `scripts/ingest_companies.py`, `scripts/ingest_revenue.py` and `scripts/clean_financials.py`. Jiya's filing and claims scripts include `scripts/ingest_10k_filing.py`, `scripts/extract_10k_text.py` and `scripts/detect_claims.py`. They use modules in `src/greencheck/`. These pipelines store company metadata, XBRL financial facts, 10-K report text, extracted paragraphs and ClimateBERT classifications in MongoDB. SEC collection and download requests must respect the SEC's access policies.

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


## Reproducibility and limitations

- Keep `run_summary.json`, integration summaries and validated snapshots aligned. Never sum processed rows across run identifiers.
- Direct reported US facility emissions are not complete corporate carbon footprints.
- Historical ownership, reporting boundaries, changes to legal entities, missing years, non-calendar revenue periods and classification uncertainty limit interpretability.
- The 100% outlier cutoff is a sensitivity analysis, not a rule for removing invalid records.
- The 21 high-priority flagged observations have not been independently verified as misleading claims.

## Lightweight checks

```powershell
python -m pytest scripts/test_pipeline.py scripts/test_clean_financials.py
python -m compileall -q scripts
```
