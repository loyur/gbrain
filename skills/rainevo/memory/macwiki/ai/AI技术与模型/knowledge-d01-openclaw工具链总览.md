---
title: "knowledge d01 openclaw工具链总览"
type: "compiled"
domain: "ai"
category: "AI技术与模型"
sources: []
provenance: {"compiled_at": "2026-06-30T03:52:28+00:00", "final_compile": "llm", "final_compiler_role": "wiki_manager_llm",
  "llm_attempts": [{"error": "local provider failed; falling back: RemoteDisconnected:
          Remote end closed connection without response", "latency_ms": 25162.41,
        "model": "glm-4.7", "ok": false, "provider": "zai"}, {"error": "", "latency_ms": 
          6445.98, "model": "deepseek-v4-flash", "ok": true, "provider": "deepseek"}],
  "llm_provider": "deepseek", "raw_file": "macraw/ai/knowledge-d01-openclaw工具链总览.md",
  "workflow": "wiki_manager.compile"}
created: "2026-06-30"
updated: "2026-06-30"
status: "published"
confidence: "medium"
generated_by: "wiki_manager"
id: "source.knowledge-d01-openclaw工具链总览"
ingestedAt: "2026-04-23 01:02:55.779000+00:00"
pageType: "source"
sourcePath: "/Users/loyu/.openclaw/workspace/memory/obsidian-export/wiki/ai/compiled/knowledge-d01-openclaw工具链总览.md"
sourceType: "local-file"
updatedAt: "2026-04-23 01:02:55.779000+00:00"

<!-- AUTO-GENERATED:WIKI-MANAGER START -->
# knowledge d01 openclaw工具链总览

## 摘要

本页面系统梳理了当前工作区中 OpenClaw 工具链的核心架构与运作机制。该工具链的核心设计理念并非罗列底层命令集合，而是围绕“任务如何进入、如何执行、如何复核、如何处理特殊场景”建立了一套结构化的固定流程。工具链采用角色化分工模式，将不同类型的任务路由至对应的专业 Agent（卧龙、张良、白起、项羽）进行处理，形成了明确的职责边界。在执行层面，工具链对编程任务、配置任务及自动化任务设置了标准化的包装器入口，并通过派工模板（sessions_spawn）实现调度接口的统一管理。尤为重要的是，该工具链将门禁与闭环机制内嵌至工作流中，所有编程与执行任务均需经过白起的复核验收方可收口，从而确保了执行口径的一致性与可追溯性。

## 关键信息

### 一、角色化路由机制

OpenClaw 工具链的首要特征是建立了一套基于任务类型的角色化路由规则。该路由规则定义了五类任务与对应执行主体的映射关系：快速问答与澄清类任务直接由卧龙响应；复杂编程代码任务需经张良执行后再交白起复核；配置、cron、SQL、自动化及文件操作等执行类任务统一走项羽通道；简单长链任务同样归属项羽处理；而高质量审查、验收复核及定点研究类任务则由白起负责。这种路由机制的本质是将工具链的核心功能从“直接执行一切”转变为“角色化分工协作”，使得各 Agent 能够专注于其擅长领域，提升整体工作效率与质量。

### 二、编程任务的标准化执行规范

针对编程类任务，工具链明确规定了标准化的调用命令格式。该命令通过包装器 `/Users/loyu/bin/codex-with-env` 进行调用，关键参数包括：`--skip-git-repo-check` 跳过 Git 仓库检查、`--full-auto` 启用全自动模式、工作目录固定为 `/Users/loyu/.openclaw/workspace`、模型指定为 `gpt-5.4`、推理强度设置为 `medium`。标准化命令的意义在于确保编程执行环境的统一性，避免因执行路径差异导致的结果偏差。

### 三、包装器入口的门禁约束

工具链对写任务（编程、配置、cron、SQL、自动化写任务）设置了严格的入口约束：包装器是唯一允许的写任务入口，任何直接落盘的操作均被禁止。这一约束的核心目的在于规避两个主要风险：一是防止不同执行主体采用不一致的执行口径；二是确保每项任务均配备完整的证据包并经过合规的复核门禁，避免绕过关键审核节点。

### 四、派工模板的调度接口设计

工具链的调度核心依赖于 `sessions_spawn(...)` 派工模板，该模板针对不同任务类型提供了三种预设形式：张良模板用于复杂代码任务、项羽模板用于执行类任务、白起模板用于复核与定点研究。值得注意的是，常规派工场景下不需手动指定 `model` 参数，系统默认读取 `openclaw.json` 中对应 Agent 的模型配置，实现了配置管理与执行逻辑的分离。

### 五、白起复核的门禁闭环机制

白起在该工具链中承担最终门禁角色，其复核结论直接决定任务的收口状态。工具链定义了四种复核结果及其对应的后续动作：`fail`（白起直接判定失败）、`pass-with-risk`（存在风险，需打回修正）、`pass-with-note`（带备注收口）、`pass`（直接收口）。触发失败判定有两个充分条件：无证据包或 `exit_code != 0`。该机制确保所有编程与执行任务均需经过统一的验收复核流程。

### 六、特殊任务的差异化约束

对于 cron、外部 I/O、回测及爬虫类任务，工具链在通用规则基础上追加了特殊约束：超时时间需至少上浮一档以应对不可控的外部依赖；cron 任务默认使用 `isolated session` 触发，且不显式绑定 `agentId`；主会话禁止直接用 `exec` 命令替代 isolated session 的功能。这些差异化约束反映了工具链对任务风险等级与运行形态的分层管理思路。

## 来源锚点

- [S1] `macraw/ai/knowledge-d01-openclaw工具链总览` (knowledge d01 openclaw工具链总览) — `macraw/ai/knowledge-d01-openclaw工具链总览.md` — 原始分类：AI技术与模型

## 板块归类

AI技术与模型

## 时间线

### 自动提取时间线

- 2026-04-01 — created: 2026-04-18（来源：[S1] `macraw/ai/knowledge-d01-openclaw工具链总览` (knowledge d01 openclaw工具链总览)）
- 2026-04-01 — updated: 2026-04-18（来源：[S1] `macraw/ai/knowledge-d01-openclaw工具链总览` (knowledge d01 openclaw工具链总览)）
- 2026-04-02 — Updated: 2026-04-23T01:02:55.779Z（来源：[S1] `macraw/ai/knowledge-d01-openclaw工具链总览` (knowledge d01 openclaw工具链总览)）

## 关联知识

### 自动交叉链接

- 领域索引: [[ai/index|AI 知识库索引]]

## 冲突与待核实

- 正文包含风险词，建议人工核实并记录。
<!-- AUTO-GENERATED:WIKI-MANAGER END -->

## Manual Notes
