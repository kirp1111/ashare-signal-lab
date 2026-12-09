"""Fetch issuer disclosure indexes, freeze actual publication time, save PDF originals."""
from concurrent.futures import ThreadPoolExecutor
from datetime import date, datetime, time, timedelta
from hashlib import sha256
import json
from pathlib import Path
import re
from subprocess import run
from shutil import copy2
import sys
from urllib.parse import urlencode, urljoin
from acquire_s1 import CN, RAW, OUT, T, TAU, fetch, save, read
from reference import MARKET
from enrich import shortlist

VENDOR="https://np-anotice-stock.eastmoney.com/api/security/ann?"
CNINFO="https://www.cninfo.com.cn/new/hisAnnouncement/query"
STATIC="https://static.cninfo.com.cn/"
BEGIN="2026-04-20"
TOMORROW=str(date.fromisoformat(T)+timedelta(days=1))
NEAR=MARKET[MARKET.index(T)-19]
RISK_TITLE=re.compile(r"减持|解禁|限售.*(?:流通|上市)|股份.*质押|立案|处罚|调查|问询|监管|风险警示|停复牌|停牌|复牌|退市|业绩.*(?:变动|预告|修正)|异常波动|重大诉讼|冻结|控制权|破产|重整|权益分派实施|回购股份")
REGULAR=re.compile(r"(?:2026年)?(?:第三季度|三季度|半年度|第一季度|一季度)报告[》”\s]*$|2025年年度报告[》”\s]*$")
CLS_KEY = re.compile(r"[\s:：·“”\"《》、,，;；\[\]（）()\-–]")
QUALIFIED_CLOCK = re.compile(r"^20\d{2}-\d\d-\d\d[ T]\d\d:\d\d:\d\d")


def stamp(value):
    point=str(value or "")
    if not QUALIFIED_CLOCK.match(point):
        return None
    clock_end=point[19:].lstrip(':.')
    fractional=re.match(r'\d{1,6}',clock_end)
    dt=datetime.fromisoformat(point[:19]+('.'+fractional.group(0) if fractional else ''))
    return dt.replace(tzinfo=CN) if dt.time()!=time() else None


def norm(title):
    # compare the issuer publication title, not news article commentary
    title=re.sub(r"<[^>]+>","",title or "")
    prefix=re.match(r"^[^:：]{1,15}[:：]", title)
    if prefix and not title[0].isdigit():
        title=title[prefix.end():]
    return CLS_KEY.sub("",title)


def key_only(title, nominal):
    return sha256((norm(title)+'\n'+str(nominal)).encode()).hexdigest()


def clean_vendor(obj):
    data=(obj or {}).get("data") or {}
    original=data.get("list") or []
    if not isinstance(original,list):
        raise ValueError("No announcement index array")
    exact=[]
    nominals=[]
    excluded=[]
    for row in original:
        raw_display=str(row.get("display_time") or "")
        nominal=str(row.get("notice_date") or "")[:10]
        when=stamp(raw_display)
        if when and when<=TAU:
            exact.append({k:v for k,v in row.items() if k in ("art_code","title","notice_date","display_time","codes","columns","attach_url")})
        elif when and when>TAU and nominal in (T,TOMORROW):
            excluded.append(key_only(row.get('title',''),nominal))
        elif not when and nominal<T and nominal!= "":
            nominals.append({k:v for k,v in row.items() if k in ("art_code","title","notice_date","display_time","codes","columns","attach_url")})
    cleaned={"total_hits":data.get("total_hits"),"total_response_rows":len(original),
             "visible_with_clock":exact,"date_only_prior":nominals,
             "excluded_title_keys":excluded,
             "http_payload_status":obj.get("success",obj.get("error"))}
    return cleaned,len(original)-len(exact)-len(nominals)


def vendor(code,*,cutoff_recheck=False):
    results=[]; nominal=[]; excluded=[]; count=0; total=None; last=0
    for page in range(1,11):
        qs={"sr":-1,"page_size":100,"page_index":page,"ann_type":"A","stock_list":code,
            "begin_time":T if cutoff_recheck else BEGIN,"end_time":TOMORROW}
        label=code+f"_{page}"+('_cutoff_punctuation' if cutoff_recheck else '')
        response=fetch(label,VENDOR+urlencode(qs),clean=clean_vendor,group="ann_vendor",attempts=2)
        if not response or response.get("total_hits") is None:
            break
        total=response["total_hits"]
        last=response["total_response_rows"]
        count+=last
        results.extend(r for r in response["visible_with_clock"] if any(c.get("stock_code")==code for c in r.get("codes",[])))
        nominal.extend(r for r in response["date_only_prior"] if any(c.get("stock_code")==code for c in r.get("codes",[])))
        excluded.extend(response.get('excluded_title_keys',[]))
        if not last or count>=total:
            break
    return {"complete":total is not None and count==total,"total":total,"count":count,"timestamped":results,
            "prior_date_only":nominal,'excluded_title_keys':list(dict.fromkeys(excluded))}


def cninfo(code,name,vi,alternate=False,coverage_start=BEGIN,org_override=None,cutoff_recheck=False):
    market="sh" if code.startswith("6") else "sz"
    issuer_id=next((a.get("inner_code") for r in vi["timestamped"]+vi["prior_date_only"] for a in r.get("codes",[])
                    if a.get("stock_code")==code and a.get("inner_code")), None)
    directory=read(RAW/("cn_directory/cninfo_sz_directory.json" if market=="sz" else "cn_directory/cninfo_sh_directory.json"),{}).get("stockList",[])
    issuer_id=next((r["orgId"] for r in directory if r.get("code")==code and r.get("orgId")),issuer_id)
    issuer_id=org_override or issuer_id
    reference={}
    for entry in vi["timestamped"]:
        reference.setdefault(norm(entry["title"]),[]).append(entry)
    excluded=set(vi.get('excluded_title_keys',[]))
    selector={"searchkey":name,"stock":""} if alternate or not issuer_id else {"searchkey":"","stock":code+","+issuer_id}
    output=[]; checked=0; total=None; uncertain=0
    def clean_ci(obj):
        a=obj.get("announcements") or []
        kept=[]
        unknown=0
        resolved_cutoff=0
        for r in a:
            if r.get("secCode")!=code:
                continue
            title=r.get("announcementTitle","")
            raw_time=r.get("announcementTime")
            ann_time=datetime.fromtimestamp(raw_time/1000,CN) if isinstance(raw_time,(int,float)) and raw_time else None
            nominal_from_url=re.search(r"/(20\d\d-\d\d-\d\d)/","/"+str(r.get("adjunctUrl","")))
            nominal=nominal_from_url.group(1) if nominal_from_url else ann_time.date().isoformat() if ann_time else None
            candidates=reference.get(norm(title),[])
            v=next((r for r in candidates if str(r.get("notice_date") or "")[:10]==nominal),None)
            if not v and nominal:
                nr=date.fromisoformat(nominal)
                v=next((r for r in candidates if str(stamp(r["display_time"]).date()) in
                        (nominal,str(nr-timedelta(days=1)))),None)
            when=stamp(v["display_time"]) if v else None
            if when and when<=TAU:
                label=when.isoformat()
            elif key_only(title,nominal) in excluded:
                resolved_cutoff+=1
                continue
            elif nominal and nominal<T:
                label=nominal+"（官方日期）"
            elif ann_time and ann_time.date().isoformat()==T and ann_time.time()!=time() and ann_time<=TAU:
                label=ann_time.isoformat()
            else:
                unknown+=1
                continue
            row={k:r[k] for k in ("secCode","secName","announcementId","announcementTitle","adjunctUrl",
                                   "announcementTime","orgId") if k in r}
            row.update(published=label,publish_day=label[:10],vendor_art=v.get("art_code") if v else None,
                       official_nominal_date=nominal)
            kept.append(row)
        return {"rows":kept,"scope_of_search_total":obj.get("totalAnnouncement"),
                "scope_of_search_found":len(a),"has_more":obj.get("hasMore",False),
                "matched_excluded_by_time":resolved_cutoff,
                "same_code_publication_time_unresolved":unknown},len(a)-len(kept)
    for page in range(1,10):
        val={"pageNum":page,"pageSize":50,"column":market+"se","tabName":"fulltext","plate":market+"mb",
             "category":"","seDate":coverage_start+"~"+TOMORROW,"sortName":"time","sortType":"desc","isHLtitle":"false",**selector}
        res=fetch(code+("_name" if alternate else "_exact")+f"_verified_{page}"+("_near" if coverage_start!=BEGIN else "")+("_canonical" if org_override else "")+('_cutoff_punctuation' if cutoff_recheck else ''),CNINFO,
                  method_data=urlencode(val).encode(),headers={"Referer":"https://www.cninfo.com.cn/","Content-Type":"application/x-www-form-urlencoded; charset=UTF-8"},
                  clean=clean_ci,group="ann_cninfo",attempts=2)
        if not res or res.get("scope_of_search_total") is None:
            break
        total=res["scope_of_search_total"]
        checked+=res["scope_of_search_found"]
        output.extend(res["rows"])
        uncertain+=res["same_code_publication_time_unresolved"]
        if not res["has_more"] or checked>=total or not res["scope_of_search_found"]:
            break
    return {"total_reported":total,"records_examined":checked,"same_code_visible":output,
            "complete":total is not None and checked==total,
            "same_code_publication_time_unresolved":uncertain,"exact_identifier":issuer_id if not alternate else None}


def clean_unlock(obj):
    body=(obj or {}).get("result")
    if not body:
        return obj,0
    kept=[]
    for row in body.get("data",[]):
        # T and prior dates can be retained. Future schedules need an issuer PDF
        # inside the permitted publication window before they influence a plan.
        if str(row.get("FREE_DATE") or "")[:10]<=T or (
                str(row.get("EUTIME") or "")[:10] and str(row.get("EUTIME") or "")[:10]<T):
            kept.append(row)
    data={**body,"data":kept,"pre_cut_returned_count":len(body.get("data",[]))}
    return {**obj,"result":data},body.get("pre_cut_returned_count",len(body.get("data",[])))-len(kept)


def unlock(code):
    col="SECUCODE,SECURITY_CODE,FREE_DATE,EUTIME,FREE_SHARES_TYPE,ABLE_FREE_SHARES,NON_FREE_SHARES,FREE_RATIO,TOTAL_SHARES"
    params={"reportName":"RPT_LIFT_STAGE","columns":col,"pageSize":500,"pageNumber":1,"filter":f'(SECURITY_CODE="{code}")',
            "sortColumns":"FREE_DATE","sortTypes":-1,"source":"WEB","client":"WEB"}
    # Future dates are potential schedules, which are used only after their publication
    # is matched to an issuer disclosure available by TAU.
    obj=fetch(code,"https://datacenter-web.eastmoney.com/api/data/v1/get?"+urlencode(params),group="ann_unlock",attempts=1,
              clean=clean_unlock)
    if not obj or not obj.get("result"):
        params["columns"]="SECUCODE,SECURITY_CODE,FREE_DATE,EUTIME,FREE_SHARES_TYPE,ABLE_FREE_SHARES"
        obj=fetch(code+"_fallback","https://datacenter-web.eastmoney.com/api/data/v1/get?"+urlencode(params),group="ann_unlock",attempts=1,clean=clean_unlock)
    d=(obj or {}).get("result") or {}
    return {"complete":d.get("count")==d.get("pre_cut_returned_count",len(d.get("data",[]))) or bool(obj and obj.get("success") and not d),
            "count":d.get("count"),"retained_schedules":[r for r in d.get("data",[]) if T<=str(r.get("FREE_DATE",""))[:10]<=str(date.fromisoformat(T)+timedelta(days=90))]}


def ann_pdf(code,event_id,url):
    folder=RAW/"ann_pdf"
    folder.mkdir(exist_ok=True)
    label=code+"_"+event_id
    for archive in ('s1_20261202','s1_20261201','s1_20261130','s1_20261127'):
        old=RAW.parent.parent/archive/'raw/ann_pdf'
        old_pdf=old/(label+".pdf")
        old_meta=read(old/(label+".meta.json"),{})
        if (folder/(label+".pdf")).is_file():
            break
        if old_pdf.is_file() and old_meta.get("url")==url and old_pdf.read_bytes()[:5]==b"%PDF-":
            for suffix in (".pdf",".txt",".meta.json"):
                previous=old/(label+suffix)
                if previous.is_file():
                    copy2(previous,folder/(label+suffix))
    pdf=fetch(code+"_"+event_id,url,format="pdf",group="ann_pdf",attempts=2)
    if pdf is None: return False,None
    p=RAW/"ann_pdf"/(code+"_"+event_id+".pdf")
    t=p.with_suffix(".txt")
    if not t.is_file():
        run(["pdftotext","-layout",str(p),str(t)],check=False,capture_output=True)
    return True,t.stat().st_size if t.is_file() else None


def evaluate_index(code,name,extra_regular=False):
    v=vendor(code)
    c=cninfo(code,name,v)
    if not c["same_code_visible"]:
        c=cninfo(code,name,v,True)
    h=unlock(code)
    docs=[]; existing=set()
    matched=set()
    c_rows=c["same_code_visible"]
    latest_regular=max((x for x in c_rows if REGULAR.search(x["announcementTitle"])),
                       key=lambda r:r["published"],default=None)
    report_types = re.compile(r"2026年(?:第三季度|三季度|半年度|第一季度|一季度)报告")
    for r in c_rows:
        title=r.get("announcementTitle","")
        d=r["publish_day"]
        if (d>=NEAR or r is latest_regular or (d>="2026-08-01" and RISK_TITLE.search(title)) or (extra_regular and "半年度报告" in title and re.search(report_types,title))) and r.get("adjunctUrl"):
            ident=str(r["announcementId"])
            source=urljoin(STATIC,r["adjunctUrl"])
            if ident in existing: continue
            existing.add(ident)
            docs.append({"title":title,"id":ident,"published":r["published"],"url":source,
                         "nominal_date":r["official_nominal_date"],"authority":"巨潮资讯原件"})
        if r.get("vendor_art"):
            matched.add(r["vendor_art"])
    for r in v["timestamped"]+v["prior_date_only"]:
        title=r.get("title","")
        d=(r.get("display_time") or r.get("notice_date") or "")[:10]
        if r["art_code"] in matched or any(norm(x["announcementTitle"])==norm(title) and
                    str(r.get("notice_date") or "")[:10]==x["official_nominal_date"] for x in c_rows):
            continue
        if d>=NEAR or (latest_regular is None and REGULAR.search(title)) or (d>="2026-08-01" and RISK_TITLE.search(title)):
            code_doc=r["art_code"]
            docs.append({"title":title,"id":code_doc,"published":r.get("display_time") or r.get("notice_date"),
                         "url":f"https://pdf.dfcfw.com/pdf/H2_{code_doc}_1.pdf","nominal_date":str(r.get("notice_date",""))[:10],
                         "authority":"东方财富披露镜像"})
    with ThreadPoolExecutor(2) as pool:
        for doc,result in zip(docs,pool.map(lambda a:ann_pdf(code,a["id"],a["url"]),docs)):
            doc["saved_pdf"],doc["text_bytes"]=result
    a={"code":code,"name":name,"period":[BEGIN,T],"recent_market_start":NEAR,
       "vendor":v,"cninfo":c,"relevant_docs":docs,"unlock":h,
       "relevant_missing_pdfs":[z["title"] for z in docs if not z["saved_pdf"]]}
    return a


def collect(file,codes=None,maxworkers=7):
    if file!="manual":
        ordered=shortlist(file)
        names={r["code"]:r["name"] for r in ordered if (r.get("l20") or 0)<=.4 and (codes is None or r["code"] in codes)}
    else:
        names={code:name for code,name in (p.split(":",1) for p in codes)}
    output=OUT/"ann_by_code"
    output.mkdir(exist_ok=True)
    with ThreadPoolExecutor(maxworkers) as pool:
        tasks={c:pool.submit(evaluate_index,c,n,True) for c,n in names.items() if not (output/(c+".json")).exists()}
        for c,f in tasks.items():
            try:
                v=f.result()
            except (OSError,ValueError,KeyError,TypeError) as error:
                print(c,"ERROR",str(error),flush=True)
                continue
            save(output/(c+".json"),v)
            print(c,v["name"],"indexes",v["cninfo"]["complete"],v["vendor"]["complete"],
                  "docs",len(v["relevant_docs"]),"missing",len(v["relevant_missing_pdfs"]),"unlock",v["unlock"]["complete"],flush=True)


if __name__=="__main__":
    collect(sys.argv[1],sys.argv[2:] or None)
