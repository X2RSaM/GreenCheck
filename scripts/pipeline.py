import argparse
import hashlib
import io
import json
import os
import re
import time
import zipfile
import pandas as pd
import requests
from datetime import datetime, timezone
from pathlib import Path
from dotenv import load_dotenv
from pymongo import MongoClient
from pymongo import ReplaceOne

ROOT = Path(__file__).resolve().parent.parent
BASE = 'https://www.epa.gov/system/files/other-files/2024-10/'
EMISSIONS_URL = BASE + '2023_data_summary_spreadsheets.zip'
PARENTS_URL = BASE + 'ghgp_data_parent_company.xlsb'

# Download once and reuse the local file.
def download(url, path):
    if not path.exists():
        with requests.get(url, timeout=(20, 180), stream=True) as response:
            response.raise_for_status()
            with path.with_suffix('.part').open('wb') as out:
                for chunk in response.iter_content(1024 * 1024):
                    out.write(chunk)
        path.with_suffix('.part').replace(path)
    return path.read_bytes()

# Normalize text for column lookup and company grouping.
def norm(value):
    return re.sub('[^a-z0-9]+', ' ', str(value).lower()).strip()

# Find a column using its possible names.
def column(headers, aliases):
    lookup = {norm(h): h for h in headers}
    for alias in aliases:
        if norm(alias) in lookup:
            return lookup[norm(alias)]
    raise ValueError(f'Missing column {aliases}; available: {list(headers)}')

ID = ['Facility ID', 'GHGRP Facility ID', 'GHG Facility ID']
YEAR = ['Reporting Year', 'Year', 'ReportingYear']
TOTAL = [
    'Total reported direct emissions',
    'Total reported direct emissions (metric tons CO2e)',
    'Total reported direct emissions (metric tons CO2 equivalent)',
    'Total Direct Emissions',
    'Total Facility Emissions (metric tons CO2e)',
]
PARENT = [
    'Parent Company Name',
    'Parent Company',
    'Reported Parent Company Name',
    'US Parent Company Name',
    'U.S. Parent Company Name',
]
SHARE = [
    'Percent Ownership',
    'Percentage Ownership',
    'Ownership Percentage',
    'Percent Ownership (%)',
    'Parent Company Percent Ownership',
    'PARENT CO. PERCENT OWNERSHIP',
]

# Locate the header and read matching Excel worksheets.
def tables(data, suffix, required):
    engine = 'pyxlsb' if suffix == '.xlsb' else 'openpyxl'
    book = pd.ExcelFile(io.BytesIO(data), engine=engine)
    for sheet in book.sheet_names:
        preview = pd.read_excel(book, sheet_name=sheet, header=None, nrows=20, dtype=str)
        for i, row in preview.iterrows():
            headers = row.fillna('').tolist()
            try:
                for aliases in required:
                    column(headers, aliases)
            except ValueError:
                continue
            yield (sheet, i, pd.read_excel(book, sheet_name=sheet, header=i, dtype=str).fillna(''))
            break

# Store raw records with source metadata before cleaning.
def ingest(db, collection, frame, source, digest, sheet, header, year=None):
    batch = []
    for i, record in enumerate(frame.to_dict('records')):
        key = f'{digest}:{sheet}:{i + header + 2}'
        batch.append({
            '_id': key,
            'snapshot': digest,
            'source': source,
            'sheet': sheet,
            'source_row': i + header + 2,
            'year_hint': year,
            'record': record,
            'retrieved_at': datetime.now(timezone.utc),
        })
    
    for start in range(0, len(batch), 1000):
        db[collection].bulk_write([ReplaceOne({'_id': r['_id']}, r, upsert=True) for r in batch[start:start + 1000]])
    return len(batch)

# Convert text to a number; invalid values become NaN.
def number(v):
    return pd.to_numeric(str(v).replace(',', '').strip(), errors='coerce')

# Validate facility identifiers, years and emissions.
def clean_facilities(rows, years):
    valid = []
    rejected = []
    for doc in rows:
        r = doc['record']
        h = r.keys()
        fid = str(r[column(h, ID)]).strip()
        year = number(doc['year_hint'] if doc['year_hint'] else r[column(h, YEAR)])
        total = number(r[column(h, TOTAL)])
        if pd.isna(year) or year not in years:
            continue
        if not fid or pd.isna(total) or total < 0:
            rejected.append(doc['_id'])
            continue
        valid.append({
            'facility_id': re.sub('\\.0$', '', fid),
            'reporting_year': int(year),
            'direct_emissions_co2e': float(total),
            'raw_id': doc['_id'],
        })
    return (pd.DataFrame(valid, columns=['facility_id', 'reporting_year', 'direct_emissions_co2e', 'raw_id']), rejected)

# Validate parent names and ownership percentages.
def clean_parents(rows, years):
    valid = []
    rejected = []
    for doc in rows:
        r = doc['record']
        h = r.keys()
        year = number(r[column(h, YEAR)])
        share = number(r[column(h, SHARE)])
        name = str(r[column(h, PARENT)]).strip()
        fid = str(r[column(h, ID)]).strip()
        if pd.isna(year) or year not in years:
            continue
        if not fid or not name or pd.isna(share) or (not 0 < share <= 100):
            rejected.append(doc['_id'])
            continue
        valid.append({
            'facility_id': re.sub('\\.0$', '', fid),
            'reporting_year': int(year),
            'company_name': name,
            'company_key': norm(name),
            'ownership_pct': float(share),
            'parent_raw_id': doc['_id'],
        })
    return (pd.DataFrame(valid, columns=[
        'facility_id',
        'reporting_year',
        'company_name',
        'company_key',
        'ownership_pct',
        'parent_raw_id',
    ]), rejected)

# Remove duplicates, check ownership totals, join and aggregate.
def aggregate(f, p):
    keys = ['facility_id', 'reporting_year']
    f = f.drop_duplicates(keys + ['direct_emissions_co2e'])
    conflicts = f.duplicated(keys, keep=False)
    conflict_count = int(conflicts.sum())
    f = f.loc[~conflicts].copy()
    p = p.drop_duplicates(keys + ['company_key', 'ownership_pct'])
    conflicts = p.duplicated(keys + ['company_key'], keep=False)
    bad = p.loc[conflicts, keys].drop_duplicates()
    p = p.merge(bad.assign(bad=True), on=keys, how='left')
    p = p[p.bad.isna()].drop(columns='bad')
    sums = p.groupby(keys).ownership_pct.transform('sum')
    p = p[sums.between(99.9, 100.1)]
    joined = f.merge(p, on=keys, how='inner', validate='one_to_many')
    joined['allocated_emissions_co2e'] = joined.direct_emissions_co2e * joined.ownership_pct / 100
    company = joined.groupby(['company_key', 'reporting_year'], as_index=False).agg(company_name=('company_name', 'first'), total_emissions_co2e=('allocated_emissions_co2e', 'sum'), facility_count=('facility_id', 'nunique'))
    company['emissions_unit'] = 'metric tonnes CO2e'
    company['allocation_method'] = 'reported year-end ownership percentage'
    company['source'] = 'EPA GHGRP direct emissions'
    return (f, joined, company, {
        'conflicting_facility_rows': conflict_count,
        'unmatched_facility_years': len(f) - len(joined[keys].drop_duplicates()),
    })

# Store a processed snapshot with its run identifier.
def save(db, name, frame, run_id):
    records = frame.to_dict('records')
    if records:
        db[name].insert_many([dict(r, run_id=run_id) for r in records])

# Run the complete workflow.
def main():
    load_dotenv(ROOT / '.env')
    parser = argparse.ArgumentParser()
    parser.add_argument('--start', type=int, default=2019)
    parser.add_argument('--end', type=int, default=2023)
    parser.add_argument('--inspect', action='store_true')
    parser.add_argument('--emissions-url', default=EMISSIONS_URL)
    parser.add_argument('--parents-url', default=PARENTS_URL)
    args = parser.parse_args()
    years = set(range(args.start, args.end + 1))
    assert years and max(years) <= 2023, 'Default release ends in 2023'
    folder = ROOT / 'data' / 'raw'
    folder.mkdir(parents=True, exist_ok=True)
    e = download(args.emissions_url, folder / 'emissions.zip')
    p = download(args.parents_url, folder / 'parents.xlsb')
    ed = hashlib.sha256(e).hexdigest()
    pdig = hashlib.sha256(p).hexdigest()
    z = zipfile.ZipFile(io.BytesIO(e))
    selected = []
    for name in z.namelist():
        if not name.lower().endswith('.xlsx'):
            continue
        match = re.search('(?<!\\d)(20\\d{2})(?!\\d)', Path(name).name)
        if not match or int(match.group()) not in years:
            continue
        year = int(match.group())
        data = z.read(name)
        for sheet, header, frame in tables(data, '.xlsx', [ID, TOTAL]):
            selected.append((name, sheet, header, frame, year))
    parents = []
    for sheet, header, frame in tables(p, '.xlsb', [ID, YEAR, PARENT, SHARE]):
        if sheet.isdigit() and int(sheet) in years:
            parents.append((sheet, header, frame))
    print('Selected emissions:', [(n, s, len(f), y) for n, s, h, f, y in selected])
    print('Parent sheets:', [(s, len(f)) for s, h, f in parents])
    print('Archive members:', z.namelist())
    if args.inspect:
        return
    if {x[4] for x in selected} != years or not parents:
        raise ValueError('Missing expected sheets; inspect workbook headers and adjust aliases/selection before running.')
    if len(selected) != len(years):
        raise ValueError('Multiple candidate sheets per year; select one direct-emissions sheet per year.')
    uri = os.getenv('MONGO_URI')
    if not uri:
        raise ValueError('Set MONGO_URI in .env')
    
    client = MongoClient(uri, serverSelectionTimeoutMS=5000)
    client.admin.command('ping')
    db = client[os.getenv('MONGO_DB', 'greencheck')]
    run_id = datetime.now(timezone.utc).isoformat()
    start = time.perf_counter()
    for name, sheet, header, frame, year in selected:
        ingest(db, 'emissions_raw', frame, args.emissions_url, ed, name + '/' + sheet, header, year)
    for sheet, header, frame in parents:
        ingest(db, 'parent_companies_raw', frame, args.parents_url, pdig, sheet, header)
    eq = {'snapshot': ed, 'year_hint': {'$in': list(years)}}
    pq = {'snapshot': pdig}
    f, fr = clean_facilities(db.emissions_raw.find(eq), years)
    pp, pr = clean_parents(db.parent_companies_raw.find(pq), years)
    f, j, c, stats = aggregate(f, pp)
    if c.empty:
        raise ValueError('No valid company-year matches; inspect identifiers and ownership units.')
    save(db, 'facilities_clean', f, run_id)
    save(db, 'facility_ownership_clean', j, run_id)
    save(db, 'emissions_clean', c, run_id)
    audit = dict(stats, run_id=run_id, raw_emissions=db.emissions_raw.count_documents(eq), raw_parents=db.parent_companies_raw.count_documents(pq), clean_facilities=len(f), company_years=len(c), allocated_rows=len(j), rejected_emissions=len(fr), rejected_parents=len(pr), seconds=round(time.perf_counter() - start, 3), status='complete', years=sorted(years), emissions_sha256=ed, parents_sha256=pdig)
    db.emissions_processing_logs.insert_one(audit.copy())
    (ROOT / 'run_summary.json').write_text(json.dumps(audit, indent=2))
    print(json.dumps(audit, indent=2))
    client.close()
if __name__ == '__main__':
    main()
