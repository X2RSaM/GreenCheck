"""GreenCheck exploratory experiment. Reads validated CSV exports; never modifies MongoDB."""
import argparse
import json
from pathlib import Path
import numpy as np
import pandas as pd
import matplotlib
matplotlib.use('Agg')
import matplotlib.pyplot as plt


def load_data(integration, validation):
    summary = json.loads((integration / 'integration_summary.json').read_text())
    checks = json.loads((validation / 'validation_summary.json').read_text())
    if not summary['written'] or not checks['all_passed'] or summary['integration_id'] != checks['integration_id']:
        raise ValueError('Published integration and successful validation must refer to the same snapshot.')
    data = pd.read_csv(integration / 'integrated_company_years.csv', dtype={'cik': str})
    review = pd.read_csv(validation / 'record_review.csv', dtype={'cik': str})
    keys = ['cik', 'year']
    data = data.merge(review[keys + ['screened_eligible']], on=keys, validate='one_to_one', how='outer', indicator=True)
    if len(data) != summary['integrated_company_years'] or not data['_merge'].eq('both').all():
        raise ValueError('CSV keys or row counts disagree with validation.')
    data = data[data.screened_eligible.eq(True)].drop(columns='_merge').copy()
    if len(data) != checks['screened_eligible_records'] or data.cik.nunique() != checks['screened_eligible_companies']:
        raise ValueError('Eligibility counts disagree with validation.')
    fields = ['emissions_co2e','revenue_usd','emissions_per_million_usd','claim_rate','environmental_claims','climate_sentences']
    if not np.isfinite(data[fields].to_numpy(dtype=float)).all() or (data.revenue_usd <= 0).any() or (data.climate_sentences <= 0).any():
        raise ValueError('Invalid eligible numeric data.')
    if not np.allclose(data.claim_rate, data.environmental_claims / data.climate_sentences):
        raise ValueError('Claim rates disagree with counts.')
    if not np.allclose(data.emissions_per_million_usd, data.emissions_co2e / data.revenue_usd * 1e6):
        raise ValueError('Intensity disagrees with source values.')
    return data.sort_values(keys), checks


def make_pairs(data):
    pairs = data.copy()
    for col in ['year','emissions_co2e','emissions_per_million_usd','claim_rate']:
        pairs['previous_' + col] = pairs.groupby('cik')[col].shift()
    pairs = pairs[pairs.year - pairs.previous_year == 1].copy()
    for col, name in [('emissions_co2e','emissions_change_pct'), ('emissions_per_million_usd','intensity_change_pct')]:
        previous = pairs['previous_' + col]
        pairs[name] = (pairs[col] - previous) / previous.where(previous > 0) * 100
    pairs['claim_rate_change_pp'] = (pairs.claim_rate - pairs.previous_claim_rate) * 100
    return pairs


def correlations(data, pairs):
    rows = []
    for frame, scope, x, y in [(data,'levels','claim_rate','emissions_co2e'), (data,'levels','claim_rate','emissions_per_million_usd')] + [(pairs,'consecutive',x,y) for x in ['claim_rate','previous_claim_rate','claim_rate_change_pp'] for y in ['emissions_change_pct','intensity_change_pct']]:
        valid = frame[[x,y]].dropna()
        rows.append({'scope':scope,'x':x,'y':y,'n':len(valid),'pearson':valid[x].corr(valid[y]),'spearman':valid[x].rank().corr(valid[y].rank())})
    return pd.DataFrame(rows)


def compare_flags(pairs, threshold):
    valid = pairs.dropna(subset=['emissions_change_pct','intensity_change_pct']).copy()
    # Communication signal: at least one model-detected claim in the current report.
    signal = valid.environmental_claims > 0
    valid['absolute_flag'] = signal & (valid.emissions_change_pct > threshold)
    valid['intensity_flag'] = signal & (valid.intensity_change_pct > threshold)
    return valid


def annual_trends(panel):
    annual = panel.groupby('year').agg(companies=('cik','nunique'), emissions_co2e=('emissions_co2e','sum'), revenue_usd=('revenue_usd','sum'), mean_claim_rate=('claim_rate','mean'), environmental_claims=('environmental_claims','sum'), climate_sentences=('climate_sentences','sum')).reset_index()
    annual['aggregate_intensity'] = annual.emissions_co2e / annual.revenue_usd * 1e6
    return annual


def plot_results(annual, pairs, flags, out):
    for col, label, filename in [('emissions_co2e','Reported emissions (tonnes CO2e)','01_emissions.png'),('aggregate_intensity','Tonnes CO2e per million USD','02_intensity.png'),('mean_claim_rate','Mean company claim rate (%)','03_claim_rate.png')]:
        plt.figure(figsize=(8,4.5)); plt.plot(annual.year, annual[col] * (100 if col=='mean_claim_rate' else 1), marker='o'); plt.xticks(annual.year); plt.ylabel(label); plt.title('Balanced panel: 28 companies' if annual.companies.iloc[0]==28 else 'Balanced panel'); plt.grid(alpha=.25); plt.tight_layout(); plt.savefig(out/filename,dpi=160); plt.close()
    for col, filename in [('emissions_change_pct','04_claims_vs_emissions.png'),('intensity_change_pct','05_claims_vs_intensity.png')]:
        plt.figure(figsize=(8,5)); plt.scatter(pairs.claim_rate*100,pairs[col],alpha=.6); plt.axhline(0,linestyle='--'); plt.xlabel('Current report claim rate (%)'); plt.ylabel(col.replace('_',' ')); plt.tight_layout(); plt.savefig(out/filename,dpi=160); plt.close()
    plt.figure(figsize=(8,4.5)); plt.plot(flags.threshold_pct,flags.absolute_flags,marker='o',label='Absolute'); plt.plot(flags.threshold_pct,flags.intensity_flags,marker='s',label='Intensity'); plt.xlabel('Increase threshold (%)'); plt.ylabel('Flagged company-year pairs'); plt.legend(); plt.tight_layout(); plt.savefig(out/'06_threshold_sensitivity.png',dpi=160); plt.close()


def main():
    parser=argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--integration-dir',type=Path,default=Path('integration_outputs'))
    parser.add_argument('--validation-dir',type=Path,default=Path('integration_validation_outputs'))
    parser.add_argument('--output-dir',type=Path,default=Path('greencheck_outputs'))
    args=parser.parse_args()
    data, checks=load_data(args.integration_dir,args.validation_dir)
    pairs=make_pairs(data)
    full=data.groupby('cik').year.apply(lambda years: set(years)==set(range(2019,2024)))
    panel=data[data.cik.isin(full[full].index)]
    if len(pairs)!=checks['consecutive_pairs'] or panel.cik.nunique()!=checks['full_five_year_companies']:
        raise ValueError('Longitudinal counts disagree with validation.')
    annual=annual_trends(panel)
    corr=correlations(data,pairs).assign(sample='all_eligible')
    corr=pd.concat([corr,correlations(panel,make_pairs(panel)).assign(sample='balanced_panel')],ignore_index=True)
    sensitivity=[]
    for threshold in [0,5,10,20]:
        f=compare_flags(pairs,threshold)
        a,b=f.absolute_flag,f.intensity_flag
        sensitivity.append({'threshold_pct':threshold,'comparable_pairs':len(f),'absolute_flags':int(a.sum()),'intensity_flags':int(b.sum()),'both':int((a&b).sum()),'absolute_only':int((a&~b).sum()),'intensity_only':int((~a&b).sum()),'neither':int((~a&~b).sum()),'agreement_pct':float((a==b).mean()*100)})
    sensitivity=pd.DataFrame(sensitivity)
    primary=compare_flags(pairs,5)
    out=args.output_dir; out.mkdir(parents=True,exist_ok=True)
    data.to_csv(out/'eligible_records.csv',index=False)
    pairs.to_csv(out/'consecutive_pairs.csv',index=False)
    annual.to_csv(out/'annual_trends.csv',index=False)
    corr.to_csv(out/'correlations.csv',index=False)
    sensitivity.to_csv(out/'method_comparison.csv',index=False)
    primary.to_csv(out/'discrepancy_indicators.csv',index=False)
    primary.groupby(['cik','sec_name']).agg(comparable_pairs=('year','size'),absolute_flags=('absolute_flag','sum'),intensity_flags=('intensity_flag','sum')).reset_index().to_csv(out/'company_results.csv',index=False)
    data[['emissions_co2e','emissions_per_million_usd','claim_rate','environmental_claims']].describe().to_csv(out/'descriptive_statistics.csv')
    plot_results(annual,pairs,sensitivity,out)
    summary={'integration_id':checks['integration_id'],'eligible_records':len(data),'eligible_companies':data.cik.nunique(),'balanced_companies':panel.cik.nunique(),'balanced_records':len(panel),'consecutive_pairs':len(pairs),'pairs_with_both_changes':len(primary),'primary_threshold_pct':5,'method_comparison':sensitivity.to_dict('records'),'correlations':json.loads(corr.to_json(orient='records')),'limitations':['Exploratory correlations; repeated company observations are not independent.','Flags are screening indicators, not verified greenwashing or accuracy measures.','EPA US facility emissions and nominal corporate revenue have different boundaries.','Current report claims are not necessarily promises about current-year emissions.','CSV exports must be from the validated snapshot; IDs and counts are checked but CSV provenance is not cryptographically verified.']}
    (out/'greencheck_summary.json').write_text(json.dumps(summary,indent=2,allow_nan=False))
    print(json.dumps({k:v for k,v in summary.items() if k not in ['correlations','limitations']},indent=2))

if __name__=='__main__':
    main()
