"""Collect point-in-time announcement indexes and publisher PDF originals."""
import concurrent.futures as cf
from urllib.parse import urlencode
from acquire import fetch, cached, DAY, RAW, ROOT, MB, CN, T, save
import datetime as dt
import json
import re
import sys

ANN_API = "https://np-anotice-stock.eastmoney.com/api/security/ann?"
CNINFO = "https://www.cninfo.com.cn/new/hisAnnouncement/query"
BROAD_BEGIN = "2026-06-15"


def stamp(value):
    prefix = (value or "")[:19]
    try:
        value = dt.datetime.fromisoformat(prefix)
    except ValueError:
        return None
    if len(prefix) < 19 or value.time() == dt.time():
        return None
    return value.replace(tzinfo=CN)


def vendor_index(code, cache_prefix="ann"):
    out = []
    totals = []
    for page in range(1,21):
        url = ANN_API + urlencode({"sr":-1,"page_size":100,"page_index":page,"ann_type":"A","stock_list":code,"begin_time":BROAD_BEGIN,"end_time":(dt.date.fromisoformat(T)+dt.timedelta(days=1)).isoformat()})
        obj = fetch(f"{cache_prefix}_{code}_{page}", url)
        data = (obj or {}).get("data") or {}
        total = data.get("total_hits")
        if total is None:
            break
        totals.append(total)
        rows = data.get("list") or []
        out.extend(rows)
        if not rows or len(out) >= total:
            break
    good = [row for row in out if stamp(row.get("display_time")) and stamp(row["display_time"]).date().isoformat()<=T]
    complete = bool(totals) and len(set(totals))==1 and len(out)==totals[0]==len({r.get("art_code") for r in out})
    return {"code":code,"total_hits":totals[-1] if totals else None,"complete":complete,"eligible_on_T":good,
            "excluded_time_unknown_or_later":len(out)-len(good),"retrieved":len(out)}


def cninfo_index(code, expected_name, vendor):
    ann_id = next((c["inner_code"] for r in vendor["eligible_on_T"] for c in r.get("codes",[]) if c["stock_code"]==code and c.get("inner_code")), "")
    market = "sh" if code.startswith("6") else "sz"
    # Short name query is used as a discovery route and every row must match secCode.
    queries = [{"searchkey":expected_name.replace(" ",""), "stock":""},
               {"searchkey":"", "stock":code+","+ann_id}]
    for index, selectors in enumerate(queries):
        params={"pageNum":1,"pageSize":50,"column":market+"se","tabName":"fulltext","plate":market+"mb",
                "category":"","seDate":f"2026-10-20~{T}","sortName":"time","sortType":"desc","isHLtitle":"false",**selectors}
        data=fetch(f"cninfo_{code}_{index}",CNINFO,payload=urlencode(params).encode(),
                   headers={"Referer":"https://www.cninfo.com.cn/","Content-Type":"application/x-www-form-urlencoded; charset=UTF-8"},
                   attempts=1)
        if data and any(x.get("secCode")==code for x in data.get("announcements") or []):
            return data
    return None


def download_relay(code, record):
    key = record["art_code"]
    return fetch(f"original_{code}_{key}",f"https://pdf.dfcfw.com/pdf/H2_{key}_1.pdf",mode="pdf")


if __name__=="__main__":
    pool = cached("pool_"+DAY)["data"]["pool"]
    # Acquire announcement indexes early for all plausible first-board/reseal cases.
    selected = [a for a in pool if MB.fullmatch(a["c"]) and a.get("lbc")==1
                and a.get("zbc",0)>0 and 5<a.get("hs",0)<35]
    if len(sys.argv)>1:
        registry={a["c"]:a for a in pool}
        selected=[registry[code] for code in sys.argv[1:]]
    with cf.ThreadPoolExecutor(max_workers=5) as ex:
        values=list(ex.map(lambda row:vendor_index(row["c"]),selected))
    save(ROOT/"announcement_indexes.json",{v["code"]:v for v in values})
    for v in values:
        print(v["code"],v["complete"],v["retrieved"],v["excluded_time_unknown_or_later"],flush=True)
