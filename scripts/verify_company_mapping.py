"""Validate reviewed EPA–SEC associations; publish only approved company-years."""
import argparse
import csv
import json
import os
from collections import Counter
from pathlib import Path
from datetime import datetime, timezone

SIC = {'4911', '4931', '4991', '1311', '2911'}
YEARS = range(2019, 2024)
# Study eligibility exclusions, not rejected identities.
EXCLUSIONS = {
    ('bkv corp', '0001838406'): 'No study-period 10-K established; S-1 outside scope.',
    ('talen energy corp', '0001622536'): 'Comparable study-period filing coverage not established; bankruptcy and emergence require further review.',
}



def read_csv(path):
    with open(path, encoding='utf-8-sig', newline='') as f:
        return list(csv.DictReader(f))


def cik(value):
    value = str(value).strip()
    if not value.isdigit() or len(value) > 10 or int(value) == 0:
        raise ValueError(f'Invalid CIK: {value}')
    return value.zfill(10)


def validate(rows, candidates, epa_years, sec, run_id):
    allowed = {(r['company_key'], cik(r['candidate_cik'])) for r in candidates
               if r['method'] == 'normalised' and r['in_scope'].lower() == 'true'
               and r['candidate_cik']}
    seen, approved, counts = set(), [], Counter()
    for r in rows:
        key = r['company_key']
        pair = (key, cik(r['candidate_cik']))
        if pair not in allowed or pair in seen:
            raise ValueError(f'Unknown or duplicate candidate: {pair}')
        seen.add(pair)
        decision = r['decision'].strip().lower()
        if decision not in {'approved', 'rejected', 'pending'}:
            raise ValueError(f'Invalid decision: {key}')
        counts[decision] += 1
        if decision == 'pending':
            continue
        if not r['evidence'].strip():
            raise ValueError(f'Evidence required: {key}')
        if decision == 'rejected':
            continue
        start, end = int(r['valid_from_year']), int(r['valid_to_year'])
        if not 2019 <= start <= end <= 2023:
            raise ValueError(f'Invalid year range: {key}')
        company = sec.get(pair[1])
        if not company or str(company.get('sic')) not in SIC:
            raise ValueError(f'SEC company missing or outside scope: {pair}')
        years = [y for y in range(start, end + 1) if (key, y) in epa_years]
        if not years:
            raise ValueError(f'No EPA records in approved period: {key}')
        for year in years:
            approved.append(dict(run_id=run_id, company_key=key, cik=pair[1],
                                 reporting_year=year, sec_name=company['name'],
                                 method='normalised', decision='approved',
                                 evidence=r['evidence'].strip(), notes=r['notes'].strip()))
    if seen != allowed:
        raise ValueError('Review CSV must contain every in-scope normalised candidate.')
    keys = [(r['company_key'], r['reporting_year']) for r in approved]
    if len(keys) != len(set(keys)):
        raise ValueError('Conflicting approved company-year mappings.')
    return approved, counts


def main():
    from dotenv import load_dotenv
    from pymongo import MongoClient
    p = argparse.ArgumentParser(description=__doc__)
    p.add_argument('--review', default='data/review/company_mapping_verified.csv')
    p.add_argument('--candidates', default='matching_outputs/matching_candidates.csv')
    p.add_argument('--exclude-pending', action='store_true', help='Explicitly exclude the two documented pending candidates')
    p.add_argument('--write', action='store_true', help='Publish fully reviewed mapping')
    args = p.parse_args()
    load_dotenv()
    run = json.loads(Path('run_summary.json').read_text(encoding='utf-8'))
    run_id = run['run_id']
    summary_path = Path(args.candidates).parent / 'matching_summary.json'
    summary = json.loads(summary_path.read_text(encoding='utf-8'))
    if summary['run_id'] != run_id:
        raise ValueError('Matching results belong to a different EPA run.')
    with MongoClient(os.getenv('MONGO_URI', 'mongodb://localhost:27017/'), serverSelectionTimeoutMS=5000) as client:
        db = client[os.getenv('MONGO_DB', 'greencheck')]
        epa = list(db.emissions_clean.find({'run_id': run_id, 'reporting_year': {'$in': list(YEARS)}}, {'company_key': 1, 'reporting_year': 1}))
        epa_years = {(r['company_key'], r['reporting_year']) for r in epa}
        if len(epa) != run['company_years'] or len(epa_years) != len(epa):
            raise ValueError('EPA snapshot missing or duplicated.')
        sec = {cik(r['cik']): r for r in db.edgar_companies_raw.find({}, {'cik': 1, 'name': 1, 'sic': 1})}
        approved, counts = validate(read_csv(args.review), read_csv(args.candidates), epa_years, sec, run_id)
        pending = {(r['company_key'], cik(r['candidate_cik'])) for r in read_csv(args.review)
                   if r['decision'].strip().lower() == 'pending'}
        excluded = [dict(company_key=k, cik=c, reason=EXCLUSIONS[(k,c)], identity_status='pending')
                    for k,c in sorted(pending) if args.exclude_pending and (k,c) in EXCLUSIONS]
        unresolved = pending - {(r['company_key'], r['cik']) for r in excluded}
        result = dict(run_id=run_id, decisions=dict(counts), exclusions=excluded,
                      unresolved_pending=len(unresolved), approved_company_years=len(approved),
                      distinct_ciks=len({r['cik'] for r in approved}), written=False)
        if args.write:
            if unresolved or not approved:
                raise ValueError('Resolve pending reviews or explicitly exclude the documented candidates; at least one approval is required.')
            if db.company_mapping.count_documents({}):
                raise ValueError('company_mapping already contains data; no overwrite performed.')
            db.company_mapping.create_index([('run_id', 1), ('company_key', 1), ('reporting_year', 1)], unique=True)
            for r in approved:
                r['verified_at'] = datetime.now(timezone.utc)
            db.company_mapping.insert_many(approved)
            result['written'] = True
        out = Path('mapping_outputs'); out.mkdir(exist_ok=True)
        (out / 'excluded_candidates.json').write_text(json.dumps(excluded, indent=2), encoding='utf-8')
        (out / 'verification_summary.json').write_text(json.dumps(result, indent=2), encoding='utf-8')
        print(json.dumps(result, indent=2))


if __name__ == '__main__':
    main()
