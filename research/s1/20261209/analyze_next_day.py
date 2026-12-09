"""Reproduce S1 signal follow-through analysis using frozen archival projections.

No orders, network access or retrospective alteration of original selections.
Run: python3 research/s1/20261209/analyze_next_day.py
"""
import csv
import json
import statistics
from collections import Counter
from decimal import Decimal
from pathlib import Path

ROOT = Path(__file__).resolve().parent


def dec(value):
    n = Decimal(str(value))
    if not n.is_finite():
        raise ValueError('Non-finite archival value')
    return n


def summarize(rows):
    values = [dec(r['next_day_return']) for r in rows]
    return {'n': len(values), 'up': sum(v > 0 for v in values),
            'flat': sum(v == 0 for v in values), 'down': sum(v < 0 for v in values),
            'up_rate': float(sum(v > 0 for v in values)/len(values)) if values else None,
            'mean': float(statistics.mean(values)) if values else None,
            'median': float(statistics.median(values)) if values else None}


def write_csv(path, rows):
    keys = list(dict.fromkeys(k for r in rows for k in r))
    with path.open('w', encoding='utf-8-sig', newline='') as f:
        w = csv.DictWriter(f, fieldnames=keys, lineterminator='\n')
        w.writeheader()
        w.writerows(rows)


def analyze(data):
    outcomes, unassessed = [], []
    seen = set()
    for item in data['signals']:
        r = item['publication']
        key = (r['code'], r['D'])
        if key in seen:
            raise ValueError('Repeated original signal')
        seen.add(key)
        if item['assessment'] in ('pending_nextday_data','not_mature_at_cutoff'):
            unassessed.append({k:r[k] for k in ('code','name','D','T','action')} |
                              {'assessment':item['assessment']})
            continue
        nxt = item['next_day']
        if nxt > data['observation_cutoff']:
            raise ValueError('Post-cutoff outcome')
        outcome = item['outcome']
        c0, c1 = dec(outcome['close_adjusted']), dec(outcome['adjusted_close_T'])
        ret = c1/c0-1
        independent = item.get('independent_daily')
        if independent:
            # Independently supplied Tencent closes, compared to the primary cache.
            for d in (r['T'], nxt):
                assert dec(independent['primary_daily'][d]['c']) == dec(independent['secondary_daily'][d]['c'])
            assert dec(independent['primary_daily'][r['T']]['c']) == c0
            assert dec(independent['primary_daily'][nxt]['c']) == c1
        # Alternate arithmetic path detects transcription / return formula errors.
        assert abs(float(ret)-(float(c1)/float(c0)-1)) < 1e-12
        m = data['benchmarks'][nxt]
        peer_current = r['hotspot_date'] == r['T'] and int(r['hotspot_streak']) >= 2
        minute = item.get('minute_audit', {})
        outcomes.append({'code':r['code'],'name':r['name'],'D':r['D'],'next_day':nxt,
                         'original_action':r['action'],'next_day_return':str(ret),
                         'sse_return':str(dec(m['sse_pct'])/100),
                         'szse_return':str(dec(m['szse_pct'])/100),
                         'relative_to_sse':str(ret-dec(m['sse_pct'])/100),
                         'vr20':r['vr20'],'l20':r['l20'],'CLV':r['CLV'],
                         'upper_wick_ratio':r['upper_wick_ratio'],
                         'hotspot_peer':r['hotspot_peer'],'hotspot_date':r['hotspot_date'],
                         'T_dated_peer_evidence':peer_current,
                         'current_peer_streak_index':item.get('current_peer_streak_index','unrecovered'),
                         'first_structure_break':outcome['first_structure_break'],
                         'original_risk':r['risk'],'assessment':item['assessment'],
                         'source':item['source_name'],
                         'original_source_sha256':item['source_sha256'], **minute})
    cohorts=[]
    for d in sorted({r['D'] for r in outcomes}):
        group=[r for r in outcomes if r['D']==d]
        summary=summarize(group)
        sse=dec(group[0]['sse_return']);sz=dec(group[0]['szse_return'])
        breaks=sum(r['first_structure_break'].startswith(r['next_day']) for r in group)
        cohorts.append({'D':d,'next_day':group[0]['next_day'],**summary,
                        'sse_return':float(sse),'szse_return':float(sz),
                        'mean_relative_to_sse':summary['mean']-float(sse),
                        'mean_relative_to_szse':summary['mean']-float(sz),
                        'confirmed_next_day_breaks':breaks})
    grouped=[]
    flags={
        'T_dated_peer_evidence':lambda r:r['T_dated_peer_evidence'],
        'L20_standard_at_most_30pct':lambda r:dec(r['l20'])<=Decimal('.30'),
        # Exploratory quality bins below are NOT activated strategy thresholds.
        'exploratory_CLV_at_least_0_8':lambda r:dec(r['CLV'])>=Decimal('.8'),
        'exploratory_VR20_at_least_4':lambda r:dec(r['vr20'])>=4,
    }
    for name,predicate in flags.items():
        for value in (True,False):
            selected=[r for r in outcomes if predicate(r)==value]
            grouped.append({'feature':name,'value':value,'D':'ALL',**summarize(selected)})
            for d in sorted({r['D'] for r in outcomes}):
                subset=[r for r in selected if r['D']==d]
                if subset:grouped.append({'feature':name,'value':value,'D':d,**summarize(subset)})
    summary={'observation_cutoff':data['observation_cutoff'],'overall':summarize(outcomes),
             'assessed_unique_stocks':len({r['code'] for r in outcomes}),
             'original_action_counts':dict(Counter(r['original_action'] for r in outcomes)),
             'source_tiers':dict(Counter(r['assessment'] for r in outcomes)),
             'unassessed_counts':dict(Counter(r['assessment'] for r in unassessed)),
             'cohorts':cohorts,
             'cohorts_below_sse_mean':sum(r['mean_relative_to_sse']<0 for r in cohorts),
             'cohorts_below_szse_mean':sum(r['mean_relative_to_szse']<0 for r in cohorts),
             'comparison_limit':'Unweighted descriptive signal returns; no sector/size/beta matching, causal attribution or actual trade P&L.',
             'actual_trading_win_rate':None}
    return outcomes,unassessed,grouped,summary


def main():
    data=json.loads((ROOT/'inputs.json').read_text(encoding='utf-8'))
    outcomes,unassessed,groups,summary=analyze(data)
    write_csv(ROOT/'signal_outcomes.csv',outcomes)
    write_csv(ROOT/'unassessed_signals.csv',unassessed)
    write_csv(ROOT/'feature_groups.csv',groups)
    (ROOT/'summary.json').write_text(json.dumps(summary,ensure_ascii=False,indent=2)+'\n',encoding='utf-8')
    print(json.dumps(summary,ensure_ascii=False,indent=2))


if __name__=='__main__':
    main()
