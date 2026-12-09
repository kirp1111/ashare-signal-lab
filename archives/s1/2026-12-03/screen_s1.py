"""S1 core and position scan, one row per security and signal date."""
from bisect import bisect_right
from collections import Counter, defaultdict
from csv import DictWriter
from datetime import date, datetime
from decimal import Decimal, InvalidOperation, ROUND_FLOOR, ROUND_HALF_UP
from pathlib import Path
from statistics import median
import argparse
import json
import re
from acquire_s1 import RAW, OUT, T, TAU, BEGIN, MB, read, save, decode
from reference import MARKET, WINDOW
import market_inputs as inputs

D=Decimal
CENT=D("0.01")
NORMAL=D("1.10")
T_IDX=MARKET.index(T)
NEXT=MARKET[T_IDX+1]
inputs.load_directory()
BASE_SEC=inputs.KNOWN_MAIN
PREV_NAMES=inputs.old_name_changes()
ST_NAME=re.compile(r"^(?:\*?ST|PT|退市)|退$", re.I)
MANUAL_RESUMES={
    "002122":{"2026-11-23":"撤销风险警示后复牌"},
    "002872":{"2026-11-24":"撤销风险警示后复牌"},
    "600185":{"2026-11-26":"重大资产重组停牌后复牌"},
    "600567":{"2026-11-26":"重大事项停牌后复牌"},
    "000820":{"2026-11-26":"实施其他风险警示后复牌"},
    "000892":{"2026-11-24":"实施其他风险警示后复牌"},
    "000635":{"2026-11-24":"筹划重大资产重组停牌后复牌"},
    "603580":{"2026-11-24":"未如期刊登重要事项后复牌"},
}
MANUAL_HALTS={
    "002122":{"2026-11-20"}, "002872":{"2026-11-23"}, "002717":set(),
    "600567":{"2026-11-25"}, "000820":{"2026-11-25"}, "000892":{"2026-11-23"},
}


def as_decimal(value):
    if value is None or value=="":
        return None
    try:
        n=D(str(value))
    except InvalidOperation:
        return None
    return n if n.is_finite() else None


def qcent(value):
    return value.quantize(CENT,rounding=ROUND_HALF_UP)


def qfloor(value):
    return value.quantize(CENT,rounding=ROUND_FLOOR)


def as_num(x,digits=None):
    if x is None:
        return None
    return float(round(x,digits)) if digits is not None else float(x)


def dated_quotes(code):
    return inputs.authoritative_quote(code)


def raw_history(code):
    return inputs.stock(code)


def parse_raw(records):
    out, issues, duplicates= {},{},Counter()
    for obj in records:
        day=obj.get("day")
        if not day or day<BEGIN or day>T:
            continue
        if day not in MARKET:
            issues[day]="非交易日记录"
            continue
        decimals=[as_decimal(obj.get(k)) for k in ("open","high","low","close","volume")]
        if any(v is None for v in decimals):
            issues[day]="OHLCV空值或非数"
            continue
        o,h,l,c,v=decimals
        if v==0:
            issues[day]="源记录成交0"
            continue
        if v!=v.to_integral_value() or not (v>0 and 0<l<=min(o,c)<=max(o,c)<=h):
            issues[day]="OHLC范围、正价或成交量单位校验失败"
            continue
        amount=as_decimal(obj.get("amount"))
        row={"o":o,"h":h,"l":l,"c":c,"v":int(v),"amount":amount if amount and amount>0 else None,
             "reference_raw":as_decimal(obj.get("reference_raw")),"volume_error":obj.get("volume_error",0),
             "volume_origin":obj.get("volume_origin",obj.get("origin")),"price_match":obj.get("price_match"),
             "secondary_volume_conflict":obj.get("secondary_volume_conflict",False)}
        if day in out:
            duplicates[day]+=1
            if row!=out[day]:
                issues[day]="重复日期OHLCV冲突"
        out[day]=row
    for day in set(out)&set(issues):
        if issues[day]=="重复日期OHLCV冲突":
            del out[day]
    return out, issues, duplicates


def clean_name(name):
    return str(name or "").replace(" ","").replace("　","")


def adjusted_by_action(bars, actions):
    out, scales, refs= {},{},{}
    issues=[]
    product=D(1)
    for day in sorted(bars, reverse=True):
        scales[day]=product
        out[day]={k:bars[day][k]*product for k in "ohlc"}
        if day not in actions:
            continue
        i=bisect_right(MARKET,day)-1
        if not i or not (p:=bars.get(MARKET[i-1])):
            issues.append("除权息基准日缺失:"+day)
            continue
        e=actions[day]
        cash=as_decimal(e.get("PRETAX_BONUS_RMB")) or D(0)
        share=as_decimal(e.get("BONUS_IT_RATIO"))
        if share is None:
            share=sum((as_decimal(e.get(k)) or D(0) for k in ("BONUS_RATIO","IT_RATIO")), D(0))
        unrounded=(p["c"]-cash/10)/(1+share/10)
        if unrounded<=0:
            issues.append("除权参考价不可用:"+day)
            continue
        refs[day]=qcent(unrounded)
        product*=unrounded/p["c"]
    missed=set(actions)-set(bars)
    issues.extend("除权日无有效行情:"+d for d in sorted(missed) if d>min(bars,default=T))
    return out,scales,refs,issues


def parse_factors(code):
    paths=[RAW/"factors"/(code+".json")]
    for p in paths:
        d=read(p)
        if d:
            return {k:D(str(v)) for k,v in d.items()}
    return {}


def apply_factors(raw, factors):
    keys=sorted(factors)
    target=bisect_right(keys,T)-1
    if target<0:
        return {},{}
    adjusted,scale={},{}
    for day,bar in raw.items():
        i=bisect_right(keys,day)-1
        if i<0:
            continue
        factor=factors[keys[target]]/factors[keys[i]]
        scale[day]=factor
        adjusted[day]={k:bar[k]*factor for k in "ohlc"}
    return adjusted,scale


def canonical_date(value):
    raw=str(value or "")[:10]
    return f"{raw[:4]}-{raw[4:6]}-{raw[6:8]}" if len(raw)==8 and raw.isdigit() else raw if len(raw)==10 else ""


def market_context():
    official_sz=read(OUT/"sz_list.json",{}).get("records",[])
    official_sh=read(OUT/"sh_list.json",{}).get("records",[])
    sh={}
    for row in official_sh:
        if str(row.get("DELIST_DATE") or "").replace("-","") not in ("","0") and str(row["DELIST_DATE"]).replace("-","")<WINDOW[0].replace("-",""):
            continue
        c=str(row.get("A_STOCK_CODE") or row.get("SECURITY_CODE_A") or row.get("COMPANY_CODE",""))
        if MB.fullmatch(c):
            sh[c]=(row.get("SECURITY_ABBR_A") or row.get("SECURITY_ABBR") or row.get("COMPANY_ABBR"),
                   canonical_date(row.get("LISTING_DATE") or row.get("LISTING_DATE_A") or row.get("LIST_DATE")))
    sz={r["A股代码"]:(r["A股简称"],r["A股上市日期"][:10]) for r in official_sz
        if r.get("板块")=="主板" and MB.fullmatch(r.get("A股代码",""))}
    ipo={r["SECURITY_CODE"]:str(r["LISTING_DATE"])[:10]
         for r in read(OUT/"ipo.json",{}).get("records",[]) if MB.fullmatch(r["SECURITY_CODE"])}
    listings={c:src[1] for c,src in (sh|sz).items() if src[1]}
    listings.update(ipo)
    scope=BASE_SEC|{c:row[0] for c,row in (sh|sz).items() if row[0]}
    names=defaultdict(list)
    for r in read(OUT/"sz_changes.json",{}).get("records",[]):
        d=r.get("变更日期","")[:10]
        c=r.get("证券代码","")
        if d>=WINDOW[0] and d<=T and MB.fullmatch(c):
            names[c].append((d,r.get("变更前简称",""),r.get("变更后简称","")))
    halts=defaultdict(set,MANUAL_HALTS)
    resumes=defaultdict(dict,MANUAL_RESUMES)
    for day, report in read(OUT/"stops.json",{}).items():
        for event in report.get("records",[]):
            c=event.get("SECURITY_CODE")
            if c not in scope:
                continue
            start=str(event.get("SUSPEND_START_DATE") or "")[:10]
            end=str(event.get("PREDICT_RESUME_DATE") or event.get("EXPECTED_RESUME_DATE") or "")[:10]
            period=str(event.get("SUSPEND_EXPIRE") or event.get("SUSPEND_PERIOD") or "")
            local_end=str(event.get("SUSPEND_END_TIME") or "")[:10]
            within_halt=(day<end) if end else (not local_end or day<=local_end)
            if start and start<=day and within_halt and not any(p in period for p in ("小时","分钟","盘中")):
                halts[c].add(day)
            if end==day and start and start<end and not any(p in period for p in ("小时","分钟","盘中")):
                resumes[c][day]=event.get("SUSPEND_REASON") or "交易状态表显示复牌"
    ameta=read(OUT/"actions.json",{})
    actions=defaultdict(dict)
    for r in ameta.get("events",[]):
        actions[r["SECURITY_CODE"]][r["EX_DIVIDEND_DATE"][:10]]=r
    return scope,listings,names,halts,resumes,actions,ameta,sh,sz


def name_on(current, changes, day):
    for effective,old,new in sorted(changes,reverse=True):
        if day<effective:
            current=old
    return clean_name(current)


def day_slice(end,n):
    i=MARKET.index(end)
    return MARKET[i-n+1:i+1]


def gaps(window, observed, halted, list_date):
    return [s for s in window if s not in observed and s not in halted and (not list_date or s>=list_date)]


def prior_qty(day,asof,bars,actions,key="v"):
    shares=D(bars[day][key])
    for effect, event in actions.items():
        if day<effect<=asof:
            split=as_decimal(event.get("BONUS_IT_RATIO"))
            if split is None:
                split=sum((as_decimal(event.get(k)) or D(0) for k in ("BONUS_RATIO","IT_RATIO")),D(0))
            if split:
                shares*=1+split/10
    return shares


def source_name(source):
    return {"sina":"新浪历史OHLCV","sina_vip":"新浪VIP历史OHLCV","sina_open":"新浪OpenAPI历史OHLCV",
            "sina_money":"新浪财经CN_MarketData","tx_day_fallback":"腾讯历史OHLCV（成交量为手，已转股）"}.get(source,source)


def assemble_stock(code,name,listing,changes,halted,resumes,actions,ameta,partial):
    feed,source=raw_history(code)
    if partial and not feed:
        return []
    bars,issues,dups=parse_raw(feed)
    q=dated_quotes(code)
    current=clean_name(q["name"] if q and q.get("name") else name)
    dates=sorted(bars)
    action_adj,action_scales,exref,adj_errors=adjusted_by_action(bars,actions)
    factors=parse_factors(code)
    if factors:
        adjusted,scales=apply_factors(bars,factors)
    else:
        adjusted,scales=action_adj,action_scales
    cross_current=bars.get(T,{}).get("price_match")
    if q and as_decimal(q.get("volume")) and T in bars:
        last=bars[T]
        exact_quote=all(last[k]==as_decimal(q[field]) for k,field in zip("ohlc",("open","high","low","close")))
        cross_current=bool(exact_quote and cross_current is not False)
    out=[]
    for day in WINDOW:
        day_i=MARKET.index(day); previous=MARKET[day_i-1]
        dname=PREV_NAMES.get(code,{}).get(day) or name_on(current,changes,day)
        row={"code":code,"name":current,"name_on_D":dname,"D":day,"T":T,"tau":TAU.isoformat(),
             "first_valid_plan":MARKET[day_i+1],"expiry":MARKET[day_i+5],
             "remaining_sessions":day_i+5-T_IDX,"next_session":NEXT,
             "source":source_name(source),"history_valid_days":len(dates),
             "earliest_valid_entry":min(dates,default=None),"latest_valid_entry":max(dates,default=None),
             "raw_issue_at_D":issues.get(day),"duplicate_D_rows":dups.get(day,0),
             "T_independent_four_prices_match":cross_current,"holding_risk_status":None,"notes":""}
        out.append(row)
        if ST_NAME.search(dname):
            row.update(scope="ST、退市整理或其他警示",action="另列",core_status="OUT_SCOPE")
            continue
        if listing and listing>day:
            row.update(scope="当日尚未上市",action="另列",core_status="OUT_SCOPE")
            continue
        if listing in MARKET and 0<=day_i-MARKET.index(listing)<5:
            row.update(scope="IPO首5个市场交易日无涨跌幅",action="另列",core_status="OUT_SCOPE")
            continue
        if day in resumes:
            row.update(scope="特殊复牌",action="另列",core_status="OUT_SCOPE",notes=resumes[day])
            continue
        if day in halted and day not in bars:
            row.update(scope="停牌有外部记录",action="另列",core_status="OUT_SCOPE")
            continue
        if day==T and q and (as_decimal(q.get("upper")) or 0)<=0 and (as_decimal(q.get("prev_ref")) or 0)>0:
            row.update(scope="供源未显示正常10%限价",action="另列",core_status="OUT_SCOPE")
            continue
        row["scope"]="适用普通10%主板"
        row.update(core_volume="PENDING",core_bull_nonlimit="PENDING",core_break="PENDING",
                   core_status="PENDING",action="C2",reason="行情缺失或规则待核")
        if day not in bars:
            row["reason"]=issues.get(day,"信号日未获有效成交日线或停复牌证据")
            if day==T and q and (as_decimal(q.get("volume")) or 0)>0 and (as_decimal(q.get("upper")) or 0)>0:
                qo,qc,qu=(as_decimal(q[k]) for k in ("open","close","upper"))
                if qc<=qo or qc==qu:
                    row.update(open_raw=as_num(qo),close_raw=as_num(qc),upper_raw=as_num(qu),
                        core_bull_nonlimit="FAIL",core_status="FAIL",action="D",
                        reason="收盘报价显示非阳线或收盘涨停，历史窗口仍待核",
                        upper_source=q.get("provider","日终报价")+"直接涨停价")
            continue
        b=bars[day]
        prior=[d for d in dates if d<day]
        vr_dates=prior[-20:]
        five=prior[-5:]
        vol_gaps=gaps(MARKET[MARKET.index(vr_dates[0]):day_i],bars,halted,listing) if vr_dates else []
        h_gaps=gaps(MARKET[MARKET.index(five[0]):day_i],bars,halted,listing) if five else []
        volumes=[prior_qty(x,day,bars,actions) for x in vr_dates]
        errors=[prior_qty(x,day,bars,actions,"volume_error") for x in vr_dates]
        median_volume=median(volumes) if len(volumes)==20 else None
        vr=D(b["v"])/median_volume if median_volume and median_volume>0 else None
        vr_low=vr_high=None
        if vr is not None and not vol_gaps and ameta.get("complete"):
            mlo=median(max(D(1),v-e) for v,e in zip(volumes,errors))
            mhi=median(v+e for v,e in zip(volumes,errors))
            vr_low=max(D(1),D(b["v"])-b["volume_error"])/mhi
            vr_high=(D(b["v"])+b["volume_error"])/mlo
            row["core_volume"]="PASS" if vr_low>=3 else "FAIL" if vr_high<3 else "PENDING"

        ref=b.get("reference_raw")
        expected=exref.get(day) if day in actions else bars[prior[-1]]["c"] if prior else None
        if day not in actions and prior and not gaps(MARKET[MARKET.index(prior[-1])+1:day_i],bars,halted,listing):
            exact_expected=expected
        elif day in actions:
            exact_expected=expected
        else:
            exact_expected=None
        flags=[]
        limit_label=None
        up=None
        if day==T and q and as_decimal(q.get("prev_ref")) and as_decimal(q.get("upper")):
            direct_ref=as_decimal(q["prev_ref"])
            direct_up=as_decimal(q["upper"])
            if qcent(direct_ref*NORMAL)==direct_up and (ref is None or ref==direct_ref):
                ref,up=direct_ref,direct_up
                limit_label=q.get("provider","日终报价")+"直接涨停价与规则核对"
            else:
                flags.append("直接限价与普通10%规则、日线参考价不一致")
        if up is None and not flags:
            if ref and exact_expected and ref!=exact_expected:
                flags.append("行情昨结与前收或除权复算不一致")
            elif ref and ref>0 and (ameta.get("complete") or exact_expected is not None):
                up=qcent(ref*NORMAL)
                limit_label="日线涨跌额反推参考价并按交易所规则复算"
            elif exact_expected and exact_expected>0 and ameta.get("complete"):
                ref=exact_expected
                up=qcent(ref*NORMAL)
                limit_label="前收或除权参考价按交易所规则复算"
        conflict=b["price_match"] is False or (day==T and cross_current is False)
        if b["c"]<=b["o"] and not conflict:
            row["core_bull_nonlimit"]="FAIL"
        elif up is not None and b["c"]==up and not conflict:
            row["core_bull_nonlimit"]="FAIL"
        elif up is not None and b["o"]<b["c"]<up and b["h"]<=up and not conflict:
            row["core_bull_nonlimit"]="PASS"
        adjb=adjusted.get(day)
        possible_h5=len(five)==5 and adjb and all(x in adjusted for x in five)
        h5=max(adjusted[x]["h"] for x in five) if possible_h5 else None
        adj_ok=bool(factors) or bool(ameta.get("complete") and not any(five and e.split(":")[-1]>=five[0] and e.split(":")[-1]<=day for e in adj_errors))
        if h5 is not None and not h_gaps and adj_ok and not conflict:
            row["core_break"]="PASS" if adjb["c"]>h5 else "FAIL"
        state=[row[k] for k in ("core_volume","core_bull_nonlimit","core_break")]
        core="FAIL" if "FAIL" in state else "PASS" if all(s=="PASS" for s in state) else "PENDING"
        key_labels=["VR20","阳线且未收涨停","收盘突破前5有效日最高"]
        row.update(core_status=core,
                   reason="；".join(k+"="+v for k,v in zip(key_labels,state) if v!="PASS"),
                   action="D" if core=="FAIL" else "C2" if core=="PENDING" else "C1")
        row.update(volume_shares=b["v"],volume_origin=b["volume_origin"],volume_error_shares=b["volume_error"],
                   amount_yuan=as_num(b["amount"]),vr20_lower=as_num(vr_low,8),vr20_upper=as_num(vr_high,8),
                   price_source_conflict=conflict,secondary_volume_conflict=b["secondary_volume_conflict"],
                   limit_reference_flags="；".join(flags),vr20_median=as_num(median_volume),vr20=as_num(vr,8),open_raw=as_num(b["o"]),
                   close_raw=as_num(b["c"]),high_raw=as_num(b["h"]),low_raw=as_num(b["l"]),upper_raw=as_num(up),
                   upper_source=limit_label,price_reference_raw=as_num(ref),
                   high_touched_limit=bool(up and b["h"]==up and b["c"]<up),
                   close_adjusted=as_num(adjb["c"],8) if adjb else None,h5_adjusted=as_num(h5,8),
                   adjusted_source="新浪前复权因子锚定T" if factors else "分红送转除权参考价锚定T",
                   volume20_first=vr_dates[0] if vr_dates else None,volume20_unresolved_market_days=",".join(vol_gaps),
                   volume20_market_span=day_i-MARKET.index(vr_dates[0]) if vr_dates else None,
                   h5_first=five[0] if five else None,h5_market_span=day_i-MARKET.index(five[0]) if five else None,
                   h5_unresolved_market_days=",".join(h_gaps),data_field_complete=all(s!="PENDING" for s in state),
                   T_actual_v=b["v"] if day==T else None)
        # A missing baseline still allows the known prices and quality fields to be reported.
        if core=="FAIL":
            continue
        if b["h"]>b["l"]:
            row["CLV"]=as_num((b["c"]-b["l"])/(b["h"]-b["l"]),6)
            row["upper_wick_ratio"]=as_num((b["h"]-max(b["o"],b["c"]))/(b["h"]-b["l"]),6)
        for label,end in (("l20",day),("l20_pre",previous)):
            span=day_slice(end,20)
            missing=gaps(span,adjusted,halted,listing)
            low=min((adjusted[x]["l"] for x in span if x in adjusted),default=None)
            ratio=(adjusted[end]["c"]/low-1) if end in adjusted and low is not None and not missing else None
            row.update({label:as_num(ratio,8),label+"_window_start":span[0],label+"_window_low":as_num(low,8),
                        label+"_unknown":",".join(missing) if missing else ("前一市场日无有效成交" if end not in adjusted else "")})
            if label=="l20":
                row["position"]="待核" if ratio is None else "标准" if ratio<=D(".30") else "边缘" if ratio<=D(".40") else "高位仅观察"
        risk_dates=(prior+[day])[-21:]
        u=risk_dates[0]
        atr_gaps=gaps(MARKET[MARKET.index(u):day_i+1],bars,halted,listing)
        true_ranges=[]
        if len(risk_dates)==21 and not atr_gaps and all(x in adjusted for x in risk_dates):
            for before,now in zip(risk_dates,risk_dates[1:]):
                y=adjusted[now]
                c0=adjusted[before]["c"]
                true_ranges.append(max(y["h"]-y["l"],abs(y["h"]-c0),abs(y["l"]-c0)))
        atr_basis=sum(true_ranges,D(0))/20 if true_ranges else None
        amount20=[bars[x]["amount"] for x in risk_dates[-20:] if bars[x]["amount"] is not None]
        historical_amount20=sum(amount20,D(0))/20 if len(amount20)==20 and len(risk_dates)>=20 and not atr_gaps else None
        atr=atr_basis/scales[day] if atr_basis is not None else None
        pmax=qfloor(b["c"]+D(".5")*atr) if atr is not None else None
        trade_p1=qcent(b["c"]*scales[day]) if day in scales else None
        trade_s0=qcent(b["o"]*scales[day]) if day in scales else None
        trade_max=qfloor((b["c"]+D(".5")*atr)*scales[day]) if atr is not None else None
        to_review=[d for d in MARKET[day_i+1:T_IDX+1] if d not in halted and d not in bars]
        below=[d for d in dates if d>day and d in scales and day in scales
               and bars[d]["l"]<qcent(b["o"]*scales[day]/scales[d])]
        if any(bars[d]["price_match"] is False for d in dates if d>day):
            to_review=sorted(set(to_review)|{d for d in dates if d>day and bars[d]["price_match"] is False})
        repaired=bool(below and T in adjusted and adjb and adjusted[T]["c"]>=adjb["o"])
        pullback=next((d for d in dates if d>day and d in adjusted and adjb and adjusted[d]["c"]<adjb["c"]),None)
        pullback_volume=(prior_qty(pullback,pullback,bars,actions)/prior_qty(day,pullback,bars,actions)) if pullback else None
        row.update(P1_D=as_num(b["c"]),S0_D=as_num(b["o"]),Pmax_D=as_num(pmax),ATR20_raw=as_num(atr,8),
                   P1=as_num(trade_p1),S0=as_num(trade_s0),Pmax=as_num(trade_max),
                   ATR20_first=risk_dates[1] if len(risk_dates)==21 else None,
                   ATR20_market_span=day_i-MARKET.index(risk_dates[1])+1 if len(risk_dates)==21 else None,
                   ATR20_market_span_with_prev=day_i-MARKET.index(u)+1,ATR20_prevclose_first=u,
                   ATR20_unknown=",".join(atr_gaps),amount20_mean_yuan=as_num(historical_amount20),min_low_cross_dates=",".join(below),
                   adjusted_close_T=as_num(adjusted[T]["c"],8) if T in adjusted else None,
                   next_position_reference_scale=as_num(scales.get(day),12),
                   after_D_unknown_days=",".join(to_review),support_repaired_T=repaired,
                   retreat_day=pullback,retreat_volume_ratio=as_num(pullback_volume,6),
                   signal_session_T_change_limit=as_num(NORMAL-1),corp_action_D_to_T=",".join(sorted(x for x in actions if day<x<=T)),
                   validity="新信号待触发" if day==T else "分钟待核" if below or to_review else "日低未破结构线")
        if core=="PASS" and (not trade_p1 or not trade_max or trade_max<=trade_p1 or
                             row["position"]=="待核" or (day!=T and row["validity"]=="分钟待核")):
            row.update(action="C2",reason="旧信号分钟或位置、价格计划待核")
    return out


def write_csv(path, data):
    columns=list(dict.fromkeys(k for row in data for k in row))
    with path.open("w",encoding="utf-8-sig",newline="") as f:
        writer=DictWriter(f,fieldnames=columns)
        writer.writeheader()
        writer.writerows(data)


def scan(partial=False):
    global read_index
    read_index=read(OUT/"history_index.json",{})
    scope,listings,names,halts,resumes,actions,ameta,sh,sz=market_context()
    if partial:
        manifest=set()
        for p in [RAW/"em_daily",RAW/"sina",RAW/"sina_vip"]:
            manifest|={v.stem for v in p.glob("*.json") if len(v.stem)==6}
        scope={c:n for c,n in scope.items() if c in manifest}
    rows=[]
    for c,n in sorted(scope.items()):
        rows.extend(assemble_stock(c,n,listings.get(c),names[c],halts[c],resumes[c],actions[c],ameta,partial))
    pool=[r for r in rows if r["scope"]=="适用普通10%主板"]
    counts=Counter((r["D"],r["core_status"]) for r in rows)
    form={day:{status:counts[(day,status)] for status in ("PASS","FAIL","PENDING","OUT_SCOPE")} for day in WINDOW}
    stats={"T":T,"tau":TAU.isoformat(),"days":WINDOW,"T_plus1":NEXT,
           "scope_mainboard_codes":len(scope),"in_scope_code_day_rows":len(pool),
           "with_valid_bars_on_D":sum(r.get("volume_shares",0)>0 for r in pool),
           "codes_with_history":len({r["code"] for r in rows if r["history_valid_days"]}),
           "codes_with_at_least90":len({r["code"] for r in rows if r["history_valid_days"]>=90}),
           "by_day":form,"corporate_action_calendar_complete":bool(ameta.get("complete")),
           "sse_official_count":len(sh),"szse_official_count":len(sz),
           "sse_sina_count":sum(c.startswith("6") for c in BASE_SEC),"szse_sina_count":sum(c.startswith("0") for c in BASE_SEC),
           "core_three_fields_complete":sum(r.get("data_field_complete",False) for r in pool),
           "core_distinct_codes":len({r["code"] for r in pool if r["core_status"]=="PASS"}),
           "T_cross_check_disagreement":len({r["code"] for r in rows if r["T_independent_four_prices_match"] is False})}
    prefix="partial_" if partial else ""
    save(OUT/(prefix+"scan.json"),rows)
    save(OUT/(prefix+"stats.json"),stats)
    write_csv(OUT/(prefix+"scan.csv"),rows)
    print(json.dumps(stats,ensure_ascii=False,indent=2),flush=True)

if __name__=="__main__":
    p=argparse.ArgumentParser()
    p.add_argument("--partial",action="store_true")
    scan(p.parse_args().partial)
