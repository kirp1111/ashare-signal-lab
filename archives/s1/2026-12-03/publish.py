"""Apply the sourced reviews and emit the code-date audit and research report."""
from collections import Counter
from pathlib import Path
from decimal import Decimal
import re

from acquire_s1 import OUT, RAW, T, TAU, read, save
from announcements import NEAR, stamp
from reference import MARKET, WINDOW
from screen_s1 import NEXT, write_csv

HERE = Path(__file__).resolve().parent
DELIVERY = HERE.parent / ('s1_delivery_'+T.replace('-',''))
PREFIX = T.replace('-','')
NOTES = read(HERE/'review_notes.json')
TRIGGER = '同一连续竞价时段两根连续、有成交、已结束1分钟收盘均>P1。第二根后60秒内且仍在连续竞价，真实报价P1<报价≤Pmax，核对当日限价、申报范围、流动性和账户后可评估申报。'
CANCEL = '任何已结束成交分钟收盘<S0使未买计划失效。到D后第5个市场交易日结束失效。'
GROUP = {'A':'条件执行','B':'条件小仓','C1':'核心命中，仅观察','C2':'关键条件待核','C3':'已失效或过期','D':'不符合或不参与'}


def links(urls):
    return ' '.join(f'[来源{i}]({url})' for i,url in enumerate(dict.fromkeys(urls),1))


def plan_filing(code, notes, recent):
    issuer=read(OUT/'ann_by_code'/(code+'.json'),{})
    vendor=issuer.get('vendor',{})
    disclosed=recent.get(code,{})
    expected=notes['quarter_id']
    pdf=RAW/'ann_pdf'/f'{code}_{expected}.pdf'
    vd=[r for r in vendor.get('timestamped',[]) if str(r['display_time'])[:10]>=NEAR]
    alternate=read(OUT/'notice_recovery_check.json',{}).get(code,{})
    unresolved=[t for t in issuer.get('relevant_missing_pdfs',[]) if t not in alternate.get('reviewed_titles',[])]
    coverage={
        'article_pdf_checked':bool(expected and pdf.is_file() and pdf.read_bytes()[:5]==b'%PDF-'),
        'recent_official_count':len({r['announcementId'] for r in disclosed.get('same_code_visible',[])}),
        'recent_count_vendor':len({r['art_code'] for r in vd}),
        'recent_official_complete':bool(disclosed.get('complete')),
        'recent_official_originals_checked':all(r.get('original_saved') for r in disclosed.get('same_code_visible',[])),
        'recent_vendor_covered':bool(vendor.get('complete')),
        'recent_vendor_pdf_unavailable':unresolved,
        'recovered_originals':alternate.get('sources',[]),
        'long_index_count':vendor.get('total'),
        'unlock_index_covered':bool(issuer.get('unlock',{}).get('complete') or alternate.get('verified_unlock_coverage')),
        'unresolved_release_count':disclosed.get('same_code_publication_time_unresolved'),
    }
    coverage['review_complete']=(coverage['article_pdf_checked'] and coverage['recent_official_complete']
                                  and coverage['recent_official_originals_checked'] and
                                  coverage['recent_vendor_covered'] and
                                  coverage['unlock_index_covered'] and
                                  not coverage['unresolved_release_count'] and
                                  not coverage['recent_vendor_pdf_unavailable'])
    return coverage


def finalize():
    rows=read(OUT/'scan.json')
    validity=read(OUT/'minute_review.json')
    indiv=read(OUT/'independent_checks.json')
    peer=read(OUT/'peer_chains.json')
    recent=read(OUT/'ann_recent_checks.json')
    planned=read(OUT/'known_actions_ahead.json',{})
    run_review=NOTES['execution_review']
    hot_obs=NOTES['hotspot_observation']
    risks=NOTES['risk_exclusions']
    audit={}
    for r in rows:
        c,d=r['code'],r['D']
        k=f'{c}_{d}'
        if r['core_status']!='PASS':
            if r['core_status']=='OUT_SCOPE':
                r['reason']=r.get('reason') or r['scope']
            if r['core_status']=='PENDING':
                r['trigger']='等待关键资料核对'
                if r['code']=='001381' and r['D']=='2026-11-30' and r.get('core_volume')=='PENDING':
                    r['reason']='VR20待核，D前仅19个有效交易日'
            continue
        v=validity[k]
        r.update(validity_proof=v['reason'],validity_state=v['state'],
                 execution_cutoff=TAU.isoformat(),independent_match=indiv.get(k,{}).get('match'))
        if r['D']<T:
            r['intraday_pierce_recovered_by_T']=r.get('support_repaired_T')
            r['support_had_minute_break']=True if v['state']=='invalid' else False if v['state']=='valid' else None
            r['support_repaired_T']=bool(r.get('support_repaired_T')) if v['state']=='invalid' else None
        if v.get('first_break'):
            r['first_structure_break']=' '.join(v['first_break'][:3])
        if c in risks:
            x=risks[c]
            r.update(action='D',reason=x['reason'],risk=x['risk'],sources=' '.join(x['sources']),
                     trigger='暂停',cancel=v['reason'])
            continue
        if v['state']=='invalid':
            r.update(action='C3',reason=v['reason'],trigger='无申报计划',cancel=v['reason'])
            continue
        if r.get('P1') and r.get('Pmax') and r['Pmax']<=r['P1']:
            r.update(action='C1',reason='Pmax不高于P1，原计划价带为空',trigger='保持观察',cancel=CANCEL)
            continue
        if v['state']=='pending' or not (r.get('P1') and r.get('Pmax')) or r.get('l20') is None:
            r.update(action='C2',reason=v['reason'] if v['state']=='pending' else '位置或价格边界待核',
                     trigger='等待必要证据',cancel=CANCEL)
            continue
        if r['l20']>.4:
            r.update(action='C1',reason='L20超过40%',
                     support='三项核心确认',counter='位置超过执行分组',
                     trigger='保持观察',cancel=CANCEL)
            continue
        if c not in run_review:
            x=hot_obs.get(c,{})
            r.update(action='C1',reason=x.get('reason','截至资料截止未确认同方向收盘连板'),
                     support=x.get('support','三项核心确认'),counter=x.get('counter',''),
                     sources=' '.join(x.get('sources',[])),trigger='保持观察',cancel=CANCEL)
            continue
        n=run_review[c]
        p=peer.get(n['peer']+'_'+n['evidence_day'],{})
        a=audit.setdefault(c,plan_filing(c,n,recent))
        checks=indiv.get(k,{})
        exdate=str(planned.get(c,{}).get('EX_DIVIDEND_DATE') or '')[:10]
        future_adjustment=bool(exdate and NEXT<=exdate<=r['expiry'])
        business_ok=n.get('business_source_confirmed')
        ok=a['review_complete'] and p.get('verified') and business_ok and checks.get('match') and not future_adjustment
        stage=('C1' if ok and n.get('pause') else
               'B' if ok and (r['l20']>.30 or n.get('risk')) else
               'A' if ok else 'C2')
        missing=[]
        if not a['article_pdf_checked']:
            missing.append('最新定期报告原件')
        if not (a['recent_official_complete'] and a['recent_vendor_covered'] and
                a['recent_official_originals_checked'] and not a['unresolved_release_count']):
            missing.append('公告检索覆盖或披露时间')
        if a['recent_vendor_pdf_unavailable']:
            missing.append('未获原件：'+'、'.join(a['recent_vendor_pdf_unavailable']))
        if not a['unlock_index_covered']:
            missing.append('解禁安排独立核验')
        if not p.get('verified'):
            missing.append('同向收盘连板')
        if not business_ok:
            missing.append('同行业务原件')
        if not checks.get('match'):
            missing.append('独立复算')
        if future_adjustment:
            missing.append('已公告除权换算 '+exdate)
        prefix='、'.join(missing)
        reason=(n['pause'] if stage=='C1' else n.get('risk','') if stage=='B' else
                '标准组，已完成必要核查' if stage=='A' else prefix+'待核')
        if r['l20']>.30 and '边缘组' not in reason and stage=='B':
            reason='L20在30%–40%边缘组。'+reason
        earliest=None
        if p.get('verified'):
            earliest=MARKET[MARKET.index(n['evidence_day'])-p['labelled_streak']+2]
        r.update(action=stage,reason=reason,support=n['support'],counter=n['counter'],
                 risk=n['risk'],future_announced_events=n['schedule'],quarter_published=n['quarter_time'],
                 hotspot_peer=n['peer']+' '+n['peer_name'],hotspot_date=n['evidence_day'],
                 hotspot_streak=p.get('labelled_streak'),hotspot_business=n['theme'],
                 hotspot_this_streak_first_two=earliest,hotspot_known_on_D=bool(earliest and earliest<=d),
                 hotspot_continuity_at_T=n.get('streak_freshness'),
                 sources=' '.join([*n['sources'],*a['recovered_originals']]),
                 trigger=TRIGGER if stage in ('A','B') else '执行暂停' if stage=='C1' else '等待必要证据',cancel=CANCEL)
    save(OUT/'filing_check_summary.json',audit)
    return rows


def price(v,digits=2):
    return '—' if v is None else f'{v:.{digits}f}'


def pct(v):
    return '—' if v is None else f'{v:.2%}'


def interval(r):
    return f'{r["D"][5:]} ｜ {r["first_valid_plan"][5:]}至{r["expiry"][5:]}'


def display_row(r):
    common=[
        r['code']+' '+r['name'], interval(r).replace('｜','／'),
        price(r.get('vr20')),
        '／'.join(price(r.get(x)) for x in ('open_raw','close_raw','upper_raw')),
        '／'.join(price(r.get(x),3) for x in ('close_adjusted','h5_adjusted')),
        '／'.join(pct(r.get(x)) for x in ('l20','l20_pre')),
        '／'.join(price(r.get(x)) for x in ('P1','Pmax','S0')),
        '／'.join(pct(r.get(x)) for x in ('CLV','upper_wick_ratio')),
    ]
    if r['action'] in ('A','B'):
        title=f'{r["hotspot_date"][5:]} {r["hotspot_peer"]} {r["hotspot_streak"]}连板'
        common += [title,r['reason']]
    else:
        common += [r.get('reason','')]
    return '| '+' | '.join(common)+' |'


def table(rows, ready=False):
    cols=['代码 名称','D／原有效期','VR20','原始O／C／涨停价','复权C／H5','L20／L20_pre','P1／Pmax／S0','CLV／上影比']
    cols+=['收盘连板证据','分档原因'] if ready else ['观察或排除原因']
    return '\n'.join(['| '+' | '.join(cols)+' |','|'+'|'.join(['---']*len(cols))+'|',*(display_row(r) for r in rows)])


def proofs(data, audit):
    seen=set()
    info=[]
    for r in data:
        c=r['code']
        if c in seen:
            continue
        seen.add(c)
        n=NOTES['execution_review'][c]
        a=audit[c]
        p=f'正式三季报可见于北京时间{n["quarter_time"]}。近20个市场日巨潮核得{a["recent_official_count"]}条，东方财富时间索引{a["recent_count_vendor"]}条，覆盖4月20日至截止的东方财富精确代码索引共{a["long_index_count"]}条。'
        info.append(f'- **{c} {r["name"]}**。{n["theme"]} {n["support"]} {n["counter"]} {n.get("streak_freshness", "")} {n["schedule"]} {p} {links([*n["sources"],*a["recovered_originals"]])}')
    return '\n'.join(info)


def report(rows):
    stats=read(OUT/'stats.json')
    audit=read(OUT/'filing_check_summary.json')
    high=[r for r in rows if r.get('core_status')=='PASS']
    by={status: sorted((r for r in high if r['action']==status), key=lambda r:(r['D'],r['code']))
        for status in ('A','B','C1','C2','C3','D')}
    by['C2']+= [r for r in rows if r['core_status']=='PENDING']
    counts={k:len(v) for k,v in by.items()}
    lengths={s:len({r['code'] for r in a}) for s,a in by.items()}
    obs=counts['C1']+counts['C2']+counts['C3']
    placed=sum(1 for r in by['C1'] if r.get('l20',0)>.4)
    population=len(rows)
    markets=stats['by_day']
    pass_total=sum(v['PASS'] for v in markets.values())
    fail_total=sum(v['FAIL'] for v in markets.values())
    pending_total=sum(v['PENDING'] for v in markets.values())
    alt_total=sum(v['OUT_SCOPE'] for v in markets.values())
    span='、'.join(d[5:] for d in stats['days'])
    cn_day=lambda day:f'{int(day[5:7])}月{int(day[8:])}日'
    today_cn, next_day_cn, sell_day = (cn_day(x) for x in (T,NEXT,MARKET[MARKET.index(NEXT)+1]))
    indexes=read(OUT/'indexes_tencent.json')
    sse=read(OUT/'sh_list.json',{})
    old_sse=(f"上交所挂牌接口本轮新取{int(sse['fresh_codes']):,}条，{int(sse['prior_retained']):,}条沿用{sse.get('prior_date','前一交易日')}名录档案，并同两路当日行情及IPO安排对照。"
             if sse.get('prior_retained') else '本轮上交所目录接口完整核对。')
    labels=['、'.join(dict.fromkeys(r['code']+' '+r['name'] for r in data)) or '暂无' for data in (by['A'],by['B'])]
    lines=[
f"""# S1 底部三倍量突破 · {T}

| 分组 | 结果 |
|---|---|
| A 条件执行 | {labels[0]}。{counts['A']}条信号。 |
| B 条件小仓 | {labels[1]}。{counts['B']}条信号、{lengths['B']}只股票。 |
| C 观察 | {obs}条。核心命中仅观察{counts['C1']}条，关键条件待核{counts['C2']}条，已失效{counts['C3']}条。 |

研究日 **{T}**，资料截止 **{TAU.strftime('%Y-%m-%d %H:%M:%S')} 北京时间**。新浪日线与腾讯日终报价均核得上证{indexes['sh000001']['close']}、深证成指{indexes['sz399001']['close']}。按两市日历，下一交易日为 **{NEXT}**。覆盖信号日{span}。条件计划自下一交易日开始按各自剩余有效期检查。市场统计择时关闭。 [上交所休市日历](https://www.sse.com.cn/disclosure/dealinstruc/closed/c/c_20251222_10802510.shtml) [深交所休市通知](https://www.szse.cn/disclosure/notice/general/t20251222_618087.html) [新浪收盘指数](https://quotes.sina.cn/cn/api/jsonp_v2.php/var%20_x=/CN_MarketDataService.getKLineData?symbol=sh000001&scale=240&ma=no&datalen=6)

## A 条件执行

{table(by['A'],True) if by['A'] else '暂无。完成现有执行核查的候选均有明确可界定的降档因素。'}

## B 条件小仓

{table(by['B'],True)}

价格单位为元。D一列为原始信号日，后接D后第1至第5个市场交易日的原有效期。前三项均通过。收盘突破按复权C与前5有效日最高价H5比较。买入阈值使用未复权价，Pmax已按分向下取整。三项逐项状态、ATR及窗口实际跨度均在候选CSV。

### 业务关联、支持、反例与公告

{proofs(by['A']+by['B'],audit)}

当日涨停池和逐股实际收盘用于定位连板，再逐日用原始收盘、当日适用限价及独立腾讯历史日线复核。连板结束日逐条注明。历史连板保留证据日期及断板情况，盘后判断使用截至{today_cn}的证据，各条信号日D与原有效期保留。 [上交所2026交易规则](https://www.sse.com.cn/lawandrules/sselawsrules2025/stocks/exchange/c/c_20260424_10816482.shtml) [深交所2026交易规则](https://www.szse.cn/lawrules/rule/trade/current/t20260424_620190.html)

### {next_day_cn}及剩余有效期

1. 仅在同一个连续竞价时段，两根连续、已结束且有真实成交的1分钟K线收盘都严格高于P1才确认。确认结束标签为09:31–11:30、13:01–14:56。缺段、午休或隔夜后重新确认。同一时段仍处于连续竞价才可评估申报。
2. 第二根结束后60秒内，真实报价须满足 **P1 < 报价 ≤ Pmax**。申报前另核当日适用涨停价、有效申报价格范围、流动性、现金、组合额度、持仓和在途委托。Pmax使用暂定0.5ATR追价限制。
3. 未买前任一已结束成交分钟收盘低于S0，原信号永久失效。买后破线记录待退出。若{next_day_cn}实际新买，常规最早于{sell_day}可卖。第5个持仓交易日复核，其他退出条件未触发时最迟第13个持仓交易日提交退出，并记录无法成交情况。
4. 账户权益E、现金、持仓和在途委托待核。多个信号对应同一股票时合并核对仓位和委托。以上是盘后条件，实际申报与成交状态未获验证。 [上交所2026交易规则](https://www.sse.com.cn/lawandrules/sselawsrules2025/stocks/exchange/c/c_20260424_10816482.shtml) [深交所2026交易规则](https://www.szse.cn/lawrules/rule/trade/current/t20260424_620190.html)

12月2日以前的旧计划均按其原信号计算剩余天数。上一轮11月26日信号的最后有效日为12月3日，下一交易日计划不再纳入。候选CSV逐条记录所列同行的最早二板日期，以及该证据截至D是否已形成。

## C 观察

### C1 核心命中，仅观察

{table(by['C1'])}

{placed}条因位置超过40%保留在C1。下列低位个股的主要证据与反例如下，C1全组无申报计划。

"""]
    for code,n in NOTES['hotspot_observation'].items():
        r=next((r for r in by['C1'] if r['code']==code),None)
        if r:
            lines.append(f'- **{code} {r["name"]}**。{n["support"]} {n["counter"]} {links(n["sources"])}')
    for r in by['C1']:
        if (n:=NOTES['execution_review'].get(r['code'],{})).get('pause'):
            lines.append(f'- **{r["code"]} {r["name"]}**。{n["theme"]} {n["peer_name"]}已核实{r["hotspot_streak"]}连板。{n["risk"]} {links(n["sources"])}')
    lines.append(f"""
### C2 关键条件待核

{table(by['C2']) if by['C2'] else '本次无。少数字段待核的记录另有确定的核心失败项，归入D，保留各项状态。'}

### C3 已失效或过期

{table(by['C3'])}

上表时间为查到并核对的最早一根结构线以下成交分钟收盘。以未买入计划为对象。收盘修复不重开已失效信号。日低、回踩量相对试盘量、截至T支撑是否修复、分钟证据和窗口跨度以候选CSV为准。回踩量取信号后第一根收盘低于P1的日线量与试盘量的比值。

## D 核心通过但排除

{table(by['D'])}
""")
    for r in by['D']:
        a=NOTES['risk_exclusions'][r['code']]
        lines.append(f'- **{r["code"]} {r["name"]}**。{r["validity_proof"]}。{a["risk"]} {links(a["sources"])}')
    lines.append(f"""
## 覆盖与复核

沪深主板报价目录交叉核对 **{stats['scope_mainboard_codes']:,}只**，上海{stats['sse_sina_count']:,}只，深圳{stats['szse_sina_count']:,}只。{old_sse} 实际日线覆盖{stats['codes_with_history']:,}只，其中{stats['codes_with_at_least90']:,}只至少90个有效交易日。以代码×信号日为统计单位。共{population:,}条，{alt_total:,}条ST、退市整理或其他警示、停牌和特殊复牌等记录另列。常规范围{stats['in_scope_code_day_rows']:,}条，其中核心结论已判{pass_total+fail_total:,}条，三个独立字段均可判{stats['core_three_fields_complete']:,}条。核心通过{pass_total}条、{stats['core_distinct_codes']}只股票，{today_cn}新信号{markets[T]['PASS']}条。已知核心失败{fail_total:,}条，核心整体待核{pending_total}条。核心结论与交易计划的待核状态各自记录。 [上交所主板目录](https://www.sse.com.cn/assortment/stock/list/share/) [深交所公司列表](https://www.szse.cn/market/product/stock/list/index.html)

| D | 核心PASS | 已知FAIL | 核心PENDING | 另列 |
|---|---:|---:|---:|---:|
""")
    for d,v in stats['by_day'].items():
        lines.append(f'| {d} | {v["PASS"]} | {v["FAIL"]} | {v["PENDING"]} | {v["OUT_SCOPE"]} |')
    lines.append(f"""
- Tushare无可用凭证。已尝试AKShare使用的东方财富批量和日线端点，两例探测均失败。历史窗口使用此前存档的东方财富和新浪日线及精确成交量。{today_cn}用新取新浪收盘目录及逐股带日期的报价补入，并用腾讯独立核对。公开报价的刷新时间可能晚于截止，日线采用已经发布的15:00收盘事实，公告另按实际披露时点截止。成交量按股，成交额按元。当前两路收盘四价分歧{stats['T_cross_check_disagreement']}只。
- 结构比较按截至T的除权日历统一价格尺度。成交量跨送转仅按股数比例调整。历史限价用前收或除权参考价及交易所规则核验。T日用于候选判断的直接限价与收盘前已适用的规则复算一致。个别参考价存在分位差，单项标PENDING。腾讯独立复算各A/B信号的VR20、H5、两项月度位置、ATR20、未复权收盘与限价参考，原始输入及比较结果随包可查。
- 巨潮资讯按代码复核{NEAR}至资料截止的20个市场交易日重要公告，东方财富有时点的公告索引覆盖4月20日起至截止。原件记录发布时间和披露日期。候选计划期间的已披露减持、解禁、停牌及公司行动逐只核对。行情及行情证据截于T。


## 执行状态

| 目标 | 前置条件与操作 | 预期与验收 | 结果状态 | 失败处理与回滚 |
|---|---|---|---|---|
| 锁定T与资料截止 | 两市日历、指数及日线日期 | 两市均有{today_cn}完整收盘，截止可追溯 | 已完成，两个指数交易日清单一致 | 日期无效时回到最近可验完整交易日 |
| 扫描核心和有效性 | 正式名录、成交和复权窗口、限价、分钟 | 阈值与窗口可复算，失效有价格证据 | 已完成，{pass_total}条核心命中 | 字段缺失单项待核，已知失败保留，不覆盖源文件 |
| 逐只核验热点和公告 | 候选独立复算、连板、最新报告和公告 | 仅足证且在有效期内的计划进A/B | 已完成，{counts['A']+counts['B']}条信号完成公告和独立行情核查 | 证据缺口保留C，重大造假列D |
| 真实交易 | 当日盘口、资金、持仓和授权 | 成交回报可以核实 | 不适用，仅交付条件计划 | 不做申报或生产状态修改 |
""")
    return '\n'.join(lines),counts


def out_of_scope(rows):
    result=[r for r in rows if r['core_status']=='OUT_SCOPE']
    cat=read(OUT/'sina_directory.json',{}).get('rows',[])
    present={r['code'] for r in rows}
    for r in cat:
        code=str(r['code'])
        if code in present:
            continue
        market='创业板' if code.startswith(('300','301')) else '科创板' if code.startswith(('688','689')) else '北交所' if str(r.get('symbol','')).startswith('bj') else '其他制度或代码'
        result.append({'code':code,'name':r['name'],'D':T,'T':T,'tau':TAU.isoformat(),'scope':market,'reason':'不纳入沪深主板普通10%筛选','core_status':'OUT_SCOPE','action':'另列'})
    return result


def main():
    DELIVERY.mkdir(exist_ok=True)
    rows=finalize()
    text,counts=report(rows)
    keeps=[r for r in rows if r['core_status'] in ('PASS','PENDING')]
    filename='S1_'+PREFIX
    (DELIVERY/(filename+'_report.md')).write_text(text,encoding='utf-8')
    write_csv(DELIVERY/(filename+'_scan.csv'),rows)
    write_csv(DELIVERY/(filename+'_candidates.csv'),keeps)
    write_csv(OUT/'other_regimes.csv',out_of_scope(rows))
    save(OUT/'final_counts.json',counts)
    print(counts,len(rows),len(keeps))


if __name__=='__main__':
    main()
