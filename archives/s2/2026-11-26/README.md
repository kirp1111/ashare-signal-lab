# 最早可核实S2执行快照：2026-11-26

这里的7个Python脚本与run_context.json逐字节来自S2_20261126_evidence.zip，并以manifest.json记录SHA256。未修补历史代码中的硬编码日期、来源处理、手工公告结论和断言。

| 代码 | 原始作用 |
|---|---|
| acquire.py | 数据源、缓存、日期和采集工具，日期固定为本研究日 |
| acquire_ann.py | 公告索引与可见时点工具 |
| acquire_candidate.py | 候选补充采集 |
| acquire_fallback.py | 备用行情与补充资料采集 |
| screen.py | 冻结日线与回封证据的7项核心判定 |
| verify.py | 新浪价格与因子、Pandas和独立分时复算 |
| finalize.py | 原公告审查断言、分档、报告与证据包输出 |

不要把这些硬编码历史采集脚本直接改日期当作当前日生产扫描器。项目提供的replay入口只读取已有证据，所有Python子进程禁用网络，且要求输出目录不存在。

```bash
python3 -m pip install -r requirements-s2.txt
python3 -m s2_baseline replay --archive /path/to/S2_20261126_evidence.zip --output output/s2/2026-11-26
```

原证据包不在Git中。所需SHA256：`563834638078d657eef07981eed900fec01d45cdabc3021d93e7b1716c04eb02`。只有同名文件不足以通过，程序实际验证包哈希和成员哈希。

2026年12月9日断网复跑screen、verify、finalize成功，7个关键输出的SHA256与原件一致。原当日A为空，B为600628新世界，属于历史复现，不是当前交易建议。此验证没有证明策略收益优势。
