"""Collect EPA and SEC identity evidence for manual review (read-only MongoDB)."""
import argparse
import csv
import json
import os
import re
import sys
from collections import defaultdict
from pathlib import Path
from datetime import datetime, timezone


def norm(value):
    return re.sub(r'[^a-z0-9]+', ' ', str(value or '').lower()).strip()


def name_key(value):
    words = norm(value).split()
    while words and words[-1] in {'inc', 'incorporated', 'corp', 'corporation', 'co', 'company', 'llc', 'ltd', 'limited', 'plc', 'lp', 'llp'}:
        words.pop()
    return ' '.join(words)


def address_key(street, city, state, zip_code):
    # Conservative comparison: no fuzzy address matching.
    zip5 = str(zip_code or '').split('-')[0].split('.')[0].strip()
    if zip5.isdigit() and len(zip5) <= 5:
        zip5 = zip5.zfill(5)
    parts = (norm(street), norm(city), norm(state), zip5)
    return parts if all(parts) and len(zip5) == 5 and zip5.isdigit() else None


def filing_rows(sub):
    recent = sub.get('filings', {}).get('recent', {})
    result = []
    for form, report, accession, document in zip(*(recent.get(k, []) for k in ('form', 'reportDate', 'accessionNumber', 'primaryDocument'))):
        if form == '10-K' and report[:4] in {'2019','2020','2021','2022','2023'}:
            result.append({'year': int(report[:4]), 'report_date': report,
                           'url': f"https://www.sec.gov/Archives/edgar/data/{int(sub['cik'])}/{accession.replace('-', '')}/{document}"})
    return result


def assess(row, epa, sub):
    current = sub.get('name', '')
    former = sub.get('formerNames', []) or []
    current_match = bool(name_key(row['epa_name'])) and name_key(row['epa_name']) == name_key(current)
    former_matches = [f for f in former if name_key(f.get('name')) == name_key(row['epa_name'])]
    addresses = set()
    for a in sub.get('addresses', {}).values():
        if isinstance(a, dict):
            key = address_key(a.get('street1'), a.get('city'), a.get('stateOrCountry'), a.get('zipCode'))
            if key:
                addresses.add(key)
    years = sorted(epa)
    address_years = [y for y in years if addresses.intersection(epa[y]['addresses'])]
    filings = filing_rows(sub)
    # Current SEC addresses are not historical proof. Never approve automatically.
    if current_match and address_years:
        status = 'corroborating_name_and_address'
    elif current_match or former_matches:
        status = 'name_only_review'
    else:
        status = 'name_conflict_review'
    return dict(company_key=row['company_key'], epa_name=row['epa_name'], candidate_cik=row['candidate_cik'],
                sec_current_name=current, sec_sic=sub.get('sic', ''), evidence_status=status,
                epa_years=years, address_match_years=address_years,
                former_name_matches=former_matches, former_names=former,
                sec_addresses=sub.get('addresses', {}), recent_10k_filings=filings,
                epa_details={str(y): {'addresses': sorted(epa[y]['addresses']), 'facility_count': len(epa[y]['facilities'])} for y in years},
                source_url=f"https://data.sec.gov/submissions/CIK{row['candidate_cik']}.json")


def main():
    from dotenv import load_dotenv
    from pymongo import MongoClient
    p = argparse.ArgumentParser(description=__doc__)
    p.add_argument('--review', default='data/review/company_mapping_verified.csv')
    p.add_argument('--output', default='identity_outputs')
    args = p.parse_args()
    load_dotenv()
    try:
        from greencheck.edgar_client import fetch_json, SUBMISSIONS_URL
    except ModuleNotFoundError as exc:
        if exc.name not in {'greencheck', 'greencheck.edgar_client'}:
            raise
        sys.path.insert(0, str(Path(__file__).resolve().parent.parent / 'src'))
        try:
            from greencheck.edgar_client import fetch_json, SUBMISSIONS_URL
        except ModuleNotFoundError as exc:
            if exc.name not in {'greencheck', 'greencheck.edgar_client'}:
                raise
            from edgar_client import fetch_json, SUBMISSIONS_URL
    if '@' not in os.getenv('SEC_USER_AGENT', ''):
        raise ValueError('Set SEC_USER_AGENT in .env to your name and real contact email.')
    with open(args.review, encoding='utf-8-sig', newline='') as f:
        rows = list(csv.DictReader(f))
    for r in rows:
        c = r['candidate_cik'].strip()
        if not c.isdigit() or not 1 <= len(c) <= 10 or int(c) == 0:
            raise ValueError(f'Invalid CIK: {c}')
        r['candidate_cik'] = c.zfill(10)
    run = json.loads(Path('run_summary.json').read_text(encoding='utf-8'))
    keys = list({r['company_key'] for r in rows})
    evidence = defaultdict(lambda: defaultdict(lambda: {'addresses': set(), 'facilities': set()}))
    with MongoClient(os.getenv('MONGO_URI', 'mongodb://localhost:27017/'), serverSelectionTimeoutMS=5000) as client:
        db = client[os.getenv('MONGO_DB', 'greencheck')]
        db.command('ping')
        allocations = list(db.facility_ownership_clean.find({'run_id': run['run_id'], 'company_key': {'$in': keys}}, {'company_key': 1, 'reporting_year': 1, 'facility_id': 1, 'parent_raw_id': 1}))
        if not allocations:
            raise ValueError('No matching EPA ownership records for this run.')
        ids = list({a['parent_raw_id'] for a in allocations})
        raw = {}
        for i in range(0, len(ids), 1000):
            for d in db.parent_companies_raw.find({'_id': {'$in': ids[i:i+1000]}, 'snapshot': run['parents_sha256']}, {'record': 1}):
                raw[d['_id']] = {norm(k): v for k,v in d['record'].items()}
        if len(raw) != len(ids):
            raise ValueError('Missing raw EPA ownership references; check restored snapshot.')
        for a in allocations:
            r = raw[a['parent_raw_id']]
            item = evidence[a['company_key']][a['reporting_year']]
            item['facilities'].add(a['facility_id'])
            addr = address_key(r.get('parent co street address'), r.get('parent co city'), r.get('parent co state'), r.get('parent co zip'))
            if addr:
                item['addresses'].add(addr)
    out = Path(args.output)
    out.mkdir(parents=True, exist_ok=True)
    cache, results = {}, []
    for i, row in enumerate(rows, 1):
        cik = row['candidate_cik']
        print(f"[{i}/{len(rows)}] {row['epa_name']}")
        try:
            if cik not in cache:
                cache[cik] = fetch_json(SUBMISSIONS_URL.format(cik10=cik))
            sub = cache[cik]
            if not sub or str(sub.get('cik', '')).zfill(10) != cik:
                raise ValueError('Missing SEC response or CIK mismatch')
            result = assess(row, evidence[row['company_key']], sub)
        except Exception as exc:
            result = dict(company_key=row['company_key'], candidate_cik=cik, evidence_status='fetch_error_review', error=str(exc))
        results.append(result)
    from collections import Counter
    summary = dict(run_id=run['run_id'], retrieved_at=datetime.now(timezone.utc).isoformat(), candidates=len(rows), statuses=dict(Counter(r['evidence_status'] for r in results)), automatic_approvals=0)
    (out/'identity_evidence.json').write_text(json.dumps(results, indent=2), encoding='utf-8')
    (out/'identity_summary.json').write_text(json.dumps(summary, indent=2), encoding='utf-8')
    fields = list(rows[0]) + ['identity_status', 'epa_years', 'address_match_years', 'sec_current_name', 'historical_name_evidence', 'sec_10k_links', 'sec_api_url', 'identity_error']
    with (out/'company_mapping_evidence.csv').open('w', encoding='utf-8-sig', newline='') as f:
        writer = csv.DictWriter(f, fieldnames=fields)
        writer.writeheader()
        for row, result in zip(rows, results):
            writer.writerow(dict(row, identity_status=result['evidence_status'], epa_years=';'.join(map(str,result.get('epa_years',[]))), address_match_years=';'.join(map(str,result.get('address_match_years',[]))), sec_current_name=result.get('sec_current_name',''), historical_name_evidence=json.dumps(result.get('former_name_matches',[])), sec_10k_links=';'.join(x['url'] for x in result.get('recent_10k_filings',[])), sec_api_url=result.get('source_url',''), identity_error=result.get('error','')))
    print(json.dumps(summary, indent=2))


if __name__ == '__main__':
    main()
