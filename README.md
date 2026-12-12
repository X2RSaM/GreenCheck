# GreenCheck

GreenCheck combines company data from SEC EDGAR with facility emissions
data from the US EPA Greenhouse Gas Reporting Program (GHGRP), stored in
MongoDB for analysis.

## Setup

From the repository root (Windows PowerShell):

```powershell
py -m venv .venv
.\.venv\Scripts\python.exe -m pip install -r requirements.txt
Copy-Item .env.example .env
```

Edit `.env` in the repository root with your MongoDB connection string
(`MONGO_URI`), database name (`MONGO_DB`) and, for the EDGAR scripts, a
`SEC_USER_AGENT` containing a real contact email. Never commit `.env`.

Start MongoDB locally, for example with Docker:

```powershell
docker compose up -d
```

## EPA emissions pipeline

Run these from the repository root. Downloaded EPA source files are cached
in `data/raw/`, the run summary is written to `run_summary.json` in the
repository root, and reports are written under `outputs/`.

```powershell
.\.venv\Scripts\python.exe scripts/pipeline.py --inspect
.\.venv\Scripts\python.exe scripts/pipeline.py
.\.venv\Scripts\python.exe scripts/validation.py
.\.venv\Scripts\python.exe scripts/analysis.py
.\.venv\Scripts\python.exe scripts/experiment.py
```

- `scripts/pipeline.py` downloads the EPA emissions and parent-company
  spreadsheets, stores raw records in MongoDB, cleans them, allocates
  facility emissions to parent companies by reported ownership
  percentage, and writes the clean collections plus `run_summary.json`.
- `scripts/validation.py` checks the completed run (counts, uniqueness,
  ownership totals, allocation formula and emissions conservation).
- `scripts/analysis.py` produces annual totals, top companies,
  distribution and company trends under `outputs/analysis/`.
- `scripts/experiment.py` compares unweighted and ownership-weighted
  allocation methods under `outputs/experiment/`.

Each completed run has a `run_id`; filter clean collections by that exact
`run_id` and do not sum across runs. Company keys are normalised names,
not verified SEC CIK matches, and ownership allocation is an analytical
proxy, not a corporate GHG inventory.

## Tests

```powershell
.\.venv\Scripts\python.exe -m pytest scripts/test_pipeline.py
```
