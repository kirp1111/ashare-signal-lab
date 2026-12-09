"""Finalize the point-in-time shortlist, report, full CSV and repro bundle."""
from collections import Counter
from datetime import datetime
from pathlib import Path
import csv
import hashlib
import json
import math
import zipfile
from acquire import ROOT, RAW, CN, T, PREV, DAY, MB, cached, save, sessions
from acquire_ann import stamp
from screen import ORDER, csvout, read

rows=read("screen_core.json")
scope=read("scope_core.json")
universe=read("universe.json")
quotes=read("quotes.json")
check=read("independent_recheck.json")
ctx=read("run_context.json")
tau=datetime.fromisoformat(ctx["tau"])
assert tau.date().isoformat()==T and tau.hour>=15
assert scope["T_pool_count_check"] and scope["previous_frozen_same_records"]
assert scope["T_pool_response_date"]==int(DAY)
assert all(x["stamp"][:8]==DAY for x in quotes.values())
assert len(rows)==len({r["code"] for r in rows})==70
assert all(x["day"][:10]==T for x in check["sina_reseal_observations"])

approved=[]
for x in rows:
    if x.get("core")=="PASS":
        approved.append(x)
assert [x["code"] for x in approved]==["600628"]
candidate=approved[0]
sina_mb={r["code"]:r for r in universe["sina_rows"] if MB.fullmatch(r.get("code",""))}
assert set(sina_mb)<=quotes.keys()
active_nonst=sum(q["volume"]>0 and "ST" not in q["name"].upper() and "退" not in q["name"] for c,q in quotes.items() if c in sina_mb)
assert active_nonst==3053

cn=cached("cninfo_precise_600628")
index=read("final_candidate_announcement_refresh.json",read("announcement_indexes.json")["600628"])
ann_by_title={x["title"].split(":",1)[-1].replace(" ",""):x for x in index["eligible_on_T"]}
cn_rows=[a for a in (cn.get("announcements") or []) if a["secCode"]=="600628" and a["adjunctUrl"].split("/")[1]<=T]
assert len(cn_rows)==cn["totalAnnouncement"] and not cn["hasMore"]
assert index["complete"]
vendor=[x for x in index["eligible_on_T"] if stamp(x["display_time"])<=tau]
vendor_late=len(index["eligible_on_T"])-len(vendor)+index["excluded_time_unknown_or_later"]
assert len(vendor)==25
for a in cn_rows:
    at=ann_by_title.get(a["announcementTitle"].replace(" ",""))
    a["verified_visible_on"]=(at or {}).get("display_time")
    if a["adjunctUrl"].split("/")[1]==T:
        assert at and stamp(at["display_time"])<=tau

recent_start=sessions("2026-10-01",T)[-20]
recent_cn=[a for a in cn_rows if (a["verified_visible_on"] or a["adjunctUrl"].split("/")[1])[:10]>=recent_start]
assert all((RAW/("cninfo_pdf_"+x["announcementId"]+".pdf")).read_bytes().startswith(b"%PDF") for x in recent_cn)
assert (RAW/"cninfo_pdf_1225450537.pdf").is_file()
assert (RAW/"cninfo_pdf_1225465283.pdf").is_file()
assert not [x for x in vendor if any(k in x["title"] for k in ("减持计划","限售股份上市","停牌","立案","退市","司法拍卖"))]
for key in ("cninfo_pdf_1225647615","cninfo_pdf_1225670275","cninfo_pdf_1225450537"):
    assert (RAW/(key+".txt")).is_file()
q3=(RAW/"cninfo_pdf_1225647615.txt").read_text()
assert "-50.98" in q3 and "-84.00" in q3 and "111,267,998.14" in q3
unlock=cached("fund_float_releases_600628")["result"]
assert unlock["count"]==len(unlock["data"])
assert max(q["FREE_DATE"][:10] for q in unlock["data"])<T
candidate.update(group="B", decision="条件小仓", risk_review="已核验，已披露经营和质押风险降档",
                 risk_reasons=["单Q3归母净利润同比−50.98%、扣非−84.00%；经营利润下滑有量化披露",
                               "非控股股东综艺控股质押8450万股，公告载占其持股99.97%及公司总股本13.06%",
                               "11月13日总经理等职务离任，公司公告称已交接"],
                 trigger="待触发／待盘口、账户和组合核验", base_branch="BASE",
                 B_budget_cap_pct_E=0.5,
                 buy_conditions="11月27日同一连续竞价段两根连续已结束1分钟K线收盘>6.38且均有成交；其后60秒内实时价格6.38<报价≤6.51、仍在连续竞价，核验限价、盘口、账户、委托",
                 cancel_conditions="报价≤6.38或60秒结束使本次确认失效；高于6.51等待回区间后重新确认；未触发当日过期；重大风险或交易限制取消",
                 base_exit_conditions="买入后已结束1分钟收盘<6.38标记结构失效，11月27日新仓受T+1约束，最早11月30日按真实可卖条件退出",
                 announcement_cutoff=ctx["tau"], minute_source_check="新浪1分钟＋腾讯分时价同序",
                 T_effective_trading_date=T,
                 confirmatory_evidence="40个有效日内两根已证实，T未复权6.38封板，实际放量4.62倍，两个异源分钟路径复核",
                 counterevidence="两根试盘都曾收盘跌破实体下沿，第二根在T未修复；MA60五日趋势下降0.42%；三季报显著下滑和股东高比例质押",
                 sources="腾讯日期直报、新浪未复权日线及分钟、东方财富封板池、巨潮原文及投资者关系活动记录")
assert candidate["Pmax_usable"] and check["status"]=="通过"
for row in rows:
    if row["group"]=="D":
        row["decision"]="不符合／不参与"
        row["trigger"]="不参与"
        row["risk_review"]="形态或范围已失败，未评级"
    elif row["group"]=="另列":
        row["decision"]="其他涨跌幅制度另列"
        row["trigger"]="不参与S2"
annout=[]
for a in cn_rows:
    annout.append({"code":"600628","announcement":a["announcementTitle"],"cninfo_id":a["announcementId"],
                   "nominal_date":a["adjunctUrl"].split("/")[1],"vendor_visible_time":a["verified_visible_on"],
                   "source_url":"https://static.cninfo.com.cn/"+a["adjunctUrl"],
                   "downloaded":(RAW/("cninfo_pdf_"+a["announcementId"]+".pdf")).is_file(),
                   "cutoff_treatment":"τ前披露，纳入相关审核"})
csvout("announcement_review.csv",annout)
save(ROOT/"announcement_check.json",{"code":"600628","asof":ctx["tau"],"lookback_market_sessions":[recent_start,T],
       "cninfo_exact_code_records":len(cn_rows),"vendor_index_records":len(vendor),"vendor_excluded_time":vendor_late,
       "cninfo_recent_pdf_count":len(recent_cn),"official_recent_pdf_all_read":True,
       "other_originals":["2026-08-01股份质押","2026-08-10权益分派","2026-08-22半年度报告","2026-11-12投资者关系活动记录"],
       "recent_original_notes":{"2026-11-12 IR":"徐重道饮片厂10月完成现场检查，截至该披露等待药监反馈。新世界大酒店股权10月20日正式挂牌至11月17日，截至τ未见可核实的成交或交割公告，按最近可见阶段。",
                                "2026-11-13 赎回":"5000万元暂时闲置募集资金产品到期赎回，本金收益已回募集资金账户"},
       "schedule_search":"巨潮证券代码索引，上交所公司公告，东方财富公告至下一名义日按实际展示时点截断，解禁索引只返3条旧记录",
       "findings":"所查资料内未发现已公告有效减持、解禁、停牌，或已核实造假、退市、重大交易限制；已量化Q3、质押和离任风险",
       "caveat":"公告展示时刻证明已可见，未宣称取得交易所首次公开到秒；未来计划只按τ前已知披露处理"})
save(ROOT/"final_sample.json",{"context":ctx,"groups":{key:[x for x in rows if x["group"]==key] for key in ("A","B","C","D","另列")},
      "executed":False,"returns_backtested":False,"account_equity":None})
csvout("S2_20261126_sealed_scan.csv",rows)
csvout("S2_20261126_candidates.csv",[x for x in rows if x["group"] in ("A","B","C")])
csvout("scope_exclusions.csv",[x for x in rows if x["scope"]!="沪深主板普通A股" or x.get("首板")=="FAIL"])
first=[x for x in rows if x.get("首板")=="PASS"]
assert len(first)==47 and sum(not x["pending"] for x in first)==46
assert set(x["core"] for x in first)=={"PASS","FAIL"} and all(x["T_Sina_Tencent_OHLC_volume_match"] for x in first)
funnel=[];eligible=first
for k in ORDER:
    subset=[x for x in eligible if x["conditions"][k]=="PASS"]
    funnel.append({"step":k,"input":len(eligible),"PASS":len(subset),"FAIL":sum(x["conditions"][k]=="FAIL" for x in eligible),
                   "PENDING":sum(x["conditions"][k]=="PENDING" for x in eligible)})
    eligible=subset
assert [x["code"] for x in eligible]==["600628"]
csvout("funnel.csv",funnel)
peer_codes=["600280","603708","601086","002419","600827","600838","600655"]
peers=[]
for c in peer_codes:
    q=quotes[c]
    peers.append({"code":c,"name":q["name"],"change_pct":(q["close"]/q["prev_ref"]-1)*100,
                  "closed_limit":q["close"]==q["upper"],"asof_quote":q["stamp"],"definition":"零售及上海商贸可比样本诊断"})
csvout("same_direction_examples.csv",peers)
meta=[]; failures=[]
for p in sorted(RAW.glob("*.meta.json")):
    rec=json.loads(p.read_text())
    line={"metadata":p.name,**rec}
    meta.append(line)
    if rec.get("failed"):failures.append(line)
for p in RAW.glob("sina_alt_*.json"):
    x=json.loads(p.read_text())
    if isinstance(x,dict) and x.get("__ERROR"):
        failures.append({"metadata":p.name,"failed":True,"reason":x["__ERRORMSG"],"http_status":200})
csvout("sources.csv",meta);csvout("source_failures.csv",failures)

def fmt(value, n=2):
    return "NA" if value is None else f"{value:.{n}f}"

def table(headers, entries):
    return "| "+" | ".join(headers)+" |\n| "+" | ".join("---" for _ in headers)+" |\n"+"\n".join("| "+" | ".join(str(cell) for cell in row)+" |" for row in entries)+"\n"

by={x["code"]:x for x in rows}
annex=[x for x in rows if x["group"]=="另列"]
tri=table(["日期","当日股数","此前20有效日中位股数","VR20","O/C/H5/历史上限 元","形态后变化"],[
 ["10月23日","29,501,917","7,110,362.5","4.14914","6.22 / 6.53 / 6.44 / 6.89","11月18日收盘跌破实体下沿6.22，T收6.38已修复。首次收低的回踩量为试盘的68.01%"],
 ["11月12日","19,497,884","9,537,281","2.04439","6.51 / 6.69 / 6.62 / 7.21","11月13日收盘跌破实体下沿6.51，T收6.38仍未修复。首次收低的回踩量为120.04%"]])
flow=table(["核心条件","进入","PASS","FAIL","PENDING"],[[x[k] for k in ("step","input","PASS","FAIL","PENDING")] for x in funnel])
near=table(["代码 名称","实际核验结果"],[
 ["002077 大港股份","11月24日量比3.17的试盘线仅一根"],
 ["000158 常山北明",f"两根试盘均超3倍，T成交量只有前一日的{fmt(by['000158']['T_to_prev_volume'])}倍"],
 ["000603 盛达资源",f"三根试盘含一根三倍量，T收23.86元低于MA60 {fmt(by['000603']['MA60'],4)}元"],
 ["603118 共进股份",f"试盘3根含两根三倍量，T收13.26元低于MA60 {fmt(by['603118']['MA60'],4)}元"],
 ["002261 拓维信息","两根试盘含三倍量，T收20.96元低于MA60 23.1377元"],
 ["002148 北纬科技","补入源漏项后首板确认，L20为109.65%，换手54.32%，开板明细待核"],
 ["603708 家家悦","补入源漏项后确认11月25日已收盘涨停9.68元，T收10.65元，为连板"],
 ["600185 珠免集团、600567 山鹰国际","公司公告确认上一市场交易日停牌，T复牌一字。另列特殊复牌"]])
peer_table=table(["样本","11月26日收盘涨跌","收盘封板"],[[p["code"]+" "+p["name"],fmt(p["change_pct"])+"%","是" if p["closed_limit"] else "否"] for p in peers])
art=f"""# 2026-11-26 两次试盘后首板启动 · S2 AI执行版1.1

| 名单 | 结果 |
| --- | --- |
| A 条件执行 | 0只 |
| B 条件小仓 | **600628 新世界**，核心全PASS。已披露单季利润下降及股东质押，降为B |
| C 观察 | 0只。核心已中但执行受限0只，核心关键条件待核0只 |

研究日T为11月26日周四，已完成收盘。北京时间资料截止 **{tau:%Y-%m-%d %H:%M:%S}**，取执行中的冻结时点与T日末较早者。T+1是11月27日周五。若当天真实买入，最早常规可卖日T+2为11月30日周一。账户权益、持仓和在途委托待核，盘后为条件计划，触发待确认。市场择时按S2默认关闭，退出用BASE。

## 600628 新世界的七项条件

| 条件 | 结果 |
| --- | --- |
| 首板前试盘 | 已核两根。其中10月23日为4.14914倍，11月12日为2.04439倍 |
| 低位 | L20 15.79%（标准），L20_pre 5.26%。两窗口低点均5.51元 |
| 首板 | T原始收盘6.38元等于直接涨停价。前一市场日正常成交，收5.80元，低于核对后的6.35元涨停价 |
| 换手 | 6.90449%。以44,663,475股除以646,875,384股独立复算 |
| 放量 | T成交44,663,475股，前一日9,666,700股，4.62034倍。相对前20日中位量4.16331倍 |
| 炸板回封 | 东方财富首封09:31:12、开板7次、末封14:19:45。独立新浪分钟价路径进一步确认 |
| 均线 | T收盘6.38元大于含T的MA60 6.33467元，领先约0.72%。MA60较5个有效交易日前下降0.42% |

新世界106个有效日覆盖6月24日至11月26日。试盘回溯窗口9月23日至11月25日，共40个有效日，待核形态日0，两个已确认日期分属不同事件。MA60从8月27日开始。L20按市场日窗口10月30日至11月26日，L20_pre按10月29日至11月25日。最新除息8月14日，每股现金0.04元，公告无送转，两个试盘基准及其他核心计算窗口都在除息后。成交量使用股数，未按股价因子调整量。

{tri}
10月23日收盘位置65.96%、上影占日内高低幅34.04%，距T 24个有效日。11月12日对应76.00%和24.00%，距T 10个有效日。回踩采用随后首次收盘低于该试盘收盘的有效日。两根均曾失守实体下沿，只有较早一根到T修复。这些是可观测的形态。

### 回封双源证据

逐笔开板次数和末封采用东方财富厂商字段。新浪不同已结束1分钟K线依次为09:32收6.38、09:44最低6.16、09:46收6.38，15:00收6.38。腾讯分时依次为6.38、6.21、6.38，交易日期均为11月26日。独立分时验证路径，7次开板仍按东方财富统计。腾讯新世界有效报价标记16:03:03，日线T日开5.81、高6.38、低5.81、收6.38，新浪独立日线四价一致，报价股数因整手展示与日线相差25股。

### 公告与反例

- [三季报原文](https://static.cninfo.com.cn/finalpage/2026-10-31/1225647615.PDF)名义日期10月31日，数据商10月30日16:38已展示。单季营收同比−7.80%，归母净利润931.80万元、同比−50.98%，扣非212.15万元、同比−84.00%。三季报将部分压力归于中药饮片项目仍在申领证照和百货暑期销售不及预期。前三季度归母仍有5,671.29万元，经营现金流净额1.1127亿元，同比+19.67%。
- [经营数据原文](https://static.cninfo.com.cn/finalpage/2026-10-31/1225647578.PDF)酒店分部本季度收入5,663万元，对照去年5,181万元，约增长9.3%。百货联营销售收入4,721万元，对照5,355万元下降。板块及酒店交易线索不足以证明T封板原因。
- [股东质押公告](https://static.cninfo.com.cn/finalpage/2026-08-01/1225450537.PDF)于7月31日16:41已展示，三季报持股表也列出累计质押8,450万股。上海综艺控股为非控股股东，按公告占其持有股份99.97%，占公司总股本13.06%。该事实是B档风险，所查资料未见已公告迫近平仓或司法处置。
- [高管离任公告](https://static.cninfo.com.cn/finalpage/2026-11-14/1225670275.PDF)于11月13日15:56已展示。沈为民因个人原因辞去董事、副董事长、总经理等职务，公司称交接完成，后续补选选聘。
- 11月12日展示的[业绩说明会记录](https://pdf.dfcfw.com/pdf/H2_AN202611121831660201_1.pdf)补充进度。徐重道基地10月已接受现场检查，记录披露时等待反馈与批复。拟出售的上海新世界大酒店股权10月20日挂牌至11月17日，所查截至τ资料内未见成交或交割公告。半年报披露该酒店自2024年起委托经营、上市公司只取固定回报，标的区别于上述酒店分部的丽笙大酒店。
- 精确代码查询2026年6月15日至τ，巨潮原始索引23条，东方财富展示时点有效索引25条（含两份投资者关系记录）。近20市场交易日为{recent_start}至11月26日，巨潮对应{len(recent_cn)}份公告PDF已保存。所查资料未见有效减持计划、将到期解禁或停牌安排，解禁索引所返3条均为历史记录。所查文件未发现已确认的重大造假、退市或交易限制。定位和回封得到支持，风险分档采用已披露经营下滑及质押，A不设硬性的盈利增长要求。

同方向样本仅作辅助。中央商场和家家悦均有实际封板，沪市商贸可比样本有涨有跌。

{peer_table}
### 11月27日条件计划

P0与BASE失效线均为**6.38元**。以截至T、10月30日至11月26日的20根TR取简单均值，ATR20为**0.2745元**。Pmax按6.38＋0.5×0.2745向下取分得**6.51元**。

1. 同一连续竞价时段内，两根连续已结束1分钟K线收盘都严格高于6.38并有成交。有效结束标签09:31–11:30、13:01–14:56。跨午休或数据缺段重新确认。
2. 第二根结束后60秒内，仍在连续竞价且实时有效报价落在**(6.38, 6.51]元**，亦即6.39–6.51元有效价格档，才评估申报。价格回到6.38及以下，本次确认失效。开盘或报价高于6.51先等待，回到区间后按新两根确认。到当天有效期仍没有确认则过期。
3. 申报前核验11月27日当日适用限价、连续竞价申报范围、实际盘口、现金、账户余额和持仓在途委托。无法核验可成交性保持待确认。出现重大风险或交易受限取消。
4. 若实际买入后已结束1分钟收盘低于6.38，记BASE结构失效。同日新仓受T+1限制，下一可卖交易日才执行；停牌、无买盘、跳空情况下实际退出可能延后。BASE无固定5天退出，TRAIL3本次未启用。
5. B单股研究上限0.5%E，单笔参考风险0.03%E，同主题合计≤5%E，总股票暴露≤20%E，并受现金和100股整数单位约束。T成交额2.8324亿元，搜狐前20个有效日均额约0.8411亿元，0.1%历史容量参照约8.41万元，真实分钟盘口另核。账户未知，实际股数留空。

## 扫描覆盖与淘汰

新浪沪深京A股列表56个非空分页，源声明5,580条与实际5,580条、唯一5,580条一致，尾页后两页为空。主板代码3,194只全部有当日腾讯报价，其中非ST、有效成交的观察子集3,053只。为补覆盖，向合并的主板代码目录请求3,488只、取得3,487只T报价，较新浪主板目录多293只当日标记记录。仅历史目录代码600849无当日报价，列为覆盖缺口。

东方财富11月26日封板接口65/65条，T和返回日一致。含62条主板代码和3条创业板记录。与逐只直接涨停价扫描合并新增5条，分别为北纬科技、家家悦及3只ST，去重后**70条**。普通主板范围62条，另有两只特殊复牌、三只风险警示和三只创业板。普通主板中**47只确认符合S2首板身份**，15只前一市场日已封板。47只均可判断总体核心状态，共1 PASS、46 FAIL、0 PENDING。46只的七项字段完整，北纬科技另有回封缺口但硬条件已FAIL。

11月25日东方财富池51/51条，今日回取的metadata qdate显示26日。与25日保存的51条逐代码原始对象相同，并用前一市场日原始日线核价。个股均以原始收盘对直接涨停价做精确匹配。普通10%历史限价用适用规则和相邻未复权价厘清参考后按分取整；特例经原文单列。

{flow}
漏斗在已核首板47只上按用户核心条件顺序累计，单股的所有失败和待核字段在CSV中并列保留。

{near}
创业板附表共{len(annex)}只。{', '.join(x['code']+' '+x['name'] for x in annex)}。风险警示停留在封板审计，不进入普通主板候选。

## 验证与复现

新世界使用独立新浪未复权历史、复权因子、CNINFO股本和 Pandas 向量化重算VR20、两根试盘、两个低位窗口、MA60、ATR20、Pmax，与主程序一致。换手按独立股数及公告股本复核。公司原文、两市场休市日历及深交所现行规则PDF已保存。东方财富主行情日线及全量快照探测遇503，涨停池正常。没有Tushare凭证。使用AKShare公开文档所对应的东方财富接口，行情回退至腾讯、新浪和搜狐。AKShare包未安装，本次以Python调用其公开文档指向的数据源。腾讯分钟K线端点失败，新浪1分钟和腾讯分时路径成功。各源累计成交量/额是否完整计入盘后交易未取得字段说明，T和T−1的核心量比取同一新浪日线口径。

当日公告通过可见时间冻结，名义日期仅作索引线索。未纳入T之后行情、晋级或事后表现。固定市场日历和清洗逻辑见Python脚本。当前标记的历史目录补报及限价差异保留在复现包。结论覆盖实际扫描池。未运行回测，暂无真实下单、成交、净收益和逐股概率。
"""
report=ROOT/"S2_20261126_report.md"
report.write_text(art,encoding="utf-8")
(ROOT/"README.md").write_text("""# S2_AI 1.1 复现说明

在目录内执行 python screen.py、python verify.py、python finalize.py。screen和finalize使用Python标准库，verify使用Pandas。均读取冻结缓存，复跑无需联网。finalize同时打包。公告正文使用pdftotext提取，原始PDF、表格与数据源元信息在raw目录。采集脚本供审计复用。

金额为人民币元，成交量为股，涨停内部以整数分判断。最终A/B/C由公告审计及量化条件决定。完整封板扫描CSV、候选CSV、试盘行/窗口CSV、风险审核、切片和已核公告一起保存。zip中的SHA256清单不含自身。

本次点时研究仅纳入截至2026-11-26且实际披露不晚于run_context所记截止的资料。东财公告查询考虑名义日期偏移，进入模型前按可见时间截断。可见时间没有替代原站首次发布时间。股票股本、固定价盘后口径及跨源差异见报告。
""",encoding="utf-8")
archive=ROOT.parent/"S2_20261126_evidence.zip"
inputs=[file for file in sorted(ROOT.rglob("*")) if file.is_file() and "__pycache__" not in file.parts and file.name!="sha256.json"]
manifest={file.relative_to(ROOT).as_posix():hashlib.sha256(file.read_bytes()).hexdigest() for file in inputs}
save(ROOT/"sha256.json",manifest)
with zipfile.ZipFile(archive,"w",zipfile.ZIP_DEFLATED,compresslevel=6) as out:
    for file in inputs+[ROOT/"sha256.json"]:
        out.write(file,ROOT.name+"/"+file.relative_to(ROOT).as_posix())
with zipfile.ZipFile(archive) as out:
    assert out.testzip() is None
    assert all(hashlib.sha256(out.read(ROOT.name+"/"+path)).hexdigest()==digest for path,digest in manifest.items())
print(json.dumps({"sample":len(rows),"first":len(first),"counts":dict(Counter(x["group"] for x in rows)),
                  "funnel":funnel,"risk_originals_recent":len(recent_cn),"failures":len(failures),
                  "archive_bytes":archive.stat().st_size,"archive_check":"通过"},ensure_ascii=False))
