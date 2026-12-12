# Read-only validation of the GreenCheck EPA pipeline results.

import json
import os
import math
from pathlib import Path

import pandas as pd
from dotenv import load_dotenv
from pymongo import MongoClient

# Reuse the same column names and cleaning rules as the pipeline.
from pipeline import ID, YEAR, PARENT, SHARE, column, number, clean_parents

KEYS = ['facility_id', 'reporting_year']
COMPANY_KEYS = ['company_key', 'reporting_year']
ROOT = Path(__file__).resolve().parent.parent
OUTPUT = ROOT / 'outputs' / 'validation'


def read_collection(db, name, query):
    return pd.DataFrame(list(db[name].find(query, {'_id': 0})))


def rejected_ownership(rows, years):
    results = []
    for doc in rows:
        record = doc['record']
        year = number(record[column(record.keys(), YEAR)])
        if pd.isna(year) or year not in years:
            continue
        fid = str(record[column(record.keys(), ID)]).strip()
        name = str(record[column(record.keys(), PARENT)]).strip()
        share = number(record[column(record.keys(), SHARE)])
        reasons = []
        if not fid:
            reasons.append('Missing facility ID')
        if not name:
            reasons.append('Missing company name')
        if pd.isna(share):
            reasons.append('Missing or non-numeric ownership')
        elif not 0 < share <= 100:
            reasons.append('Ownership outside (0, 100]')
        if reasons:
            results.append({'raw_id': doc['_id'], 'facility_id': fid,
                            'reporting_year': int(year), 'company_name': name,
                            'ownership_pct': share, 'reason': '; '.join(reasons)})
    return pd.DataFrame(results, columns=['raw_id', 'facility_id', 'reporting_year',
                                          'company_name', 'ownership_pct', 'reason'])


def unmatched_facilities(facilities, allocated, parents, raw_parents, years):
    matched = allocated[KEYS].drop_duplicates()
    missing = facilities.merge(matched, on=KEYS, how='left', indicator=True)
    missing = missing[missing['_merge'] == 'left_only'].drop(columns='_merge').copy()
    raw_keys = set()
    for doc in raw_parents:
        record = doc['record']
        year = number(record[column(record.keys(), YEAR)])
        if pd.notna(year) and year in years:
            fid = str(record[column(record.keys(), ID)]).strip().removesuffix('.0')
            raw_keys.add((fid, int(year)))
    parents = parents.drop_duplicates(KEYS + ['company_key', 'ownership_pct'])
    groups = {key: group for key, group in parents.groupby(KEYS)}
    reasons = []
    for row in missing.itertuples():
        key = (row.facility_id, row.reporting_year)
        group = groups.get(key)
        if key not in raw_keys:
            reason = 'No raw ownership record'
        elif group is None:
            reason = 'All ownership records rejected'
        elif group['company_key'].duplicated().any():
            reason = 'Conflicting ownership percentages'
        elif not 99.9 <= group['ownership_pct'].sum() <= 100.1:
            reason = 'Ownership total outside 99.9–100.1%'
        else:
            reason = 'Other mismatch: investigate'
        reasons.append(reason)
    missing['reason'] = reasons
    return missing


def main():
    load_dotenv(ROOT / '.env')
    uri = os.getenv('MONGO_URI')
    if not uri:
        raise ValueError('Set MONGO_URI in .env')
    audit = json.loads((ROOT / 'run_summary.json').read_text())
    if audit['status'] != 'complete':
        raise ValueError('Select a completed pipeline run')
    years = set(audit['years'])
    query = {'run_id': audit['run_id']}
    OUTPUT.mkdir(parents=True, exist_ok=True)

    with MongoClient(uri, serverSelectionTimeoutMS=5000) as client:
        client.admin.command('ping')
        db = client[os.getenv('MONGO_DB', 'greencheck')]
        facilities = read_collection(db, 'facilities_clean', query)
        allocated = read_collection(db, 'facility_ownership_clean', query)
        companies = read_collection(db, 'emissions_clean', query)
        raw_parents = list(db.parent_companies_raw.find({'snapshot': audit['parents_sha256']}))
        raw_count = db.emissions_raw.count_documents({
            'snapshot': audit['emissions_sha256'], 'year_hint': {'$in': sorted(years)}})

    if facilities.empty or allocated.empty or companies.empty or not raw_parents:
        raise ValueError('Missing data for this run or snapshot. Check .env and run_summary.json.')

    rejected = rejected_ownership(raw_parents, years)
    parents, _ = clean_parents(raw_parents, years)
    unmatched = unmatched_facilities(facilities, allocated, parents, raw_parents, years)

    # Compare original emissions and allocated emissions for each matched facility.
    totals = allocated.groupby(KEYS, as_index=False).agg(
        ownership_total=('ownership_pct', 'sum'),
        allocated_total=('allocated_emissions_co2e', 'sum'))
    conservation = facilities.merge(totals, on=KEYS, how='inner')
    conservation['difference'] = conservation['allocated_total'] - conservation['direct_emissions_co2e']
    conservation['within_tolerance'] = conservation['difference'].abs() <= (
        conservation['direct_emissions_co2e'].abs() * 0.001 + 0.000001)
    before = float(conservation['direct_emissions_co2e'].sum())
    after = float(conservation['allocated_total'].sum())

    # Independently recompute the expected company totals from allocated rows.
    expected = allocated.groupby(COMPANY_KEYS, as_index=False).agg(
        expected_total=('allocated_emissions_co2e', 'sum'),
        expected_facilities=('facility_id', 'nunique'))
    comparison = companies.merge(expected, on=COMPANY_KEYS, how='outer', indicator=True)
    comparison['correct'] = (
        (comparison['_merge'] == 'both') &
        (comparison['total_emissions_co2e'] - comparison['expected_total']).abs().le(
            comparison['expected_total'].abs() * 1e-9 + 1e-6) &
        (comparison['facility_count'] == comparison['expected_facilities']))

    required = ['company_key', 'company_name', 'reporting_year', 'total_emissions_co2e', 'facility_count']
    missing_values = int(companies[required].isna().sum().sum())
    blank_names = int((companies['company_key'].fillna('').str.strip() == '').sum())
    calculated = allocated['direct_emissions_co2e'] * allocated['ownership_pct'] / 100
    tests = {
        'raw_counts_match': raw_count == audit['raw_emissions'] and len(raw_parents) == audit['raw_parents'],
        'processed_counts_match': len(facilities) == audit['clean_facilities'] and len(allocated) == audit['allocated_rows'] and len(companies) == audit['company_years'],
        'rejected_count_matches': len(rejected) == audit['rejected_parents'],
        'unmatched_count_matches': len(unmatched) == audit['unmatched_facility_years'],
        'unique_facility_years': not facilities.duplicated(KEYS).any(),
        'unique_company_years': not companies.duplicated(COMPANY_KEYS).any(),
        'unique_allocations': not allocated.duplicated(KEYS + ['company_key']).any(),
        'valid_years': all(set(frame['reporting_year']) <= years for frame in [facilities, allocated, companies]),
        'no_missing_company_values': missing_values == 0 and blank_names == 0,
        'valid_ownership': bool(allocated['ownership_pct'].gt(0).all() and allocated['ownership_pct'].le(100).all()),
        'ownership_totals_valid': bool(totals['ownership_total'].between(99.9, 100.1).all()),
        'allocation_formula_correct': bool((calculated - allocated['allocated_emissions_co2e']).abs().le(calculated.abs() * 1e-9 + 1e-6).all()),
        'all_allocations_have_facilities': len(conservation) == len(totals),
        'facility_emissions_conserved': bool(conservation['within_tolerance'].all()),
        'company_aggregation_correct': bool(comparison['correct'].all()),
        'nonnegative_finite_emissions': all(frame[field].map(lambda x: math.isfinite(x) and x >= 0).all() for frame, field in [(facilities, 'direct_emissions_co2e'), (allocated, 'allocated_emissions_co2e'), (companies, 'total_emissions_co2e')]),
    }
    summary = {
        'run_id': audit['run_id'],
        'tests': {name: bool(result) for name, result in tests.items()},
        'tests_passed': sum(bool(result) for result in tests.values()),
        'tests_total': len(tests),
        'rejected_ownership': len(rejected),
        'rejection_reason_combinations': rejected['reason'].value_counts().to_dict(),
        'unmatched_facilities': len(unmatched),
        'unmatched_reasons': unmatched['reason'].value_counts().to_dict(),
        'matching_rate_pct': round(100 * len(conservation) / len(facilities), 4),
        'matched_emissions_before': before,
        'matched_emissions_after': after,
        'emissions_difference': after - before,
        'unmatched_emissions': float(unmatched['direct_emissions_co2e'].sum()),
        'conservation_tolerance_pct': 0.1,
    }
    rejected.to_csv(OUTPUT / 'rejected_ownership.csv', index=False)
    unmatched.to_csv(OUTPUT / 'unmatched_facilities.csv', index=False)
    conservation.to_csv(OUTPUT / 'emissions_conservation.csv', index=False)
    comparison.to_csv(OUTPUT / 'company_validation.csv', index=False)
    (OUTPUT / 'validation_summary.json').write_text(json.dumps(summary, indent=2), encoding='utf-8')
    print(json.dumps(summary, indent=2))
    print('Reports saved in', OUTPUT)


if __name__ == '__main__':
    main()
