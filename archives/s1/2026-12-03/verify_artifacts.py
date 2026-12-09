"""Validate the saved research outputs against the same-date input evidence."""
from collections import Counter
from csv import DictReader
from decimal import Decimal, ROUND_FLOOR
from pathlib import Path
from acquire_s1 import OUT, T, TAU, read
from market_inputs import effective_sessions
from reference import MARKET

N=Decimal
ROOT=Path(__file__).resolve().parent.parent
DEST=ROOT/('s1_delivery_'+T.replace('-',''))
PREFIX='S1_'+T.replace('-','')


def csv_rows(suffix):
    with (DEST/(PREFIX+'_'+suffix+'.csv')).open(encoding='utf-8-sig') as f:
        return list(DictReader(f))


def main():
    all_rows=csv_rows('scan')
    active=csv_rows('candidates')
    market=read(OUT/'stats.json')
    reviews=read(OUT/'independent_checks.json')
    filings=read(OUT/'filing_check_summary.json')
    chains=read(OUT/'peer_chains.json')
    st=Counter(x['core_status'] for x in all_rows)
    assert len(all_rows)==len({(x['code'],x['D']) for x in all_rows})==market['scope_mainboard_codes']*5
    assert len(active)==st['PASS']+st['PENDING']
    assert all(x['tau']==TAU.isoformat() and x['D']<=T for x in all_rows)
    act=Counter(x['action'] for x in active)
    for column, amount in read(OUT/'final_counts.json').items():
        assert act[column]==amount
    for x in active:
        code,d=x['code'],x['D']
        if x['core_status']=='PASS':
            assert all(x['core_'+column]=='PASS' for column in ('volume','bull_nonlimit','break'))
            assert N(x['vr20_lower'])>=3
            assert N(x['open_raw'])<N(x['close_raw'])<N(x['upper_raw'])
            assert N(x['close_adjusted'])>N(x['h5_adjusted'])
        if x['action'] in ('A','B'):
            assert reviews[code+'_'+d]['match'] and filings[code]['review_complete']
            assert chains[x['hotspot_peer'].split()[0]+'_'+x['hotspot_date']]['verified']
            assert N(x['Pmax'])>N(x['P1'])
            rounded=(N(x['P1_D'])+N('.5')*N(x['ATR20_raw'])).quantize(N('.01'),rounding=ROUND_FLOOR)
            assert rounded==N(x['Pmax_D'])
            position=MARKET.index(d)
            assert x['first_valid_plan']==MARKET[position+1] and x['expiry']==MARKET[position+5]
            assert x['next_session']==MARKET[MARKET.index(T)+1] and x['next_session']<=x['expiry']
        if x['action']=='C3':
            assert x['first_structure_break']
    assert effective_sessions()==len([day for day in MARKET if day<=T])==111
    assert any(x['code']=='002406' and x['D']=='2026-11-30' and x['action']=='C3' and
               x['first_structure_break']=='2026-12-01 13:10 5.990' for x in active)
    for docs in read(OUT/'ann_recent_checks.json').values():
        for doc in docs.get('same_code_visible',[]):
            point=doc['published']
            assert doc['publish_day']<=T and ('T' not in point or point<=TAU.isoformat())
    assert any(x['code']=='000756' and x['D']=='2026-12-01' and x['action']=='C3' and
               x['first_structure_break']=='2026-12-02 09:31 12.380' for x in active)
    assert any(x['code']=='603898' and x['D']=='2026-11-27' and x['action']=='C3' for x in active)
    assert any(x['code']=='600628' and x['D']=='2026-11-27' and x['action']=='C3' for x in active)
    assert [x['code'] for x in active if x['core_status']=='PENDING']==['001381']
    pending=next(x for x in active if x['core_status']=='PENDING')
    assert pending['l20'] and pending['l20_pre'] and pending['P1'] and pending['S0'] and not pending['Pmax']
    print('Verified',len(all_rows),'unique records with the frozen cutoff and all actions',dict(act),flush=True)


if __name__=='__main__':
    main()
