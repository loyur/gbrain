---
title: "knowledge b04 证据包规范"
type: "compiled"
domain: "ai"
category: "Agent与自动化系统"
sources: []
provenance: {"compiled_at": "2026-06-30T03:58:53+00:00", "final_compile": "llm", "final_compiler_role": "wiki_manager_llm",
  "llm_attempts": [{"error": "local provider failed; falling back: RemoteDisconnected:
          Remote end closed connection without response", "latency_ms": 25161.83,
        "model": "glm-4.7", "ok": false, "provider": "zai"}, {"error": "", "latency_ms": 
          5551.52, "model": "deepseek-v4-flash", "ok": true, "provider": "deepseek"}],
  "llm_provider": "deepseek", "raw_file": "macraw/ai/knowledge-b04-证据包规范.md", "workflow": "wiki_manager.compile"}
created: "2026-06-30"
updated: "2026-06-30"
status: "published"
confidence: "medium"
generated_by: "wiki_manager"
id: "source.knowledge-b04-证据包规范"
ingestedAt: "2026-04-23 01:02:42.349000+00:00"
pageType: "source"
sourcePath: "/Users/loyu/.openclaw/workspace/memory/obsidian-export/wiki/ai/compiled/knowledge-b04-证据包规范.md"
sourceType: "local-file"
updatedAt: "2026-04-23 01:02:42.349000+00:00"

<!-- AUTO-GENERATED:WIKI-MANAGER START -->
# knowledge b04 证据包规范

## 摘要

证据包（execution_receipt）是白起复核流程的前置门禁系统，其核心功能是确保执行任务在进入人工复核前满足最低完整性要求。根据AGENTS.md第4节规定，证据包必须存放于固定路径`/Users/loyu/.openclaw/workspace/execution_receipt/`，并包含六个标准化文件。门禁机制采用“全有或全无”的二元判定逻辑：任何文件缺失或非零退出码都将直接触发fail状态，导致复核流程在入口处终止。这种设计反映了工程实践中对可追溯性和失败快速检测的重视。

## 关键信息

### 一、证据包的目录规范与路径固定性

证据包采用强制性的固定路径存储机制，不允许执行者自行决定存放位置或临时替代方案。AGENTS.md明确指定证据包目录为`/Users/loyu/.openclaw/workspace/execution_receipt/`。这一设计确保了白起复核系统能够以确定性方式定位和检索证据材料。在实际工程场景中，固定路径避免了因路径配置错误或执行者遗忘放置位置而导致复核失败的问题。规范文本强调“这意味着证据包有固定位置，不应临时放在其他目录替代”，表明路径约束是强制性的设计决策而非可协商的偏好。

### 二、六文件清单的完整性要求

证据包的内容由六个标准化文件构成，缺一不可，构成复核的最低材料门槛。规范明确列出必须包含的文件清单：`codex.log`（执行日志）、`exit_code`（退出状态码）、`before.sha256`（执行前哈希校验）、`after.sha256`（执行后哈希校验）、`changed_files.txt`（变更文件列表）、`execution_receipt.json`（结构化收据）。这六项文件的设计逻辑体现了完整审计链理念：日志提供执行轨迹、退出码标识执行结果、哈希值确保工件完整性、变更列表记录产出变化、JSON文件提供机器可读的元数据汇总。规范指出“这6项共同构成白起复核前的最低材料要求”，强调清单穷尽性。

### 三、二元门禁机制与失败快速检测

门禁规则采用严格的二元判定，任何非正常状态均导致流程终止而非降级处理。AGENTS.md的门禁规则表述直接明确：“缺件，白起直接fail”、“exit_code != 0，白起直接fail”。这种设计避免了部分失败场景下的模糊地带，要求执行者在提交复核前必须自行完成所有前置检查。规范明确“证据包不是‘尽量提供’的附件，而是复核前置条件”，将证据包的性质从可选附件提升为强制性门槛。退出码非零直接失败的设计体现了fail-fast原则，防止异常状态进入后续人工审核流程。

### 四、进入白起复核的三条件模型

任务进入白起复核需同时满足目录存在、文件齐全、退出码为零三个条件，任一缺失均阻断流程。规范总结了进入复核的具体条件：①证据包目录存在；②6个文件齐全；③exit_code为0。三条件采用“与”逻辑串联，意味着即使目录存在且退出码为零，只要文件清单不完整，复核流程仍会在门禁处终止。这种设计确保了复核输入的一致性和可预期性，便于白起系统建立标准化的处理流程。规范指出“如果其中任一条件不满足，复核流程就在门禁处终止”，体现了门禁作为流程把关的过滤作用。

## 来源锚点

- [S1] `macraw/ai/knowledge-b04-证据包规范` (knowledge b04 证据包规范) — `macraw/ai/knowledge-b04-证据包规范.md` — 原始分类：Agent与自动化系统

## 板块归类

Agent与自动化系统

## 时间线

### 自动提取时间线

- 2026-04-01 — created: 2026-04-18（来源：[S1] `macraw/ai/knowledge-b04-证据包规范` (knowledge b04 证据包规范)）
- 2026-04-01 — updated: 2026-04-18（来源：[S1] `macraw/ai/knowledge-b04-证据包规范` (knowledge b04 证据包规范)）
- 2026-04-02 — Updated: 2026-04-23T01:02:42.349Z（来源：[S1] `macraw/ai/knowledge-b04-证据包规范` (knowledge b04 证据包规范)）

## 关联知识

### 自动交叉链接

- 领域索引: [[ai/index|AI 知识库索引]]
<!-- AUTO-GENERATED:WIKI-MANAGER END -->

## Manual Notes
