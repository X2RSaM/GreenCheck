# exploratory analysis of validated EPA emissions.

import json
import os
from pathlib import Path

import matplotlib.pyplot as plt
import pandas as pd
from dotenv import load_dotenv
from pymongo import MongoClient

BASE = Path(__file__).resolve().parent
ROOT = BASE.parent
OUTPUT = ROOT / 'outputs' / 'analysis'
EMISSIONS = 'total_emissions_co2e'
YEAR = 'reporting_year'


def load_data():
    # Use only the successful, validated pipeline run.
    summary = json.loads((ROOT / 'run_summary.json').read_text())
    run_id = summary['run_id']
    load_dotenv(ROOT / '.env')
    uri = os.getenv('MONGO_URI')
    if not uri:
        raise ValueError('Set MONGO_URI in .env')
    database_name = os.getenv('MONGO_DB', 'greencheck')
    query = {'run_id': run_id}
    projection = {'_id': 0, 'run_id': 0}

    with MongoClient(uri, serverSelectionTimeoutMS=5000) as client:
        db = client[database_name]
        companies = pd.DataFrame(list(db.emissions_clean.find(query, projection)))
        facilities = pd.DataFrame(list(db.facilities_clean.find(query, projection)))
        allocations = pd.DataFrame(list(db.facility_ownership_clean.find(query, projection)))

    for frame, key in [(companies, 'company_years'),
                       (facilities, 'clean_facilities'),
                       (allocations, 'allocated_rows')]:
        if frame.empty or len(frame) != summary[key]:
            raise ValueError(f'Unexpected record count for {key}; check run_id and database')
    return companies, facilities, allocations, summary


def save_plot(filename):
    plt.tight_layout()
    plt.savefig(OUTPUT / filename, dpi=200, bbox_inches='tight')
    plt.close()


def annual_analysis(companies, facilities, allocations):
    # Compare allocated totals with original facility emissions and coverage.
    keys = ['facility_id', YEAR]
    matched_keys = allocations[keys].drop_duplicates()
    matched = facilities.merge(matched_keys, on=keys, validate='one_to_one')
    annual = facilities.groupby(YEAR)['direct_emissions_co2e'].sum().to_frame('reported_co2e')
    annual['matched_co2e'] = matched.groupby(YEAR)['direct_emissions_co2e'].sum()
    annual['matched_co2e'] = annual['matched_co2e'].fillna(0)
    annual['allocated_co2e'] = companies.groupby(YEAR)[EMISSIONS].sum()
    annual['allocated_co2e'] = annual['allocated_co2e'].fillna(0)
    annual['coverage_pct'] = 100 * annual['matched_co2e'] / annual['reported_co2e'].replace(0, float('nan'))
    annual['company_count'] = companies.groupby(YEAR)['company_key'].nunique()
    annual['company_count'] = annual['company_count'].fillna(0).astype(int)
    annual.to_csv(OUTPUT / 'annual_emissions.csv')

    plt.figure(figsize=(9, 5))
    plt.plot(annual.index, annual['reported_co2e'] / 1e6, marker='o', label='All selected facilities')
    plt.plot(annual.index, annual['allocated_co2e'] / 1e6, marker='s', label='Allocated to parents')
    plt.xticks(annual.index)
    plt.ylabel('Million metric tonnes CO2e')
    plt.title('Annual reported and allocated emissions')
    plt.legend()
    save_plot('01_annual_emissions.png')
    return annual


def top_companies(companies, year):
    # Rank companies in one year, not across unequal reporting periods.
    latest = companies[companies[YEAR] == year].copy()
    top = latest.nlargest(10, EMISSIONS)
    top.to_csv(OUTPUT / 'top_10_companies.csv', index=False)
    chart = top.sort_values(EMISSIONS)
    plt.figure(figsize=(10, 6))
    plt.barh(chart['company_name'], chart[EMISSIONS] / 1e6)
    plt.xlabel('Million metric tonnes CO2e')
    plt.title(f'Top 10 parent companies by allocated emissions ({year})')
    save_plot('02_top_companies.png')
    return latest, top


def distribution(latest, year):
    # Log scale makes the wide range of positive emissions easier to see.
    positive = latest.loc[latest[EMISSIONS] > 0, EMISSIONS]
    zero_count = int((latest[EMISSIONS] == 0).sum())
    plt.figure(figsize=(9, 5))
    if not positive.empty:
        import numpy as np
        plt.hist(np.log10(positive), bins=30)
    plt.xlabel('log10(metric tonnes CO2e)')
    plt.ylabel('Number of companies')
    plt.title(f'Positive company emissions distribution ({year}); zero records: {zero_count}')
    save_plot('03_distribution.png')
    stats = latest[EMISSIONS].describe()
    stats.to_csv(OUTPUT / 'descriptive_statistics.csv', header=['value'])
    return stats, zero_count


def company_trends(companies, years):
    # Compare only companies present in every selected year.
    wide = companies.pivot(index='company_key', columns=YEAR, values=EMISSIONS)
    wide = wide.reindex(columns=years).dropna()
    first, last = years[0], years[-1]
    # Percentage change is undefined when starting emissions are zero.
    wide = wide[wide[first] > 0].copy()
    wide['change_pct'] = 100 * (wide[last] - wide[first]) / wide[first]
    names = companies[companies[YEAR] == last].set_index('company_key')['company_name']
    wide['company_name'] = names.reindex(wide.index)
    wide.to_csv(OUTPUT / 'company_changes.csv')

    # Select the largest five final-year emitters in the comparable cohort.
    selected = wide.nlargest(5, last)
    plt.figure(figsize=(10, 6))
    for _, row in selected.iterrows():
        plt.plot(years, row[years].astype(float) / 1e6, marker='o', label=row['company_name'])
    plt.xticks(years)
    plt.ylabel('Million metric tonnes CO2e')
    plt.title('Trends of five largest final-year emitters with complete coverage')
    if not selected.empty:
        plt.legend(fontsize=8)
    save_plot('04_company_trends.png')
    return wide


def main():
    OUTPUT.mkdir(parents=True, exist_ok=True)
    companies, facilities, allocations, run = load_data()
    years = sorted(run['years'])
    annual = annual_analysis(companies, facilities, allocations)
    latest, top = top_companies(companies, years[-1])
    stats, zeros = distribution(latest, years[-1])
    changes = company_trends(companies, years)
    reported = float(annual['reported_co2e'].sum())
    matched = float(annual['matched_co2e'].sum())
    result = {
        'run_id': run['run_id'],
        'years': years,
        'company_year_records': len(companies),
        'distinct_company_keys': int(companies['company_key'].nunique()),
        'latest_year': years[-1],
        'latest_year_companies': len(latest),
        'latest_year_zero_emissions': zeros,
        'latest_year_mean_co2e': float(stats['mean']),
        'latest_year_median_co2e': float(stats['50%']),
        'reported_co2e': reported,
        'matched_co2e': matched,
        'allocated_co2e': float(annual['allocated_co2e'].sum()),
        'emissions_coverage_pct': 100 * matched / reported if reported else None,
        'comparable_companies_positive_baseline': len(changes),
        'companies_increased': int((changes['change_pct'] > 0).sum()),
        'companies_decreased': int((changes['change_pct'] < 0).sum()),
        'companies_unchanged': int((changes['change_pct'] == 0).sum()),
    }
    (OUTPUT / 'analysis_summary.json').write_text(json.dumps(result, indent=4))
    print(json.dumps(result, indent=4))
    print('\nTop companies:')
    print(top[['company_name', EMISSIONS]].to_string(index=False))
    print(f'\nResults saved in {OUTPUT}')


if __name__ == '__main__':
    main()
