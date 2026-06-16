---
name: reports
version: 1.0.0
description: 回测报告与策略分析报告输出目录。存储回测报告 .md 文件，供查阅、对比和审核。
triggers:
  - "reports"
  - "回测报告"
  - "策略分析报告"
---

# Reports

## 定位
`skills/reports/` 是回测报告与策略分析报告的存储目录，不包含可执行脚本。

## 包含内容
- `ma_stop_loss_profit_report.md` — 均线止盈止损策略回测报告
- 后续回望/回测输出也可存放于此

## 不做什么
- 不产生新报告（由回望、回测等 skill 生成后输出至此）
- 不包含运行逻辑

## 使用方式
- Agent 可在需要查阅历史回测报告时读取本目录文件
- 新报告产出后按约定格式写入本目录
