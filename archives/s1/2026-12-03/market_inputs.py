"""Reconcile dated OHLCV with the exact-share Sina records and publishable scope."""
from collections import defaultdict
from datetime import date
from decimal import Decimal, InvalidOperation
from pathlib import Path
import re

from acquire_s1 import OUT, RAW, T, read
from reference import MARKET

PRIOR = Path(__file__).resolve().parent.parent/'prior_s1'/'s1_run'/'raw'
PRIOR_T = '2026-11-26'
FRIDAY_T = '2026-11-27'
FRIDAY = Path(__file__).resolve().parent.parent/'s1_20261127'
MONDAY_T = '2026-11-30'
MONDAY = Path(__file__).resolve().parent.parent/'s1_20261130'
TUESDAY_T = '2026-12-01'
TUESDAY = Path(__file__).resolve().parent.parent/'s1_20261201'
WEDNESDAY_T = '2026-12-02'
WEDNESDAY = Path(__file__).resolve().parent.parent/'s1_20261202'
OLD = (('sina','{code}.json'),('sina_open','{code}.json'),('sina_vip','{code}.json'),
       ('asof_earlier_run','sina_recheck_{code}.json'),('asof_earlier_run','sina_{code}.json'),
       ('asof_earlier_run','sina_alt_{code}.json'))
D = Decimal
CURRENT = {}
FRIDAY_DIRECTORY = {}
MONDAY_DIRECTORY = {}
TUESDAY_DIRECTORY = {}
WEDNESDAY_DIRECTORY = {}
PREVIOUS_Q = {}
TENCENT_QUOTES = {}
FROZEN_DAILY = {}
KNOWN_MAIN = {}


def load_directory():
    global CURRENT, PREVIOUS_Q, KNOWN_MAIN, FRIDAY_DIRECTORY, MONDAY_DIRECTORY, TUESDAY_DIRECTORY, WEDNESDAY_DIRECTORY, TENCENT_QUOTES, FROZEN_DAILY
    CURRENT = {str(r['code']):r for r in read(OUT/'sina_directory.json',{}).get('rows',[])}
    dated = read(OUT/'sina_dated_snapshot.json',{})
    if dated.get('date')==T:
        CURRENT.update({str(r['code']):r for r in dated.get('rows',[]) if r.get('date')==T})
    FRIDAY_DIRECTORY = {str(r['code']):r for r in read(FRIDAY/'out/sina_directory.json',{}).get('rows',[])}
    MONDAY_DIRECTORY = {str(r['code']):r for r in read(MONDAY/'out/sina_directory.json',{}).get('rows',[])}
    TUESDAY_DIRECTORY = {str(r['code']):r for r in read(TUESDAY/'out/sina_directory.json',{}).get('rows',[])}
    WEDNESDAY_DIRECTORY = {str(r['code']):r for r in read(WEDNESDAY/'out/sina_directory.json',{}).get('rows',[])}
    PREVIOUS_Q = read(PRIOR/'asof_earlier_run'/'quotes.json',{})
    KNOWN_MAIN = read(OUT/'universe_names.json',{})
    TENCENT_QUOTES = read(OUT/'tencent_quotes.json',{})
    FROZEN_DAILY = {g:set(c) for g,c in read(OUT/'history_input_snapshot.json',{}).get('accepted',{}).items()}


def dec(x):
    try:
        value = D(str(x))
    except InvalidOperation:
        return None
    return value if value.is_finite() else None


def current_bars(group,code,default):
    if group in FROZEN_DAILY and code not in FROZEN_DAILY[group]:
        return default
    return read(RAW/group/(code+'.json'),default)


def sina_sources(code):
    newer = current_bars('sina',code,[]) + current_bars('sina_vip',code,[])
    old = {}
    for folder, target in OLD:
        path = PRIOR/folder/target.format(code=code)
        for row in read(path,[]):
            day = str(row.get('day',''))
            if day<=PRIOR_T:
                old.setdefault(day,{**row,'origin':'Sina dated archive '+folder})
        if len(old)>=105:
            break
    for root, cut in ((MONDAY,MONDAY_T),(TUESDAY,TUESDAY_T),(WEDNESDAY,WEDNESDAY_T)):
        for row in read(root/'raw/sina'/(code+'.json'),[]):
            day = str(row.get('day',''))
            if day<=cut:
                old[day] = {**row,'origin':'Sina dated archive '+cut}
    for row in newer:
        day = str(row.get('day',''))
        if day<=T:
            old[day] = {**row,'origin':'Sina fresh dated bars'}
    for d, directory, origin in ((FRIDAY_T,FRIDAY_DIRECTORY,'Sina Friday close archive'),
                                 (MONDAY_T,MONDAY_DIRECTORY,'Sina November 30 close archive'),
                                 (TUESDAY_T,TUESDAY_DIRECTORY,'Sina December 1 close archive'),
                                 (WEDNESDAY_T,WEDNESDAY_DIRECTORY,'Sina December 2 close archive'),
                                 (T,CURRENT,'Sina T close catalog')):
        row=directory.get(code)
        if row and d in old and old[d].get('settlement') is None and ohlc(old[d])==ohlc({**row,'close':row.get('trade')}):
            old[d]['settlement']=row.get('settlement')
        if row and d not in old and str(row.get('ticktime',''))>='15:00:00':
            old[d]={'day':d,'open':row.get('open'),'high':row.get('high'),'low':row.get('low'),
                    'close':row.get('trade'),'volume':row.get('volume'),'amount':row.get('amount'),
                    'settlement':row.get('settlement'),'origin':origin}
    return old


def east_rows(code):
    dated = current_bars('em_daily',code,{})
    monday = read(MONDAY/'raw/em_daily'/(code+'.json'),{})
    tuesday = read(TUESDAY/'raw/em_daily'/(code+'.json'),{})
    wednesday = read(WEDNESDAY/'raw/em_daily'/(code+'.json'),{})
    data = dated or wednesday or tuesday or monday or read(FRIDAY/'raw/em_daily'/(code+'.json'),{})
    source = ('Eastmoney dated raw OHLCV' if dated else 'Eastmoney 12-02 dated cache' if wednesday else 'Eastmoney 12-01 dated cache' if tuesday else
              'Eastmoney 11-30 dated cache' if monday else 'Eastmoney 11-27 dated cache')
    for row in data.get('klines',[]):
        parts = row.split(',')
        if len(parts)>=11:
            day,op,cl,hi,lo,v,amt,_,pct,delta,turn = parts[:11]
            if day>T:
                continue
            try:
                volume = int(v)*100
            except ValueError:
                volume = None
            change = dec(delta)
            price = dec(cl)
            ref = price-change if price is not None and change is not None else None
            yield {'day':day,'open':op,'high':hi,'low':lo,'close':cl,'volume':volume,'amount':amt,
                   'reference_raw':str(ref) if ref is not None else None,'pct':pct,'turn':turn,
                   'volume_error':100,'origin':source}


def ohlc(row):
    return tuple(dec(row.get(k)) for k in ('open','high','low','close'))


def stock(code):
    # Two authenticated-by-date public data feeds. Preserve the primary Eastmoney
    # OHLC if both match and replace the whole-lot display with exact share counts.
    alternative = sina_sources(code)
    observed = set()
    rows = []
    for base in east_rows(code):
        day = base['day']
        observed.add(day)
        match = alternative.get(day)
        if match:
            p = ohlc(base)
            q = ohlc(match)
            ev,sv = dec(base['volume']),dec(match.get('volume'))
            if p==q and ev is not None and sv is not None and abs(ev-sv)<=100:
                base.update(volume=int(sv),volume_error=0,volume_origin=match['origin'],
                            price_match=True)
            elif (ev or 0)>0 and (sv or 0)>0:
                base.update(price_match=p==q,secondary_volume_conflict=True)
        rows.append(base)
    for d in sorted(alternative.keys()-observed):
        row = alternative[d]
        s = CURRENT.get(code, {}) if d==T else (PREVIOUS_Q or {}).get(code,{}) if d==PRIOR_T else {}
        settlement = row.get('settlement')
        if settlement is None and s.get('prev_ref') is not None:
            settlement = str(D(s['prev_ref'])/100)
        rows.append({**row,'reference_raw':settlement,'volume_error':0,
                     'volume_origin':row['origin'],'price_match':None})
    rows.sort(key=lambda r:r['day'])
    return rows, ('东方财富日线＋新浪精确量和日终交叉核对' if observed else '新浪原始日线或收盘报价')


def authoritative_quote(code):
    r = read(RAW/'em_limit'/(code+'.json'),{})
    if r:
        return {'name':r.get('f58'),'volume':r.get('f47',0)*100,'prev_ref':r.get('f60'),
                'upper':r.get('f51'),'open':r.get('f46'),'high':r.get('f44'),
                'low':r.get('f45'),'close':r.get('f43'),'stamp':r.get('audit_beijing'),
                'snapshot_after_tau':r.get('snapshot_after_tau'),
                'provider':'东方财富'}
    tx=TENCENT_QUOTES.get(code)
    return {**tx,'provider':'腾讯'} if tx else None


def old_name_changes():
    p=OUT/'prior_day_names.json'
    return read(p,{})


def effective_sessions():
    def dated(original,alternate):
        em=read(OUT/(original+'.json'),{}).get('klines',[])
        return {v[:10] for v in em} if em else {x['day'] for x in read(OUT/(alternate+'.json'),[]) if x['day']>=MARKET[0]}
    returned=dated('sse_index','sse_index_sina')
    if returned!=dated('szse_index','szse_index_sina'):
        raise ValueError('沪深指数返回交易日期不一致')
    if returned!={d for d in MARKET if d<=T}:
        raise ValueError('日历与收盘指数返回日期不一致')
    return len(returned)
