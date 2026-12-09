"""Retrieve current dated quote corroboration without using later business dates."""
from concurrent.futures import ThreadPoolExecutor
from datetime import datetime
from decimal import Decimal, InvalidOperation
import re

from acquire_s1 import CN, T, TAU, OUT, RAW, decode, fetch, read, save, ticker

LINE = re.compile(r'v_((?:sh|sz|bj)[0-9]{6})="([^"]*)";?')


def quote_objects(text):
    rows={}
    for symbol,body in LINE.findall(text):
        f=body.split('~')
        if len(f)<49 or len(f[30])!=14 or f[30][:8]!=T.replace('-',''):
            continue
        stamp=datetime.strptime(f[30],'%Y%m%d%H%M%S').replace(tzinfo=CN)
        if stamp.hour<15:
            continue
        try:
            volume=int(f[6])*100
            amount=int(f[35].rsplit('/',1)[-1])
        except (ValueError,IndexError):
            volume,amount=0,None
        rows[symbol]={
            'name':f[1], 'code':f[2], 'symbol':symbol,'open':f[5],'close':f[3],
            'high':f[33],'low':f[34],'prev_ref':f[4],'volume':volume,'amount':amount,
            'upper':f[47],'lower':f[48],'stamp':stamp.isoformat(),'snapshot_after_tau':stamp>TAU,
        }
    return rows


def batch(pair):
    number,symbols=pair
    url='https://qt.gtimg.cn/q='+','.join(symbols)
    # The raw text cache contains same-day observations only. The query may be
    # reused for a dated research run, so clip its unparsed text at download.
    def clean(data):
        text=decode(data)
        first=LINE.findall(text)
        accepted=[]
        for symbol,body in first:
            f=body.split('~')
            if len(f)>30 and f[30][:8]==T.replace('-',''):
                accepted.append(f'v_{symbol}="{body}";')
        return '\n'.join(accepted).encode('utf-8'),len(first)-len(accepted)
    v=fetch(f'quote_{number:03d}',url,format='text',clean=clean,group='quote_tencent',
            headers={'Referer':'https://gu.qq.com/'},attempts=2)
    return quote_objects(decode(v)) if v else {}


def main():
    universe=read(OUT/'universe_names.json',{})
    names=[ticker(c) for c in sorted(universe)]
    names+=['sh000001','sz399001','sz399006','sh000688']
    tasks=list(enumerate(names[i:i+55] for i in range(0,len(names),55)))
    rows={}
    with ThreadPoolExecutor(max_workers=15) as pool:
        for page in pool.map(batch,tasks):
            rows.update(page)
    save(OUT/'tencent_quotes.json',{r['code']:r for s,r in rows.items() if s not in ('sh000001','sz399001','sz399006','sh000688')})
    indices={k:rows[k] for k in ('sh000001','sz399001','sz399006','sh000688') if k in rows}
    save(OUT/'indexes_tencent.json',indices)
    print('valid dated quotes',len(rows)-len(indices),'of',len(universe),flush=True)
    print('indices',{k:(r['close'],r['stamp']) for k,r in indices.items()},flush=True)


if __name__=='__main__':
    main()
