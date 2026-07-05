---
title: AI Wiki 维护巡检报告
type: log
domain: ai
category: AI技术与模型
sources: []
provenance:
  compiled_at: '2026-06-29T00:06:27+00:00'
  final_compile: llm
  final_compiler_role: wiki_manager_llm
  llm_attempts:
  - error: ''
    latency_ms: 262407.43
    model: glm-4.7
    ok: true
    provider: zai
  llm_provider: zai
  raw_file: macraw/ai/ai-wiki-maintenance-report-2026-04-30.md
  workflow: wiki_manager.compile_batch
created: '2026-04-30'
updated: '2026-06-29'
status: draft
confidence: medium
generated_by: wiki_manager
---
<!-- AUTO-GENERATED:WIKI-MANAGER START -->
# AI Wiki 维护巡检报告 (2026-04-30)

## 摘要
本报告对 AI Wiki 的 raw/ 和 compiled/ 目录进行了巡检，发现了版本不一致（Stale）和文件缺失（Missing）的问题，识别了若干高价值未编译文件，并提出了重建与索引优化建议。

## 关键信息

### 目录检查结果
- **Raw 目录**：共 148 个 .md 文件，无空文件或纯 frontmatter 文件。
- **Compiled 目录**：共 97 个 .md 文件，存在大量不一致。
  - **Stale 文件**：10 个文件 compiled 版本落后于 raw（如“任务路由规则”、“模型配置与选型”等）。
  - **Missing 文件**：50+ 个文件在 compiled/ 中缺失，主要集中在“经验沉淀”（券商研报）、“工具链”、“记忆系统”等板块。

### 关键 Raw 文件发现
巡检发现以下 Raw 文件内容质量高，建议纳入 Compiled：
- **TRS Skill Card 评估**：清华 TRS 框架评估与落地建议。
- **知识图谱结构洞察**：gbrain 社区检测报告，含 4115 节点分析。
- **记忆演化模式分析**：events.jsonl 实证分析，指出 37% 重复率问题。
- **排障检查清单**：常见故障排查流程。

### 建议行动
- **P1**：触发 wiki_compile 重建，消除 raw 与 compiled 的差距。
- **P2**：为“工作流程”、“工具链”、“经验沉淀”三个板块建立 compiled/ 子目录索引。
- **P3**：将“经验沉淀”中的券商研报移至 Finance Wiki。

## 来源锚点

- [S1] `macraw/ai/ai-wiki-maintenance-report-2026-04-30` (AI Wiki 维护巡检报告) — `macraw/ai/ai-wiki-maintenance-report-2026-04-30.md` — 原始分类：AI技术与模型

## 板块归类
AI技术与模型

## 时间线

### 自动提取时间线

- 2026-04-02 — 10. **GitHub 爬虫学习**（`github_crawler_learning/2026-04-28.md`）— AKShare + Scrapling 分析（来源：[S1] `macraw/ai/ai-wiki-maintenance-report-2026-04-30` (AI Wiki 维护巡检报告)）
- 2026-04-02 — memory/debate/ | 1 个近期文件（2026-04-24 debate results）— 已存在于 raw/（来源：[S1] `macraw/ai/ai-wiki-maintenance-report-2026-04-30` (AI Wiki 维护巡检报告)）
- 2026-04-03 — # AI Wiki 维护巡检报告（2026-04-30）（来源：[S1] `macraw/ai/ai-wiki-maintenance-report-2026-04-30` (AI Wiki 维护巡检报告)）
- 2026-04-03 — *报告生成时间：2026-04-30 07:00 CST*（来源：[S1] `macraw/ai/ai-wiki-maintenance-report-2026-04-30` (AI Wiki 维护巡检报告)）

## 关联知识

### 自动交叉链接

- 领域索引: [[ai/index|AI 知识库索引]]

## 冲突与待核实

- 正文包含风险词，建议人工核实并记录。
<!-- AUTO-GENERATED:WIKI-MANAGER END -->

## Manual Notes

