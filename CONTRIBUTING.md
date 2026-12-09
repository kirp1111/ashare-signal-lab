# Contributing

Run `python3 -m unittest discover -s tests -v` before opening a PR. Document any changes to timing, thresholds, or input schemas. Rebuild the demo if a change affects the rendered report.

Use small synthetic fixtures for bug reports. Review the [data policy](DATA_POLICY.md) before sharing inputs or generated reports.
# 提示词与策略版本

完整规范见[prompts/README.md](prompts/README.md)。已冻结策略目录保留原正文和参数，新规则用独立版本目录记录完整稿、父版本、变更原因、状态及启用日期。程序修复、数据更正和运行日期变化分别记录，不自动升级策略版本。

提交前运行`python3 -m s1_baseline verify`及`python3 -m unittest discover -s tests -v`。不得把公式PASS自动解释为必要核查完成，也不得把合成示例写成真实交易结果。
