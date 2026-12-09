"""Fetch the market directory, dated bars, official references, and sealed-board pools."""
from concurrent.futures import ThreadPoolExecutor
from datetime import datetime
from pathlib import Path
import argparse
import re
from urllib.parse import urlencode

from acquire_s1 import BEGIN, CN, DAY, MB, OUT, RAW, SINA_HEAD, T, TAU, SINALIST
from acquire_s1 import fetch, map_jobs, read, save, sina, ticker
from reference import MARKET, WINDOW

EM_LIST = 'https://push2.eastmoney.com/api/qt/clist/get?'
EM_DAILY = 'https://push2his.eastmoney.com/api/qt/stock/kline/get?'
EM_LIMIT = 'https://push2.eastmoney.com/api/qt/stock/get?'
EM_SEALED = 'https://push2ex.eastmoney.com/getTopicZTPool?'
EM_ACTION = 'https://datacenter-web.eastmoney.com/api/data/v1/get?'
PROBE = 'https://quote.eastmoney.com/'
SH_INDEX, SZ_INDEX = '1.000001', '0.399001'
HEAD = {'Referer':PROBE}


def as_url(base, params):
    return base + urlencode(params, safe=':,+~')


def clipped_list(obj):
    b = obj.get('data') or {}
    rows = b.get('diff') or []
    if isinstance(rows, dict):
        rows = list(rows.values())
    if not isinstance(rows, list):
        raise ValueError('Invalid snapshot list')
    kept = [row for row in rows if str(row.get('f297') or DAY).replace('-', '') <= DAY]
    for row in kept:
        try:
            dt = datetime.fromtimestamp(int(row.get('f124')), CN)
        except (ValueError, TypeError, OverflowError):
            continue
        row['audit_stamp_state'] = ('future_date' if dt.date().isoformat() > T else
                                    'T_snapshot_after_tau' if dt > TAU else 'at_or_before_tau')
    return {'total':b.get('total'),'rows':[r for r in kept if r.get('audit_stamp_state') != 'future_date']}, len(rows)-sum(r.get('audit_stamp_state') != 'future_date' for r in kept)


def em_list(market_filter, label):
    def page(n):
        p = {'pn':n,'pz':100,'po':0,'np':1,'fltt':2,'fid':'f12','fs':market_filter,
             'fields':'f2,f3,f5,f6,f12,f13,f14,f15,f16,f17,f18,f124,f152,f297'}
        return fetch(f'{label}_{n:03d}',as_url(EM_LIST,p),group='em_list',headers=HEAD,clean=clipped_list)
    first = page(1)
    if not first or not first['rows'] or not first['total']:
        return {'complete':False,'rows':[]}
    width = len(first['rows'])
    with ThreadPoolExecutor(max_workers=12) as pool:
        pages = list(pool.map(page, range(2,(int(first['total'])+width-1)//width+1)))
    rows = [r for p in [first,*pages] if p for r in p['rows']]
    keys = [(str(r.get('f13')),r.get('f12')) for r in rows]
    return {'complete':len(set(keys))==len(keys)==int(first['total']),
            'total':first['total'],'rows':rows,'duplicate_keys':len(keys)-len(set(keys))}


def sina_directory():
    count = fetch('count',SINALIST+'getHQNodeStockCount?node=hs_a',group='sina_list',headers=SINA_HEAD)
    count = int(count or 0)
    def page(n):
        q = {'page':n,'num':80,'sort':'symbol','asc':1,'node':'hs_a','symbol':'','_s_r_a':'init'}
        return fetch(f'page_{n:03d}',as_url(SINALIST+'getHQNodeData?',q),group='sina_list',headers=SINA_HEAD)
    with ThreadPoolExecutor(max_workers=12) as pool:
        pages = list(pool.map(page, range(1,(count+79)//80+1)))
    rows = [r for p in pages if isinstance(p,list) for r in p]
    keys = [r['symbol'] for r in rows]
    return {'complete':bool(count) and count==len(set(keys))==len(keys),'total':count,
            'rows':rows,'duplicate_keys':len(keys)-len(set(keys))}


def clean_east_bars(obj, secid):
    b = (obj or {}).get('data') or {}
    items = b.get('klines') or []
    if str(b.get('code')) != secid.split('.')[1] or not items:
        raise ValueError('No matching dated Eastmoney bars')
    kept = [line for line in items if isinstance(line,str) and re.fullmatch(r'\d{4}-\d{2}-\d{2}',line[:10])
            and BEGIN <= line[:10] <= T]
    if not kept:
        raise ValueError('No Eastmoney bar dates in requested window')
    return {'code':str(b['code']),'name':b.get('name'),'market':b.get('market'),
            'preKPrice':b.get('preKPrice'),'klines':kept},len(items)-len(kept)


def bars(code, adjusted=False, secid=None, start=BEGIN):
    sec = secid or ('1.' if code.startswith('6') else '0.') + code
    q = {'secid':sec,'klt':101,'fqt':int(adjusted),'beg':start.replace('-',''),'end':DAY,
         'fields1':'f1,f2,f3,f4,f5,f6','fields2':'f51,f52,f53,f54,f55,f56,f57,f58,f59,f60,f61'}
    return fetch(code,as_url(EM_DAILY,q),headers=HEAD,group=('em_qfq' if adjusted else 'em_daily'),
                 clean=lambda x:clean_east_bars(x,sec),attempts=2)


def quote(code):
    secid = ('1.' if code.startswith('6') else '0.') + code
    q = {'secid':secid,'fltt':2,'fields':'f43,f44,f45,f46,f47,f48,f51,f52,f57,f58,f60,f86,f292'}
    def clean(obj):
        b = (obj or {}).get('data') or {}
        if b.get('f57') != code:
            raise ValueError('No matching quote')
        stamp = datetime.fromtimestamp(int(b['f86']), CN)
        if stamp.date().isoformat() != T or stamp.hour < 15:
            raise ValueError('Quote lacks a T post-close timestamp')
        return {**b,'audit_beijing':stamp.isoformat(),'snapshot_after_tau':stamp>TAU},0
    return fetch(code,as_url(EM_LIMIT,q),headers=HEAD,group='em_limit',clean=clean,attempts=2)


def sealed(day):
    key = day.replace('-','')
    q = {'ut':'7eea3edcaed734bea9cbfc24409ed989','dpt':'wz.ztzt','Pageindex':0,
         'pagesize':1000,'sort':'fbt:asc','date':key}
    def clean(obj):
        p = obj.get('data') or {}
        if str(p.get('qdate'))!=key or 'pool' not in p:
            raise ValueError('No date-bound sealed pool')
        return p, 0
    return fetch('sealed_'+key,as_url(EM_SEALED,q),group='hotspot',clean=clean,headers=HEAD)


def directory():
    jobs = {
        'east_main': lambda:em_list('m:0+t:6,m:1+t:2','main'),
        'east_other': lambda:em_list('m:0+t:80,m:1+t:23,m:0+t:81+s:2048','other'),
        'sina_directory':sina_directory,
        'sse_index': lambda:bars('index_sse',secid=SH_INDEX),
        'szse_index': lambda:bars('index_szse',secid=SZ_INDEX),
        'calendar_sh': lambda:fetch('sse_calendar','https://www.sse.com.cn/disclosure/dealinstruc/closed/c/c_20251222_10802510.shtml',group='exchange',format='text'),
        'calendar_sz': lambda:fetch('szse_calendar','https://www.szse.cn/disclosure/notice/general/t20251222_618087.html',group='exchange',format='text'),
        'rules_sh': lambda:fetch('sse_trade_rules','https://www.sse.com.cn/lawandrules/sselawsrules2025/stocks/exchange/c/c_20260424_10816482.shtml',group='exchange',format='text'),
        'rules_sz': lambda:fetch('szse_trade_rules','https://www.szse.cn/lawrules/rule/trade/current/t20260424_620190.html',group='exchange',format='text'),
    }
    jobs.update({f'seal_{d}':lambda day=d:sealed(day) for d in MARKET[MARKET.index(T)-9:MARKET.index(T)+1]})
    with ThreadPoolExecutor(max_workers=16) as pool:
        futures = {name:pool.submit(fn) for name,fn in jobs.items()}
        for name,future in futures.items():
            try:
                value = future.result()
            except (ValueError,OSError,KeyError,TypeError) as exc:
                print(name,'error',str(exc),flush=True)
                continue
            if isinstance(value,dict):
                save(OUT/(name+'.json'),value)
                print(name,{k:v for k,v in value.items() if not isinstance(v,(dict,list))},len(value.get('rows',value.get('pool',value.get('klines',[])))),flush=True)
            else:
                print(name,len(value or b''),flush=True)


def main_universe():
    east = read(OUT/'east_main.json',{}).get('rows',[])
    sina_rows = read(OUT/'sina_directory.json',{}).get('rows',[])
    names = {r['f12']:r['f14'] for r in east if MB.fullmatch(str(r.get('f12')))
             and isinstance(r.get('f5'), (int,float)) and r['f5']>0}
    names.update({r['code']:r['name'] for r in sina_rows if MB.fullmatch(str(r.get('code')))})
    for r in read(OUT/'sz_list.json',{}).get('records',[]):
        if r.get('板块')=='主板' and MB.fullmatch(r.get('A股代码','')):
            names[r['A股代码']] = r['A股简称']
    for r in read(OUT/'sh_list.json',{}).get('records',[]):
        if str(r.get("DELIST_DATE") or "").replace("-","") not in ("","0") and str(r["DELIST_DATE"]).replace("-","")<WINDOW[0].replace("-",""):
            continue
        c = str(r.get('A_STOCK_CODE') or r.get('SECURITY_CODE_A') or r.get('COMPANY_CODE',''))
        if MB.fullmatch(c):
            names[c] = r.get('SECURITY_ABBR_A') or r.get('SECURITY_ABBR') or r.get('COMPANY_ABBR') or names.get(c,c)
    return names


def market_history(workers):
    universe = main_universe()
    save(OUT/'universe_names.json',universe)
    print('Universe input',len(universe),flush=True)
    def run(code):
        value = bars(code)
        if value:
            return [len(value['klines']),value['klines'][-1][:10],'eastmoney']
        alt = sina(code,'sina',attempts=2)
        if alt:
            return [len(alt),alt[-1]['day'],'sina']
        return [0,None,None]
    results = map_jobs(sorted(universe),run,workers,'daily')
    save(OUT/'market_history.json',results)
    print('histories',sum(isinstance(row,list) and row[0]>0 for row in results.values()),'/',len(results),flush=True)


if __name__ == '__main__':
    parser = argparse.ArgumentParser()
    parser.add_argument('stage',choices=('directory','history'))
    parser.add_argument('--workers',type=int,default=30)
    args = parser.parse_args()
    if args.stage=='directory':
        directory()
    else:
        market_history(args.workers)
