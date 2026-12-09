# 原仓库v0.2.0简化原型说明

以下为旧入口的说明，包含13日确认等原型假设。完整S1 v1.1基线见[独立说明](s1/README.md)。

# AStock Signal Lab · A 股量价信号实验室

把低位放量突破（S1）和两次试盘后首板（S2）转成可复查的日线筛选规则。指定一个研究日，输出候选、量比和参考价，并给出下一交易日的人工复核清单。

An offline, point-in-time scanner for two A-share price and volume setups. Every signal carries the dates and measurements needed to inspect it. The bundled report uses synthetic data.

![S1 和 S2 合成数据筛选报告](preview.png)

## 快速开始 · Quick start

需要 Python 3.10 或更高版本。程序只用标准库。

```sh
python3 main.py --demo --as-of 2025-03-26
python3 -m unittest discover -s tests -v
```

用浏览器打开 `output/index.html`。用 `output/signals.csv` 核对信号依据。仓库附有[预生成的合成报告](../demo/index.html)和[结果 CSV](../demo/signals.csv)，可克隆后离线打开。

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

策略构想来自仓库所有者的研究，原型由 AI 辅助实现。随附 CSV 与报告全部采用合成数据。参见[数据政策](../DATA_POLICY.md)、[版本记录](../CHANGELOG.md)和 [MIT 许可证](../LICENSE)。
