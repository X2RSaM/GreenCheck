"""GreenCheck: integrate verified EPA, SEC revenue and ClimateBERT data.
Default is read-only. Use --write to publish a new integration snapshot.
"""
import argparse
import json
import math
import os
from collections import Counter, defaultdict
from datetime import datetime, timezone
from pathlib import Path

import pandas as pd


def unique_index(rows, fields):
    result = {}
    for row in rows:
        key = tuple(row[f] for f in fields)
        if key in result:
            raise ValueError(f'Duplicate key: {key}')
        result[key] = row
    return result


def integrate(mappings, allocations, financials, filings, claims):
    mapping = unique_index(mappings, ['company_key', 'reporting_year'])
    unique_index(allocations, ['facility_id', 'reporting_year', 'company_key'])
    finance = unique_index(financials, ['cik', 'year'])
    groups = defaultdict(list)
    for row in allocations:
        match = mapping.get((row['company_key'], row['reporting_year']))
        if match:
            groups[(match['cik'], row['reporting_year'])].append(row)
    expected = {(m['cik'], m['reporting_year']) for m in mappings}
    if set(groups) != expected or {(r['company_key'], r['reporting_year']) for rows in groups.values() for r in rows} != set(mapping):
        raise ValueError('Some verified mappings have no facility allocations')
    reports = defaultdict(list)
    for row in filings:
        reports[(row['cik'], row['year'])].append(row)
    sentences = defaultdict(list)
    for row in claims:
        sentences[(row['cik'], row['year'], row['accession_number'])].append(row)
    output = []
    for (cik, year), rows in sorted(groups.items()):
        keys = sorted({r['company_key'] for r in rows})
        counts = Counter(r['facility_id'] for r in rows)
        overlap = sum(n > 1 for n in counts.values())
        emissions = sum(float(r['allocated_emissions_co2e']) for r in rows)
        if not math.isfinite(emissions) or emissions < 0:
            raise ValueError('Invalid emissions total')
        fin = finance.get((cik, year), {})
        revenue = fin.get('revenue_usd')
        valid_revenue = isinstance(revenue, (int, float)) and math.isfinite(revenue) and revenue > 0
        calendar_aligned = (fin.get('period_start') == f'{year}-01-01' and fin.get('period_end') == f'{year}-12-31')
        available = reports[(cik, year)]
        report = available[0] if len(available) == 1 else {}
        accession = report.get('accession_number')
        detected = sentences[(cik, year, accession)] if accession else []
        status = ('missing_report' if not available else 'multiple_reports_review' if len(available) > 1 else 'no_sentence_records_review' if not detected else 'sentence_records_present')
        positive = [r for r in detected if r.get('is_claim') is True]
        if any(not isinstance(r.get('is_claim'), bool) for r in detected):
            raise ValueError(f'Invalid claim label for {cik}, {year}')
        targets = Counter(r.get('target_type', 'none') for r in positive)
        output.append(dict(cik=cik, year=year, sec_name=mapping[(keys[0], year)]['sec_name'], epa_company_keys=keys,
            emissions_co2e=emissions, facility_count=len(counts), overlapping_facilities=overlap,
            revenue_usd=revenue if valid_revenue else None, revenue_concept=fin.get('concept'),
            period_start=fin.get('period_start'), period_end=fin.get('period_end'), calendar_aligned=calendar_aligned,
            emissions_per_million_usd=emissions/revenue*1e6 if valid_revenue and calendar_aligned and not overlap else None,
            report_count=len(available), accession_number=accession, text_truncated=report.get('text_truncated'),
            claims_status=status, climate_sentences=len(detected) if detected else None,
            environmental_claims=len(positive) if detected else None,
            claim_rate=len(positive)/len(detected) if detected else None,
            net_zero_claims=targets['net_zero'] if detected else None,
            reduction_claims=targets['reduction'] if detected else None,
            provisional_complete=bool(valid_revenue and detected and not overlap),
            structural_change_review=any(word in mapping[(keys[0], year)]['sec_name'].upper() for word in ('EXELON','CONSTELLATION','APA CORP','ATLAS ENERGY','TALEN','BKV','PG&E','PACIFIC GAS','ENTERGY TEXAS'))))
    return output


def main():
    from dotenv import load_dotenv
    from pymongo import MongoClient
    load_dotenv()
    parser = argparse.ArgumentParser()
    parser.add_argument('--write', action='store_true')
    parser.add_argument('--claims-db', default='jiya_import')
    args = parser.parse_args()
    run = json.loads(Path('run_summary.json').read_text())
    run_id = run['run_id']
    client = MongoClient(os.getenv('MONGO_URI', 'mongodb://localhost:27017/'), serverSelectionTimeoutMS=5000)
    client.admin.command('ping')
    db = client[os.getenv('MONGO_DB', 'greencheck')]
    jiya = client[args.claims_db]
    for database, names in [(db, ['company_mapping','facility_ownership_clean','emissions_clean','financials']), (jiya, ['filings_raw','claims'])]:
        if not set(names).issubset(database.list_collection_names()):
            raise ValueError(f'Missing required collections in {database.name}')
    mappings = list(db.company_mapping.find({'run_id': run_id, 'decision':'approved'}, {'_id':0}))
    if not mappings:
        raise ValueError('No approved mappings for this EPA run')
    ciks = sorted({r['cik'] for r in mappings})
    query = {'cik': {'$in': ciks}, 'year': {'$in': list(range(2019,2024))}}
    allocations = list(db.facility_ownership_clean.find({'run_id':run_id}, {'_id':0,'facility_id':1,'reporting_year':1,'company_key':1,'allocated_emissions_co2e':1}))
    if len(allocations) != run['allocated_rows']:
        raise ValueError('EPA allocation count differs from run summary')
    financials = list(db.financials.find(query, {'_id':0}))
    filings = list(jiya.filings_raw.find(query, {'_id':0,'cik':1,'year':1,'accession_number':1,'text_truncated':1}))
    claims = list(jiya.claims.find(query, {'_id':0,'cik':1,'year':1,'accession_number':1,'is_claim':1,'target_type':1}))
    rows = integrate(mappings, allocations, financials, filings, claims)
    epa = unique_index(db.emissions_clean.find({'run_id':run_id}), ['company_key','reporting_year'])
    reference = sum(epa[(m['company_key'],m['reporting_year'])]['total_emissions_co2e'] for m in mappings)
    if not math.isclose(sum(r['emissions_co2e'] for r in rows), reference, rel_tol=1e-10, abs_tol=0.01):
        raise ValueError('Mapped emissions conservation failed')
    snapshot = datetime.now(timezone.utc).isoformat()
    summary = dict(run_id=run_id, integration_id=snapshot, approved_mappings=len(mappings), distinct_ciks=len(ciks),
        integrated_company_years=len(rows), revenue_available=sum(r['revenue_usd'] is not None for r in rows),
        calendar_aligned=sum(r['calendar_aligned'] for r in rows), claims_status=dict(Counter(r['claims_status'] for r in rows)),
        overlapping_company_years=sum(r['overlapping_facilities']>0 for r in rows),
        provisional_complete=sum(r['provisional_complete'] for r in rows), emissions_conserved=True, written=False)
    folder = Path('integration_outputs'); folder.mkdir(exist_ok=True)
    pd.DataFrame(rows).to_csv(folder/'integrated_company_years.csv', index=False)
    pd.DataFrame([r for r in rows if not r['provisional_complete'] or not r['calendar_aligned'] or r['structural_change_review']]).to_csv(folder/'integration_review.csv', index=False)
    if args.write:
        col = db.greencheck_integrated
        col.create_index([('integration_id',1),('cik',1),('year',1)], unique=True)
        col.insert_many([dict(r, integration_id=snapshot, run_id=run_id) for r in rows])
        summary['written'] = True
    (folder/'integration_summary.json').write_text(json.dumps(summary, indent=2))
    print(json.dumps(summary, indent=2))
    client.close()


if __name__ == '__main__':
    main()
