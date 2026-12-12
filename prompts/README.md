# 策略提示词目录

当前快照日期为 2026-12-13。项目版本 v0.4.0，各策略独立编号。没有正式版号的四套按归档日期标识。仓库保存加密文本，策略名称、状态、既有研究代码和参数可公开查看。早期提交及旧分支仍可能含曾公开的原文。

| 编号 | 标识 | 策略 | 研究阶段 | 密文 | 状态 |
|---|---|---|---|---|---|
| 01 | CHIP | 筹码沉淀与产业催化 | 启动前 | [快照](chip/snapshot-2026-12-13/prompt.enc) | 研究 |
| 02 | RELAY | 主线情绪与资金接力 | 首板至三板 | [快照](relay/snapshot-2026-12-13/prompt.enc) | 研究 |
| 03 | EVENT | 重大事件驱动 | 公告后 | [快照](event/snapshot-2026-12-13/prompt.enc) | 研究 |
| 04 | B2 | 长上影大跌后二板缩量 | 二板之后 | [快照](b2/snapshot-2026-12-13/prompt.enc) | 冻结变体 |
| 05 | S1 | 底部三倍量突破 | 首板之前 | [v1.2](s1/v1.2/prompt.enc) | 当前运行 |
| 06 | S2 | 两次试盘后首板启动 | 首板次日 | [v1.2](s2/v1.2/prompt.enc) | 当前运行 |
| 07 | BOARD | 首板次日打板 | 半路与触板分轨 | [v7.1](board/v7.1/prompt.enc) | 修订候选 |
| 08 | REBOUND | 超跌反弹 | 急跌后 | [v2](rebound/v2/prompt.enc) | 基线与延后入场研究稿 |

历史基线保留 [S1 v1.1](s1/v1.1/prompt.enc) 与 [S2 v1.1](s2/v1.1/prompt.enc)。可核对 [S1 修订记录](s1/v1.2/CHANGELOG.md)、[S2 来源与实现](s2/HISTORY.md) 和[版本注册表](registry.json)。历史执行代码的日期与策略版本号分别记录。各策略的分组字母不通用。研究稿不表示实盘启用或收益验证。

## 本地使用

先在已核实的代码版本中检查完整性。仅校验密文使用 Python 3.10 或更新版本的标准库。

```bash
python3 prompt_vault.py verify
```

仅在自己信任的电脑上解密。密钥文件和导出目录均应位于仓库以外。下面的示例假设密钥保存在个人下载目录，输出目录必须尚不存在。请勿将密钥粘贴到网页、命令行参数、日志、议题或 CI。

```bash
python3 -m venv .venv
.venv/bin/python -m pip install cryptography
.venv/bin/python prompt_vault.py unlock --key "$HOME/Downloads/SignalLab-Recovery-Key.txt" --out "$HOME/SignalLab-Private"
```

默认导出八套当前版本。要包含历史基线，追加 `--history` 并选择新的输出目录。解密程序先核验所有所选记录，认证失败时不导出。请单独备份密钥，仓库无法恢复遗失的密钥。

## 维护

每条记录使用 AES-256-GCM 和独立的 12 字节随机 nonce。文件为 Base64 编码的 nonce、密文与 16 字节认证标签，附加认证数据为 UTF-8 编码的 `signal-lab:1:` 加仓库内密文相对路径。每版 metadata.json 和注册表分别记录原文与密文的 SHA-256。公开校验验证归档一致性，持钥解密额外验证认证标签和原文指纹。

新增前先在本地比对原文指纹。相同内容沿用已有版本，不重新加密。同版本出现不同内容须先核对来源并独立分版。新版本使用新目录和新 nonce，登记当前版本、父版本、修改原因及状态。不得提交明文、密钥、原文差异或解密结果。提交前运行以下检查。

```bash
python3 prompt_vault.py verify
python3 -m s1_baseline verify
python3 -m s2_baseline verify
python3 -m unittest discover -s tests
```
