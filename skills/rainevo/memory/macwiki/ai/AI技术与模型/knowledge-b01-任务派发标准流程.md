---
title: "knowledge b01 任务派发标准流程"
type: "compiled"
domain: "ai"
category: "AI技术与模型"
sources: []
provenance: {"compiled_at": "2026-06-30T03:35:21+00:00", "final_compile": "llm", "final_compiler_role": "wiki_manager_llm",
  "llm_attempts": [{"error": "local provider failed; falling back: RemoteDisconnected:
          Remote end closed connection without response", "latency_ms": 25172.43,
        "model": "glm-4.7", "ok": false, "provider": "zai"}, {"error": "", "latency_ms": 
          6317.51, "model": "deepseek-v4-flash", "ok": true, "provider": "deepseek"}],
  "llm_provider": "deepseek", "raw_file": "macraw/ai/knowledge-b01-任务派发标准流程.md", "workflow": "wiki_manager.compile"}
created: "2026-06-30"
updated: "2026-06-30"
status: "published"
confidence: "medium"
generated_by: "wiki_manager"
id: "source.knowledge-b01-任务派发标准流程"
ingestedAt: "2026-04-23 01:02:22.400000+00:00"
pageType: "source"
sourcePath: "/Users/loyu/.openclaw/workspace/memory/obsidian-export/wiki/ai/compiled/knowledge-b01-任务派发标准流程.md"
sourceType: "local-file"
updatedAt: "2026-04-23 01:02:22.400000+00:00"

<!-- AUTO-GENERATED:WIKI-MANAGER START -->
# knowledge b01 任务派发标准流程

## 摘要

任务派发标准流程是一套基于角色约束、模板约束与复核约束的标准化工作流，其核心逻辑为“先判断任务类型，再按固定模板派发，执行完成后进入复核闭环”。根据任务性质，系统将任务路由至不同角色：快速问答类由卧龙直接响应，执行类派给项羽，复杂编程代码派给张良，高质量审查与复核派给白起。每条派发信息须包含任务目标、执行边界、验收标准与超时时间四要素。执行完毕后，所有任务均须经白起复核并输出verdict，根据结果决定收口或打回修正。该流程旨在实现角色专业化分工、明确任务边界与统一质量审核。

## 关键信息

### 一、任务分类与角色路由机制

任务派发的首要步骤是进行任务分类，不同类型的任务对应不同的处理路径与执行角色。系统将任务划分为五个类别：
- **快速问答、澄清、结果转述**：由卧龙直接响应。
- **自动化、配置、cron、SQL、文件操作、数据处理等执行任务**，以及**批处理、巡检、回填、周期性流水线等简单长链任务**：统一派给项羽。
- **复杂编程代码任务**：派给张良。
- **高质量审查、验收复核、定点研究**：派给白起。

系统已明确废止A/B双路由机制，所有任务均按角色路由执行。

### 二、标准化派发模板与信息要素

派发信息具有明确的最小组成要素：
- 项羽和张良的派发模板要求采用“目标+边界+验收标准”的描述方式。
- 白起的派发模板则强调任务类型与具体复核内容。

标准派发信息需包含以下四要素：
1. **任务目标**：明确要达成的结果。
2. **执行边界**：界定任务范围与限制条件。
3. **验收标准**：用于判断任务完成质量。
4. **超时时间**：项羽与张良默认1200秒，白起默认900秒。

常规派工默认不显式传递模型参数，子agent的模型由配置文件决定。所有编程、配置、cron、SQL、自动化写任务必须通过包装器这一唯一允许的写任务入口。

### 三、白起复核闭环机制

白起复核是任务派发流程的质量把控核心环节。所有编程与执行任务完成后均须提交证据包给白起复核，白起根据证据包与执行结果输出四种verdict：
- **fail**：执行失败，存在明显问题。
- **pass-with-risk**：通过但存在潜在风险。
- **pass-with-note**：通过但需备注。
- **pass**：完全通过。

若出现无证据包或`exit_code != 0`的情况，白起直接判定为fail。对于fail或pass-with-risk的结果，任务需打回执行者修正后重新提交复核；对于pass-with-note的结果，需备注后收口；对于pass则直接收口。这一机制确保所有执行结果均纳入质量审核范畴，避免绕过审核直接收口。

### 四、特殊任务类型的额外约束

对于cron任务与外部I/O类任务，系统设有额外的规则约束：
- **超时规则**：cron、外部I/O、回测、爬虫类任务需至少上浮一档超时时间。
- **运行形态**：cron任务默认使用`isolated session`触发，不显式绑定`agentId`；isolated session类任务不允许主会话直接用`exec`代替。

这些规则表明任务派发流程需综合考虑任务性质与运行形态，不能仅依据任务表面名称进行分类与派发。

### 五、流程设计的目的与价值

综合任务派发标准流程的设计意图，其核心目的包含三个维度：
1. **角色专业化分工**：确保正确的角色处理正确的任务类型。
2. **边界明确化**：使每次派发都附带清晰的任务边界与验收标准。
3. **质量统一化**：所有执行结果统一进入白起复核回路，防止绕过审核直接收口。

这三个维度共同构成了任务派发作为标准工作流的价值基础，使其超越简单的任务转交功能，成为具有角色约束、模板约束和复核约束的综合性管理机制。

## 来源锚点

- [S1] `macraw/ai/knowledge-b01-任务派发标准流程` (knowledge b01 任务派发标准流程) — `macraw/ai/knowledge-b01-任务派发标准流程.md` — 原始分类：AI技术与模型

## 板块归类

AI技术与模型

## 时间线

### 自动提取时间线

- 2026-04-01 — created: 2026-04-18（来源：[S1] `macraw/ai/knowledge-b01-任务派发标准流程` (knowledge b01 任务派发标准流程)）
- 2026-04-01 — updated: 2026-04-18（来源：[S1] `macraw/ai/knowledge-b01-任务派发标准流程` (knowledge b01 任务派发标准流程)）
- 2026-04-02 — Updated: 2026-04-23T01:02:22.400Z（来源：[S1] `macraw/ai/knowledge-b01-任务派发标准流程` (knowledge b01 任务派发标准流程)）

## 关联知识

### 自动交叉链接

- 领域索引: [[ai/index|AI 知识库索引]]
<!-- AUTO-GENERATED:WIKI-MANAGER END -->

## Manual Notes
