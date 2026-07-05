---
title: Wiki 召回层级与经验晋升设计
type: compiled
domain: ai
category: 记忆系统
sources: []
provenance:
  compiled_at: '2026-06-30T05:21:49+00:00'
  final_compile: llm
  final_compiler_role: wiki_manager_llm
  llm_attempts:
  - error: 'local provider failed; falling back: HTTP 429: {"error": "HTTP 429", "detail":
      "{\"type\":\"error\",\"error\":{\"type\":\"rate_limit_error\",\"code\":\"1302\",\"message\":\"[1302][您的账户已达到速率限制，请您控制请求频率][20260630132143b2d1147b16c44dd1]\"},\"request_id\":\"20260630132143b2d1147b16c44dd1\"}"}'
    latency_ms: 483.3
    model: glm-4.7
    ok: false
    provider: zai
  - error: ''
    latency_ms: 5396.05
    model: deepseek-v4-flash
    ok: true
    provider: deepseek
  llm_provider: deepseek
  raw_file: macraw/ai/memory-system/wiki-recall-and-promotion-design.md
  workflow: wiki_manager.compile
created: '2026-04-28'
updated: '2026-06-30'
status: published
confidence: medium
generated_by: wiki_manager
source: memory/wiki_integration_research_report.md
tags:
- 记忆系统
- wiki
- 召回
- 晋升
- 架构
---
<!-- AUTO-GENERATED:WIKI-MANAGER START -->
# Wiki 召回层级与经验晋升设计

## 摘要
本文档基于 2026-04-25 的个人 Wiki 知识库深度整合报告，定义了 Wiki 在记忆系统中的定位（L1 级召回来源，高于碎片化经验）、三层召回架构（L1 宪法层、L2 融合召回、L3 Wiki 补偿），以及从每日经验到 Wiki 编译的晋升管道与维护治理方案。同时列出了落地优先级任务（P0-P2）。

## 关键信息

### Wiki 在记忆系统中的定位
- **AI Wiki (L0/L1)**：作为“系统宪法”，包含跨会话、跨任务的绝对铁律（路由、角色、底线）。
- **Finance Wiki (L1)**：作为“领域百科”，包含行业分析框架、交易规则细节、宏观变量监控指标。
- **定位结论**：Wiki compiled 应作为 **L1 级召回来源**，高于 mem0/gbrain 的碎片化经验。Wiki 负责“规则与框架”，mem0/gbrain 负责“个案与教训”。

### 召回机制设计
- **三层召回架构**：
  - **L1（宪法层）**：召回源为 AI Wiki L0 节点，系统/路由类查询 **强制** 路由至此。
  - **L2（融合召回）**：默认召回路径，使用 fusion_recall / gbrain。
  - **L3（Wiki 补偿）**：当 L2 相似度 < 0.7 时触发，使用 Wiki compiled 全文搜索。
- **memory_search + wiki 集成**：
  - `corpus=wiki` 路径应指向 `memory/obsidian-export/wiki/*/compiled/`。
  - 确保 `no_ignore=true` 或在 `.gitignore` 中为编译后目录设白名单。
  - 铁律优先原则：系统/路由类查询必须强制路由至 AI Wiki。

### 经验晋升机制（Wiki Promotion）
- **晋升管道**：每日经验 (`pending_fusion_write.jsonl`) → 引用 ≥ 3 次 或 标记为 High Importance → Wiki Raw 候选 → 审核 → 编译进入 `compiled/` → gbrain 向量化 (`index_wiki_to_gbrain.py`)。
- **维护治理方案**：
  - cron 自动编译：每日，由张居正负责。
  - 质量巡检：每周日，由 `memeo_sunday_workflow` 负责。
  - 晋升审查：达到阈值时触发，由白起负责。
- **落地优先级**：
  - **P0**：修正召回路径，解除对 `compiled/` 的过滤；AGENTS.md 同步脚本接入 wiki compile 流水线。
  - **P1**：落地 `index_wiki_to_gbrain.py`；启用 Finance Wiki 宏观/热点自动回填；建立 `wiki_promoter.py` 经验晋升脚本。
  - **P2**：编写 AI Wiki 应急排查 Playbook；建立 Wiki 召回回归测试集。

## 来源锚点

- [S1] `macraw/ai/memory-system/wiki-recall-and-promotion-design` (Wiki 召回层级与经验晋升设计) — `macraw/ai/memory-system/wiki-recall-and-promotion-design.md` — 原始分类：记忆系统

## 板块归类
- 记忆系统

## 时间线

### 自动提取时间线

- 2026-04-02 — > 基于 2026-04-25 的个人 Wiki 知识库深度整合报告。（来源：[S1] `macraw/ai/memory-system/wiki-recall-and-promotion-design` (Wiki 召回层级与经验晋升设计)）

## 关联知识

### 自动交叉链接

- 领域索引: [[ai/index|AI 知识库索引]]
<!-- AUTO-GENERATED:WIKI-MANAGER END -->

## Manual Notes

