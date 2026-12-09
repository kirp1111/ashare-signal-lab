"""Official directories, effective-date corporate actions and trading-status records."""
from concurrent.futures import ThreadPoolExecutor
from datetime import date, timedelta
from io import BytesIO
import re
from urllib.parse import urlencode
from acquire_s1 import fetch, RAW, OUT, T, TAU, BEGIN, MB, sessions, save, read, decode

EM="https://datacenter-web.eastmoney.com/api/data/v1/get?"
EX_REPORT="RPT_SHAREBONUS_DET"
STOP="RPT_CUSTOM_SUSPEND_DATA_INTERFACE"
EX_COLS="SECUCODE,SECURITY_CODE,SECURITY_NAME_ABBR,EX_DIVIDEND_DATE,NOTICE_DATE,PRETAX_BONUS_RMB,BONUS_IT_RATIO,BONUS_RATIO,IT_RATIO,IMPL_PLAN_PROFILE,ASSIGN_PROGRESS"
LIST_COLS="SECUCODE,SECURITY_CODE,SECURITY_NAME,LISTING_DATE,TRADE_MARKET"
MARKET=sessions(BEGIN, str(date.fromisoformat(T)+timedelta(days=14)))
WINDOW=MARKET[MARKET.index(T)-4:MARKET.index(T)+1]


def em_page(report, columns, flt, sort, page, size, label):
    data={"reportName":report,"columns":columns,"filter":flt,"pageNumber":page,"pageSize":size,
          "sortColumns":sort,"sortTypes":",".join("1" for _ in sort.split(",")),"source":"WEB","client":"WEB"}
    def clean_halt(response):
        block = response.get("result")
        if not block:
            return response, 0
        rows = block["data"]
        keep = [r for r in rows if str(r.get("SUSPEND_START_DATE") or "")[:10]<=T]
        dropped = len(rows)-len(keep)
        block = {**block,"data":keep,"count":block["count"]-dropped,"rows_after_T_removed":dropped}
        return {**response,"result":block}, dropped
    return fetch(f"{label}_{page:02d}", EM+urlencode(data),group="reference", attempts=2,
                 clean=clean_halt if report==STOP else None)


def corporate_actions():
    flt=f"(EX_DIVIDEND_DATE>='{BEGIN}')(EX_DIVIDEND_DATE<='{T}')"
    def page(n):
        return em_page(EX_REPORT,EX_COLS,flt,"EX_DIVIDEND_DATE,SECURITY_CODE",n,500,"action_calendar")
    first=page(1)
    if not first or not first.get("result"):
        return {"complete":False,"events":[]}
    res=first["result"]
    with ThreadPoolExecutor(5) as pool:
        later=list(pool.map(page,range(2,int(res["pages"])+1)))
    rows=[x for p in [first,*later] if p and p.get("result") for x in p["result"]["data"]]
    main_rows=[r for r in rows if MB.fullmatch(r["SECURITY_CODE"])]
    unique={(r["SECURITY_CODE"],str(r["EX_DIVIDEND_DATE"])[:10]) for r in main_rows}
    all_publish_valid=all(str(x.get("EX_DIVIDEND_DATE",""))[:10]<=T and str(x.get("NOTICE_DATE",""))[:10]<=T for x in rows)
    return {"complete":len(rows)==res["count"] and len(main_rows)==len(unique) and all_publish_valid,
            "count":res["count"], "pages":res["pages"], "unique_event_keys":len(unique),
            "events":[x for x in rows if str(x["EX_DIVIDEND_DATE"])[:10]<=T and MB.fullmatch(x["SECURITY_CODE"])]}


def all_pauses():
    def one(day):
        response=em_page(STOP,"ALL",'(MARKET="全部")(DATETIME=' + chr(39) + day + chr(39) + ')',"SECURITY_CODE",1,500,"halts_"+day)
        result=(response or {}).get("result")
        if not result:
            return day,{"records":[],"complete":bool(response and response.get("success")),"note":(response or {}).get("message")}
        return day,{"records":result["data"],"complete":len(result["data"])==result["count"],
                    "count":result["count"]}
    start=MARKET[MARKET.index(T)-32]
    dates=[day for day in MARKET if start<=day<=T]
    with ThreadPoolExecutor(6) as pool:
        return dict(pool.map(one,dates))


def official_shenzhen(catalog,tab,extra=None):
    req={"SHOWTYPE":"xlsx","CATALOGID":catalog,"TABKEY":tab,**(extra or {})}
    label="szse_"+catalog+"_"+tab
    raw=fetch(label,"https://www.szse.cn/api/report/ShowReport?"+urlencode(req),group="reference",format="binary",
              headers={"Referer":"https://www.szse.cn/"},attempts=1)
    if not raw or not raw.startswith(b"PK"):
        return {"complete":False,"records":[]}
    import pandas as pd
    frame=pd.read_excel(BytesIO(raw),dtype=str)
    frame=frame.fillna("")
    cols=list(frame.columns)
    records=[{k:str(v).strip() for k,v in x.items()} for x in frame.to_dict("records")]
    return {"columns":cols,"records":records,"complete":bool(records)}


def official_shanghai():
    def page(n, variant):
        req={"STOCK_TYPE":"1","REG_PROVINCE":"","CSRC_CODE":"","STOCK_CODE":"","sqlId":"COMMON_SSE_CP_GPJCTPZ_GPLB_GP_L",
             "isPagination":"true","type":"inParams","pageHelp.cacheSize":1,
             "pageHelp.pageSize":100,"pageHelp.pageNo":n,"pageHelp.beginPage":n,"pageHelp.endPage":n}
        url=f"https://{variant}/sseQuery/commonQuery.do?"+urlencode(req)
        return fetch("sse_list_"+variant.replace(".","_")+f"_{n:02d}", url,group="reference",attempts=1,
                     headers={"Referer":"https://www.sse.com.cn/","Origin":"https://www.sse.com.cn"})
    for host in ("query.sse.com.cn","www.sse.com.cn"):
        obj=page(1,host)
        if not obj:
            continue
        meta=obj.get("pageHelp") or {}
        rows=obj.get("result") or meta.get("data") or []
        pages=meta.get("pageCount") or meta.get("pagecount") or meta.get("totalPages") or 1
        with ThreadPoolExecutor(5) as pool:
            for a in pool.map(lambda n:page(n,host), range(2,int(pages)+1)):
                if a:
                    rows.extend(a.get("result") or (a.get("pageHelp") or {}).get("data") or [])
        return {"complete":len(rows)==meta.get("total",meta.get("totalCount")) and len(rows)>0,
                "expected":meta.get("total",meta.get("totalCount")),"pages":pages,"records":rows}
    return {"complete":False,"records":[]}


def exact_em_probes():
    def batch():
        p={"pn":1,"pz":10,"fid":"f3","fs":"m:0+t:6,m:1+t:2","fields":"f12,f14,f2,f17,f18"}
        return fetch("akshare_em_snapshot","https://82.push2.eastmoney.com/api/qt/clist/get?"+urlencode(p),group="reference",attempts=1)
    def bars():
        p={"secid":"1.600000","fields1":"f1,f2,f3,f4,f5,f6","fields2":"f51,f52,f53,f54,f55,f56,f57,f58,f59,f60,f61",
           "klt":101,"fqt":0,"beg":BEGIN.replace("-",""),"end":T.replace("-","")}
        return fetch("akshare_em_kline","https://push2his.eastmoney.com/api/qt/stock/kline/get?"+urlencode(p),group="reference",attempts=1)
    return {"snapshot":bool(batch()),"daily":bool(bars())}


def main():
    def ipo():
        report=em_page("RPTA_APP_IPOAPPLY",LIST_COLS,f"(LISTING_DATE>='2026-10-01')(LISTING_DATE<='{T}')",
                       "LISTING_DATE",1,100,"short_ipo")
        data=(report or {}).get("result") or {}
        return {"complete":"count" in data and len(data.get("data",[]))==data["count"],"records":data.get("data",[])}
    jobs={"actions":corporate_actions,"stops":all_pauses,"sh_list":official_shanghai,
          "sz_list":lambda:official_shenzhen("1110","tab1",{"selectModule":"main"}),
          "sz_changes":lambda:official_shenzhen("SSGSGMXX","tab2"),
          "ipo":ipo,"em_probes":exact_em_probes}
    with ThreadPoolExecutor(8) as pool:
        futures={k:pool.submit(job) for k,job in jobs.items()}
        for k,f in futures.items():
            try:
                value=f.result()
            except (ValueError,OSError,AttributeError,KeyError,ImportError) as e:
                value={"complete":False,"error":str(e)}
            save(OUT/(k+".json"),value)
            print(k,value.get("complete"),len(value.get("events",value.get("records",[]))),value.get("count"),
                  value.get("error"),flush=True)

if __name__=="__main__":
    main()
