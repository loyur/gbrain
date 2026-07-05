---
title: "knowledge a03 任务路由规则"
type: "compiled"
domain: "ai"
category: "AI技术与模型"
sources: []
provenance: {"compiled_at": "2026-06-30T03:51:55+00:00", "final_compile": "llm", "final_compiler_role": "wiki_manager_llm",
  "llm_attempts": [{"error": "local provider failed; falling back: RemoteDisconnected:
          Remote end closed connection without response", "latency_ms": 25162.46,
        "model": "glm-4.7", "ok": false, "provider": "zai"}, {"error": "", "latency_ms": 
          6608.09, "model": "deepseek-v4-flash", "ok": true, "provider": "deepseek"}],
  "llm_provider": "deepseek", "raw_file": "macraw/ai/knowledge-a03-任务路由规则.md", "workflow": "wiki_manager.compile"}
created: "2026-06-30"
updated: "2026-06-30"
status: "published"
confidence: "medium"
generated_by: "wiki_manager"
id: "source.knowledge-a03-任务路由规则"
ingestedAt: "2026-04-23 01:01:42.608000+00:00"
pageType: "source"
sourcePath: "/Users/loyu/.openclaw/workspace/memory/obsidian-export/wiki/ai/compiled/knowledge-a03-任务路由规则.md"
sourceType: "local-file"
updatedAt: "2026-04-23 01:01:42.608000+00:00"

<!-- AUTO-GENERATED:WIKI-MANAGER START -->
# knowledge a03 任务路由规则

## 摘要
卧龙系统通过角色化分工实现任务的智能路由分配，其核心设计理念是将不同复杂度的任务导向最适配的执行角色。系统建立了从快速问答到复杂编程的完整映射体系，并配置了白起作为强制复核节点形成质量闭环。该路由机制明确废止了A/B双路由模式，转而采用统一的角色路由策略，同时对高阶模型的使用范围进行了明确限制，以避免资源错配。整体架构体现了“路由与执行分离、复核与闭环并行”的设计哲学。

## 关键信息

### 一、角色映射机制与任务分类
卧龙系统将任务类型与执行角色建立了明确的固定映射关系，形成了五类基础路由路径：
- **快速问答、澄清及结果转述**等低复杂度交互任务 → 卧龙
- **执行类任务**（自动化、配置、Cron作业、SQL操作、文件操作及数据处理等）→ 项羽
- **简单长链任务**（批处理、巡检、回填及周期性流水线）→ 项羽
- **复杂编程代码任务** → 张良
- **高质量审查、验收复核及定点研究** → 白起

该映射表为系统提供了稳定的任务分流基线，确保各类任务均有明确的处理入口。

### 二、分层判断流程与优先级设计
系统遵循严格的分层顺序进行路由判断：
1. 首先判定是否为快速问答或结果转述 → 卧龙处理
2. 继而判断是否属于执行类任务且不涉及复杂源代码实现 → 项羽处理
3. 随后识别是否存在复杂编程代码修改、重构或代码级bug修复 → 张良处理
4. 最后针对高质量审查与验收复核任务 → 白起承接

四个层级从简单到复杂、从交互到执行递进，确保路由决策的确定性。

### 三、补充规则与约束边界
系统规定了若干必须同时遵守的补充规则：
- A/B双路由模式已正式废止，统一改为按角色路由执行
- Cron任务默认以`isolated`方式触发，不指定特定角色处理
- 白起与张良作为高阶模型，明确不承接Cron任务和简单长链任务
- 卧龙作为路由协调者，明确不亲自执行任何任务，其职能严格限定在任务分配层面

### 四、执行闭环与复核机制
任务路由延伸至完整的执行闭环：
- 项羽负责的执行类任务完成后，自动进入白起的复核流程
- 张良负责的复杂编程任务完成后，同样进入白起复核环节
- 白起输出verdict后，任务方可最终收口

形成“执行-复核-收口”的三层闭环结构，有效降低任务输出的风险敞口。

### 五、任务语义类型自动识别机制
系统引入了基于语义关键词的自动识别机制，将任务语义分为四个层级：
- **L1研究类**：关键词如研究、分析、学习
- **L2编程代码类**：关键词如代码、实现、修复
- **L3执行类**：关键词如自动化、配置、批处理
- **L4问答/澄清类**

识别时遵循L1 > L2 > L3的优先级决策树，并设有特殊规则（如任务名含“学习/研究/分析”但仅有L3关键词时，需升一级复核）。此机制通过语义预检确保任务按其实际内容类型路由，而非机械分配。

### 六、路由原则的哲学内涵
从整体设计可归纳出五条核心原则：
- 问答类任务由卧龙直接处理以提高响应效率
- 执行类任务优先交给项羽以实现专业分工
- 复杂编程类任务仅交给张良以确保技术深度
- 审查和研究类任务仅交给白起以维护质量标准
- 卧龙负责路由调度但不代替执行者落地实现

通过明确分工降低串位风险，为每类任务设置固定入口与固定闭环，构建可预期、可控的系统运作模式。

## 来源锚点

- [S1] `macraw/ai/knowledge-a03-任务路由规则` (knowledge a03 任务路由规则) — `macraw/ai/knowledge-a03-任务路由规则.md` — 原始分类：AI技术与模型

## 板块归类
AI技术与模型

## 时间线

### 自动提取时间线

- 2026-04-02 — Updated: 2026-04-23T01:01:42.608Z（来源：[S1] `macraw/ai/knowledge-a03-任务路由规则` (knowledge a03 任务路由规则)）
- 2026-04-02 — created: 2026-04-21（来源：[S1] `macraw/ai/knowledge-a03-任务路由规则` (knowledge a03 任务路由规则)）
- 2026-04-02 — updated: 2026-04-21（来源：[S1] `macraw/ai/knowledge-a03-任务路由规则` (knowledge a03 任务路由规则)）

## 关联知识

### 自动交叉链接

- 领域索引: [[ai/index|AI 知识库索引]]
<!-- AUTO-GENERATED:WIKI-MANAGER END -->

## Manual Notes
