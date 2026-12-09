"""Validate the dates of the closing Sina quotes for the known roster and IPO deltas."""
from concurrent.futures import ThreadPoolExecutor
from datetime import datetime
import re

from acquire_s1 import CN, OUT, T, SINA_HEAD, decode, fetch, read, save, ticker


LINE=re.compile(r'var hq_str_((?:sh|sz|bj)\d{6})="([^\"]*)";')
OLD=OUT.parent.parent/'s1_20261202'


def rows(payload):
    result=[]
    for symbol,body in LINE.findall(payload):
        fields=body.split(',')
        if len(fields)<32 or fields[30]!=T or not '15:00:00'<=fields[31]<='23:59:59':
            continue
        name,op,previous,close,hi,lo,*_=fields
        result.append({'symbol':symbol,'code':symbol[2:],'name':name,'open':op,'settlement':previous,
                       'trade':close,'high':hi,'low':lo,'volume':fields[8],'amount':fields[9],
                       'date':fields[30],'ticktime':fields[31]})
    return result


def batch(job):
    n,items=job
    u='https://hq.sinajs.cn/list='+','.join(items)

    def clean(payload):
        raw=LINE.findall(decode(payload))
        matched={(r['symbol'],r['date']) for r in rows(decode(payload))}
        kept=[f'var hq_str_{symbol}="{body}";' for symbol,body in raw if (symbol,T) in matched]
        return '\n'.join(kept).encode('utf-8'),len(raw)-len(kept)

    answer=fetch(f'part_{n:03d}',u,format='text',group='sina_hq',headers=SINA_HEAD,clean=clean,attempts=2)
    return rows(decode(answer)) if answer else []


def main():
    previous=read(OLD/'out/sina_directory.json',{}).get('rows',[])
    symbols={x['symbol'] for x in previous if isinstance(x.get('symbol'),str) and re.fullmatch(r'(?:sh|sz|bj)\d{6}',x['symbol'])}
    symbols.update(ticker(x) for x in read(OUT/'universe_names.json',{}))
    for ipo in read(OUT/'ipo.json',{}).get('records',[]):
        if str(ipo.get('LISTING_DATE',''))[:10]==T:
            parts=ipo['SECUCODE'].lower().split('.')
            symbols.add(parts[1]+parts[0])
    symbols=sorted(symbols)
    work=list(enumerate(symbols[i:i+52] for i in range(0,len(symbols),52)))
    with ThreadPoolExecutor(12) as pool:
        values={r['symbol']:r for part in pool.map(batch,work) for r in part}
    save(OUT/'sina_dated_snapshot.json',{'date':T,'fetched':datetime.now(CN).isoformat(),
         'expected':len(symbols),'lacked':sorted(set(symbols)-values.keys()),'rows':list(values.values())})
    print('Dated Sina snapshots',len(values),'of',len(symbols),flush=True)


if __name__=='__main__':
    main()
