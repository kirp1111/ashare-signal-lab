"""Dated public-data retrieval for S1. Feed processing accepts only dates <= T."""
import argparse
from concurrent.futures import ThreadPoolExecutor, as_completed
from datetime import date, datetime, timedelta
from hashlib import sha256
import json
import os
from pathlib import Path
import re
from tempfile import NamedTemporaryFile
import time
from urllib.parse import urlencode
from urllib.request import Request, urlopen
from zoneinfo import ZoneInfo
from zipfile import ZipFile

ROOT = Path(__file__).resolve().parent
RAW = ROOT / "raw"
OUT = ROOT / "out"
RAW.mkdir(exist_ok=True)
OUT.mkdir(exist_ok=True)
CN = ZoneInfo("Asia/Shanghai")
T = "2026-12-03"
TAU = datetime.fromisoformat("2026-12-03T16:00:51+08:00")
DAY = T.replace("-", "")
BEGIN = "2026-06-24"
SINALIST = "https://vip.stock.finance.sina.com.cn/quotes_service/api/json_v2.php/Market_Center."
MB = re.compile(r"(?:00[0-3]|60[0135])\d{3}$")
SINA_HEAD = {"Referer": "https://finance.sina.com.cn/"}
HOLIDAYS = set("2026-06-19 2026-09-25 2026-10-01 2026-10-02 2026-10-05 2026-10-06 2026-10-07".split())


def save(path, value):
    with NamedTemporaryFile(mode="w", encoding="utf-8", dir=path.parent, suffix=".tmp", delete=False) as handle:
        temporary=Path(handle.name)
        json.dump(value,handle,ensure_ascii=False,separators=(",", ":"))
    temporary.replace(path)


def read(path, default=None):
    return json.loads(path.read_bytes()) if path.exists() else default


def sessions(begin, end):
    first, last = date.fromisoformat(begin), date.fromisoformat(end)
    return [
        str(day) for i in range((last - first).days + 1)
        if (day := first + timedelta(days=i)).weekday() < 5 and str(day) not in HOLIDAYS
    ]


def ticker(code):
    return ("sh" if code.startswith("6") else "sz") + code


def decode(body):
    try:
        return body.decode("utf-8-sig")
    except UnicodeDecodeError:
        return body.decode("gb18030", errors="replace")


def fetch(label, url, *, method_data=None, headers=None, format="json", attempts=2,
          clean=None, group="misc", force=False):
    folder = RAW / group
    folder.mkdir(exist_ok=True)
    ext = {"json": ".json", "jsonp": ".json", "pdf": ".pdf", "text": ".txt", "binary": ".bin"}[format]
    payload_path = folder / (label + ext)
    log_path = folder / (label + ".meta.json")
    if payload_path.is_file() and not force:
        return read(payload_path) if ext == ".json" else payload_path.read_bytes()
    req = Request(url, data=method_data, headers={"User-Agent":"Mozilla/5.0", **(headers or {})})
    log = {"url": url, "beijing": datetime.now(CN).isoformat(timespec="milliseconds"),
           "format": format, "attempts": []}
    if method_data:
        log["body"] = decode(method_data)
    if log_path.is_file():
        log["previous_attempts"] = read(log_path).get("attempts")
    for i in range(attempts):
        now = time.monotonic()
        try:
            with urlopen(req, timeout=9) as response:
                body = response.read(20_000_000)
                log["http_date"] = response.headers.get("Date")
                log["http_status"] = response.status
            log["sha256_http_body"] = sha256(body).hexdigest()
            log["response_bytes"] = len(body)
            value = body
            removed = 0
            if format in {"json", "jsonp"}:
                decoded = decode(body)
                if format == "jsonp":
                    if decoded.lstrip().startswith(("[", "{")):
                        value = decoded
                    else:
                        match = re.search(r"[\[{]", decoded)
                        if not match:
                            raise ValueError("JSONP has no array or object")
                        value = decoded[match.start():]
                else:
                    value = decoded
                value = json.JSONDecoder().raw_decode(value.lstrip())[0] if format=="jsonp" else json.loads(value)
            if format == "pdf" and not body.startswith(b"%PDF"):
                raise ValueError("Response is not a PDF")
            if clean:
                value, removed = clean(value)
            if format in {"json", "jsonp"}:
                save(payload_path, value)
                if not removed:
                    (folder / (label + ".response")).write_bytes(body)
            else:
                payload_path.write_bytes(value)
            log["rows_after_cut_or_unusable_removed"] = removed
            log["attempts"].append({"n":i+1,"ok":True,"elapsed_ms":round((time.monotonic()-now)*1000)})
            save(log_path, log)
            return value
        except (OSError, ValueError, TypeError, KeyError) as error:
            log["attempts"].append({"n":i+1,"ok":False,"error":str(error),
                                    "status":getattr(error,"code",None),
                                    "elapsed_ms":round((time.monotonic()-now)*1000)})
            if i + 1 < attempts:
                time.sleep(.25)
    log["failed"] = True
    save(log_path, log)
    return None


def clean_sina(value):
    array = value if isinstance(value, list) else value.get("result", {}).get("data") if isinstance(value, dict) else None
    if not isinstance(array, list) or not array:
        raise ValueError("Sina has no daily array")
    rows = [x for x in array if isinstance(x, dict) and re.fullmatch(r"\d{4}-\d\d-\d\d", str(x.get("day",""))) and x["day"] <= T]
    if not rows:
        raise ValueError("Sina has no dated observations as of T")
    return rows, len(array) - len(rows)


def clean_tencent(value, code):
    block = (value.get("data") or {}).get(ticker(code)) if isinstance(value, dict) else None
    if not isinstance(block, dict):
        raise ValueError("Tencent has no data for requested ticker")
    keep, dropped = {}, 0
    keys = [key for key in ("day", "qfqday", "hfqday") if isinstance(block.get(key), list)]
    for key in keys:
        keep[key] = [x for x in block[key] if isinstance(x, list) and len(x) >= 6 and
                     re.fullmatch(r"\d{4}-\d\d-\d\d",str(x[0])) and x[0]<=T]
        dropped += len(block[key])-len(keep[key])
    if not any(keep.values()):
        raise ValueError("Tencent has no dated data through T")
    # The optional qt, ms and corporate-action blocks are live, and are excluded.
    dropped += len(set(block)-set(keys))
    return keep, dropped


def sina(code, source, attempts=1):
    endpoints = {
        "sina": "https://quotes.sina.cn/cn/api/jsonp_v2.php/var%20_x=/CN_MarketDataService.getKLineData?",
        "sina_vip": "https://vip.stock.finance.sina.com.cn/quotes_service/api/json_v2.php/CN_MarketDataService.getKLineData?",
        "sina_open": "https://quotes.sina.cn/cn/api/openapi.php/CN_MarketDataService.getKLineData?",
        "sina_money": "https://money.finance.sina.com.cn/quotes_service/api/json_v2.php/CN_MarketData.getKLineData?"
    }
    query = urlencode({"symbol":ticker(code),"scale":240,"ma":"no","datalen":155})
    return fetch(code, endpoints[source]+query, headers=SINA_HEAD, clean=clean_sina,
                 group=source, format="jsonp" if source == "sina" else "json", attempts=attempts)


def tencent(code, kind, alt=False):
    host = "ifzq.gtimg.cn" if alt else "web.ifzq.gtimg.cn"
    endpoint = "newfqkline" if alt else "fqkline"
    query = urlencode({"_var":"kline_day"+kind,"param":f"{ticker(code)},day,{BEGIN},{T},120,{kind}"}, safe=",")
    label = ("qfq" if kind else "day") + ("_alt" if alt else "")
    return fetch(code, f"https://{host}/appstock/app/{endpoint}/get?"+query, format="jsonp",
                 group="tx_"+label, clean=lambda data:clean_tencent(data, code),attempts=1)


def public_inputs(archive):
    variants = {
        "sina_list": ["raw/sina_count", "raw/sina_count_recheck"],
        "sse_szse": ["raw/sse_calendar", "raw/szse_calendar", "raw/sse_trade_rules", "raw/szse_trade_rules"],
        "universe": ["universe", "quotes", "raw/prior_catalog"]
    }
    with ZipFile(archive) as z:
        expected = z.namelist()
        root = "s2_20261126/"
        imported = RAW / "asof_earlier_run"
        imported.mkdir(exist_ok=True)
        allow = {root+s+ext for xs in variants.values() for s in xs
                 for ext in (".json",".meta.json",".html",".pdf")}
        cached_files = [
            item for item in expected if item in allow
            or re.fullmatch(root+r"raw/(?:quote_\d+|sina_page_\d+|pool_202611(?:2[03456])|(?:sina|sina_alt|sina_recheck|qfq|qfq_alt|factor|sohu|sohu_short)_\d{6})\.(?:json|txt|meta\.json)", item)]
        for item in cached_files:
            filename = Path(item).name
            body = z.read(item)
            # Verify earlier-run day/hour on every historical array imported for reuse.
            match = re.fullmatch(r"(sina|sina_alt|sina_recheck)_(\d{6})\.json", filename)
            if match:
                try:
                    cleaned, _ = clean_sina(json.loads(body))
                except ValueError:
                    continue
                save(imported / filename, cleaned)
                continue
            (imported / filename).write_bytes(body)
    universe = read(imported/"universe.json")
    quotes = read(imported/"quotes.json")
    codes = {x["code"] for x in universe["sina_rows"] if MB.fullmatch(x["code"])} | set(quotes)
    historical = read(imported/"prior_catalog.json",{}).get("rows",[])
    codes |= {x["f12"] for x in historical if MB.fullmatch(x["f12"])}
    save(OUT/"universe_inputs.json", {"parent_zip":archive.name,"parent_sha256":sha256(archive.read_bytes()).hexdigest(),
                                      "codes": sorted(codes),"cached_verified_quote_count":len(quotes),
                                      "cached_sina_count":universe["sina_count"],
                                      "cached_directories":[item for item in variants]})
    print("Universe union",len(codes),"earlier dated quotes",len(quotes),"imported files",len(cached_files),flush=True)


def get_history(code, retry_secondary):
    previous = RAW / "asof_earlier_run"
    for source in ("sina","sina_vip","sina_open","sina_money"):
        data = read(RAW/source/(code+".json"))
        if data:
            return code, source, len(data),data[-1]["day"]
    for source in ("sina_recheck","sina","sina_alt"):
        data = read(previous/(source+"_"+code+".json"))
        if data and len(data)>=20 and data[-1]["day"] == T:
            return code, "earlier_"+source,len(data),data[-1]["day"]
    requested = ("sina_vip", "sina_open", "sina_money") if retry_secondary else ("sina",)
    for source in requested:
        data = sina(code, source)
        if data:
            return code,source,len(data),data[-1]["day"]
    return code,None,0,None


def map_jobs(items, worker, workers, kind):
    output = {}
    with ThreadPoolExecutor(max_workers=workers) as executor:
        tasks = {executor.submit(worker, item):item for item in items}
        for i, future in enumerate(as_completed(tasks), 1):
            key = tasks[future]
            try:
                output[key] = future.result()
            except (OSError, ValueError, TypeError, KeyError) as exc:
                output[key] = {"error":str(exc)}
            if i%200==0 or i==len(tasks):
                print(kind,i,"/",len(tasks),flush=True)
    return output


def primary(workers, retry_secondary):
    codes = read(OUT/"universe_inputs.json")["codes"]
    previous = read(OUT/"history_index.json", {})
    if retry_secondary:
        codes = [c for c in codes if not previous.get(c, [None,None])[1]]
    results = map_jobs(codes, lambda code:get_history(code,retry_secondary), workers, "history")
    previous.update(results)
    save(OUT/"history_index.json", previous)
    print("Dated histories",sum(bool(v[1]) for v in previous.values() if isinstance(v,(list,tuple))),
          "of",len(previous),flush=True)


if __name__ == "__main__":
    p = argparse.ArgumentParser()
    p.add_argument("stage",choices=["bootstrap","history","retry"])
    p.add_argument("--parent",type=Path)
    p.add_argument("--workers",type=int,default=14)
    args = p.parse_args()
    if args.stage == "bootstrap":
        public_inputs(args.parent)
    else:
        primary(args.workers,args.stage=="retry")
