"""Read-only sensitivity analysis of the validated GreenCheck experiment."""
import argparse
import json
from pathlib import Path
import numpy as np
import pandas as pd
import matplotlib.pyplot as plt
from greencheck import load_data, make_pairs


def agreement(frame, threshold, signal):
    a = signal & (frame.emissions_change_pct > threshold)
    b = signal & (frame.intensity_change_pct > threshold)
    n = len(frame)
    both = int((a & b).sum())
    union = int((a | b).sum())
    observed = (a == b).mean()
    expected = a.mean()*b.mean() + (1-a.mean())*(1-b.mean())
    return dict(n=n, absolute_flags=int(a.sum()), intensity_flags=int(b.sum()), both=both,
                absolute_only=int((a & ~b).sum()), intensity_only=int((b & ~a).sum()),
                neither=n-union, agreement_pct=100*observed,
                kappa=(observed-expected)/(1-expected) if expected < 1 else np.nan,
                jaccard=both/union if union else np.nan)


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--integration-dir', type=Path, default=Path('integration_outputs'))
    parser.add_argument('--validation-dir', type=Path, default=Path('integration_validation_outputs'))
    parser.add_argument('--output-dir', type=Path, default=Path('robustness_outputs'))
    args = parser.parse_args()
    data, checks = load_data(args.integration_dir, args.validation_dir)
    pairs = make_pairs(data)
    if len(pairs) != checks['consecutive_pairs']:
        raise ValueError('Pair count disagrees with validation')
    valid = pairs.dropna(subset=['emissions_change_pct','intensity_change_pct']).copy()
    full = data.groupby('cik').year.apply(lambda y: set(y)==set(range(2019,2024)))
    if full.sum() != checks['full_five_year_companies']:
        raise ValueError('Balanced panel disagrees with validation')
    # Fixed, symmetric exploratory cutoff; keep primary sample unchanged.
    extreme = valid[['emissions_change_pct','intensity_change_pct']].abs().gt(100).any(axis=1)
    samples = {'all':valid, 'without_extremes':valid.loc[~extreme], 'balanced':valid[valid.cik.isin(full[full].index)]}
    for col in ['net_zero_claims','reduction_claims']:
        if col not in valid or valid[col].isna().any() or (valid[col]<0).any() or (valid[col]>valid.environmental_claims).any():
            raise ValueError('Invalid target counts: '+col)
        valid[col+'_rate'] = valid[col]/valid.climate_sentences
    # Refresh subsets after adding rates.
    samples = {'all':valid, 'without_extremes':valid.loc[~extreme], 'balanced':valid[valid.cik.isin(full[full].index)]}
    corr, metrics = [], []
    for sample, frame in samples.items():
        for x in ['claim_rate','previous_claim_rate','claim_rate_change_pp','net_zero_claims_rate','reduction_claims_rate']:
            for y in ['emissions_change_pct','intensity_change_pct']:
                z=frame[[x,y]].dropna()
                corr.append(dict(sample=sample, x=x,y=y,n=len(z),pearson=z[x].corr(z[y]),spearman=z[x].rank().corr(z[y].rank())))
        for signal_name, col in [('general','environmental_claims'),('net_zero','net_zero_claims'),('reduction','reduction_claims')]:
            for threshold in [0,5,10,20]:
                metrics.append(dict(sample=sample,signal=signal_name,threshold_pct=threshold,**agreement(frame,threshold,frame[col]>0)))
    corr=pd.DataFrame(corr); metrics=pd.DataFrame(metrics)
    out=args.output_dir; out.mkdir(parents=True,exist_ok=True)
    corr.to_csv(out/'correlation_sensitivity.csv',index=False)
    metrics.to_csv(out/'agreement_metrics.csv',index=False)
    valid.loc[extreme].to_csv(out/'extreme_observations.csv',index=False)
    priority=valid[(valid.environmental_claims>0)&(valid.emissions_change_pct>5)&(valid.intensity_change_pct>5)].copy()
    for col in ['claim_excerpt','target_year','claim_scope','boundary_evidence','review_decision','review_notes']:
        priority[col]=''
    priority.to_csv(out/'priority_review.csv',index=False)
    m=metrics[(metrics['sample']=='all')&(metrics.signal=='general')]
    plt.figure(figsize=(8,4.5)); plt.plot(m.threshold_pct,m.kappa,marker='o',label='Cohen’s kappa'); plt.plot(m.threshold_pct,m.jaccard,marker='s',label='Jaccard'); plt.xlabel('Increase threshold (%)'); plt.ylabel('Agreement coefficient'); plt.title('Agreement beyond raw matching rates'); plt.legend(); plt.grid(alpha=.2); plt.tight_layout(); plt.savefig(out/'01_agreement.png',dpi=160); plt.close()
    for i,y in enumerate(['emissions_change_pct','intensity_change_pct'],2):
        plt.figure(figsize=(8,4.5)); plt.scatter(samples['without_extremes'].claim_rate*100,samples['without_extremes'][y],alpha=.6); plt.axhline(0,linestyle='--'); plt.xlabel('Current report claim rate (%)'); plt.ylabel(y.replace('_',' ')); plt.title('Sensitivity sample: both changes within ±100%'); plt.tight_layout(); plt.savefig(out/f'0{i}_trimmed_scatter.png',dpi=160); plt.close()
    summary=dict(integration_id=checks['integration_id'],comparable_pairs=len(valid),extreme_pairs=int(extreme.sum()),sensitivity_pairs=int((~extreme).sum()),balanced_pairs=len(samples['balanced']),priority_reviews=len(priority),primary_metrics=json.loads(metrics[metrics.threshold_pct.eq(5)].to_json(orient='records')),correlations=json.loads(corr.to_json(orient='records')),limitations=['100% cutoff is exploratory, not a data-error criterion.','Target signals are model labels, not verified commitments.','Agreement is not accuracy.','Repeated observations are not independent; correlations are descriptive.','Priority review requires human examination of original claims and boundaries.'])
    (out/'robustness_summary.json').write_text(json.dumps(summary,indent=2,allow_nan=False))
    print(json.dumps({k:v for k,v in summary.items() if k not in ['correlations','primary_metrics','limitations']},indent=2))

if __name__=='__main__':
    main()
