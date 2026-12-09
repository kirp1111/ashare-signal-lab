"""Public market-data collector for the frozen S2 research day."""
from concurrent.futures import ThreadPoolExecutor
from datetime import date, datetime, timedelta, timezone
from decimal import Decimal, ROUND_HALF_UP
from functools import partial
from pathlib import Path
from urllib.parse import urlencode
from urllib.request import Request, urlopen
from urllib.error import HTTPError
import hashlib
import json
import math
import re
import sys
import time

ROOT = Path(__file__).resolve().parent
RAW = ROOT / "raw"
RAW.mkdir(exist_ok=True)
CN = timezone(timedelta(hours=8))
T = "2026-12-03"
PREV = "2026-12-02"
DAY = T.replace("-", "")
BEGIN = "2026-06-24"
SINA = "https://vip.stock.finance.sina.com.cn/quotes_service/api/json_v2.php/Market_Center."
MB = re.compile(r"^(?:00[0-3]|60[0135])\d{3}$")
SSE_HOLIDAYS = set("2026-09-25 2026-10-01 2026-10-02 2026-10-05 2026-10-06 2026-10-07".split())
HEAD = {"User-Agent": "Mozilla/5.0", "Referer": "https://quote.eastmoney.com/"}


def save(path, data):
    path.write_text(json.dumps(data, ensure_ascii=False, indent=2))


def cached(key, default=None):
    p = RAW / (key + ".json")
    return json.loads(p.read_text()) if p.is_file() else default


def fetch(key, url, *, mode="json", payload=None, headers=None, attempts=2):
    ext = {"json": ".json", "text": ".txt", "pdf": ".pdf", "docx": ".docx", "html": ".html", "jsonp": ".json"}[mode]
    target = RAW / (key + ext)
    metadata = RAW / (key + ".meta.json")
    req = Request(url, data=payload, headers={**HEAD, **(headers or {})})
    log = {"url": url, "retrieved_beijing": datetime.now(CN).isoformat(), "attempts": [], "mode": mode}
    if payload:
        log["request_parameters"] = payload.decode()
    if target.is_file():
        return target.read_bytes() if mode in ("pdf","docx") else json.loads(target.read_text()) if ext == ".json" else target.read_text()
    if metadata.is_file():
        old_log = json.loads(metadata.read_text())
        if old_log.get("failed"):
            log["prior_failed_run"] = old_log
    for attempt in range(attempts):
        try:
            with urlopen(req, timeout=9) as response:
                body = response.read()
                log.update(http_status=response.status, http_date=response.headers.get("Date"))
            (RAW / (key + ".response.bin")).write_bytes(body)
            log.update(sha256=hashlib.sha256(body).hexdigest(), response_bytes=len(body))
            if mode in ("pdf","docx"):
                magic=b"%PDF" if mode=="pdf" else b"PK\x03\x04"
                if not body.startswith(magic):
                    raise ValueError(f"HTTP response is not {mode}")
                target.write_bytes(body)
                result = body
            else:
                try:
                    value = body.decode("utf-8-sig")
                except UnicodeDecodeError:
                    value = body.decode("gb18030", errors="replace")
                if mode == "jsonp":
                    value = value[value.index("(")+1:value.rindex(")")].strip()
                if ext == ".json":
                    result = json.loads(value)
                    save(target, result)
                else:
                    result = value
                    target.write_text(value)
            save(metadata, log)
            return result
        except (Exception,) as err:
            if isinstance(err, HTTPError):
                log.update(http_status=err.code)
            log["attempts"].append(str(err))
            if attempt + 1 < attempts:
                time.sleep(.3)
    log["failed"] = True
    save(metadata, log)
    return None


def sessions(begin, end):
    d = date.fromisoformat(begin)
    finish = date.fromisoformat(end)
    output = []
    while d <= finish:
        if d.weekday() < 5 and d.isoformat() not in SSE_HOLIDAYS:
            output.append(d.isoformat())
        d += timedelta(days=1)
    return output


def ticker(code):
    if code.startswith("92"):
        return "bj" + code
    return ("sh" if code.startswith(("6", "9")) else "sz") + code


def cents(v):
    return int((Decimal(str(v))*100).quantize(Decimal(1), rounding=ROUND_HALF_UP))


def pool(when):
    day = when.replace("-", "")
    params = {"ut":"7eea3edcaed734bea9cbfc24409ed989","dpt":"wz.ztzt","Pageindex":0,"pagesize":1000,"sort":"fbt:asc","date":day}
    return fetch("pool_" + day, "https://push2ex.eastmoney.com/getTopicZTPool?" + urlencode(params))


def em_daily(code, fqt=0):
    m = 1 if ticker(code).startswith("sh") else 0
    query = urlencode({"secid":f"{m}.{code}","fields1":"f1,f2,f3,f4,f5,f6","fields2":"f51,f52,f53,f54,f55,f56,f57,f58,f59,f60,f61","klt":101,"fqt":fqt,"beg":BEGIN.replace("-",""),"end":DAY,"lmt":180})
    return fetch(f"em_daily_{fqt}_{code}", "https://push2his.eastmoney.com/api/qt/stock/kline/get?" + query, attempts=1)


def all_sina_page(n):
    return fetch(f"sina_page_{n}", SINA + "getHQNodeData?" + urlencode({"num":100,"sort":"symbol","asc":1,"node":"hs_a","symbol":"","_s_r_a":"page","page":n}), headers={"Referer":"https://finance.sina.com.cn/"})


def quote_batch(index, codes):
    qs = [ticker(c) for c in codes]
    return fetch(f"quote_{index:02d}","https://qt.gtimg.cn/q=" + ",".join(qs),mode="text",headers={"Referer":"https://gu.qq.com/"})


def parse_quotes(body):
    for _, code, text in re.findall(r'v_(sh|sz|bj)(\d{6})="([^"]*)"', body or ""):
        a = text.split("~")
        if len(a)<49 or not re.fullmatch(r"\d{14}", a[30]) or a[30][:8]!=DAY:
            continue
        try:
            yield code, {"code":code, "name":a[1], "close":cents(a[3]), "prev_ref":cents(a[4]),
                         "open":cents(a[5]), "volume":int(a[6])*100, "stamp":a[30],
                         "high":cents(a[33]), "low":cents(a[34]),
                         "amount":int(a[35].split("/")[-1]), "turnover":a[38],
                         "cap_yi":a[44],"upper":cents(a[47]),"lower":cents(a[48])}
        except (ValueError, ArithmeticError):
            continue


def collect_universe(pool_rows):
    count_url = SINA + "getHQNodeStockCount?node=hs_a"
    with ThreadPoolExecutor(max_workers=6) as ex:
        first_count = ex.submit(fetch, "sina_count", count_url)
        first_page = ex.submit(all_sina_page, 1)
        cp = first_count.result()
        fp = first_page.result()
        n = int(cp) if str(cp).isdigit() else None
        num_pages = math.ceil(n/len(fp)) if n and isinstance(fp,list) and fp else 56
        pages = list(ex.map(all_sina_page, range(2,num_pages+3)))
        pages = [fp] + pages
        n2 = fetch("sina_count_recheck", count_url)
        rows = [r for p in pages if isinstance(p,list) for r in p]
        codes = {r["code"] for r in rows if MB.fullmatch(r.get("code",""))}
        prior = RAW / "prior_catalog.json"
        if prior.exists():
            codes.update(x["f12"] for x in json.loads(prior.read_text())["rows"] if MB.fullmatch(x["f12"]))
        codes.update(r["c"] for r in pool_rows if MB.fullmatch(r["c"]))
        codes = sorted(codes)
        # Fixed mapping makes a repeated run reuse the same batch request.
        batches = [codes[i:i+75] for i in range(0,len(codes),75)]
        bodies = list(ex.map(lambda x: quote_batch(*x), enumerate(batches)))
    quotes = dict(item for body in bodies for item in parse_quotes(body))
    save(ROOT/"quotes.json", quotes)
    unique = len({r["symbol"] for r in rows})
    save(ROOT/"universe.json", {"sina_count":n,"sina_count_recheck":n2, "sina_actual_records":len(rows),
                              "sina_unique":unique,"sina_pages_counts":[len(p) if isinstance(p,list) else None for p in pages],
                              "sina_rows":rows,"requested_mainboard":len(codes),"dated_quotes":len(quotes),
                              "missing_quote_codes":sorted(set(codes)-set(quotes))})
    print("Universe count/actual/unique/codes/dated quotes:",n,len(rows),unique,len(codes),len(quotes), flush=True)


def history(job):
    source, code = job
    symbol = ticker(code)
    if source in {"qfq","day"}:
        return fetch(f"{source}_{code}", "https://web.ifzq.gtimg.cn/appstock/app/fqkline/get?" + urlencode({"param":f"{symbol},day,{BEGIN},{T},170,{source if source=='qfq' else ''}"}))
    if source == "sina":
        return fetch(f"sina_{code}","https://quotes.sina.cn/cn/api/jsonp_v2.php/var%20_x=/CN_MarketDataService.getKLineData?" + urlencode({"symbol":symbol,"scale":240,"ma":"no","datalen":155}), mode="jsonp",headers={"Referer":"https://finance.sina.com.cn/"})
    return fetch(f"sohu_{code}", "https://q.stock.sohu.com/hisHq?" + urlencode({"code":"cn_"+code,"start":BEGIN.replace("-",""),"end":DAY,"stat":1,"order":"D","period":"d","rt":"json"}),headers={"Referer":f"https://q.stock.sohu.com/cn/{code}/lshq.shtml"}, attempts=1)


def collect_histories(codes, count_only=False):
    jobs = [(s,c) for c in sorted(codes) for s in ("sina","qfq","sohu")]
    with ThreadPoolExecutor(max_workers=6) as ex:
        for i,(job,result) in enumerate(zip(jobs, ex.map(history,jobs)),1):
            if not count_only or i%10==0 or i==len(jobs):
                print(i, "/", len(jobs), *job, "response" if result else "missing", flush=True)


if __name__ == "__main__":
    stage = sys.argv[1]
    if stage == "pools":
        with ThreadPoolExecutor(max_workers=3) as ex:
            dates = [T,PREV]
            for d,r in zip(dates, ex.map(pool, dates)):
                data = (r or {}).get("data") or {}
                print(d, data.get("qdate"),data.get("tc"),len(data.get("pool") or []),flush=True)
    elif stage == "universe":
        pool_rows = (cached("pool_"+DAY) or {}).get("data",{}).get("pool",[])
        collect_universe(pool_rows)
    elif stage == "hist":
        pool_rows = (cached("pool_"+DAY) or {}).get("data",{}).get("pool",[])
        codes = {x["c"] for x in pool_rows if MB.fullmatch(x["c"])}
        quotes = ROOT/"quotes.json"
        if quotes.exists():
            codes.update(c for c,q in json.loads(quotes.read_text()).items() if q["upper"]>0 and q["close"]==q["upper"] and q["volume"]>0)
        collect_histories(codes,True)
