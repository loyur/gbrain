---
type: report
title: Memory Evolution Papers Assessment
date: '2026-07-01T00:00:00.000Z'
source: zhuque-research
ingested_via: 'mcp:put_page'
ingested_at: '2026-07-01T01:00:23.445Z'
source_kind: 'mcp:put_page'
tags:
  - deltamem
  - live-evo
  - memory-evolution
  - memrl
  - survey
---

# 记忆进化策略论文评估报告：DeltaMem / Live-Evo / MemRL

## 综合结论

### 优先级排序

| 优先级 | 论文 | 评分 | 价值 |
|--------|------|------|------|
| 🥇 **第一优先** | **Live-Evo** | ⭐⭐⭐⭐⭐ | 双银行结构 + 动态权重衰减，直击"自动遗忘"缺失 |
| 🥇 **并列第一** | **MemRL** | ⭐⭐⭐⭐⭐ | Q-value 两阶段检索，纯增量提升召回质量 |
| 🥈 **第二优先** | **DeltaMem** | ⭐⭐⭐⭐ | 端到端 RL 训练周期长，但奖励设计有架构指导意义 |

### 轻量起步方案（建议 2 周内）

```
Week 1: MemRL Phase 1 + Live-Evo Phase 1 (并行)
├── memory.db 加 utility_score 字段（初始 0.5）
├── curator 报告后根据任务结果调整 weight/utility_score
├── 每条记忆增加 weight 字段（初始 1.0）
└── core.log 加反馈标记以支持闭环

Week 2: MemRL Phase 3 + Live-Evo Phase 2 (串行)
├── gbrain recall 加两阶段检索（相似度 → 价值重排序）
├── background_review 输出编译为 guideline 存入 brain
└── 可选：A/B 对比有记忆/无记忆结果记录到日志
```

### 要点
- 不引入新框架，所有改动在现有 curator + memory.db + gbrain recall 上做增量
- 不训练模型，纯非参数化策略调整
- 每条改动加 feature flag，不破坏现有逻辑
