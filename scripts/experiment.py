# compare emissions attribution methods.
import json
from time import perf_counter
from statistics import median

import pandas as pd
import matplotlib.pyplot as plt
from analysis import load_data, ROOT

OUTPUT = ROOT / 'outputs' / 'experiment'
KEYS = ['facility_id', 'reporting_year']
COMPANY_KEYS = ['company_key', 'reporting_year']
DIRECT = 'direct_emissions_co2e'
TOTAL = 'total_emissions_co2e'
REPEATS = 10


def facility_method(facilities):
    # A: original emissions, without company attribution.
    return facilities.groupby(KEYS, as_index=False)[DIRECT].sum()


def company_method(ownership, weighted):
    # B: full emissions for every owner; C: proportional emissions.
    rows = ownership.copy()
    if weighted:
        rows['assigned'] = rows[DIRECT] * rows['ownership_pct'] / 100
    else:
        rows['assigned'] = rows[DIRECT]
    companies = rows.groupby(COMPANY_KEYS, as_index=False)['assigned'].sum()
    companies = companies.rename(columns={'assigned': TOTAL})
    by_facility = rows.groupby(KEYS, as_index=False)['assigned'].sum()
    return companies, by_facility


def benchmark(function, *args):
    # Warm up once, then measure computation only (no MongoDB or file I/O).
    result = function(*args)
    times = []
    for i in range(REPEATS):
        start = perf_counter()
        function(*args)
        times.append((perf_counter() - start) * 1000)
    return result, median(times)


def evaluate(name, reference, assigned, runtime, company_count):
    comparison = reference.merge(assigned, on=KEYS, validate='one_to_one')
    if len(comparison) != len(reference):
        raise ValueError('Missing facility-year in experiment')
    comparison['error'] = comparison['assigned'] - comparison[DIRECT]
    original = comparison[DIRECT].sum()
    total = comparison['assigned'].sum()
    tolerance = comparison[DIRECT] * 0.001 + 1e-8
    outside = comparison['error'].abs() > tolerance
    metrics = {
        'method': name,
        'matched_facility_years': len(comparison),
        'company_years': company_count,
        'total_co2e': float(total),
        'signed_error_co2e': float(total - original),
        'signed_error_pct': float((total - original) / original * 100),
        'absolute_facility_error_co2e': float(comparison['error'].abs().sum()),
        'absolute_facility_error_pct': float(comparison['error'].abs().sum() / original * 100),
        'facilities_outside_tolerance': int(outside.sum()),
        'median_runtime_ms': float(runtime),
    }
    return metrics, comparison


def main():
    stored, facilities, ownership, summary = load_data()
    OUTPUT.mkdir(parents=True, exist_ok=True)
    # Same facility-year population for all three methods.
    matched_keys = ownership[KEYS].drop_duplicates()
    matched = facilities.merge(matched_keys, on=KEYS, validate='one_to_one')
    if len(matched) != len(matched_keys):
        raise ValueError('Ownership references missing facilities')
    # Take original emissions from the facility collection, not stored allocations.
    ownership = ownership[KEYS + ['company_key', 'ownership_pct']].merge(
        matched[KEYS + [DIRECT]], on=KEYS, validate='many_to_one')
    if ownership.duplicated(KEYS + ['company_key']).any():
        raise ValueError('Duplicate ownership rows')
    reference, time_a = benchmark(facility_method, matched)
    (companies_b, facility_b), time_b = benchmark(company_method, ownership, False)
    (companies_c, facility_c), time_c = benchmark(company_method, ownership, True)
    a, _ = evaluate('A - Facility reference', reference,
                    reference.rename(columns={DIRECT: 'assigned'}), time_a, None)
    b, detail_b = evaluate('B - Unweighted', reference, facility_b, time_b, len(companies_b))
    c, detail_c = evaluate('C - Weighted', reference, facility_c, time_c, len(companies_c))
    # Check that method C reproduces the stored pipeline results.
    check = stored[COMPANY_KEYS + [TOTAL]].merge(
        companies_c, on=COMPANY_KEYS, how='outer', suffixes=('_stored', '_new'),
        validate='one_to_one', indicator=True)
    difference = (check[TOTAL + '_stored'] - check[TOTAL + '_new']).abs()
    reproduced = bool((check['_merge'] == 'both').all() and
                      (difference <= check[TOTAL + '_stored'].abs() * 1e-9 + 1e-6).all())
    if not reproduced:
        raise ValueError('Weighted results do not reproduce the stored pipeline')
    results = pd.DataFrame([a, b, c])
    results.to_csv(OUTPUT / 'method_comparison.csv', index=False)
    detail_b.to_csv(OUTPUT / 'unweighted_facility_errors.csv', index=False)
    detail_c.to_csv(OUTPUT / 'weighted_facility_errors.csv', index=False)
    comparison = companies_b.merge(companies_c, on=COMPANY_KEYS,
                                    suffixes=('_unweighted', '_weighted'), validate='one_to_one')
    comparison.to_csv(OUTPUT / 'company_comparison.csv', index=False)
    original = float(reference[DIRECT].sum())
    all_emissions = float(facilities[DIRECT].sum())
    owner_counts = ownership.groupby(KEYS).size()
    report = {
        'run_id': summary['run_id'],
        'repeats': REPEATS,
        'facility_year_coverage_pct': len(matched) / len(facilities) * 100,
        'emissions_coverage_pct': original / all_emissions * 100,
        'multi_owner_facility_years': int((owner_counts > 1).sum()),
        'reference_co2e': original,
        'weighted_reproduces_pipeline': reproduced,
        'methods': [a, b, c],
    }
    (OUTPUT / 'experiment_summary.json').write_text(json.dumps(report, indent=4), encoding='utf-8')
    for column, label, filename in [
        ('total_co2e', 'Billion metric tonnes CO2e', '01_total_emissions.png'),
        ('absolute_facility_error_pct', 'Absolute facility error (%)', '02_allocation_error.png'),
        ('median_runtime_ms', 'Median computation time (ms)', '03_runtime.png'),
    ]:
        values = results[column]
        if column == 'total_co2e':
            values = values / 1e9
        plt.figure(figsize=(8, 5))
        bars = plt.bar(['A: Reference', 'B: Unweighted', 'C: Weighted'], values)
        plt.bar_label(bars, fmt='%.6g', padding=3)
        plt.ylabel(label)
        plt.ylim(0, max(values.max() * 1.18, 1e-8))
        plt.tight_layout()
        plt.savefig(OUTPUT / filename, dpi=200)
        plt.close()
    print(results.to_string(index=False))
    print('\nResults saved in:', OUTPUT)


if __name__ == '__main__':
    main()
