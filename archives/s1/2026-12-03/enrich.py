"""Additional point-in-time evidence for possible S1 matches and old-signal validity."""
from concurrent.futures import ThreadPoolExecutor
from datetime import date, datetime, timedelta
from urllib.parse import urlencode
import json
import re
import sys
from acquire_s1 import (BEGIN, DAY, OUT, RAW, SINA_HEAD, T, TAU, decode, fetch, map_jobs,
                        read, save, tencent, ticker)
from reference import WINDOW, MARKET


def factor(code):
    return fetch(code,f"https://finance.sina.com.cn/realstock/company/{ticker(code)}/qfq.js",
                 format="jsonp",group="factors",headers=SINA_HEAD,attempts=1,
                 clean=lambda obj:({x["d"]:x["f"] for x in obj["data"] if x["d"]<=T},
                                   sum(x["d"]>T for x in obj["data"])))


def clean_minutes(obj):
    items=obj if isinstance(obj,list) else (obj.get("result") or {}).get("data")
    if not isinstance(items,list) or not items:
        raise ValueError("No minute rows")
    kept=[]
    for x in items:
        when=str(x.get("day") or "")
        if len(when)>=16 and WINDOW[0]<=when[:10]<=T and when[11:16]<="15:00":
            kept.append(x)
    if not kept:
        raise ValueError("No accepted minute rows")
    return kept,len(items)-len(kept)


def minute(code,secondary=False):
    base="https://vip.stock.finance.sina.com.cn/quotes_service/api/json_v2.php/CN_MarketDataService.getKLineData?" if secondary else "https://quotes.sina.cn/cn/api/jsonp_v2.php/var%20_x=/CN_MarketDataService.getKLineData?"
    query=urlencode({"symbol":ticker(code),"scale":1,"ma":"no","datalen":1200})
    return fetch(code,base+query,format="json" if secondary else "jsonp",group="minute_sina_alt" if secondary else "minute_sina",
                 headers=SINA_HEAD,clean=clean_minutes,attempts=1)


def clean_sohu(obj):
    if not isinstance(obj,list):
        raise ValueError("Invalid Sohu daily data")
    kept=0
    for o in obj:
        old=o.get("hq") or []
        new=[x for x in old if len(x)>=9 and x[0]<=T]
        kept+=len(old)-len(new)
        o["hq"]=new
        # Sohu's optional status summary can encompass its full response, so skip it if adjusted.
        if new!=old:
            o.pop("stat",None)
    if not any((o.get("hq") for o in obj)):
        raise ValueError("No Sohu daily data")
    return obj,kept


def sohu(code,short=True):
    since="20260901" if short else BEGIN.replace("-","")
    query=urlencode({"code":"cn_"+code,"start":since,"end":DAY,"stat":1,"order":"D","period":"d","rt":"json"})
    return fetch(code,"https://q.stock.sohu.com/hisHq?"+query,group="sohu_short" if short else "sohu",
                 headers={"Referer":f"https://q.stock.sohu.com/cn/{code}/lshq.shtml"},clean=clean_sohu,attempts=1)


def archives():
    endpoints={
        "cls":"https://www.cls.cn/detail/2545297",
        "kanpanba":"https://www.kanpanba.com/limit/"+T,
        "zhishi":"https://zhishi.ltd/replay?"+urlencode({"date":T,"tab":"limitup"}),
    }
    jobs={}
    for day in WINDOW:
        short=day.replace("-","")
        jobs["replay_"+short]={"url":f"https://www.dabanke.com/index-{short}.html","format":"text"}
        qry={"ut":"7eea3edcaed734bea9cbfc24409ed989","dpt":"wz.ztzt","Pageindex":0,"pagesize":1000,
             "sort":"fbt:asc","date":short}
        jobs["sealed_"+short]={"url":"https://push2ex.eastmoney.com/getTopicZTPool?"+urlencode(qry)}
    jobs.update({k:{"url":v,"format":"text"} for k,v in endpoints.items()})
    with ThreadPoolExecutor(8) as executor:
        fs={k:executor.submit(fetch,k,group="hotspot",attempts=2,**q) for k,q in jobs.items()}
        for k,f in fs.items():
            data=f.result()
            if isinstance(data,dict):
                b=data.get("data") or {}
                print(k,b.get("qdate"),b.get("tc"),len(b.get("pool",[])),flush=True)
            else:
                print(k, len(data or b""),flush=True)


def shortlist(filename):
    rows=read(OUT/filename,[])
    return [r for r in rows
            if r["core_status"]=="PASS" or (
               r["core_status"]=="PENDING" and (r.get("vr20") or 0)>=3 and
               (r.get("open_raw") or 0)<(r.get("close_raw") or 0) and
               (r.get("upper_raw") is None or r["close_raw"]<r["upper_raw"]) and
               (r.get("h5_adjusted") is None or (r.get("close_adjusted") or 0)>r["h5_adjusted"]))]


def acquire(filename,quality="possible",workers=12):
    candidates=shortlist(filename)
    jobs=set()
    for row in candidates:
        code=row["code"]
        jobs.add(("factor",code))
        if row.get("min_low_cross_dates"):
            jobs.add(("minute",code))
        if row["core_status"]=="PASS" and row.get("l20") is not None and row["l20"]<=.4:
            jobs|={("tx_day",code),("tx_qfq",code),("sohu",code)}
    def get(job):
        kind,code=job
        if kind=="factor":
            answer=factor(code)
        elif kind=="minute":
            answer=minute(code) or minute(code,True)
        elif kind=="tx_day":
            answer=tencent(code,"",True) or tencent(code,"")
        elif kind=="tx_qfq":
            answer=tencent(code,"qfq",True) or tencent(code,"qfq")
        else:
            answer=sohu(code)
        return [kind,code,bool(answer),len(answer or [])]
    work=sorted(jobs)
    results=map_jobs(work,get,workers,"supplement")
    save(OUT/(quality+"_evidence_jobs.json"),list(results.values()))
    print("rows",len(candidates),"unique",len({r['code'] for r in candidates}),"jobs",len(work),
          "valid objects",sum(isinstance(x,list) and x[2] for x in results.values()),flush=True)

if __name__=="__main__":
    if len(sys.argv)==1 or sys.argv[1]=="archives":
        archives()
    else:
        acquire(sys.argv[1], sys.argv[2] if len(sys.argv)>2 else "possible")
