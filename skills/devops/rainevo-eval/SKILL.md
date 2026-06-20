---
name: rainevo-eval
name_cn: 双向记忆系统
description: Rainevo 双向内存机制（forward RAG + backward capture + crystallization）的考核评估与优化执行框架
version: 1.0.0
author: 大象
platforms: [macos, linux]
metadata:
  hermes:
    tags: [rainevo, memory, provider, evaluation, optimization]
    related_skills: [hermes-routing-brain, hermes-multi-role-system, rainevo-core]
triggers:
  - 考核/评估双向内存机制
  - 优化 Rainevo Memory Provider
  - 检查 hermes-session 页面
  - prefetch/sync_turn 评估
  - Rainevo 健康检查
---

# Rainevo 双向内存机制 — 考核与优化执行框架

> 用于评估 RainevoMemoryProvider（plugins/rainevo/__init__.py）的运行效果、发现问题、执行优化。

## 背景

RainevoMemoryProvider 于 2026-06-20 14:33 激活（commit `bba2d5fd` + `410acb9c`），提供：
- **正向 RAG (prefetch)**：每轮对话前自动查询 gbrain 知识库，注入 `<rainevo-context>` 标签
- **反向捕获 (sync_turn)**：有价值对话轮次异步写入 hermes-session 类型页面
- **会话结晶 (on_session_end)**：会话结束时生成结晶摘要写入 gbrain
- **工具暴露**：`rainevo_query`、`rainevo_save`

## 考核五维

### 1. 正向 RAG 质量

| 指标 | 测量方式 | 达标线 |
|---|---|---|
| 命中率 | context 与用户问题的语义匹配（抽样） | ≥60% |
| 延迟 | queue→ready 时间 | <3s |
| 利用率 | 模型实际调用 rainevo_query 频次 | 每周≥3次 |
| 噪音率 | 注入内容与话题无关比例（抽样） | ≤20% |
| fail-open | gbrain 失败次数/总 prefetch | ≤5% |

### 2. 反向捕获质量

| 指标 | 测量方式 | 达标线 |
|---|---|---|
| 捕获率 | 非 trivial turn 被 sync 的比例 | ≥80% |
| 写入成功率 | gbrain capture → true | ≥90% |
| 内容完整性 | 关键决策不被 20K cap 截断 | 99% |
| 写入延迟 | turn→gbrain 可查时间 | <10s |

### 3. 会话结晶

| 指标 | 达标线 |
|---|---|
| 结晶覆盖率 | ≥90% |
| 有用性（含关键决策） | ≥80% |

### 4. 稳定性

| 指标 | 达标线 |
|---|---|
| fail-open 完整 | 必须 100% |
| 线程泄漏 | 0 orphan |
| 12h RSS 增长 | <50MB |
| 日志噪音 | <10 warning/天 |

## 每周评估

```python
gbrain stats | grep hermes-session          # 页面数
gbrain query --query "crystallization" -l 5 # 最近写入
grep "Rainevo.*failed" ~/.hermes/logs/*.log # 异常
```

## 优化清单（10 项 — 已全部落地）

| 档位 | 项 | 状态 | Commit |
|---|---|---|---|
| P0 | sync_turn 保序 + 告警 + 捕获粒度 + 结晶去重 | ✅ | `a659e0b4` |
| P1-P2 | prefetch 限流 + recency + 可见性 + expand | ✅ | `d22117b0` |
| P0 | 监控 cron 双节奏（6h 快速 + 每日完整） | ✅ | cron `d9ff8cf23b33` + `3676c1c8c9c3` |

## 验证命令

```bash
grep 'provider: rainevo' ~/.hermes/config.yaml  # 是否激活
gbrain stats | grep hermes-session               # 页面计数
gbrain query --query "hermes-session" --limit 5  # 最近写入
grep -r "Rainevo.*failed" ~/.hermes/logs/        # 日志异常
```
