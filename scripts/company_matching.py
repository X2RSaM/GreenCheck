"""Compare EPA-to-SEC name matching; candidates are not verified identities."""
import argparse
import json
import re
import time
from collections import defaultdict
from pathlib import Path

import pandas as pd
from dotenv import load_dotenv
from pymongo import MongoClient
import os
from rapidfuzz import fuzz, process

YEARS = range(2019, 2024)
SIC = {'4911', '4931', '4991', '1311', '2911'}
SUFFIXES = {'inc', 'incorporated', 'corp', 'corporation', 'co', 'company', 'llc', 'ltd', 'limited', 'plc', 'lp', 'llp'}


def exact(name):
    return ' '.join(name.casefold().split())


def normalise(name):
    words = re.findall(r'[a-z0-9]+', name.casefold().replace('&', ' and '))
    while words and words[-1] in SUFFIXES:
        words.pop()
    return ' '.join(words)


def build_index(companies, transform):
    index = defaultdict(set)
    for company in companies:
        key = transform(company['name'])
        if key:
            index[key].add(company['cik'])
    return index


def match_names(epa, sec, method, threshold=90, margin=5):
    transform = exact if method == 'exact' else normalise
    index = build_index(sec, transform)
    names = {c['cik']: c['name'] for c in sec}
    choices = list(index)
    rows = []
    for item in epa:
        key = transform(item['company_name'])
        candidates = []
        if key and key in index:
            candidates = [(key, 100.0)]
        elif key and method == 'fuzzy':
            candidates = [(name, score) for name, score, _ in process.extract(key, choices, scorer=fuzz.ratio, limit=2)]
        best, score = candidates[0] if candidates else ('', 0.0)
        second = candidates[1][1] if len(candidates) > 1 else 0.0
        ids = sorted(index.get(best, []))
        status = 'unmatched'
        if ids and score >= threshold:
            status = 'ambiguous' if len(ids) != 1 or (method == 'fuzzy' and score-second < margin) else 'candidate'
        cik = ids[0] if status == 'candidate' else ''
        rows.append(dict(company_key=item['company_key'], epa_name=item['company_name'], method=method,
                         candidate_cik=cik, sec_name=names.get(cik, ''), score=round(score, 2),
                         second_score=round(second, 2), status=status, alternative_ciks=';'.join(ids),
                         alternative_name=candidates[1][0] if len(candidates)>1 else ''))
    return pd.DataFrame(rows)


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument('--sec-db', default='greencheck')
    parser.add_argument('--summary', default='run_summary.json')
    parser.add_argument('--all-industries', action='store_true')
    args = parser.parse_args()
    load_dotenv()
    run = json.loads(Path(args.summary).read_text(encoding='utf-8'))
    client = MongoClient(os.getenv('MONGO_URI', 'mongodb://localhost:27017'), serverSelectionTimeoutMS=5000)
    try:
        client.admin.command('ping')
        db = client[os.getenv('MONGO_DB', 'greencheck')]
        epa = pd.DataFrame(list(db.emissions_clean.find({'run_id':run['run_id'], 'reporting_year':{'$in':list(YEARS)}}, {'_id':0,'company_key':1,'company_name':1,'reporting_year':1})))
        sec = list(client[args.sec_db].edgar_companies_raw.find({}, {'_id':0,'cik':1,'name':1,'sic':1}))
    finally:
        client.close()
    if epa.empty or not sec:
        raise ValueError('EPA or SEC collection is empty. Check run_summary.json and --sec-db.')
    if len(epa) != run['company_years'] or epa.duplicated(['company_key','reporting_year']).any():
        raise ValueError('EPA snapshot count or uniqueness check failed.')
    sec = [c for c in sec if isinstance(c.get('name'),str) and c['name'].strip() and str(c.get('cik','')).isdigit()]
    for c in sec:
        c['cik'] = str(c['cik']).zfill(10)
    if len({c['cik'] for c in sec}) != len(sec):
        raise ValueError('Duplicate SEC CIKs; inspect imported collection.')
    # Match against all SEC names to avoid forcing a match into a target industry.
    eligible = {c['cik'] for c in sec if args.all_industries or str(c.get('sic')) in SIC}
    if not eligible:
        raise ValueError('No SEC companies in selected industries.')
    unique = epa.sort_values('reporting_year').drop_duplicates('company_key', keep='last').to_dict('records')
    out = Path('matching_outputs'); out.mkdir(exist_ok=True)
    results = []; frames = []
    for method in ['exact','normalised','fuzzy']:
        start = time.perf_counter()
        frame = match_names(unique, sec, method)
        elapsed = (time.perf_counter()-start)*1000
        frame['in_scope'] = frame.candidate_cik.isin(eligible)
        accepted = frame.status.eq('candidate') & frame.in_scope
        count = int(accepted.sum())
        results.append(dict(method=method, epa_keys=len(unique), candidates_in_scope=count,
                            candidate_coverage_pct=100*count/len(unique), ambiguous=int(frame.status.eq('ambiguous').sum()),
                            candidates_outside_scope=int((frame.status.eq('candidate') & ~frame.in_scope).sum()),
                            unmatched=int(frame.status.eq('unmatched').sum()), runtime_ms=elapsed))
        frames.append(frame)
    all_matches = pd.concat(frames, ignore_index=True)
    all_matches.to_csv(out/'matching_candidates.csv', index=False)
    comparison = pd.DataFrame(results)
    comparison.to_csv(out/'method_comparison.csv', index=False)
    review = frames[-1].loc[frames[-1].in_scope | frames[-1].status.eq('ambiguous')].copy()
    review['verified_cik'] = ''
    review['decision'] = ''  # accept / reject / unresolved
    review['evidence'] = ''
    review_path = out/'manual_review.csv'
    if review_path.exists():
        review_path = out/'manual_review_new.csv'
    review.to_csv(review_path,index=False)
    summary = dict(run_id=run['run_id'], sec_database=args.sec_db, sec_companies=len(sec), eligible_sec_companies=len(eligible), epa_company_years=len(epa), fuzzy_threshold=90, fuzzy_margin=5, methods=results)
    (out/'matching_summary.json').write_text(json.dumps(summary,indent=2),encoding='utf-8')
    print(comparison.to_string(index=False))
    print('Candidates only; no verified mapping written to MongoDB.')


if __name__ == '__main__':
    main()
