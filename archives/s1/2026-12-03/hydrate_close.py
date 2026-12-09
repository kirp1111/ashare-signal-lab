"""Reconcile today's roster, dated indices and source archives before the core scan."""
from concurrent.futures import ThreadPoolExecutor
from csv import DictReader
from collections import defaultdict
from datetime import datetime
import importlib.util
import os
from shutil import copy2
from urllib.parse import urlencode

from acquire_s1 import CN, OUT, RAW, T, TAU, SINA_HEAD, clean_sina, fetch, read, save
from market import main_universe
from reference import MARKET, WINDOW, EX_COLS, EX_REPORT, em_page

PREV=OUT.parent.parent/'s1_20261202'
FRIDAY=OUT.parent.parent/'s1_20261127'


def index(item):
    name,symbol=item
    url='https://quotes.sina.cn/cn/api/jsonp_v2.php/var%20_x=/CN_MarketDataService.getKLineData?'+urlencode(
        {'symbol':symbol,'scale':240,'ma':'no','datalen':155})
    rows=fetch(name,url,format='jsonp',group='index_sina',headers=SINA_HEAD,clean=clean_sina,attempts=3)
    if rows:
        save(OUT/(name+'.json'),rows)
        print(name,len(rows),'last date / close',rows[-1]['day'],rows[-1]['close'],flush=True)


def known_future_actions():
    last=MARKET[MARKET.index(T)+5]
    where=f"(EX_DIVIDEND_DATE>'{T}')(EX_DIVIDEND_DATE<='{last}')(NOTICE_DATE<'{T}')"
    a=em_page(EX_REPORT,EX_COLS,where,'EX_DIVIDEND_DATE,SECURITY_CODE',1,500,'scheduled_known') or {}
    d=a.get('result') or {}
    rows=[r for r in d.get('data',[]) if T<str(r.get('EX_DIVIDEND_DATE',''))[:10]<=last and str(r.get('NOTICE_DATE',''))[:10]<T]
    save(OUT/'known_actions_ahead.json',{r['SECURITY_CODE']:r for r in rows})
    save(OUT/'known_actions_ahead_scope.json',{'present':bool(d),'complete':d.get('count')==len(rows),
         'count':len(rows),'last_ex_date_inclusive':last,'same_day_requires_actual_publication_timestamp':True})


def history():
    prior=defaultdict(dict)
    earlier=OUT.parent.parent/'s1_delivery_20261202'/'S1_20261202_scan.csv'
    with earlier.open(encoding='utf-8-sig',newline='') as f:
        for r in DictReader(f):
            if r['D'] in WINDOW and r['name_on_D']:
                prior[r['code']][r['D']]=r['name_on_D']
    save(OUT/'prior_day_names.json',prior)
    paths=[*PREV.joinpath('out').glob('seal_*.json'),*FRIDAY.joinpath('out').glob('seal_*.json')]
    for x in paths:
        if not OUT.joinpath(x.name).is_file():
            copy2(x,OUT/x.name)
    for x in (PREV/'raw/cn_directory').glob('*'):
        (RAW/'cn_directory').mkdir(exist_ok=True)
        copy2(x,RAW/'cn_directory'/x.name)
    opts={'tushare_token_available':any(bool(os.getenv(k)) for k in ('TUSHARE_TOKEN','TS_TOKEN','TUSHARE_API_TOKEN')),
          'akshare_installed':bool(importlib.util.find_spec('akshare'))}
    save(OUT/'source_access.json',opts)


def issuer_roster():
    fresh=read(OUT/'sh_list.json',{})
    if not fresh.get('complete'):
        old=read(PREV/'out/sh_list.json',{})
        key=lambda r:str(r.get('A_STOCK_CODE') or r.get('SECURITY_CODE_A') or r.get('COMPANY_CODE',''))
        by={key(r):r for r in old['records'] if key(r)}
        new={key(r):r for r in fresh.get('records',[]) if key(r)}
        by.update(new)
        save(OUT/'sh_current_attempt.json',fresh)
        targets=fresh.get('expected',old.get('expected'))
        save(OUT/'sh_list.json',{**fresh,'expected':targets,'complete':len(by)==targets,'records':list(by.values()),
             'fresh_codes':len(new),'prior_retained':len(by.keys()-new.keys()),'prior_date':'2026-12-02'})
    names=main_universe()
    old=read(PREV/'out/universe_names.json',{})
    save(OUT/'universe_names.json',names)
    print('Roster input',len(names),'added',sorted(names.keys()-old.keys()),'removed',sorted(old.keys()-names.keys()),flush=True)
    cats=read(OUT/'sina_directory.json',{})
    qq=read(OUT/'tencent_quotes.json',{})
    print('Sina total / completeness',cats.get('total'),cats.get('complete'),
          'Tencent main codes',len(qq),'new roster codes without Tencent',sorted(names.keys()-qq.keys()),flush=True)


if __name__=='__main__':
    import sys
    if 'roster' in sys.argv:
        issuer_roster()
    else:
        with ThreadPoolExecutor(5) as pool:
            jobs=[pool.submit(index,x) for x in (('sse_index_sina','sh000001'),('szse_index_sina','sz399001'))]
            jobs.extend(pool.submit(job) for job in (history,known_future_actions))
            for job in jobs:
                job.result()
