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
    csvout(f"S2_{DAY}_candidates.csv",[r for g in ("A","B","C") for r in groups[g]])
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
                ["低位",r["低位"],f"L20 {pct(r['L20'])}；L20_pre {pct(r['L20_pre'])}"],
                ["首板",r["首板"],f"T原始收盘 {num(r['P0'])}元，直接涨停价 {num(r['T_upper_yuan'])}元。前一市场日原收盘 {num(r['previous_actual_close'])}元，上限 {num(r['prev_upper_reconstructed'])}元"],
                ["换手",r["换手"],num(r["turnover_pct"],4)+"%，成交股数／行情流通A股"],
                ["放量",r["放量"],f"{num(r['T_to_prev_volume'],4)}倍 {r.get('volume_label') or ''}，T日成交 {num(r['Tvolume_shares'],0)}股，前一市场日 {num(r['prevolume_shares'],0)}股"],
                ["回封",r["回封"],f"厂商开板 {r['opens'] if r['opens'] is not None else 'NA'}次，首封 {time6(r['first_seal'])}，末封 {time6(r['last_seal'])}。{r['reseal_evidence']}"],
                ["MA60",r["MA60_gate"],f"{num(r['MA60'],4)}元，起始 {r['MA60_first_date'] or 'NA'}，较5个有效日前 {pct(r['MA60_5slope'])}"]]))
            lines.append(f"40个有效日窗口 {r['trial_window_start']} 至 {r['trial_window_end']}，其中待核条目{r['trial_unknown_days']}。L20市场窗口 {r['l20_start']} 至 {T}，L20_pre市场窗口 {r['l20_pre_start']} 至 {PREV}。T量对前20有效日中位量 {num(r['T_VR20'],4)} 倍。")
            case_trials=[x for x in trials if x["code"]==code]
            if case_trials:
                lines.append(table(["日期 / 距T有效日","当日股数 / 前20日中位股数","VR20 / H5 / 上限","收盘位置 / 上影占全幅","实体与回踩反例"],[
                    [f"{s['date']} / {s['effective_days_to_T']}",f"{num(s['volume_shares'],0)} / {num(s['vr20_base_shares'],1)}",
                     f"{num(s['vr20'],5)} / {num(s['h5'])} / {num(s['upper_reconstructed'])}",
                     f"{pct(s['closing_position'])} / {pct(s['upper_wick_ratio'])}",
                     f"首次失守 {s['first_body_break']}，实体下沿 {num(s['body_lower'])}，到T{'已修复' if s['recovered_at_T']=='True' else '仍未修复' if s['recovered_at_T']=='False' else '未见失守或修复待核'}。首次回踩 {s['first_pullback_date']}，其量/试盘量 {pct(s['first_pullback_volume_ratio_to_setup'])}"]
                    for s in case_trials]))
                lines.append("首次回踩以随后首个收盘低于试盘收盘的有效日衡量。试盘是价格和成交量形态。")
            check=CHECK.get(code,{})
            if check.get("sina_reseal"):
                p=check["sina_reseal"]
                a,b,c=p["price_path"]
                lines.append(f"独立分时复核为新浪 {a['at'][11:16]}收{num(a['close'])}、{b['at'][11:16]}低{num(b['low'])}、{c['at'][11:16]}收{num(c['close'])}元。{p['bars_count']}根当日有量分钟线，15:00收{num(p['last_close'])}元。腾讯分时同序证据 {check.get('tencent_price_path') or 'NA'}。分时只独立验证顺序，开板次数和末封沿用东方财富口径。")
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
                        lines.append(f"发行人交流记录由{doc['known_date']}的披露索引定位，已回补原始文档。[交流记录原件]({doc['alternate_original_url']})")
            if r.get("turnover_float_recheck") is not None:
                lines.append(f"用公告无限售股 {num(r['disclosed_float_shares'],0)} 股和实际成交股数复算换手 {num(r['turnover_float_recheck'],6)}%。腾讯直报价换手 {num(check.get('tencent_turnover'))}%。")
            if r.get("T_provider_industry"):
                peers=[(c,p["n"],QUOTES[c]) for c,p in POOL.items() if c!=code and p.get("hybk")==r["T_provider_industry"] and c in QUOTES
                       and QUOTES[c]["close"]==QUOTES[c]["upper"]>0][:5]
                lines.append("东方财富 "+r["T_provider_industry"]+" 同行业封板样本（按来源池顺序举例）　"+
                         "、".join(f"{c} {n} {pct(q['close']/q['prev_ref']-1)}" for c,n,q in peers)+"。这些是实际封板同类样本。")
            elif MANUAL.get(code,{}).get("peers"):
                peer_codes=MANUAL[code]["peers"]
                peers=[(c,QUOTES[c]) for c in peer_codes if c in QUOTES and QUOTES[c]["prev_ref"]>0]
                lines.append("可比机械传动及机器人链样本的T日真实收盘表现。"+
                             "、".join(f"{c} {q['name']} {pct(q['close']/q['prev_ref']-1)}" for c,q in peers)+"。")
            if r.get("buy_conditions"):
                lines.extend([f"**{NEXT}条款**　P0 {num(r['P0'])}元，BASE失效线 {num(r['BASE_line'])}元，ATR20 {num(r['ATR20_raw'],4)}元（TR起始{r['ATR20_first_TR_date']}），Pmax {num(r['Pmax'])}元。",
                  "1. "+r["buy_conditions"]+"。分钟结束标签为09:31–11:30及13:01–14:56。午休、缺段或隔夜前的分钟线不能拼接。",
                  "2. "+r["cancel_conditions"]+"。低开或盘中低于P0的未买状态只等待新确认。",
                  "3. "+r["exit_conditions"]+"。跌停无买盘、停牌和跳空可延迟退出并增加损失。",
                  f"4. 单股研究预算上限{r['position_cap_pct_E']}%E，单笔参考风险0.03%E，同主题≤5%E，总股票暴露≤20%E。T成交额{num(r['T_amount_yuan']/1e8)}亿元，前20有效日成交额均值{num(r['previous20_amount_mean_yuan']/1e8) if r['previous20_amount_mean_yuan'] else 'NA'}亿元，0.1%容量参照{num(r['capacity_reference_yuan']/1e4) if r['capacity_reference_yuan'] else 'NA'}万元。实际申报受盘口、现金、组合余额、持仓在途和100股单位约束。账户权益未知，实际股数为NA。"])
    case_pending=sum(r.get("observation_type")=="关键条件待核" for r in groups["C"])
    case_restrained=len(groups["C"])-case_pending
    tm=Counter(r["core"] for r in confirmed)
    scope=Counter(r["scope"] for r in SCAN)
    unknown_id=sum(r.get("首板")=="PENDING" for r in eligible)
    active=sum(1 for r in UNIVERSE["sina_rows"] if MB.fullmatch(r["code"]) and r["code"] in QUOTES
               and QUOTES[r["code"]]["volume"]>0 and not re.search("ST|退",QUOTES[r["code"]]["name"],re.I))
    lines.extend(["## 范围与淘汰",
        f"新浪沪深京目录接口声明{UNIVERSE['sina_count']}条，拼接{UNIVERSE['sina_actual_records']}条、去重{UNIVERSE['sina_unique']}条。命中本次主板代码规则{SCOPE['sina_mainboard_catalog']}只，均有腾讯T日行情，可见非ST有成交{active}只。历史目录仅用于补充查询代码。合并代码请求{UNIVERSE['requested_mainboard']}，取得有T标记报价{UNIVERSE['dated_quotes']}，唯一无回报记录是历史目录旧代码600849。上海医药2010年已从600849更为601607。现时报价的额外代码未作为官方上市总数。[上海医药2010年报](https://static.sse.com.cn/cs/zhs/scfw/gg/ssgs/2011-03-09/601607_2010_n.pdf)",
        f"东财T日元数据{SCOPE['T_pool_response_date']}，封板接口{len(POOL)}/{len(POOL)}唯一记录。腾讯直报收盘及限价精确匹配主板{COVERAGE['vendor_pool_counts']['shsz_mainboard']['exact_EOD_upper_match']}条、其他制度{COVERAGE['vendor_pool_counts']['other_rules']['exact_EOD_upper_match']}条。逐代码扫描再补出{len(SCOPE['T_direct_added'])}只主板封板，总扫描{len(SCAN)}只。普通主板{len(eligible)}只，风险警示／退市整理{scope['风险警示/退市整理不纳入']}只，特殊复牌{scope['特殊复牌另列']}只，其他制度{len(groups['另列'])}只。T−1回查返回{SCOPE['prev_pool_resp_meta']}，实际唯一记录{SCOPE['previous_pool_refresh_unique']}条，同代码有{SCOPE['previous_pool_refresh_price_disagreements']}条价格与原冻结池不符。研究采用{PREV}时点已取得的{SCOPE['previous_pool_count']}条原冻结记录，结合前日直报限价与历史未复权收盘。",
        f"普通主板已确认首板{len(confirmed)}只，首板状态待核{unknown_id}只。已确认首板中，七项字段均可判断{sum(not r['pending'] for r in confirmed)}只，总体状态已有充分依据{tm['PASS']+tm['FAIL']}只，其中PASS {tm['PASS']}、FAIL {tm['FAIL']}、PENDING {tm['PENDING']}。C中核心已中、执行受限{case_restrained}只，关键条件待核{case_pending}只。先核身份并保留逐项状态，以下从普通主板封板样本按策略条款顺序累积。",
        table(["条件","进入","PASS","FAIL","PENDING"],[[f[k] for k in ("gate","input","PASS","FAIL","PENDING")] for f in funnel]),
        f"{sum(r.get('effective_rows',0)>=90 for r in eligible)}/{len(eligible)}只普通主板取得至少90根有效日线。{source_failure_count}条下载或发现失败记录见来源台账。所有实际失败与待核项保留在全量CSV。已知失败即D，其他字段缺失仍列为待核。",
        "## 独立校验与资料边界",
        "原始行情以新浪股数和未复权价格为首选，搜狐或东财在缺失日期补充，整手乘以100。腾讯或东财前复权用于位置、均线和ATR。基础现行普通10%限价优先用腾讯当日字段，历史按适用参考价与最小价位计算，前日已公布池辅助判断。Sina独立行情样本与Pandas单独计算保存于复算文件。用于判定的日期不晚于T，披露查询以可见时点截断。东财同源池与日线的交叉属于一致性核查。",
        "无可用Tushare凭证，AKShare包获取失败已记入日志。Python直接调用东方财富公开封板接口，并交叉使用腾讯、新浪、搜狐。开板次数是数据商口径，分钟价格路径无法确认排队和成交。公告可见时点使用数据商展示时间并与巨潮原文核对，具有时点精度和公开范围的局限。",
        "执行状态待触发与账户核验，无真实委托或成交。未运行收益回测。"])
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
        "最终样本、筛选漏斗、逐日试盘明细、原文公告索引、独立复算和失败台账在根目录。\n\n"
        "离线复算依次运行 python screen.py、python verify.py、python finalize.py。verify.py 使用 pandas。"
        "冻结后的行情和公告缓存保留不重抓。逐股公告风险复核的判断及股本依据见 verified_risks.json。\n\n"
        "回补可使用 acquire.py、review_sources.py、acquire_fallback.py，研究参数是本次已冻结日期。\n",
        encoding="utf-8")
    records={}
    for p in sorted(ROOT.rglob("*")):
        if p.is_file() and "__pycache__" not in p.parts and p.name!="sha256.json":
            records[str(p.relative_to(ROOT))]=hashlib.sha256(p.read_bytes()).hexdigest()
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
