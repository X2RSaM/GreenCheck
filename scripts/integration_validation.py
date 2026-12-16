"""Read-only validation of a published GreenCheck integration snapshot."""
import argparse
import json
import math
import os
from collections import Counter, defaultdict
from pathlib import Path

import pandas as pd


def close(a, b):
    if a is None or b is None:
        return a is None and b is None
    return math.isclose(a, b, rel_tol=1e-10, abs_tol=0.000001)


def validate(rows, mappings, emissions, financials, filings, claims, summary):
    tests = []
    def check(name, condition):
        tests.append({'test': name, 'passed': bool(condition)})
    keys = [(r['cik'], r['year']) for r in rows]
    expected = defaultdict(list)
    for m in mappings:
        expected[m['cik'], m['reporting_year']].append(m['company_key'])
    epa = {(r['company_key'], r['reporting_year']): r['total_emissions_co2e'] for r in emissions}
    finance = {(r['cik'], r['year']): r for r in financials}
    reports = defaultdict(list)
    for f in filings:
        reports[f['cik'], f['year']].append(f)
    sentences = defaultdict(list)
    for c in claims:
        sentences[c['cik'], c['year'], c['accession_number']].append(c)
    check('Published snapshot and row count', summary['written'] and len(rows) == summary['integrated_company_years'])
    check('Unique CIK-year', len(keys) == len(set(keys)))
    check('Expected mapping coverage', set(keys) == set(expected) and len(mappings) == summary['approved_mappings'])
    check('Valid years and CIKs', all(2019 <= y <= 2023 and isinstance(c,str) and len(c)==10 and c.isdigit() for c,y in keys))
    check('Unique source keys', len(epa)==len(emissions) and len(finance)==len(financials) and len({(m['company_key'],m['reporting_year']) for m in mappings})==len(mappings))
    errors = defaultdict(list)
    review = []
    eligible = []
    for r in rows:
        key = r['cik'], r['year']; cik, year = key
        def test(name, ok):
            if not ok: errors[name].append(f'{cik}:{year}')
        source_keys = expected[key]
        amounts = [epa.get((k,year)) for k in source_keys]
        e = r['emissions_co2e']; rev = r['revenue_usd']
        test('EPA keys and emissions', bool(amounts) and all(a is not None for a in amounts) and sorted(source_keys)==sorted(r['epa_company_keys']) and close(e,sum(a for a in amounts if a is not None)))
        test('Valid emissions', math.isfinite(e) and e>=0)
        f = finance.get(key,{})
        v = f.get('revenue_usd'); valid = isinstance(v,(int,float)) and math.isfinite(v) and v>0
        aligned = f.get('period_start')==f'{year}-01-01' and f.get('period_end')==f'{year}-12-31'
        test('Revenue and period source agreement', close(rev,v if valid else None) and r['calendar_aligned']==aligned and r.get('period_start')==f.get('period_start') and r.get('period_end')==f.get('period_end'))
        overlap = r['overlapping_facilities']
        test('Intensity formula', close(r['emissions_per_million_usd'], e/rev*1e6 if valid and aligned and not overlap and rev else None))
        fs = reports[key]; report = fs[0] if len(fs)==1 else {}
        acc = report.get('accession_number'); cs = sentences[cik,year,acc] if acc else []
        status = 'missing_report' if not fs else 'multiple_reports_review' if len(fs)>1 else 'sentence_records_present' if cs else 'no_sentence_records_review'
        test('Filing references and status', r['report_count']==len(fs) and r['accession_number']==acc and r['claims_status']==status and r.get('text_truncated')==report.get('text_truncated'))
        pos = [c for c in cs if c.get('is_claim') is True]; targets=Counter(c.get('target_type','none') for c in pos)
        test('Claim labels and targets', all(isinstance(c.get('is_claim'),bool) for c in cs) and set(targets)<= {'none','net_zero','reduction'})
        test('Claim counts and missing values', r['climate_sentences']==(len(cs) if cs else None) and r['environmental_claims']==(len(pos) if cs else None) and r['net_zero_claims']==(targets['net_zero'] if cs else None) and r['reduction_claims']==(targets['reduction'] if cs else None))
        test('Claim rate formula', close(r['claim_rate'],len(pos)/len(cs) if cs else None))
        test('Completeness flag', r['provisional_complete']==bool(valid and cs and not overlap))
        reasons=[]
        if not valid: reasons.append('missing_or_invalid_revenue')
        if not aligned: reasons.append('noncalendar_or_missing_period')
        if status!='sentence_records_present': reasons.append(status)
        if report.get('text_truncated') is not False: reasons.append('truncated_or_unknown_text')
        if overlap: reasons.append('overlapping_facilities')
        if r['structural_change_review']: reasons.append('structural_or_boundary_review')
        if any(f'{cik}:{year}' in vals for vals in errors.values()): reasons.append('validation_error')
        review.append({'cik':cik,'year':year,'sec_name':r['sec_name'],'screened_eligible':not reasons,'reasons':'; '.join(reasons)})
        if not reasons: eligible.append(r)
    for name in ['EPA keys and emissions','Valid emissions','Revenue and period source agreement','Intensity formula','Filing references and status','Claim labels and targets','Claim counts and missing values','Claim rate formula','Completeness flag']:
        check(name,not errors[name])
    check('Total mapped emissions conservation', close(sum(r['emissions_co2e'] for r in rows),sum(epa.get((m['company_key'],m['reporting_year']),float('nan')) for m in mappings)))
    check('Summary completeness count',sum(r['provisional_complete'] for r in rows)==summary['provisional_complete'])
    years=defaultdict(set)
    for r in eligible: years[r['cik']].add(r['year'])
    panel=[{'cik':c,'years':','.join(map(str,sorted(ys))),'year_count':len(ys),'full_panel':ys==set(range(2019,2024)),'consecutive_pairs':sum(y+1 in ys for y in ys)} for c,ys in sorted(years.items())]
    result={'integration_id':summary['integration_id'],'run_id':summary['run_id'],'tests_passed':sum(t['passed'] for t in tests),'tests_total':len(tests),'all_passed':all(t['passed'] for t in tests),'screened_eligible_records':len(eligible),'screened_eligible_companies':len(years),'full_five_year_companies':sum(p['full_panel'] for p in panel),'consecutive_pairs':sum(p['consecutive_pairs'] for p in panel),'review_reasons':dict(Counter(reason for r in review for reason in r['reasons'].split('; ') if reason)),'tests':tests,'failed_keys':{k:v for k,v in errors.items() if v}}
    return result, review, panel


def main():
    from dotenv import load_dotenv
    from pymongo import MongoClient
    load_dotenv()
    p=argparse.ArgumentParser(); p.add_argument('--summary',default='integration_outputs/integration_summary.json'); p.add_argument('--claims-db',default='jiya_import'); args=p.parse_args()
    summary=json.loads(Path(args.summary).read_text())
    if not summary['written']: raise ValueError('Use the published integration summary')
    with MongoClient(os.getenv('MONGO_URI','mongodb://localhost:27017/'),serverSelectionTimeoutMS=5000) as client:
        client.admin.command('ping'); db=client[os.getenv('MONGO_DB','greencheck')]; jiya=client[args.claims_db]
        rows=list(db.greencheck_integrated.find({'integration_id':summary['integration_id'],'run_id':summary['run_id']},{'_id':0}))
        if not rows: raise ValueError('Published snapshot not found')
        mappings=list(db.company_mapping.find({'run_id':summary['run_id'],'decision':'approved'}))
        q={'cik':{'$in':list({m['cik'] for m in mappings})},'year':{'$in':list(range(2019,2024))}}
        result,review,panel=validate(rows,mappings,list(db.emissions_clean.find({'run_id':summary['run_id']})),list(db.financials.find(q)),list(jiya.filings_raw.find(q,{'cik':1,'year':1,'accession_number':1,'text_truncated':1})),list(jiya.claims.find(q,{'cik':1,'year':1,'accession_number':1,'is_claim':1,'target_type':1})),summary)
    folder=Path('integration_validation_outputs'); folder.mkdir(exist_ok=True)
    (folder/'validation_summary.json').write_text(json.dumps(result,indent=2))
    pd.DataFrame(review).to_csv(folder/'record_review.csv',index=False)
    pd.DataFrame(panel,columns=['cik','years','year_count','full_panel','consecutive_pairs']).to_csv(folder/'longitudinal_coverage.csv',index=False)
    print(json.dumps(result,indent=2))
    if not result['all_passed']: raise SystemExit(1)

if __name__=='__main__': main()
