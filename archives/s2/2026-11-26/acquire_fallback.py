"""Retrieve alternative qfq/amount and share-action evidence for current sealed names."""
from concurrent.futures import ThreadPoolExecutor
from urllib.parse import urlencode
from acquire import fetch, ticker, BEGIN, T, DAY, MB, cached, ROOT, RAW
import json
import sys


def get(job):
    kind, code = job
    symbol = ticker(code)
    headers={"Referer":"https://finance.sina.com.cn/"}
    if kind == "qfqalt":
        return fetch("qfq_alt_"+code,"https://ifzq.gtimg.cn/appstock/app/fqkline/get?"+urlencode({"param":f"{symbol},day,{BEGIN},{T},160,qfq"}))
    if kind == "factor":
        return fetch("factor_"+code,f"https://finance.sina.com.cn/realstock/company/{symbol}/qfq.js",mode="text",headers=headers)
    if kind == "sohushort":
        return fetch("sohu_short_"+code, "https://q.stock.sohu.com/hisHq?"+ urlencode({"code":"cn_"+code,"start":"20260901","end":DAY,"stat":1,"order":"D","period":"d","rt":"json"}),headers={"Referer":f"https://q.stock.sohu.com/cn/{code}/lshq.shtml"},attempts=1)
    return fetch("sina_alt_"+code, "https://vip.stock.finance.sina.com.cn/quotes_service/api/json_v2.php/CN_MarketDataService.getKLineData?"+urlencode({"symbol":symbol,"scale":240,"ma":"no","datalen":155}),headers=headers)


if __name__ == "__main__":
    q=json.loads((ROOT/"quotes.json").read_text());pool=cached("pool_"+DAY)["data"]["pool"]
    e={x["c"]:x for x in pool}
    sealed=set(x["c"] for x in pool if MB.fullmatch(x["c"])) | {c for c,a in q.items() if a["volume"]>0 and a["upper"]==a["close"] and a["upper"]>0}
    jobs=[]
    for code in sorted(sealed):
        if not cached("qfq_"+code):
            jobs.append(("qfqalt",code))
        if not cached("sina_"+code):
            jobs.append(("sinaalt",code))
        if not cached("sohu_"+code) and e.get(code,{}).get("lbc")==1:
            jobs.append(("sohushort",code))
        if e.get(code,{}).get("lbc")==1 and e[code].get("zbc",0)>0 and 5<e[code]["hs"]<35:
            jobs.append(("factor",code))
    with ThreadPoolExecutor(6) as executor:
        for j,result in zip(jobs,executor.map(get,jobs)):print(j,bool(result),flush=True)
