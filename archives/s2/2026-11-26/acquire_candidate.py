"""Download date-filtered exchange/CNINFO originals and independent minute checks."""
from concurrent.futures import ThreadPoolExecutor
from urllib.parse import urlencode
from acquire import fetch, ROOT, T
from acquire_ann import CNINFO
import json

CODE="600628"
site="https://static.cninfo.com.cn/"
index=json.loads((ROOT/"raw/cninfo_600628_0.json").read_text())
params={"pageNum":1,"pageSize":50,"column":"sse","tabName":"fulltext","stock":"600628,gssh0600628",
        "plate":"shmb","searchkey":"","category":"","seDate":"2026-06-15~"+T,"sortName":"time","sortType":"desc","isHLtitle":"false"}
jobs=[("cninfo_precise_600628",CNINFO,"json",urlencode(params).encode(),
       {"Referer":"https://www.cninfo.com.cn/","Content-Type":"application/x-www-form-urlencoded; charset=UTF-8"})]
for row in index["announcements"]:
    if row["secCode"]!=CODE or row["adjunctUrl"].split("/")[1]>T:
        continue
    jobs.append(("cninfo_pdf_"+row["announcementId"],site+row["adjunctUrl"],"pdf",None,None))
jobs += [
 ("fund_float_releases_600628","https://datacenter-web.eastmoney.com/api/data/v1/get?"+urlencode({"reportName":"RPT_LIFT_STAGE","columns":"SECUCODE,SECURITY_CODE,FREE_DATE,EUTIME,FREE_SHARES_TYPE,ABLE_FREE_SHARES","pageSize":500,"pageNumber":1,"filter":"(SECURITY_CODE=\"600628\")","sortColumns":"FREE_DATE","sortTypes":-1,"source":"WEB","client":"WEB"}),"json",None,None),
 ("company_sse_600628","https://www.sse.com.cn/assortment/stock/list/info/company/index.shtml?COMPANY_CODE=600628","html",None,None),
 ("index_sse_rule","https://www.sse.com.cn/lawandrules/sselawsrules2025/stocks/exchange/c/c_20260424_10816482.shtml","html",None,None),
]
def job(x):
    key,url,mode,payload,headers=x
    value=fetch(key,url,mode=mode,payload=payload,headers=headers)
    return key,type(value).__name__,len(value) if value else None
if __name__=="__main__":
    with ThreadPoolExecutor(5) as pool:
        for line in pool.map(job,jobs): print(*line,flush=True)
