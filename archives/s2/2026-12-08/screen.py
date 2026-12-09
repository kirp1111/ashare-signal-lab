"""Frozen data calculations for S2_AI 1.1. No network or brokerage actions."""
from collections import Counter
from decimal import Decimal, ROUND_FLOOR, ROUND_HALF_UP
from pathlib import Path
from statistics import median
from math import isfinite
import csv
import json
import re
from acquire import ROOT, RAW, T, PREV, DAY, MB, BEGIN, cached, cents, sessions, ticker, save

D = Decimal
PASS, FAIL, PENDING = "PASS", "FAIL", "PENDING"
CALENDAR = sessions("2026-06-24",T)
ORDER = ["试盘", "低位", "首板", "换手", "放量", "回封", "MA60"]


def read(name, fallback=None):
    file = ROOT/name
    return json.loads(file.read_text()) if file.exists() else fallback


def csvout(name, records, empty_fields=None):
    fields = list(dict.fromkeys(k for row in records for k in row)) or empty_fields or ["code"]
    with (ROOT/name).open("w", newline="", encoding="utf-8-sig") as fil:
        writer = csv.DictWriter(fil, fieldnames=fields, restval="NA")
        writer.writeheader()
        for row in records:
            writer.writerow({k: "NA" if val is None else json.dumps(val,ensure_ascii=False) if isinstance(val,(list,dict)) else val for k,val in row.items()})


def price_dict(source, code):
    if source == "Sina":
        alternatives = [cached(prefix+code) for prefix in ("sina_recheck_","sina_","sina_alt_")]
        data = next((value for value in alternatives if isinstance(value,list) and value), [])
        out={}
        for row in data:
            day=row["day"][:10]
            if day>T or day<BEGIN:
                continue
            try:
                out[day]={field:cents(row[field]) for field in ("open","close","high","low")}
                out[day]["volume"]=int(row["volume"])
            except (ArithmeticError,ValueError,TypeError,KeyError):
                out.pop(day,None)
        return out
    if source == "Sohu":
        out={}
        for key in (f"sohu_amount_{code}_nov10", "sohu_short_"+code, "sohu_"+code):
            cache=cached(key) or []
            if not isinstance(cache,list) or not cache:
                continue
            for row in cache[0].get("hq",[]):
                day=row[0]
                if not BEGIN<=day<=T:
                    continue
                try:
                    out[day]={"open":cents(row[1]),"close":cents(row[2]),"low":cents(row[5]),"high":cents(row[6]),
                              "change":cents(row[3]),"amount":float(D(row[8])*10000),
                              "volume":int(row[7])*100,"turnover":float(row[9].strip("%"))}
                except (ArithmeticError,ValueError,TypeError,IndexError):
                    continue
        return out
    if source == "EM":
        data = (cached(f"em_daily_0_{code}") or {}).get("data") or {}
        out = {}
        for line in data.get("klines", []):
            day, o, c, h, l, vol, amt, _, pct, chg, turn = line.split(",")
            if not BEGIN <= day <= T:
                continue
            try:
                out[day] = {"open": cents(o), "close": cents(c), "high": cents(h),
                            "low": cents(l), "volume": int(vol)*100, "amount": float(amt),
                            "change": cents(chg), "turnover": float(turn), "pct": float(pct)}
            except (ValueError, ArithmeticError):
                continue
        return out
    return {}


def qfq_rows(code):
    em = (cached(f"em_daily_1_{code}") or {}).get("data") or {}
    emrows = {}
    for line in em.get("klines", []):
        d, o, c, h, l, v, *_ = line.split(",")
        if BEGIN <= d <= T:
            emrows[d] = {"open":o,"close":c,"high":h,"low":l,"volume":int(v)*100}
    unadjusted = []
    for key in ("qfq_","qfq_alt_"):
        data=(cached(key+code) or {}).get("data") or {}
        block=data.get(ticker(code),{})
        array=block.get("qfqday")
        if array:
            return {
                x[0]:{"open":x[1],"close":x[2],"high":x[3],"low":x[4],"volume":int(D(x[5])*100)}
                for x in array if BEGIN<=x[0]<=T
            },key
        if block.get("day"):
            unadjusted = block["day"]
    if emrows:
        return emrows, "em_daily_1_"
    # Tencent can label a no-action window day even when qfq was requested.
    # Treat those prices as one scale only from the last verified corporate-action factor date.
    factor_file=RAW/f"factor_{code}.txt"
    if unadjusted and factor_file.is_file():
        try:
            factors=json.JSONDecoder().raw_decode(factor_file.read_text().split("=",1)[1].lstrip())[0]["data"]
            last_factor=max((r["d"] for r in factors if r["d"]<=T),default=None)
        except (ValueError,KeyError,TypeError,IndexError):
            last_factor=None
        if last_factor:
            out={x[0]:{"open":x[1],"close":x[2],"high":x[3],"low":x[4],"volume":int(D(x[5])*100)}
                 for x in unadjusted if max(BEGIN,last_factor)<=x[0]<=T}
            if out:
                return out,"腾讯未复权日线，新浪因子验证窗口价格尺度恒定"
    return {}, None


def latest_pool(day):
    data=(cached("pool_"+day.replace("-","")) or {}).get("data",{})
    rows=data.get("pool") or []
    return {r["c"]:r for r in rows}, bool(rows) and len(rows)==data.get("tc")==len({r["c"] for r in rows}), data.get("qdate")


def upper10(ref):
    return max(ref+1,int((D(ref)*D("1.10")).to_integral_value(rounding=ROUND_HALF_UP)))


def raw_ok(x):
    return bool(x and x["volume"]>0 and 0<x["low"]<=min(x["open"],x["close"])<=max(x["open"],x["close"])<=x["high"])


def monotonic_scale(a, b, p, q):
    """Rounding-aware check that adjacent bars share one price mapping."""
    if not a or not b or not p or not q:
        return False
    keys=("open","close","high","low")
    ra=[D(u[f])/100 for u in (a,b) for f in keys]
    qa=[D(u[f]) for u in (p,q) for f in keys]
    if any(x<=0 for x in ra+qa):
        return False
    if max(v-u for v,u in zip(qa,ra))-min(v-u for v,u in zip(qa,ra))<=D(".010001"):
        return True
    ratios=[(v-D(".005001"))/u for v,u in zip(qa,ra)]
    highs=[(v+D(".005001"))/u for v,u in zip(qa,ra)]
    return max(ratios)<=min(highs)


def period_contiguous(days, start, end):
    if not days or days[0]>start or days[-1]<end:
        return False
    expected = {d for d in CALENDAR if start<=d<=end}
    return expected <= set(days)


def audited_upper(day, i, dates, raw, adj, sohu, freeze_action):
    """Reconstruct the exchange price only when reference basis has been checked."""
    if i==0 or day<"2026-07-06":
        return None,"历史制度或参考价待核"
    prior=dates[i-1]
    if day not in CALENDAR or CALENDAR.index(day)==0 or CALENDAR[CALENDAR.index(day)-1]!=prior:
        return None,"此前市场日交易缺口，复牌及参考价待核"
    today, yesterday=raw[day],raw[prior]
    action = freeze_action.get(day)
    if action and action.get("reference_cents") is not None:
        return upper10(action["reference_cents"]),"已核权除息参考价"
    other=sohu.get(day)
    if other and other["close"]==today["close"]:
        if other["close"]-other["change"]!=yesterday["close"]:
            return None,"历史行情涨跌额中的有效昨收与上一收盘不一致，除权参考价待核"
        return upper10(yesterday["close"]), "普通10%按未复权昨收取整，行情涨跌额已独立核对参考价"
    if not monotonic_scale(yesterday,today,adj.get(prior),adj.get(day)):
        return None,"复权与原始价格映射变化或缺数，除权参考价待核"
    return upper10(yesterday["close"]), "普通10%按未复权昨收取整，已检查复权映射与相邻交易日"


def window_metrics(adjusted, market_end, n, verified_suspensions):
    d=[x for x in CALENDAR if x<=market_end][-n:]
    if len(d)<n or market_end not in adjusted or any(x not in adjusted and x not in verified_suspensions for x in d):
        return None,d
    low=min(D(adjusted[x]["low"]) for x in d if x in adjusted and x not in verified_suspensions)
    return D(adjusted[market_end]["close"])/low-1,d


def minute_reseal(code, upper_cents):
    if upper_cents is None:
        return None
    raw = cached("sina_1m_"+code)
    if not isinstance(raw, list):
        return None
    bars = sorted((x for x in raw if x.get("day","")[:10] == T and int(x["volume"]) > 0
                   and ("09:31:00" <= x["day"][11:] <= "11:30:00"
                        or "13:01:00" <= x["day"][11:] <= "15:00:00")), key=lambda x: x["day"])
    if len(bars) != len({x["day"] for x in bars}):
        return None
    first = next((x for x in bars if cents(x["close"]) == upper_cents), None)
    lower = next((x for x in bars if first and x["day"] > first["day"] and cents(x["low"]) < upper_cents), None)
    last = next((x for x in bars if lower and x["day"] > lower["day"] and cents(x["close"]) == upper_cents), None)
    if not last:
        return None
    return [{"date": x["day"], "close": float(x["close"]), "low": float(x["low"]),
             "volume_shares": int(x["volume"])} for x in (first, lower, last)]


def setup_diagnostics(dates, raw, adj, sohu, code, q_ok, verified_suspensions):
    result=[]; detail=[]
    pre=[d for d in dates if d<T]
    actions=read("audited_ex_dates.json",{}).get(code,{})
    for i in range(max(0,len(pre)-40),len(pre)):
        d=pre[i]; a=adj.get(d); r=raw[d]; vol_base=None; h5=None
        v_prev=pre[max(0,i-20):i]; h_prev=pre[max(0,i-5):i]
        if len(v_prev)==20 and period_contiguous(sorted(set(dates)|verified_suspensions),v_prev[0],d) and not any(
                  z.get("share_scale_changed") and v_prev[0]<=k<=d for k,z in actions.items()):
            vol_base=D(median(raw[x]["volume"] for x in v_prev))
        if len(h_prev)==5 and all(x in adj for x in h_prev):
            h5=max(D(adj[x]["high"]) for x in h_prev)
        vr=D(r["volume"])/vol_base if vol_base else None
        up_source=None;u=None
        if r["close"]<=r["open"] or (a and h5 is not None and D(a["close"])<=h5) or (vr is not None and vr<=1):
            state=FAIL
        elif a is None or h5 is None or vr is None or not q_ok:
            state=PENDING
        else:
            u,up_source=audited_upper(d,i,dates,raw,adj,sohu,actions)
            state=PENDING if u is None else PASS if r["close"]<u else FAIL
        row={"code":code,"date":d,"state":state,"vr20":float(vr) if vr is not None else None,"vr20_base_shares":float(vol_base) if vol_base else None,
              "volume_shares":r["volume"],"open_raw":r["open"]/100,"close_raw":r["close"]/100,
              "h5":float(h5) if h5 is not None else None,"upper_reconstructed":u/100 if u else None,"upper_source":up_source,
              "base_first_valid":v_prev[0] if v_prev else None,"base_last_valid":v_prev[-1] if v_prev else None,"triple":vr>=3 if state==PASS else None}
        detail.append(row)
        if state==PASS:
            body=min(D(a["open"]),D(a["close"]))
            after=[x for x in dates if x>d and x in adj]
            breaks=[x for x in after if D(adj[x]["close"])<body]
            pullbacks=[x for x in after if D(adj[x]["close"])<D(a["close"])]
            width=D(a["high"])-D(a["low"])
            full_after=period_contiguous(sorted(set(dates)|verified_suspensions),d,T) and len(after)==len([x for x in dates if x>d])
            result.append({**row,"i":i,"calendar_days_to_T":(PathDate(T)-PathDate(d)).days,"effective_days_to_T":len(dates)-1-i,
                           "closing_position":float((D(a["close"])-D(a["low"]))/width) if width>0 else None,
                           "upper_wick_ratio":float((D(a["high"])-max(D(a["open"]),D(a["close"])))/width) if width>0 else None,
                           "body_lower":float(body),"any_close_below_body":True if breaks else False if full_after else None,
                           "first_body_break":breaks[0] if breaks else None,"recovered_at_T":D(adj[T]["close"])>=body if breaks and T in adj else None,
                           "first_pullback_date":pullbacks[0] if pullbacks else None,
                           "first_pullback_volume_ratio_to_setup":raw[pullbacks[0]]["volume"]/r["volume"] if pullbacks else None})
    coverage=len(pre)>=40 and (not pre or period_contiguous(sorted(set(dates)|verified_suspensions),pre[-40],T))
    unknown=sum(x["state"]==PENDING for x in detail)
    triples=sum(bool(x["triple"]) for x in result)
    possible_triple=any(row["state"]==PENDING and (row["vr20"] is None or row["vr20"]>=3) for row in detail)
    if len(result)>=2 and triples>=1:
        setup=PASS
    elif coverage and (not unknown or len(result)>=2 and not possible_triple):
        setup=FAIL
    else:
        setup=PENDING
    return setup,result,detail,coverage,unknown


def PathDate(day):
    from datetime import date
    return date.fromisoformat(day)


def calc_one(code, item, q, previous, previous_ok, snapshot, previous_quote):
    suspension = read("verified_suspensions.json",{}).get(code,{})
    suspended_dates = set(sessions(suspension["start"],suspension["end"])) if suspension else set()
    raw_sina=price_dict("Sina",code)
    sohu=price_dict("Sohu",code)
    em=price_dict("EM",code)
    adj,adjusted_source=qfq_rows(code)
    raw={d:r for d,r in raw_sina.items() if raw_ok(r)}
    for d,r in sohu.items():
        if d not in raw and raw_ok(r):
            raw[d]=r
    for d,r in em.items():
        if d not in raw and raw_ok(r):
            raw[d]=r
    refs={**em, **sohu}
    t_source_match=bool(q and T in raw_sina and all(raw_sina[T][f]==q[f] for f in ("open","close","high","low")) and abs(raw_sina[T]["volume"]-q["volume"])<100)
    if q and raw_ok(q) and q["stamp"][8:] >= "150000" and T not in raw:
        raw[T]={k:q[k] for k in ("open","close","high","low","volume")}
    adj = {day: prices for day, prices in adj.items() if day in raw and day not in suspended_dates}
    dates=sorted(raw)
    prior=next((x for x in reversed(dates) if x<T), None)
    bridge=False
    if adjusted_source and adjusted_source!="未明确复权" and q and T in raw and prior in adj:
        if all(abs(D(adj[prior][k])-D(raw[prior][k])/100)<= D(".005") for k in ("open","close","high","low")) and q["prev_ref"]==raw[prior]["close"]:
            derived={k:str(D(raw[T][k])/100) for k in ("open","close","high","low")}
            if T not in adj:
                adj[T]={**derived,"volume":raw[T]["volume"]}
                bridge=True
    q_ok=bool(adjusted_source and adjusted_source!="未明确复权" and prior in adj)
    # Checks directly identify capture errors. Action dates are handled with evidence.
    volume_comparisons = [abs(raw[d]["volume"]-adj[d]["volume"]) for d in set(raw)&set(adj) if d!=T]
    extreme_volume_mismatches = sum(v>=100 for v in volume_comparisons)
    if extreme_volume_mismatches:
        # Treat volume-dependent setup evidence as pending until consistency is resolved.
        q_ok=False
    known_dates=sorted(set(dates)|suspended_dates)
    state, setups, detail, forty_complete, unknown = setup_diagnostics(dates,raw,adj,refs,code,q_ok,suspended_dates)
    l20,l20d=window_metrics(adj,T,20,suspended_dates)
    prelow,prelowd=window_metrics(adj,PREV,20,suspended_dates)
    low_gate=PENDING if l20 is None else PASS if l20<=D(".40") else FAIL
    name=q["name"] if q else (item or {}).get("n") or "NA"
    flags=("ST" in name.upper() or "退" in name)
    # Broker/vendor direct limits plus independent T raw OHLC and prior-day evidence.
    tpass=bool(q and q["volume"]>0 and q["stamp"][8:]>="150000" and q["upper"]>0 and q["close"]==q["upper"] and q["lower"]>0 and q["upper"]==upper10(q["prev_ref"]))
    if PREV in raw and T in raw and PREV in dates:
        prev_up,prev_method=audited_upper(PREV,dates.index(PREV),dates,raw,adj,refs,read("audited_ex_dates.json",{}).get(code,{}))
    else:
        prev_up,prev_method=None,"前一市场日无已核实成交"
    prev_direct_ok=bool(previous_quote and PREV in raw and previous_quote["upper"]>0
                        and previous_quote["stamp"][:8]==PREV.replace("-","") and previous_quote["stamp"][8:]>="150000"
                        and previous_quote["volume"]>0 and previous_quote["close"]==raw[PREV]["close"])
    if prev_direct_ok:
        prev_up=previous_quote["upper"]
        prev_method="腾讯T−1冻结直报限价与独立历史未复权收盘核对"
    from_prev_pool=previous.get(code)
    prior_sealed=bool(not prev_direct_ok and from_prev_pool and PREV in raw and raw[PREV]["close"]==int(from_prev_pool["p"])//10)
    prev_supported=bool((prev_direct_ok or (previous_ok and code not in previous))
                        and prev_up and PREV in raw and raw[PREV]["close"]<prev_up)
    prior_method="上一池成员及历史原始收盘核价" if prior_sealed else prev_method
    first_gate=FAIL if flags or PREV in suspended_dates or prior_sealed or (prev_up is not None and PREV in raw and raw[PREV]["close"]==prev_up) or (q and q["stamp"][8:]>="150000" and q["close"]!=q["upper"]) else PASS if tpass and (t_source_match or (item and int(item["p"])//10==q["close"])) and prev_supported else PENDING
    pool_source_good=bool(item and q and int(item["p"])//10==q["close"]==q["upper"] and q["stamp"][8:]>="150000")
    turn=D(str(item["hs"])) if pool_source_good else D(q["turnover"]) if q and q.get("turnover") else None
    turn_gate=PENDING if turn is None or (not pool_source_good and turn in (D(5),D(35))) else PASS if D(5)<turn<D(35) else FAIL
    if PREV in suspended_dates:
        prior_method="公司公告确认上一市场交易日停牌，T复牌"
    shares_ratio=D(raw[T]["volume"])/D(raw[PREV]["volume"]) if T in raw and PREV in raw else None
    vol_gate=PENDING if shares_ratio is None else PASS if shares_ratio>1 else FAIL
    open_count=item.get("zbc") if pool_source_good else None
    first_seal=item.get("fbt") if pool_source_good else None
    last_seal=item.get("lbt") if pool_source_good else None
    if open_count is None or not last_seal or not first_seal or last_seal<first_seal:
        reseal_gate=PENDING
        reseal_evidence="待核验，未取得有序回封或字段有效证据"
    elif open_count==0:
        reseal_gate=FAIL
        reseal_evidence="东方财富T日开板次数0，末封与收盘价格已核"
    elif last_seal>first_seal:
        reseal_gate=PASS
        reseal_evidence="东方财富T日开板次数与末封，独立行情复核收盘=涨停价"
    else:
        reseal_gate=PENDING
        reseal_evidence="开板次数与封板时间顺序不一致"
    minute_path = minute_reseal(code, q["upper"] if tpass else None)
    if minute_path and reseal_gate != PASS:
        reseal_gate=PASS
        reseal_evidence="新浪T日三个不同已结束1分钟K线的有序价格路径代理"
    elif minute_path:
        reseal_evidence+="；新浪T日1分钟价格路径独立验证"
    eff=[d for d in dates if d<=T]
    d60=eff[-60:]
    ma60=sum(D(adj[d]["close"]) for d in d60)/60 if len(d60)==60 and all(d in adj for d in d60) and period_contiguous(known_dates,d60[0],T) else None
    ma_prev=sum(D(adj[d]["close"]) for d in eff[-65:-5])/60 if len(eff)>=65 and all(d in adj for d in eff[-65:-5]) and period_contiguous(known_dates,eff[-65],eff[-6]) else None
    ma_gate=PENDING if ma60 is None else PASS if D(adj[T]["close"])>ma60 else FAIL
    atr=None;pmax=None
    p0=D(q["close"])/100 if tpass else None
    if len(eff)>=21 and all(d in adj for d in eff[-21:]) and period_contiguous(known_dates,eff[-21],T):
        values=[]
        for prior_date,current in zip(eff[-21:-1],eff[-20:]):
            h,l,prev=D(adj[current]["high"]),D(adj[current]["low"]),D(adj[prior_date]["close"])
            values.append(max(h-l,abs(h-prev),abs(l-prev)))
        atr=sum(values)/20
        if p0 is not None:
            atr*=p0/D(adj[T]["close"])
            pmax=(p0+D(".5")*atr).quantize(D(".01"),rounding=ROUND_FLOOR)
    statuses=dict(zip(ORDER,[state,low_gate,first_gate,turn_gate,vol_gate,reseal_gate,ma_gate]))
    if flags:
        core=FAIL
    else:
        core=FAIL if FAIL in statuses.values() else PENDING if PENDING in statuses.values() else PASS
    negatives=[s for s in ORDER if statuses[s]==FAIL]
    gaps=[s for s in ORDER if statuses[s]==PENDING]
    amount_basis=None
    avg_amount=None
    if len(eff)>=21:
        for label, data in (("东方财富未复权历史日线", em), ("搜狐历史日线", sohu)):
            if all(d in data and data[d]["amount"]>0 for d in eff[-21:-1]):
                avg_amount=sum(data[d]["amount"] for d in eff[-21:-1])/20
                amount_basis=label
                break
    assignment="D" if core==FAIL else "C"
    scope="风险警示/退市整理不纳入" if flags else "特殊复牌另列" if PREV in suspended_dates else "沪深主板普通A股"
    record={"code":code,"name":name,"scope":scope,"core":core,"group":assignment,**{k:v for k,v in statuses.items() if k!="MA60"},"MA60_gate":ma_gate,"conditions":statuses,"known_fails":negatives,"pending":gaps,
            "first_unique_fail":negatives[0] if negatives else None, "trial_count_verified":len(setups),
            "suspension_verified":PREV in suspended_dates, "suspension_source":suspension.get("source"),
            "triple_count_verified":sum(bool(s["triple"]) for s in setups),"trial_dates_vr":[[s["date"],s["vr20"]] for s in setups],
            "trial_max_vr20":max((s["vr20"] for s in setups),default=None),
            "trial_unknown_days":unknown,"forty_window_complete":forty_complete,
            "trial_window_start":detail[0]["date"] if detail else None,"trial_window_end":detail[-1]["date"] if detail else None,
            "L20":float(l20) if l20 is not None else None,"L20_pre":float(prelow) if prelow is not None else None,
            "l20_start":l20d[0] if l20d else None,"l20_pre_start":prelowd[0] if prelowd else None,
            "MA60":float(ma60) if ma60 is not None else None,"MA60_5slope":float(ma60/ma_prev-1) if ma60 and ma_prev else None,
            "MA60_first_date":d60[0] if len(d60)==60 else None, "ATR20_raw":float(atr) if atr is not None else None,
            "ATR20_first_TR_date":eff[-20] if len(eff)>=21 else None,
            "P0":float(p0) if p0 is not None else None,"Pmax":float(pmax) if pmax is not None else None,"BASE_line":float(p0) if p0 is not None else None,
            "Pmax_usable":bool(pmax is not None and p0 is not None and pmax>p0),
            "turnover_pct":float(turn) if turn is not None else None, "turnover_basis":"成交股数/行情流通A股，东财明细或腾讯，非有效自由流通",
            "prevolume_shares":raw.get(PREV,{}).get("volume"),"Tvolume_shares":raw.get(T,{}).get("volume"),
            "T_to_prev_volume":float(shares_ratio) if shares_ratio is not None else None,
            "volume_label":"倍量" if shares_ratio is not None and shares_ratio>=2 else "微放量" if shares_ratio is not None and shares_ratio>1 else None,
            "T_VR20":float(D(raw[T]["volume"])/D(median(raw[d]["volume"] for d in eff[-21:-1]))) if T in raw and len(eff)>=21 and period_contiguous(known_dates,eff[-21],T) else None,
            "T_amount_yuan":em.get(T,{}).get("amount",q["amount"] if q else None),"T_amount_source":"东方财富未复权历史日线" if T in em else "腾讯T日直接报价" if q else None,
            "previous20_amount_mean_yuan":avg_amount,"amount_average_source":amount_basis,
            "capacity_reference_yuan":avg_amount*.001 if avg_amount is not None else None,
            "first_seal":first_seal,"last_seal":last_seal,"opens":open_count,"reseal_evidence":reseal_evidence,"minute_reseal_path":minute_path,
            "nonflat":bool(T in raw and raw[T]["high"]>raw[T]["low"]),"vendor_continuous":item.get("lbc") if item else None,
            "vendor_rolling_board_label":item.get("zttj") if item else None,
            "T_pool_member":bool(item),"T_quote_timestamp":q["stamp"] if q else None,"T_Sina_Tencent_OHLC_volume_match":t_source_match,
            "T_upper_yuan":q["upper"]/100 if tpass else None,"T_prev_ref_yuan":q["prev_ref"]/100 if q else None,
            "previous_actual_close":raw.get(PREV,{}).get("close",0)/100 if PREV in raw else None,
            "prev_upper_reconstructed":prev_up/100 if prev_up else None,"prev_limit_evidence":prior_method,
            "prev_limit_from_frozen_direct":prev_direct_ok,
            "sina_rows":len(raw_sina),"sohu_rows":len(sohu),"eastmoney_rows":len(em),"effective_rows":len(dates),
            "effective_first_date":dates[0] if dates else None,"effective_last_date":dates[-1] if dates else None,
            "qfq_source":adjusted_source,"qfq_bridged_T":bridge,"qfq_volume_inconsistent_days":extreme_volume_mismatches,
            "qfq_volume_comparisons":len(volume_comparisons),"T_day_independent_sina_snapshot":bool(snapshot and q and all(cents(snapshot[f])==q[k] for f,k in (("trade","close"),("high","high"),("low","low"),("open","open"))))}
    return record, setups, detail, {"raw":raw,"qfq":adj,"sohu":sohu,"eastmoney":em}


def main():
    quotes=read("quotes.json",{}); u=read("universe.json",{})
    previous_quotes=cached("preceding_quotes_frozen",{})
    tpool, tgood, qdate=latest_pool(T)
    if not tgood or str(qdate) != DAY:
        raise RuntimeError("The current-session vendor archive did not verify its date and deduplicated total.")
    refreshed, refreshed_good, pdate=latest_pool(PREV)
    frozen_data=(cached("preceding_pool_frozen") or {}).get("data") or {}
    frozen_rows=frozen_data.get("pool") or []
    archive={x["c"]:x for x in frozen_rows}
    archive_good=(str(frozen_data.get("qdate"))==PREV.replace("-","")
                  and len(archive)==len(frozen_rows)==frozen_data.get("tc") and bool(archive))
    prior_same=archive==refreshed
    pp=archive if archive_good else refreshed
    pgood=archive_good or (refreshed_good and str(pdate)==PREV.replace("-",""))
    differences={"requested_date":PREV,"refresh_return_date":pdate,"raw_reported_count":
                 ((cached("pool_"+PREV.replace("-","")) or {}).get("data") or {}).get("tc"),
                 "returned_unique":len(refreshed),"archived_count":len(archive),"archive_qualified":archive_good,
                 "missing_from_refresh":sorted(archive.keys()-refreshed.keys()),
                 "extra_from_refresh":sorted(refreshed.keys()-archive.keys()),
                 "close_price_disagreement":[{"code":c,"archive_yuan":archive[c]["p"]/1000,
                                              "refresh_yuan":refreshed[c]["p"]/1000}
                                             for c in sorted(archive.keys()&refreshed.keys())
                                             if archive[c]["p"]!=refreshed[c]["p"]],
                 "decision":"采用具备真实日期的冻结池及逐股限价" if archive_good else "优先逐股前一日直报限价"}
    save(ROOT/"preceding_pool_comparison.json",differences)
    added={c for c,q in quotes.items() if q["upper"]>0 and q["close"]==q["upper"] and q["volume"]>0 and q["stamp"][8:]>="150000"}-tpool.keys()
    others=read("other_board_quotes.json",{})
    outside_added={c for c,q in others.items() if q["upper"]>0 and q["close"]==q["upper"] and q["volume"]>0
                   and q["stamp"][8:] >= "150000"}-tpool.keys()
    keys=sorted(tpool.keys()|added|outside_added)
    snapshot={r["code"]:r for r in u.get("sina_rows",[]) if MB.fullmatch(r["code"])}
    rows=[]; trials=[]; diagnostic=[]; joins={}
    for c in keys:
        if not MB.fullmatch(c):
            item=tpool.get(c)
            q=others.get(c)
            board="创业板" if c.startswith(("300","301")) else "科创板" if c.startswith("688") else "北交所" if c.startswith("92") else "其他"
            rows.append({"code":c,"name":q["name"] if q else item["n"],"scope":"20%等其他制度附表","board":board,
                         "core":None,"group":"另列","T_pool_member":bool(item),"P0":q["close"]/100 if q else int(item["p"])/1000,
                         "T_upper_yuan":q["upper"]/100 if q else None,"T_quote_timestamp":q["stamp"] if q else None})
            continue
        result,setups,detail,normalized=calc_one(c,tpool.get(c),quotes.get(c),pp,pgood,snapshot.get(c),previous_quotes.get(c))
        rows.append(result)
        trials.extend(setups)
        diagnostic.extend(detail)
        joins[c]=normalized
    save(ROOT/"screen_core.json",rows)
    save(ROOT/"normalized_histories.json",joins)
    csvout("setup_evidence.csv",trials)
    csvout("trial_window_all_rows.csv",diagnostic)
    csvout("sealed_scan_pre_risk.csv",rows)
    status={"T":T,"T_pool_response_date":qdate,"T_pool_unique_count":len(tpool),"T_pool_count_check":tgood,
            "prev_pool_resp_meta":pdate,"previous_pool_count":len(pp),"previous_frozen_same_records":prior_same,
            "previous_archive_qualified":archive_good,
            "previous_pool_refresh_unique":len(refreshed),
            "previous_pool_refresh_price_disagreements":len(differences["close_price_disagreement"]),
            "T_scan_union":len(rows),"T_direct_added":sorted(added),"T_other_direct_added":sorted(outside_added),"sina_mainboard_catalog":len(snapshot),
            "sina_mainboard_dated_quotes":len(set(snapshot)&set(quotes)),"mainboard_cached_catalog_extra_dated_quotes":len(set(quotes)-set(snapshot)),
            "revalidate_vendor_lbc_conflicts":[r["code"] for r in rows if r.get("vendor_continuous")==1 and r.get("首板")==FAIL],
            "normal_board_first_count":sum(r.get("首板")==PASS for r in rows),
            "core_counts":dict(Counter(r["core"] or "另列" for r in rows))}
    save(ROOT/"scope_core.json",status)
    print(json.dumps(status,ensure_ascii=False),flush=True)
    for r in rows:
        if r.get("首板")==PASS or r.get("core")==PENDING:
            print(r["code"],r["name"],r["core"],r["known_fails"],r["pending"],r.get("trial_dates_vr"),
                  "L20",r.get("L20"),"ret",r.get("T_to_prev_volume"),"Pmax",r.get("Pmax"))
if __name__=="__main__":
    main()
