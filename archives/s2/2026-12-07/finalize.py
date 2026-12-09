"""Build the frozen S2 shortlist, evidence report, source ledger and replay archive."""
from collections import Counter
from datetime import datetime
from decimal import Decimal
from pathlib import Path
import csv
import hashlib
import json
import math
import re
import zipfile

from acquire import CN, DAY, MB, RAW, ROOT, T, PREV, cached, save, sessions
from acquire_ann import stamp
from screen import ORDER, csvout, read

CONTEXT=read("run_context.json")
TAU=datetime.fromisoformat(CONTEXT["tau"])
SCAN=read("screen_core.json")
SCOPE=read("scope_core.json")
UNIVERSE=read("universe.json")
QUOTES=read("quotes.json")
OTHER_QUOTES=read("other_board_quotes.json",{})
COVERAGE=read("coverage_validation.json",{})
CHECK=read("independent_recheck.json",{})
MANUAL=read("verified_risks.json",{})
POOL={a["c"]:a for a in cached("pool_"+DAY)["data"]["pool"]}
AB=["A","B"]
NEXT=CONTEXT["T_plus_1"]
SELL=CONTEXT["T_plus_2"]
MAIN="沪深主板普通A股"
LOOKBACK=sessions("2026-10-01",T)[-20]
assert TAU.date().isoformat()==T and TAU.hour>=15
assert len(SCAN)==len({r["code"] for r in SCAN})
assert SCOPE["T_pool_count_check"] and SCOPE["previous_archive_qualified"]
assert SCOPE["T_pool_response_date"]==int(DAY)
assert all(x["stamp"][:8]==DAY for x in QUOTES.values())
assert CONTEXT["T_plus_1"]==sessions(T,SELL)[1]

def num(value, digits=2):
    return "NA" if value is None or value=="NA" else f"{float(value):,.{digits}f}"


def pct(value):
    return "NA" if value is None or value=="NA" else num(100*float(value))+"%"


def time6(value):
    x=f"{value:06d}" if value is not None else ""
    return ":".join((x[:2],x[2:4],x[4:])) if x else "NA"


def table(columns, values):
    def line(row):
        return "| "+" | ".join(str(c).replace("|","／").replace("\n"," ") for c in row)+" |"
    return "\n".join([line(columns),line(["---"]*len(columns)),*(line(r) for r in values)])+"\n"


def load_trials():
    with (ROOT/"setup_evidence.csv").open(encoding="utf-8-sig",newline="") as f:
        return list(csv.DictReader(f))


def conditions_for(row, source, verification):
    code=row["code"]
    row.update(announcement_cutoff=CONTEXT["tau"],verified_risk=None,trigger="不参与",decision="")
    if row["group"]=="另列":
        row["decision"]="其他制度单列"
        return
    if row["core"]=="FAIL":
        row["decision"]="D 不符合"
        return
    if row["core"]=="PENDING":
        row["observation_type"]="关键条件待核"
        row["decision"]="C 观察"
        return
    notes=MANUAL.get(code,{})
    if notes.get("major_risk") is True:
        row.update(group="D",decision="D 已核实重大风险",verified_risk=notes)
        return
    reviewed=source.get("review_targets",[])
    document_ids={a["id"] for a in reviewed if a.get("text_file")}
    supplemental=notes.get("supplemental_gaps",{})
    pdf_ok=(bool(reviewed) and source.get("latest_official_periodic_id") in document_ids
            and all(ident in document_ids for ident,_ in notes.get("facts",[]))
            and all(a.get("text_file") or a["id"] in supplemental for a in reviewed))
    official=source.get("corporate_index",{})
    review_ok=((official.get("complete") or official.get("recent_complete")) and source.get("vendor_complete")
               and source.get("latest_official_periodic_id") and not source.get("unknown_T_time_ids")
               and source.get("asof")==CONTEXT["tau"] and pdf_ok and notes.get("completed"))
    issues=[]
    if not review_ok:
        issues.append("截至资料截止时点的原文、最新定期报告或重要风险核查待核")
    if verification.get("status")!="通过":
        issues.extend(verification.get("critical_issues",["独立量价复算待核"]))
    if not row["Pmax_usable"]:
        issues.append("ATR或有效买价区间待核")
    if issues:
        row.update(observation_type="核心已中、执行受限",observation_issues=issues,decision="C 观察")
        return
    if notes.get("float_a_shares"):
        turn=100*row["Tvolume_shares"]/notes["float_a_shares"]
        row["disclosed_float_shares"]=notes["float_a_shares"]
        row["turnover_float_recheck"]=turn
        if abs(turn-row["turnover_pct"])>=.005:
            row.update(observation_type="核心已中、执行受限",observation_issues=["公告流通股复算与行情换手差异待核"],decision="C 观察")
            return
    edge=row["L20"]>.30
    bounded=notes.get("bounded",[])
    group="B" if edge or bounded else "A"
    p0,pmax=(num(row[k]) for k in ("P0","Pmax"))
    row.update(group=group,decision="B 条件小仓" if group=="B" else "A 条件执行",
               trigger="待触发，待账户和盘口核验",verified_risk=notes,
               grade_reasons=(["L20大于30%且不超过40%"] if edge else [])+bounded,
               base_branch="BASE",position_cap_pct_E=.5 if group=="B" else 1,
               buy_conditions=f"{NEXT}同一连续竞价段两根连续已结束1分钟收盘均>{p0}且均有成交，第二根结束后60秒内仍在连续竞价且{p0}<真实报价≤{pmax}，并核验当日限价、申报范围、盘口和账户",
               cancel_conditions=f"报价回到{p0}及以下或60秒窗口结束，本次确认失效。超过{pmax}先等待回价并重新确认。重大风险、交易受限、重复持仓或在途委托取消，当天未触发过期",
               exit_conditions=f"BASE，买入后已结束1分钟收盘<{p0}标记结构失效，同日新仓不可常规卖出，最早{SELL}按真实可卖条件处理",
               source_summary="东方财富封板明细、腾讯T日直报限价、新浪原始日线与分时、复权日线、巨潮公告原文")
    assert row["BASE_line"]==row["P0"] and row["Pmax"]>row["P0"]


def build():
    output={}
    announcement_rows=[]
    for row in SCAN:
        code=row["code"]
        source=read(f"risk_sources_{code}.json",{})
        conditions_for(row,source,CHECK.get(code,{}))
        if source:
            output[code]=source
            announcement_rows.extend({**a,"review_asof":source["asof"]} for a in source["review_targets"])
        q=QUOTES.get(code) or OTHER_QUOTES.get(code)
        row["T_direct_sealed"]=bool(q and q["volume"]>0 and q["close"]==q["upper"]>0 and q["stamp"][8:]>="150000") if q else None
        row["T_provider_industry"]=POOL.get(code,{}).get("hybk")
    groups={g:[r for r in SCAN if r["group"]==g] for g in ["A","B","C","D","另列"]}
    eligible=[x for x in SCAN if x["scope"]==MAIN]
    confirmed=[x for x in eligible if x.get("首板")=="PASS"]
    funnel=[]; in_scope=eligible
    for gate in ORDER:
        counts=Counter(x["conditions"][gate] for x in in_scope)
        funnel.append({"gate":gate,"input":len(in_scope),**{s:counts[s] for s in ("PASS","FAIL","PENDING")}})
        in_scope=[x for x in in_scope if x["conditions"][gate]=="PASS"]
    assert {r["code"] for r in in_scope}=={r["code"] for r in eligible if r["core"]=="PASS"}
    assert all(r["core"]=="PASS" for k in AB for r in groups[k])
    assert all(r["group"]=="D" for r in eligible if r["core"]=="FAIL")
    assert all(r["group"]=="C" for r in eligible if r["core"]=="PENDING")
    assert not any(r["core"] is None for r in eligible)
    csvout(f"S2_{DAY}_sealed_scan.csv",SCAN)
    candidate_fields = ["code","name","group","core","conditions","known_fails","pending","trial_dates_vr",
                        "L20","L20_pre","turnover_pct","T_to_prev_volume","MA60","reseal_evidence","P0","Pmax",
                        "BASE_line","buy_conditions","cancel_conditions","exit_conditions","announcement_cutoff","trigger"]
    csvout(f"S2_{DAY}_candidates.csv",[r for g in ("A","B","C") for r in groups[g]],candidate_fields)
    csvout("funnel.csv",funnel)
    csvout("announcement_review.csv",announcement_rows)
    fail=[]; meta=[]
    for file in sorted(RAW.rglob("*.meta.json")):
        record=json.loads(file.read_text())
        item={"cache_metadata":str(file.relative_to(RAW)),**record}
        meta.append(item)
        if record.get("failed"):
            fail.append(item)
    for file in sorted(RAW.glob("cninfo_precise_*json")):
        if not file.name.endswith(".meta.json") and not json.loads(file.read_text()).get("totalAnnouncement"):
            fail.append({"cache_metadata":file.name,"failed":True,"reason":"旧候选orgId查询空。通过代码/简称发现精确orgId后重新取数"})
    csvout("sources.csv",meta)
    csvout("source_failures.csv",fail)
    save(ROOT/"final_sample.json",{"context":CONTEXT,"scope":SCOPE,"counts":{g:len(x) for g,x in groups.items()},
         "normal_board":{"sealed":len(eligible),"identified_first":len(confirmed),"completely_evaluated_first":sum(not x["pending"] for x in confirmed),
         "confirmed_first_statuses":dict(Counter(r["core"] for r in confirmed))},"groups":groups,"funnel":funnel})
    render(groups,eligible,confirmed,funnel,output,len(fail))


def render(groups,eligible,confirmed,funnel,sources,source_failure_count):
    def group_line(g):
        rows=groups[g]
        return "、".join(f"{r['code']} {r['name']}" for r in rows) if rows else "0只"
    lines=[f"# {T} 两次试盘后首板启动 · S2_AI执行版1.1",table(["名单","股票"],[
        ["A 条件执行",group_line("A")],["B 条件小仓",group_line("B")],["C 观察",group_line("C")]]),
        f"**时间锚**　T为{T}，T−1为{PREV}，T+1为{NEXT}，T+2为{SELL}。北京时间资料截止{TAU:%Y-%m-%d %H:%M:%S}。日线和当日回封均按T期间的实际记录，公告按截止前可见时点处理。市场择时关闭，退出分支BASE。",
        "交易日历和制度见[上交所2026年休市安排](https://www.sse.com.cn/disclosure/announcement/general/c/c_20251222_10802507.shtml)、[深交所2026年休市安排](https://dataclouds.cninfo.com.cn/sjother2/regulatory/2025/20251222/50b258f0d89b4076b459eb746a7e100d.pdf)、[上交所2026年交易规则](https://www.sse.com.cn/lawandrules/sselawsrules2025/stocks/exchange/c/c_20260424_10816482.shtml)、[深交所2026年交易规则](https://docs.static.szse.cn/www/lawrules/rule/trade/W020260424690713155663.pdf)。",
        "## 名单证据"]
    trials=load_trials()
    for g in AB+["C"]:
        for r in groups[g]:
            code=r["code"]
            lines.append(f"### {g} · {code} {r['name']} · 核心{r['core']}")
            if g=="C":
                lines.append("观察原因　"+"；".join(r.get("observation_issues") or r.get("pending") or ["待核验"]))
            vr="、".join(f"{d} {num(x,4)}倍" for d,x in r["trial_dates_vr"]) or "NA"
            lines.append(table(["核心条件","状态","数值与证据"],[
                ["试盘",r["试盘"],vr],
                ["低位",r["低位"],f"L20 {pct(r['L20'])}，L20_pre {pct(r['L20_pre'])}"],
                ["首板",r["首板"],f"T原始收盘 {num(r['P0'])}元，直接涨停价 {num(r['T_upper_yuan'])}元。前一市场日原收盘 {num(r['previous_actual_close'])}元，上限 {num(r['prev_upper_reconstructed'])}元"],
                ["换手",r["换手"],num(r["turnover_pct"],4)+"%，成交股数／行情流通A股"],
                ["放量",r["放量"],f"{num(r['T_to_prev_volume'],4)}倍 {r.get('volume_label') or ''}，T日成交 {num(r['Tvolume_shares'],0)}股，前一市场日 {num(r['prevolume_shares'],0)}股"],
                ["回封",r["回封"],f"厂商开板 {r['opens'] if r['opens'] is not None else 'NA'}次，首封 {time6(r['first_seal'])}，末封 {time6(r['last_seal'])}。{r['reseal_evidence']}"],
                ["MA60",r["MA60_gate"],f"{num(r['MA60'],4)}元，起始 {r['MA60_first_date'] or 'NA'}，较5个有效日前 {pct(r['MA60_5slope'])}"]]))
            lines.append(f"40个有效日窗口 {r['trial_window_start']} 至 {r['trial_window_end']}，其中待核条目{r['trial_unknown_days']}。L20市场窗口 {r['l20_start']} 至 {T}，L20_pre市场窗口 {r['l20_pre_start']} 至 {PREV}。T量对前20有效日中位量 {num(r['T_VR20'],4)} 倍。")
            case_trials=[x for x in trials if x["code"]==code]
            if case_trials:
                def body_test(s):
                    if s['any_close_below_body']=='False':
                        return f"截至T从未收盘跌破实体下沿 {num(s['body_lower'])}元"
                    if s['any_close_below_body']=='True':
                        status='已修复' if s['recovered_at_T']=='True' else '仍未修复' if s['recovered_at_T']=='False' else '修复待核'
                        return f"{s['first_body_break']}首次收盘跌破实体下沿 {num(s['body_lower'])}元，至T{status}"
                    return f"实体下沿 {num(s['body_lower'])}元，完整路径待核"
                lines.append(table(["日期 / 距T有效日","当日股数 / 前20日中位股数","VR20 / H5 / 上限","收盘位置 / 上影占全幅","实体与回踩反例"],[
                    [f"{s['date']} / {s['effective_days_to_T']}",f"{num(s['volume_shares'],0)} / {num(s['vr20_base_shares'],1)}",
                     f"{num(s['vr20'],5)} / {num(s['h5'])} / {num(s['upper_reconstructed'])}",
                     f"{pct(s['closing_position'])} / {pct(s['upper_wick_ratio'])}",
                     body_test(s)+f"。首次回踩 {s['first_pullback_date']}，其量/试盘量 {pct(s['first_pullback_volume_ratio_to_setup'])}"]
                    for s in case_trials]))
                lines.append("首次回踩以随后首个收盘低于试盘收盘的有效日衡量。试盘是价格和成交量形态。")
            check=CHECK.get(code,{})
            if check.get("status")=="通过":
                lines.append(
                    f"独立复算确认 {check['n_overlap']} 根相同试盘，"
                    f"L20 {pct(check['l20'])}，MA60 {num(check['ma60'],6)} 元，"
                    f"ATR20 {num(check['atr20_raw'],4)} 元，Pmax {num(check['pmax'])} 元。"
                    + check["price_basis"] + "。"
                )
            if check.get("sina_reseal"):
                p=check["sina_reseal"]
                a,b,c=p["price_path"]
                line=f"新浪分时 {a['at'][11:16]}收{num(a['close'])}、{b['at'][11:16]}低{num(b['low'])}、{c['at'][11:16]}收{num(c['close'])}元。当天有量分钟线{p['bars_count']}根，{p['last_bar'][11:16]}收{num(p['last_close'])}元。"
                if check.get('tencent_price_path'):
                    line+="腾讯同序价格样本为"+"、".join(t[:2]+":"+t[2:]+" "+v+"元" for t,v in check['tencent_price_path'])+"。"
                lines.append(line+"分时核验价格顺序。开板次数和末封采用东方财富定义。")
            if r.get("grade_reasons"):
                lines.extend(["**分档与公告**",*["- "+s for s in r["grade_reasons"]]])
            source=sources.get(code,{})
            facts=MANUAL.get(code,{}).get("facts",[])
            orig={x["id"]:x for x in source.get("review_targets",[])}
            for ident,detail in facts:
                a=orig.get(ident)
                if a:
                    lines.append(f"- {a['known_at'][:19] if a['known_at'] else a['known_date']} 已展示。{detail} [{a['title']}]({a.get('alternate_original_url') or a['direct_url']})")
            if source:
                official=source["corporate_index"]
                lines.append(f"以精确代码检索 {source['scope_begin']} 至τ，巨潮声明 {official['total']} 条，取得并去重 {official.get('unique_returned',len(official['announcements']))} 条，东财有效时点索引 {source['vendor_visible_count']} 条。近20个市场日 {LOOKBACK} 至 {T}。按重要事项和最新定期报告取原文 {source.get('original_success',source['pdf_success'])}/{source['pdf_targets']}。"+MANUAL.get(code,{}).get("checked_scope_outcome",""))
                if official.get("pagination_anomalies"):
                    lines.append(f"巨潮远期分页回送重复记录。最近页最早日期为{official['first_page_oldest_nominal']}，已覆盖近20市场日区间。更早的未终止安排辅查东财完整索引及发行人披露原件。")
                supplemental=MANUAL.get(code,{}).get("supplemental_gaps",{})
                for doc in source.get("review_targets",[]):
                    if not doc.get("text_file") and doc["id"] in supplemental:
                        lines.append("辅助材料缺口。"+supplemental[doc["id"]])
                    if doc.get("alternate_original_url") and doc.get("text_file"):
                        lines.append(f"{doc['known_date']}披露索引所附文件已回补。[披露文件]({doc['alternate_original_url']})")
            if r.get("turnover_float_recheck") is not None:
                lines.append(f"用公告无限售股 {num(r['disclosed_float_shares'],0)} 股和实际成交股数复算换手 {num(r['turnover_float_recheck'],6)}%。腾讯直报价换手 {num(check.get('tencent_turnover'))}%。")
            if MANUAL.get(code,{}).get("market_evidence_note"):
                lines.append(MANUAL[code]["market_evidence_note"])
            if r.get("T_provider_industry"):
                peers=[(c,p["n"],QUOTES[c]) for c,p in POOL.items() if c!=code and p.get("hybk")==r["T_provider_industry"] and c in QUOTES
                       and QUOTES[c]["close"]==QUOTES[c]["upper"]>0][:5]
                if peers:
                    members = "、".join(f"{c} {n} {pct(q['close']/q['prev_ref']-1)}" for c,n,q in peers)
                    lines.append("东方财富"+r["T_provider_industry"]+"同行业封板样本。"+members+"。")
            if MANUAL.get(code,{}).get("peers"):
                peer_codes=MANUAL[code]["peers"]
                peers=[(c,QUOTES[c]) for c in peer_codes if c in QUOTES and QUOTES[c]["prev_ref"]>0]
                lines.append("同产业链可比样本T日收盘表现为"+
                             "、".join(f"{c} {q['name']} {pct(q['close']/q['prev_ref']-1)}" for c,q in peers)+"。同行样本仅用于解释当日强弱。")
            if r.get("buy_conditions"):
                lines.extend([f"**{NEXT}条款**　P0 {num(r['P0'])}元，BASE失效线 {num(r['BASE_line'])}元，ATR20 {num(r['ATR20_raw'],4)}元（TR起始{r['ATR20_first_TR_date']}），Pmax {num(r['Pmax'])}元。",
                  "1. "+r["buy_conditions"]+"。分钟结束标签为09:31–11:30及13:01–14:56。午休、缺段或隔夜前的分钟线不能拼接。",
                  "2. "+r["cancel_conditions"]+"。低开或盘中低于P0的未买状态只等待新确认。",
                  "3. "+r["exit_conditions"]+"。跌停无买盘、停牌和跳空可延迟退出并增加损失。",
                  f"4. 单股研究预算上限{r['position_cap_pct_E']}%E，单笔参考风险0.03%E，同主题≤5%E，总股票暴露≤20%E。T成交额{num(r['T_amount_yuan']/1e8)}亿元，前20有效日成交额均值{num(r['previous20_amount_mean_yuan']/1e8) if r['previous20_amount_mean_yuan'] else 'NA'}亿元，0.1%容量参照{num(r['capacity_reference_yuan']/1e4) if r['capacity_reference_yuan'] else 'NA'}万元。实际申报受盘口、现金、组合余额、持仓在途和100股单位约束。账户权益未知，实际股数为NA。"])
    if not any(groups[g] for g in AB):
        lines.append(f"{NEXT}的 S2 条件申报名单为空。BASE 等待实际买入才开始记录持仓失效，{SELL}是本轮新买入最早常规可卖的市场日。账户权益、持仓及在途委托均未知。")

    hua=next((r for r in groups["D"] if r["code"]=="603112" and r.get("known_fails")==["试盘"]),None)
    if hua:
        checked=CHECK.get("603112",{})
        lines.extend(["## 临界淘汰与反例", "### 603112 华翔股份 · D 不符合",
            f"{hua['trial_window_start']}至{hua['trial_window_end']}的40个有效日均可判断。三根试盘里最高的VR20为{num(max(v for _,v in hua['trial_dates_vr']),4)}倍，三倍量条件失败。T日VR20为{num(hua['T_VR20'],4)}倍，40日窗口止于T前。公司分红原文与搜狐日线共同确认11月9日的适用参考价为15.16元，重建涨停价16.68元，当天收16.24元。分红只涉及现金，历史量按真实成交股数。",
            table(["试盘日","成交量（股）","前20日中位量（股）","VR20","相距T（有效日）","收盘位置／上影","实体下沿与回踩"],[
                [x["date"], num(x["volume_shares"],0), num(x["vr20_base_shares"],1), num(x["vr20"],4), x["effective_days_to_T"],
                 pct(x["closing_position"])+"／"+pct(x["upper_wick_ratio"]),
                 f"{x['first_body_break']}首破{num(x['body_lower'])}元，至T修复。{x['first_pullback_date']}首次回踩量为该线{pct(x['first_pullback_volume_ratio_to_setup'])}"]
                for x in trials if x["code"]=="603112"]),
            f"T首板收盘及涨停价均{num(hua['P0'])}元，前一市场日收{num(hua['previous_actual_close'])}元、涨停价{num(hua['prev_upper_reconstructed'])}元。L20 {pct(hua['L20'])}，L20_pre {pct(hua['L20_pre'])}。换手{num(hua['turnover_pct'],4)}%，首板量为前日的{num(hua['T_to_prev_volume'],4)}倍。MA60 {num(hua['MA60'],4)}元，较5个有效日前{pct(hua['MA60_5slope'])}。成交额{num(hua['T_amount_yuan']/1e8)}亿元，前20有效日均额{num(hua['previous20_amount_mean_yuan']/1e8)}亿元。",
            f"东方财富记录开板{hua['opens']}次，首封{time6(hua['first_seal'])}、末封{time6(hua['last_seal'])}。P0与BASE参考线均{num(hua['P0'])}元，ATR20 {num(hua['ATR20_raw'],4)}元，公式参考Pmax {num(hua['Pmax'])}元。因核心失败，上述价带没有申报资格。"])
        path=checked.get("sina_reseal",{}).get("price_path",[])
        if path:
            a,b,c=path
            lines.append(f"新浪三个不同已完成分钟依次为{a['at'][11:16]}收{num(a['close'])}元、{b['at'][11:16]}低{num(b['low'])}元、{c['at'][11:16]}收{num(c['close'])}元。腾讯分时也复现同序，属于价格路径证据。")
        if checked.get("status")=="通过":
            alt=checked.get("sohu_trial_volume_crosscheck",[])
            lines.append(f"Pandas及新浪复权因子独立复算得到{checked['n_overlap']}根共同试盘，最高VR20 {num(checked['trial_max_vr20'],4)}倍，MA60 {num(checked['ma60'],4)}元。搜狐成交量按手转股的量比为"+"、".join(num(a['vr20'],4) for a in alt)+"倍。两套价格得到相同的门槛判断。")
        docs={doc["id"]:doc for doc in sources.get("603112",{}).get("review_targets",[])}
        for ident,detail in MANUAL.get("603112",{}).get("facts",[]):
            if ident in docs:
                doc=docs[ident]
                lines.append(f"- {doc['known_at'][:19] if doc['known_at'] else doc['known_date']} 已披露。{detail} [{doc['title']}]({doc['direct_url']})")
        review=sources.get("603112",{})
        if review:
            official=review["corporate_index"]
            lines.append(f"公告核验覆盖近20个市场日{LOOKBACK}至{T}及仍相关的较早安排。巨潮首有效页{official['unique_returned']}条，最早至{official['first_page_oldest_nominal']}。较早分页出现重复，另核东财合格时点索引{review['vendor_visible_count']}条及公司原文{review['original_success']}/{review['pdf_targets']}份。权益分派原文另存。")
        for code in ("603118","600280","603708","600983","000062"):
            row=next((r for r in groups["D"] if r["code"]==code),None)
            if row:
                lines.append(f"- {code} {row['name']}，失败项为{'、'.join(row['known_fails'])}。L20 {pct(row['L20'])}，换手{num(row['turnover_pct'])}%，T量／前日 {num(row['T_to_prev_volume'],4)}倍，开板{row['opens']}次。")

    case_pending=sum(r.get("observation_type")=="关键条件待核" for r in groups["C"])
    case_restrained=len(groups["C"])-case_pending
    tm=Counter(r["core"] for r in confirmed)
    scope=Counter(r["scope"] for r in SCAN)
    unknown_id=sum(r.get("首板")=="PENDING" for r in eligible)
    active=COVERAGE['mainboard_ordinary_10pct_active_catalog']
    other=COVERAGE['other_board_dated_quotes']
    min_tick,max_tick=COVERAGE['sina_eod_tick_times_mainboard']
    ak=cached('akshare_check',{})
    lines.extend(["## 范围与淘汰",
        f"新浪沪深京目录声明{UNIVERSE['sina_count']}条，分页拼接及去重均为{UNIVERSE['sina_unique']}条。目录内主板{SCOPE['sina_mainboard_catalog']}只，T日有成交{COVERAGE['mainboard_active_catalog']}只。新浪与腾讯收盘价吻合{COVERAGE['mainboard_crosschecked_sina_closes']}只。以普通10%且非风险警示计算实际交易股票池为{active}只。其他板块取得{other}/{COVERAGE['other_board_requested']}只T日报价。主板补充请求的未回报码为{UNIVERSE['missing_quote_codes']}。历史目录仅用于补充代码。",
        f"东方财富T日元数据{SCOPE['T_pool_response_date']}，封板接口{len(POOL)}/{len(POOL)}条唯一记录。腾讯直报收盘及限价精确匹配主板{COVERAGE['vendor_pool_counts']['shsz_mainboard']['exact_EOD_upper_match']}条、其他制度{COVERAGE['vendor_pool_counts']['other_rules']['exact_EOD_upper_match']}条。逐代码扫描再补出{len(SCOPE['T_direct_added'])}只主板与{len(SCOPE['T_other_direct_added'])}只其他制度封板，总扫描{len(SCAN)}只。普通主板{len(eligible)}只，风险警示／退市整理{scope['风险警示/退市整理不纳入']}只，特殊复牌{scope['特殊复牌另列']}只，其他制度{len(groups['另列'])}只。T−1回查元数据标成{SCOPE['prev_pool_resp_meta']}。该返回与冻结池同代码价格差异为{SCOPE['previous_pool_refresh_price_disagreements']}条。采用{PREV}保存的{SCOPE['previous_pool_count']}条原冻结记录，结合前日直报限价与历史未复权收盘。",
        f"普通主板已确认首板{len(confirmed)}只，首板状态待核{unknown_id}只。已确认首板中，七项字段均可判断{sum(not r['pending'] for r in confirmed)}只，总体状态已有充分依据{tm['PASS']+tm['FAIL']}只，其中PASS {tm['PASS']}、FAIL {tm['FAIL']}、PENDING {tm['PENDING']}。C中核心已中、执行受限{case_restrained}只，关键条件待核{case_pending}只。先核身份并保留逐项状态，以下从普通主板封板样本按策略条款顺序累积。",
        table(["条件","进入","PASS","FAIL","PENDING"],[[f[k] for k in ("gate","input","PASS","FAIL","PENDING")] for f in funnel]),
        f"{sum(r.get('effective_rows',0)>=90 for r in eligible)}/{len(eligible)}只普通主板取得至少90根有效日线。{source_failure_count}条下载或发现失败记录见来源台账。所有实际失败与待核项保留在全量CSV。已知失败即D，其他字段缺失仍列为待核。",
        "## 独立校验与资料边界",
        f"新浪主板成交快照行情标时{min_tick}至{max_tick}，均在截止时点前。腾讯行情刷新标时晚于截止的活跃股票数为{COVERAGE['tencent_quotes_after_cutoff_in_active_catalog']}。复算使用当日收盘及有明确当日时点的分时证据。公告按首显时间截断，保留原文与索引供复查。成交额采用日终汇总。依据沪深交易规则，合规盘后固定价格交易在结束后计入当日总量总额。各股盘后固定单列量为NA。",
        "日线以新浪未复权价及真实股数为主。跨日价格用腾讯或东财前复权。主板限价优先采用直报并以适用参考价四舍五入核对。独立复算以Pandas实现，回封另用新浪与腾讯分时核对价格路径。交易所逐笔队列为NA。",
        f"无可用Tushare凭证。AKShare {ak.get('version','NA')} 返回{ak.get('rows','NA')}条封板记录，与东方财富同源。下载异常及回补见来源台账。公告时点以数据商首显与巨潮原文交叉核对。",
        ("执行状态待触发与账户核验。" if any(groups[g] for g in AB) else "本日没有可触发的条件申报计划。")+"本次为单日实筛，实盘结果与费用后收益均为NA。"])
    lines.extend(["## 核验状态",
        table(["任务","状态","验收结果"],[
            ["时间和股票池", "已完成", "按沪深休市公告确认T及后续交易日，逐代码核对收盘与限价"],
            ["形态与价格", "已完成", "实际运行日线计算，保存独立复算、缺失字段与已证实失败项"],
            ["A/B公告门槛", "已完成" if any(groups[g] for g in AB) else "不适用", "核对定期报告、重要公告及公告时点，临界样本查证见上"],
            ["盘口和账户", "待执行" if any(groups[g] for g in AB) else "不适用", f"{NEXT}按是否有资格进入条件申报核验，权益、现金、持仓和在途委托未知"],
            ["委托与回测", "不适用", "本次交付条件计划和数据审计"]
        ]),
        "日终复算通过限价取整、公告截止毫秒、换手5%和35%、低位40%及三倍量边界，另回代P0和公式价带。关键缺数保留在CSV，失败重试及回补见来源台账。离线复查可在新目录解压快照，重跑脚本只会重建该目录的研究结果。"])
    if groups["另列"]:
        lines.append("其他制度完整明细见全量CSV。")
    for r in SCAN:
        if r["scope"]=="特殊复牌另列":
            lines.append(f"{r['code']} {r['name']}在T−1全天停牌，T为特殊复牌，不符合前一市场日正常交易条件。[停复牌公告]({r['suspension_source']})")
    (ROOT/f"S2_{DAY}_report.md").write_text("\n\n".join(lines)+"\n",encoding="utf-8")


def package():
    (ROOT/"README.md").write_text(
        f"# S2 {T} 复查\n\n"
        "run_context.json 固化参数及北京时间截止。raw 包含原始响应、时间、字段和失败重试，公告原件与文本一并保存。"
        "最终样本、筛选漏斗、逐日试盘明细、原文公告索引、独立复算和失败台账在根目录。"
        "下载的 PDF 和 DOCX 原件保留 SHA256。仅省略与原件字节完全相同的 response.bin 副本。\n\n"
        "离线复算依次运行 python reconcile_hua.py、python screen.py、python audit_coverage.py、python verify.py 603112、python validate_capacity.py、python verify_delivery.py、python finalize.py。verify.py 使用 pandas。"
        "冻结后的行情和公告缓存保留不重抓。逐股公告风险复核的判断及股本依据见 verified_risks.json。\n\n"
        "回补可使用 acquire.py、review_sources.py、acquire_fallback.py，研究参数是本次已冻结日期。\n",
        encoding="utf-8")
    records={}
    def file_digest(path):
        with path.open('rb') as stream:
            return hashlib.file_digest(stream, 'sha256').hexdigest()

    for p in sorted(ROOT.rglob("*")):
        if p.is_file() and "__pycache__" not in p.parts and p.name!="sha256.json":
            digest=file_digest(p)
            if p.name.endswith('.response.bin'):
                stem=p.name.removesuffix('.response.bin')
                copies=[p.with_name(stem+s) for s in ('.pdf','.docx')]
                if any(c.is_file() and c.stat().st_size==p.stat().st_size and file_digest(c)==digest for c in copies):
                    continue
            records[str(p.relative_to(ROOT))]=digest
    save(ROOT/"sha256.json",records)
    bundle=ROOT.parent/f"S2_{DAY}_evidence.zip"
    with zipfile.ZipFile(bundle,"w",compression=zipfile.ZIP_DEFLATED,compresslevel=5) as z:
        for name in list(records)+["sha256.json"]:
            z.write(ROOT/name,f"s2_{DAY}/"+name)
    with zipfile.ZipFile(bundle) as z:
        assert z.testzip() is None
    print(bundle,len(records),bundle.stat().st_size)


if __name__=="__main__":
    build()
    package()
