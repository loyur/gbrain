---
title: Wiki 知识库整合方案
type: compiled
domain: ai
category: 记忆系统
sources: []
provenance:
  compiled_at: '2026-06-30T05:14:46+00:00'
  final_compile: llm
  final_compiler_role: wiki_manager_llm
  llm_attempts:
  - error: 'local provider failed; falling back: HTTP 429: {"error": "HTTP 429", "detail":
      "{\"type\":\"error\",\"error\":{\"type\":\"rate_limit_error\",\"code\":\"1302\",\"message\":\"[1302][您的账户已达到速率限制，请您控制请求频率][20260630131440c38d6f9713244e89]\"},\"request_id\":\"20260630131440c38d6f9713244e89\"}"}'
    latency_ms: 802.28
    model: glm-4.7
    ok: false
    provider: zai
  - error: ''
    latency_ms: 6357.82
    model: deepseek-v4-flash
    ok: true
    provider: deepseek
  llm_provider: deepseek
  raw_file: macraw/ai/memory-system/Wiki知识库整合方案.md
  workflow: wiki_manager.compile
created: '2026-04-28'
updated: '2026-06-30'
status: published
confidence: medium
generated_by: wiki_manager
source:
- memory/wiki_integration_research_report.md
tags:
- ai
- wiki
- 记忆系统
- 知识库
- 召回
---
<!-- AUTO-GENERATED:WIKI-MANAGER START -->
# Wiki 知识库整合方案

## 摘要

本文档是 Wiki 在记忆系统中的整合方案，完成于 2026-04-25，状态为“研究完成/待执行”。核心内容涵盖 Wiki 在记忆系统中的定位、AI Wiki 与 Finance Wiki 的现状评估、召回机制设计、维护治理方案、与经验结晶的整合，以及落地优先级。方案旨在将 Wiki 作为 L1 级召回来源，高于碎片化经验，负责“规则与框架”，而碎片记忆负责“个案与教训”。

## 关键信息

### Wiki 在记忆系统中的定位与层级

- **AI Wiki (L0/L1)**：系统宪法，包含跨会话、跨任务的绝对铁律（路由、角色、底线）。
- **Finance Wiki (L1)**：领域百科，包含行业分析框架、交易规则细节、宏观变量监控指标。
- **核心结论**：Wiki compiled 应作为 **L1 级召回来源**，高于碎片化经验。Wiki 负责“规则与框架”，碎片记忆负责“个案与教训”。

### 现状评估与改进建议

- **AI Wiki 现状评估**：结论为 **PASS**。结构完整，核心文件（A01-A03）清晰定义了卧龙系统的运作方式。
  - **改进建议 (P2)**：
    - 增加 **Emergency Playbooks**：针对 API 529、Codex 超时等常见工程故障的标准化排查手册。
    - 同步 `AGENTS.md` 变更：建立自动化同步机制将 AGENTS.md 内容定期固化到 Wiki。
- **Finance Wiki 现状评估**：结论为 **PASS-WITH-RISK**。交易规则部分（持仓股票池）非常详实，但宏观分析和行业研究（sectors）多为“空壳模板”，数据新鲜度严重不足。
  - **改进建议 (P1)**：
    - 启动数据自动化回填：利用 `daily_news_to_knowledge.py` 将行业热点、宏观变量自动写入 Wiki raw。
    - 整合风险参数：将各策略的止损线、止盈阈值在 Wiki 中心化维护，而非硬编码在代码中。

### 召回机制与维护治理

- **召回机制设计**：
  - **`memory_search` 生效**：修改插件配置，将 `corpus=wiki` 路径显式指向 `memory/obsidian-export/wiki/*/compiled/`。
  - **自动 Fallback**：当 `fusion_recall` (L2) 相似度低于 0.7 时，触发 Wiki (L1) 全文检索或目录标题匹配。
  - **铁律优先**：系统/路由类查询强制路由至 AI Wiki L0 节点。
- **维护治理方案**：
  - **编译**：每日 cron，自动 compile，LLM 通道：opencode-go/deepseek-v4-flash（主）→ deepseek-v4-flash（备）。
  - **质量巡检**：每周日，`memevo_sunday_workflow` 触发。
  - **经验晋升 (Wiki Promotion)**：按需，经验原子在 `pending_fusion_write` 被引用 >3 次或标记 High Importance → 自动生成 Wiki Raw。
  - **回归测试 (P2)**：编译后，自动运行黄金 Query 集合，验证召回结果是否符合预期。

### 与经验结晶的整合及落地优先级

- **关系定义**：
  - `pending_fusion_write` 是 Wiki 的 **预备役**。
  - Wiki 是 `pending_fusion_write` 的 **升维终点**。
- **整合动作**：落地 `index_wiki_to_gbrain.py`，实现 Wiki 内容的向量化检索，解决 Wiki 节点过大导致的 Context 浪费。
- **落地优先级**：
  - **P0（1-2天）**：
    1. 修正召回路径，解除对 compiled/ 的过滤。
    2. 将 AGENTS.md 同步脚本接入 Wiki compile 流水线。
  - **P1（3-5天）**：
    1. 落地 `index_wiki_to_gbrain.py`。
    2. 启用 Finance Wiki 宏观/热点自动回填流水线。
    3. 建立 `wiki_promoter.py` 经验晋升脚本。
  - **P2（5-7天）**：
    1. Emergency Playbooks。
    2. 回归测试套件。

## 来源锚点

- [S1] `macraw/ai/memory-system/Wiki知识库整合方案` (Wiki 知识库整合方案) — `macraw/ai/memory-system/Wiki知识库整合方案.md` — 原始分类：记忆系统

## 板块归类

记忆系统

## 时间线

### 自动提取时间线

- 2026-04-02 — > 日期：2026-04-25 | 状态：研究完成/待执行（来源：[S1] `macraw/ai/memory-system/Wiki知识库整合方案` (Wiki 知识库整合方案)）
- 2026-04-02 — `memory/wiki_integration_research_report.md` — 完整研究报告（2026-04-25）（来源：[S1] `macraw/ai/memory-system/Wiki知识库整合方案` (Wiki 知识库整合方案)）

## 关联知识

### 自动交叉链接

- 领域索引: [[ai/index|AI 知识库索引]]
<!-- AUTO-GENERATED:WIKI-MANAGER END -->

## Manual Notes

