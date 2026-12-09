"""Find peers across the frozen market window for manual issuer review."""
from collections import defaultdict
from decimal import Decimal
from acquire_s1 import OUT, T, read, save
from screen_s1 import (MARKET, T_IDX, ST_NAME, PREV_NAMES, as_decimal, dated_quotes,
        market_context, name_on, parse_raw, qcent, raw_history)

scope,listings,names,halts,resumes,actions,ameta,*_=market_context()
start=MARKET[T_IDX-9]
result=defaultdict(list)
for code,name in sorted(scope.items()):
    bars,_,_=parse_raw(raw_history(code)[0])
    prior=None
    run=0
    for d in MARKET[:T_IDX+1]:
        bar=bars.get(d)
        if not bar:
            run=0
            continue
        if d<start:
            prior=bar
            continue
        listing=listings.get(code)
        dname=PREV_NAMES.get(code,{}).get(d) or name_on(name,names[code],d)
        if (not prior or d in resumes[code] or d in halts[code] or ST_NAME.search(dname) or
                (listing in MARKET and 0<=MARKET.index(d)-MARKET.index(listing)<5)):
            run=0
            prior=bar
            continue
        ref=bar.get('reference_raw') or prior['c']
        upper=qcent(ref*Decimal('1.10'))
        quote=dated_quotes(code) if d==T else None
        if quote and (as_decimal(quote.get('upper'))!=upper or as_decimal(quote.get('close'))!=bar['c']):
            run=0
            prior=bar
            continue
        run=run+1 if bar['c']==upper else 0
        if run>=2:
            result[d].append({'code':code,'name':dname,'chain':run,'close':str(bar['c']),
                'source':'初选索引，入档前用同行独立数据逐日复核'})
        prior=bar
save(OUT/'all_mainboard_board_streaks.json',result)
for d in sorted(result):
    print(d,len(result[d]),' '.join(f"{r['code']} {r['name']}({r['chain']})" for r in result[d]))
