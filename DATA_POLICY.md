# 数据与研究边界 · Data policy

- `data/demo.csv`、`demo/`、`docs/` 使用固定合成样本及其输出。示例中的日期、价格、计数和统计量只服务于演示与测试。
- 自备 CSV 时，请核对数据使用权、交易日完整性、数据发布时间及字段口径。将输入和报告保存在本地，避免把私有数据、密钥、公司环境信息或个人交易记录加入提交。
- 程序离线读取 CSV。示例报告为自包含 HTML，容器镜像只复制程序和合成输入。导出报告可能包含自备 CSV 中的值，应按输入数据的权限管理。
- CSV 中可能被电子表格识别为公式的文本带前置单引号。数值字段仍按数字写出。

All bundled data and prebuilt reports are synthetic. Keep licensed inputs and generated reports local and out of version control. The CLI has no network calls or broker integration.
