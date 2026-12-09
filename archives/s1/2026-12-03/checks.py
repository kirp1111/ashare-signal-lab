"""Independent vector calculations, dated limit-board evidence, and minute invalidations."""
from collections import defaultdict
from decimal import Decimal, ROUND_HALF_UP
from math import isclose
from pathlib import Path

import pandas as pd

from acquire_s1 import OUT, RAW, T, read, save
from market_inputs import PRIOR, FRIDAY, MONDAY, MONDAY_T, TUESDAY, TUESDAY_T, WEDNESDAY, WEDNESDAY_T
from reference import MARKET, WINDOW
import screen_s1 as scan

Q = Decimal('0.01')
EPS = 1e-9
EXP_AM = {f'{n//60:02d}:{n%60:02d}' for n in range(9*60+31,11*60+31)}
EXP_PM = {f'{n//60:02d}:{n%60:02d}' for n in range(13*60+1,14*60+58)}
EXP = EXP_AM | EXP_PM | {'15:00'}
DATED_LIMITS={T:read(OUT/'tencent_quotes.json',{}),TUESDAY_T:read(TUESDAY/'out/tencent_quotes.json',{}),
              WEDNESDAY_T:read(WEDNESDAY/'out/tencent_quotes.json',{})}


def amount(x):
    try:
        n=Decimal(str(x))
        return n if n.is_finite() else None
    except ArithmeticError:
        return None


def cent(x):
    return x.quantize(Q,rounding=ROUND_HALF_UP)


def get_minutes(code):
    choices = ((PRIOR/'minute_sina'/(code+'.json'),'/11-26档案'),
               (FRIDAY/'raw/minute_sina'/(code+'.json'),'/11-27档案'),
               (FRIDAY/'raw/minute_sina_alt'/(code+'.json'),'/11-27档案'),
               (MONDAY/'raw/minute_sina'/(code+'.json'),'/11-30档案'),
               (MONDAY/'raw/minute_sina_alt'/(code+'.json'),'/11-30档案'),
               (TUESDAY/'raw/minute_sina'/(code+'.json'),'/12-01档案'),
               (TUESDAY/'raw/minute_sina_alt'/(code+'.json'),'/12-01档案'),
               (WEDNESDAY/'raw/minute_sina'/(code+'.json'),'/12-02档案'),
               (WEDNESDAY/'raw/minute_sina_alt'/(code+'.json'),'/12-02档案'),
               (RAW/'minute_sina'/(code+'.json'),''),
               (RAW/'minute_sina_alt'/(code+'.json'),''),(RAW/'minute_em'/(code+'.json'),''))
    by_day = defaultdict(list)
    for path,tag in choices:
        bars = defaultdict(dict)
        conflicts = set()
        for raw in read(path,[]):
            d,l = raw['day'][:10],raw['day'][11:16]
            if d not in WINDOW or l not in EXP:
                continue
            o,h,lo,c,v = (amount(raw.get(k)) for k in ('open','high','low','close','volume'))
            if any(x is None for x in (o,h,lo,c,v)) or not (0<lo<=min(o,c)<=max(o,c)<=h and v>=0):
                continue
            rec = (o,h,lo,c,v)
            if l in bars[d] and bars[d][l]!=rec:
                conflicts.add(d)
            bars[d][l]=rec
        for d, records in bars.items():
            if d not in conflicts:
                by_day[d].append((path.parent.name + tag,records))
    return by_day


def validity(row, stock, events, options):
    if row['D']==T:
        return {'state':'new','evidence':{},'reason':'当日新信号，下一交易日起待触发'}
    day = row['D']
    _,scales,_,_ = scan.adjusted_by_action(stock,events)
    issues = set(filter(None,row.get('after_D_unknown_days','').split(',')))
    lows = list(filter(None,row.get('min_low_cross_dates','').split(',')))
    evidence = {}
    earliest_hit=None
    for d in lows:
        if d not in scales or day not in scales:
            issues.add(d)
            continue
        raw_line=cent(Decimal(str(row['S0_D']))*scales[day]/scales[d])
        validated = []
        for source, minutes in options.get(d,[]):
            daily = stock[d]
            valid = {k:x for k,x in minutes.items()
                     if daily['l'] <= x[2] <= x[1] <= daily['h']}
            agree_close = '15:00' not in valid or valid['15:00'][3]==daily['c']
            if not agree_close:
                continue
            hits = [(k,v[3]) for k,v in sorted(valid.items()) if v[-1]>0 and v[3]<raw_line]
            full = valid.keys() == EXP and min(b[2] for b in valid.values())==daily['l']
            # Trading feeds commonly omit the 14:57 boundary interval as
            # a standalone record. An omitted interval is never inferred.
            validated.append((source,len(valid),hits,full))
        found = sorted((m,str(c),src) for src,_,hits,_ in validated for m,c in hits)
        full = any(v[3] for v in validated)
        evidence[d]={'S0_same_day':str(raw_line),'minute_sources':
                     [{'source':src,'bars':n,'full':complete,'break_count':len(h)}
                      for src,n,h,complete in validated], 'first_break':found[0] if found else None}
        if found and earliest_hit is None:
            earliest_hit=(d,*found[0])
        elif not full and not found:
            issues.add(d)
    if earliest_hit:
        d, m, c, src = earliest_hit
        return {'state':'invalid','evidence':evidence,'first_break':list(earliest_hit),
                'reason':f'{d[5:]} {m} 成交分钟收盘{c}低于当日结构线{evidence[d]["S0_same_day"]}'}
    if issues:
        return {'state':'pending','evidence':evidence,'reason':'分钟或停复牌资料待核 '+','.join(sorted(issues))}
    return {'state':'valid','evidence':evidence,
            'reason':'跨线日的已结束分钟收盘均守住结构线' if lows else '后续各有效日最低价均未跌破结构线'}


def tencent_rows(code):
    sources=((RAW,'tx_day_alt',T,''),(RAW,'tx_day',T,''),
             (WEDNESDAY/'raw','tx_day_alt',WEDNESDAY_T,'/12-02档案'),
             (WEDNESDAY/'raw','tx_day',WEDNESDAY_T,'/12-02档案'),
             (TUESDAY/'raw','tx_day_alt',TUESDAY_T,'/12-01档案'),
             (TUESDAY/'raw','tx_day',TUESDAY_T,'/12-01档案'),
             (MONDAY/'raw','tx_day_alt',MONDAY_T,'/11-30档案'),
             (MONDAY/'raw','tx_day',MONDAY_T,'/11-30档案'))
    for root, group, cut, suffix in sources:
        arr=read(root/group/(code+'.json'),{}).get('day') or []
        if not arr:
            continue
        out = {}
        for d,o,c,h,l,v,*_ in arr:
            if d in MARKET and d<=cut and float(v)>0:
                if d in out:
                    raise ValueError('Tencent duplicate bar '+code+' '+d)
                out[d]={'o':float(o),'h':float(h),'l':float(l),'c':float(c),'v':float(v)*100}
        return out,group+suffix
    return {},None


def independent(row, events):
    code,day=row['code'],row['D']
    raw,source=tencent_rows(code)
    exit_value={'independent_source':source,'match':False}
    if day not in raw or len([k for k in raw if k<day])<20:
        return {**exit_value,'reason':'独立日线有效窗口缺失'}
    df=pd.DataFrame.from_dict(raw,orient='index').sort_index()
    adj = df.copy()
    factor = 1.0
    for e,doc in sorted(events.items(), reverse=True):
        if e>day:
            continue
        j = df.index.searchsorted(e)
        if j==0:
            continue
        prior=float(df.iloc[j-1].c)
        split=float(doc.get('BONUS_IT_RATIO') or ((doc.get('BONUS_RATIO') or 0)+(doc.get('IT_RATIO') or 0)))
        cash=float(doc.get('PRETAX_BONUS_RMB') or 0)
        step=(prior-cash/10)/(1+split/10)/prior
        adj.loc[adj.index<e,list('ohlc')]=adj.loc[adj.index<e,list('ohlc')]*step
        adj.loc[adj.index<e,'v']*=1+split/10
        factor*=step
    day_i=MARKET.index(day)
    i=adj.index.get_loc(day)
    prev=MARKET[day_i-1]
    d20=MARKET[day_i-19:day_i+1]
    p20=MARKET[day_i-20:day_i]
    h5=float(adj.iloc[i-5:i]['h'].max())
    close=float(adj.loc[day,'c'])
    base=float(adj.iloc[i-20:i]['v'].median())
    vol=float(adj.loc[day,'v'])/base
    l20=close/float(adj.loc[adj.index.intersection(d20),'l'].min())-1
    l20_pre=float(adj.loc[prev,'c'])/float(adj.loc[adj.index.intersection(p20),'l'].min())-1 if prev in adj.index else None
    span=adj.iloc[i-20:i+1]
    prevc=span['c'].shift()
    ranges=pd.concat([span['h']-span['l'],(span['h']-prevc).abs(),(span['l']-prevc).abs()],axis=1).max(axis=1)
    atr=float(ranges.iloc[1:].mean())
    ref = amount(raw[prev]['c']) if prev in raw else amount(df.iloc[i-1].c)
    if day in events:
        doc=events[day]
        split=amount(doc.get('BONUS_IT_RATIO') or ((doc.get('BONUS_RATIO') or 0)+(doc.get('IT_RATIO') or 0)))
        cash=amount(doc.get('PRETAX_BONUS_RMB') or 0)
        ref=cent((ref-cash/10)/(1+split/10))
    upper=cent(ref*Decimal('1.1'))
    raw_close_match=isclose(raw[day]['c'],row['close_raw'],abs_tol=EPS)
    upper_match=(float(upper)==row.get('upper_raw'))
    # Main table is on T scale. Compare the within-day H5 ratio to avoid a
    # change in display scale when an ex-date lies between D and T.
    h5_main=row['h5_adjusted']/row['close_adjusted']
    cond={'raw_close_match':raw_close_match,'limit_match':upper_match,
          'vr20_threshold_match':vol>=3 and abs(vol-row['vr20'])<=0.005,
          'h5_match':close>h5 and isclose(h5/close,h5_main,abs_tol=.00001),
          'l20_match':isclose(l20,row['l20'],abs_tol=.00001),
          'atr_match':isclose(atr,row['ATR20_raw'],abs_tol=.00001)}
    direct=DATED_LIMITS.get(day,{}).get(code)
    if direct:
        cond['direct_D_limit_match']=(direct['stamp'][:10]==day and amount(direct['upper'])==upper
                                      and amount(direct['close'])==amount(raw[day]['c']))
    if l20_pre is not None and row.get('l20_pre') is not None:
        cond['l20_pre_match']=isclose(l20_pre,row['l20_pre'],abs_tol=.00001)
    return {**exit_value,'vr20':vol,'h5_on_D_scale':h5,'close_on_D_scale':close,
            'l20':l20,'l20_pre':l20_pre,'atr20_raw':atr,
            'raw_close':raw[day]['c'],'upper_from_rule':str(upper),
            'direct_D_upper':direct['upper'] if direct else None,
            'checks':cond,'match':all(cond.values())}


def peer_chain(code, end, count):
    tx,_=tencent_rows(code)
    em,_=scan.raw_history(code)
    main,_,_=scan.parse_raw(em)
    actions=scan.market_context()[5].get(code,{})
    values={}
    for d in MARKET[MARKET.index(end)-count:MARKET.index(end)+1]:
        cur=main.get(d)
        pday=MARKET[MARKET.index(d)-1]
        prev=main.get(pday)
        if not prev and cur:
            pdays=[day for day in main if day<d]
            if pdays:
                actual=max(pdays)
                _,listings,_,halts,_,_,_,_,_=scan.market_context()
                gaps=MARKET[MARKET.index(actual)+1:MARKET.index(d)]
                if gaps and all(x in halts[code] for x in gaps):
                    pday=actual
                    prev=main[actual]
        if not cur or not prev:
            continue
        adj_ref=cur.get('reference_raw') or prev['c']
        exact=scan.as_decimal(tx.get(d,{}).get('c'))
        prev_exact=scan.as_decimal(tx.get(pday,{}).get('c'))
        if d in actions:
            event=actions[d]
            ratio=scan.as_decimal(event.get('BONUS_IT_RATIO')) or Decimal(0)
            cash=scan.as_decimal(event.get('PRETAX_BONUS_RMB')) or Decimal(0)
            ex_cent=cent((prev['c']-cash/10)/(1+ratio/10))
            if adj_ref!=ex_cent:
                continue
        else:
            ex_cent=prev['c']
        up=cent(ex_cent*(Decimal('1.2') if code.startswith(('300','301','688','689')) else Decimal('1.1')))
        quote=scan.dated_quotes(code) if d==T else None
        values[d]={'close':float(cur['c']),'upper':float(up),'close_match_independent':
                   exact==cur['c'] and prev_exact==prev['c'],'sealed':cur['c']==up,
                   'reference_known':adj_ref==ex_cent and
                   (not quote or scan.as_decimal(quote.get('upper'))==up)}
    wanted=MARKET[MARKET.index(end)-count+1:MARKET.index(end)+1]
    return {'code':code,'evidence_day':end,'labelled_streak':count,
            'verified':len(wanted)==count and all(values.get(d,{}).get('sealed') and values[d]['reference_known'] and
                                               values[d]['close_match_independent'] for d in wanted),
            'prices':values}


def main():
    ctx=scan.market_context()
    actions=ctx[5]
    rows=read(OUT/'scan.json',[])
    pass_rows=[r for r in rows if r['core_status']=='PASS']
    codes={r['code'] for r in pass_rows}
    stocks={c:scan.parse_raw(scan.raw_history(c)[0])[0] for c in sorted(codes)}
    minute_inputs={c:get_minutes(c) for c in sorted(codes)}
    quality={}
    val={}
    indep={}
    for row in pass_rows:
        c,d=row['code'],row['D']
        key=c+'_'+d
        val[key]=validity(row,stocks[c],actions.get(c,{}),minute_inputs[c])
        if val[key]['state'] in ('new','valid') and row.get('l20') is not None and row['l20']<=.4:
            indep[key]=independent(row,actions.get(c,{}))
    save(OUT/'minute_review.json',val)
    save(OUT/'independent_checks.json',indep)
    for row in pass_rows:
        c,d=row['code'],row['D']
        key=c+'_'+d
        print(d,c,row['name'],f'{row["l20"]:.2%}' if row.get('l20') is not None else None,val[key]['state'],val[key]['reason'],
              ('Independent:'+str(indep[key]['match']) if key in indep else ''),flush=True)


if __name__=='__main__':
    main()
