# AStock Signal Lab · A 股量价信号实验室

## 独立策略仓库

自 2026-12-13 起，每套策略在自己的仓库中维护。点击策略名称查看对应项目、版本记录和使用说明。下表记录拆分时的版本，后续更新以各项目为准。

| 编号 | 策略项目 | 标识 | 拆分版本 | 状态 |
|---|---|---|---|---|
| 01 | [筹码沉淀与产业催化](https://github.com/kirp1111/ashare-chip-catalyst) | CHIP | 快照 2026-12-13 | 研究 |
| 02 | [主线情绪与资金接力](https://github.com/kirp1111/ashare-theme-relay) | RELAY | 快照 2026-12-13 | 研究 |
| 03 | [重大事件驱动](https://github.com/kirp1111/ashare-event-driven) | EVENT | 快照 2026-12-13 | 研究 |
| 04 | [长上影大跌后二板缩量](https://github.com/kirp1111/ashare-b2-contraction) | B2 | 快照 2026-12-13 | 冻结变体 |
| 05 | [底部三倍量突破](https://github.com/kirp1111/ashare-s1-volume-breakout) | S1 | v1.2 | 运行 |
| 06 | [两次试盘后首板启动](https://github.com/kirp1111/ashare-s2-first-board) | S2 | v1.2 | 运行 |
| 07 | [首板次日打板](https://github.com/kirp1111/ashare-first-board-entry) | BOARD | v7.1 | 修订候选 |
| 08 | [超跌反弹](https://github.com/kirp1111/ashare-oversold-rebound) | REBOUND | v2 | 研究稿 |

新仓库使用独立的提交历史。提示词仅以密文保存，密钥由持有人单独保管。S1、S2 包含各自的历史实现和测试，另外六套提供研究文本及校验工具。

## 综合仓库历史快照

以下保留 v0.4.0 的复核材料和兼容入口，不再作为八套策略的统一更新入口。

**项目版本 v0.4.0** · [八套策略与版本索引](prompts/README.md) · [本地校验与解密](prompts/README.md#本地使用)

当前目录收录 8 套策略的最新提示词及 2 份历史基线。S1 和 S2 的运行版均为 v1.2。其余六套为研究或候选版本。公开代码、原有参数和研究结果仍可阅读，当前提示词正文以密文存储。早期提交含曾公开的 S1、S2 文本。请勿把密钥、解密文件或原文差异提交至仓库。

## S2原始完整基线

| 内容 | 入口 |
|---|---|
| 完整提示词、参数与来源 | [S2 v1.1 prompt.enc](prompts/s2/v1.1/prompt.enc) · [参数](prompts/s2/v1.1/parameters.json) · [来源与指纹](prompts/s2/v1.1/metadata.json) |
| 提示词与实现版本区别 | [S2历史说明](prompts/s2/HISTORY.md) · [全部提示词版本](prompts/README.md) |
| 最早可核实执行源码 | [2026-11-26原样快照](archives/s2/2026-11-26/README.md) |
| 后续8个研究日的实现与差异 | [实现索引](archives/s2/README.md) |
| 使用方式与实际验证 | [S2基线说明](docs/s2/README.md) · [验证记录](docs/s2/VALIDATION.md) |
| 尚未启用的优化建议 | [S2研究提案](docs/s2/AUDIT_PROPOSALS.md) |

```bash
python3 -m s2_baseline verify
python3 -m s2_baseline versions
python3 -m pip install -r requirements-s2.txt
python3 -m s2_baseline replay --archive /path/to/S2_20261126_evidence.zip --output output/s2/2026-11-26
```

最早实际代码与提示词分别保存；历史实现日期不是新提示词版本。复跑需要已有的原始证据包，先核验原包哈希，再断网执行原脚本并比对7份关键输出。公开仓库不包含原始行情缓存和公告PDF，不把项目验证当作交易收益回测。

## S1当前版本与原始基线

**当前提示词采用S1 v1.2研究修订。**查看[新版密文](prompts/s1/v1.2/prompt.enc)、[v1.1→v1.2差异与原因](prompts/s1/v1.2/CHANGELOG.md)和[60条新信号的次日复核](research/s1/20261209/REPORT.md)。v1.1原文及基线分支保留。

v1.2要求A/B的同向同行在T收盘仍连续≥2板，增加公告事件闭环、结构化风险和每日差距复盘。三项核心数值、原有效期及交易确认参数保留。该修订尚未证明盈利提升，详细反例、缺失样本与实施范围见报告。

离线`core`入口仍明确标记v1.1公式基线，数学公式也适用于本次v1.2。`s1_baseline.policy_v1_2`提供当前热点证据门禁及A/B导出断言。完整A/B研究仍须真实行情与公告核查，不能把公式示例当作新版已完成的全市场筛选。

以下为原始基线归档说明。

保存策略原文、固定参数、实际运行实现和可复核的公式。当前已将 **S1_AI执行版1.1——底部三倍量突破** 建立为独立冻结基线，方便以后逐版比较。

## S1原始完整基线

| 内容 | 入口 |
|---|---|
| 完整原始提示词 | [S1 v1.1 prompt.enc](prompts/s1/v1.1/prompt.enc) |
| 固定参数 | [parameters.json](prompts/s1/v1.1/parameters.json) |
| 提示词版本索引、来源与SHA256 | [版本目录](prompts/README.md) · [metadata.json](prompts/s1/v1.1/metadata.json) |
| 实际运行代码原样归档 | [2026-12-03实现快照](archives/s1/2026-12-03/README.md) |
| 运行方式、数据要求与实现范围 | [S1基线说明](docs/s1/README.md) |
| 审计发现和后续建议 | [尚未启用的研究提案](docs/s1/AUDIT_PROPOSALS.md) |

此处记录 S1 v1.1 原始基线。更早原始构想没有被补写为不存在的“v1.0完整稿”。历史运行日期、程序版本、策略版本与审计建议分别保存，后续每个提示词版本独立保存完整正文、参数、父版本、变更原因和启用状态。

Python 3.10+，以下S1入口只用标准库。

```bash
python3 -m s1_baseline verify
python3 -m s1_baseline core --input examples/s1/synthetic_input.json --out output/s1_core.json
python3 -m unittest discover -s tests -v
```

公式入口输出三项状态、VR20、H5、L20与L20_pre、ATR20、原始价格线和D后五个市场交易日有效期。T之后的行情先截断，月度位置按市场日历窗口计算。演示数据均为人工合成，不代表真实股票或实际市场日历。

**公式命中后的动作统一待核。**该入口没有自动完成公告、热点业务、独立数据来源和旧计划分钟有效性核查，不据此生成A/B，不连接交易账户。完整历史研究流程代码保留于实现快照中，恢复运行还需原始证据包与跨日历史目录。

v1.1基线归档工作没有增加热点新鲜度、大盘门控或其他选股门槛。后续v1.2的变更按独立版本记录。根目录`main.py`旧原型的13日确认与完整S1 v1.1的5日有效期有明确差异，分别保留。

## 以下为旧S1/S2简化原型

把低位放量突破（S1）和两次试盘后首板（S2）转成可复查的日线筛选规则。指定一个研究日，输出候选、量比和参考价，并给出下一交易日的人工复核清单。

An offline, point-in-time scanner for two A-share price and volume setups. Every signal carries the dates and measurements needed to inspect it. The bundled report uses synthetic data.

![S1 和 S2 合成数据筛选报告](docs/preview.png)

## 快速开始 · Quick start

需要 Python 3.10 或更高版本。程序只用标准库。

```sh
python3 main.py --demo --as-of 2025-03-26
python3 -m unittest discover -s tests -v
```

用浏览器打开 `output/index.html`。用 `output/signals.csv` 核对信号依据。仓库附有[预生成的合成报告](demo/index.html)和[结果 CSV](demo/signals.csv)，可克隆后离线打开。

```mermaid
flowchart LR
    A["日线 CSV"] --> B["校验并按标的、日期整理"]
    B --> C["截断至研究日"]
    C --> D["S1 和 S2 规则"]
    D --> E["HTML 与 CSV"]
```

## 研究规则

| 策略 | 原型筛选口径 |
|---|---|
| S1 试盘 | 当日成交量除以前 20 个有效日成交量中位数，量比 VR20 ≥ 3。收阳、收盘未封涨停，收盘突破此前 5 个有效日的最高价。 |
| S1 首次确认 | 试盘后 13 个有效日内，收盘首次高于试盘收盘价。期间收盘低于试盘开盘价则失效。多个试盘都满足时取最近一次，试盘与确认可同日出现。 |
| S2 首板 | 此前 20 个有效日内有至少两次突破试盘，量比均 ≥ 1.5，且至少一次 ≥ 3。研究日收阳并收于涨停价，前一有效日未收于涨停价，当日非一字板。换手率 5%–35%，收盘高于 MA60，较近 20 个有效日最低价的涨幅 ≤ 40%。 |
| S2 优选形态 | 近 20 个有效日低点至收盘的涨幅 ≤ 30%，换手率 8%–20%。 |

S2 会列出最近一次与较早一次符合条件的试盘、两日 VR20 和 MA60。1.5 倍量比属于原型假设。人工复核清单用于对照流动性、公告、涨跌停记录和大盘风险。本版本的输出为研究观察。

## 自备数据

```sh
python3 main.py --csv private-data/daily.csv --as-of 2025-03-26 --out output
```

CSV 表头为 `date,symbol,open,high,low,close,volume,turnover_pct,limit_up,eligible`。日期用 `YYYY-MM-DD`。去除停牌日，提供连续有效交易记录。同一标的同一天只允许一行。`turnover_pct` 用百分数，例如 8 代表 8%。OHLC 和数据商的实际涨停价需使用一致的价格口径。`eligible` 由使用者按研究范围核实后填 1 或 0，例如是否属于普通 10% 涨跌停的非 ST 主板股票。所有行都会校验，策略运算只使用研究日及以前的行。

## Docker

```sh
docker build -t ashare-signal-lab:demo .
container=$(docker create --network none ashare-signal-lab:demo --demo --as-of 2025-03-26)
docker start -a "$container"
mkdir -p output
docker cp "$container:/app/output/." output/
docker rm "$container"
```

## 范围与维护

`main.py` 实现输入校验与策略，`reporting.py` 导出报告，`tests/` 验证边界与时间截断。GitHub Actions 运行三版本 Python 测试、合成演示及容器检查。公告、自由流通市值、题材和盘口复核由研究者完成。后续可在有授权的数据上核验交易日与公司行为，再扩展历史筛选与执行条件。

策略构想来自仓库所有者的研究，原型由 AI 辅助实现。随附 CSV 与报告全部采用合成数据。参见[数据政策](DATA_POLICY.md)、[版本记录](CHANGELOG.md)和 [MIT 许可证](LICENSE)。
