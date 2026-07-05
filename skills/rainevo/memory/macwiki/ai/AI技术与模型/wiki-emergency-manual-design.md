---
title: AI Wiki 应急手册 (Emergency Manual) 设计方案
type: compiled
domain: ai
category: AI技术与模型
sources: []
provenance:
  compiled_at: '2026-06-30T03:56:43+00:00'
  final_compile: llm
  final_compiler_role: wiki_manager_llm
  llm_attempts:
  - error: 'local provider failed; falling back: RemoteDisconnected: Remote end closed
      connection without response'
    latency_ms: 25159.6
    model: glm-4.7
    ok: false
    provider: zai
  - error: ''
    latency_ms: 5760.93
    model: deepseek-v4-flash
    ok: true
    provider: deepseek
  llm_provider: deepseek
  raw_file: macraw/ai/system-architecture/internal/wiki-emergency-manual-design.md
  workflow: wiki_manager.compile
created: '2026-06-30'
updated: '2026-06-30'
status: published
confidence: medium
generated_by: wiki_manager
---
<!-- AUTO-GENERATED:WIKI-MANAGER START -->
# AI Wiki 应急手册 (Emergency Manual) 设计方案

## 摘要

本文档由设计者白起于2026-04-25制定，旨在为AI助手在无法通过自动化召回获取Wiki知识或主会话上下文丢失时，提供一套标准的人工/脚本干预路径。核心目标是确保知识库的“最后1公里”可达。文档包含知识索引目录、应急排查路径及常见问题FAQ。

## 关键信息

### 1. 知识索引目录结构

当前Wiki（AI Domain）文件分布在 `memory/obsidian-export/wiki/ai/compiled/` 目录下，主要分类如下：

- **A. 系统架构 (System Architecture)**
  - `A01-卧龙系统总览.md`: 整体框架与组件关系。
  - `A02-角色职责定义.md`: 不同Agent角色（如白起、卧龙）的职责。
  - `A03-任务路由规则.md`: 任务如何分发。
- **B. 任务与流程 (Tasks & Workflow)**
  - `B01-任务派发标准流程.md`: P0-P2任务处理规范。
  - `B02-超时管理与升级策略.md`: 长耗时任务处理。
  - `B03-白起复核回路.md`: 质量控制流程。
- **D. 技能与工具 (Skills & Tools)**
  - `D01-OpenClaw工具链总览.md`: 核心工具列表。
  - `D02-Memory系统架构/指南.md`: 记忆系统使用与维护。
  - `D04-Skill调用机制.md`: 技能扩展协议。
- **E/F. 记忆与实盘 (Memory & Trading)**
  - `E01-Memevo架构总览.md`: 记忆演化系统设计。
  - `F02-QMT实盘经验集.md`: 量化交易实盘注意事项。

### 2. 应急排查路径（三步法）

当召回失败时，按以下顺序排查：

- **Step 1: 检查 Compiled 目录**
  - 在shell中搜索关键词：`grep -r "关键词" memory/obsidian-export/wiki/ai/compiled/`
  - 如果 `compiled` 目录为空或文件缺失，说明编译链路中断。

- **Step 2: 检查 Raw 源文件**
  - 检查 `memory/obsidian-export/wiki/ai/raw/` 目录。
  - 如果 `raw` 有文件但 `compiled` 没有，手动触发编译：`python3 skills/memevo/scripts/wiki_compile.py --wiki ai`

- **Step 3: 检查 Mem0 索引状态**
  - 检查是否已同步到mem0：`python3 scripts/memory_consolidation/index_wiki_to_gbrain.py --domain ai --dry-run`
  - 如果 `planned_writes > 0`，说明有更新未同步，执行：`python3 scripts/memory_consolidation/index_wiki_to_gbrain.py --domain ai`

### 3. 常见问题FAQ

- **Q: 为什么搜索“Memevo”没结果？**
  - A: 检查 `fusion_recall` 是否开启了 `L3-wiki` 模式（`--layers L1,L2,L3`），或使用 `cascade-recall` 命令查看L1命中情况。
- **Q: 如何强制刷新某个Wiki页面的索引？**
  - A: 修改 `raw` 文件的内容（如加个空格），重新编译并执行 `index_wiki_to_gbrain.py`。

## 来源锚点

- [S1] `macraw/ai/system-architecture/internal/wiki-emergency-manual-design` (AI Wiki 应急手册 (Emergency Manual) 设计方案) — `macraw/ai/system-architecture/internal/wiki-emergency-manual-design.md` — 原始分类：AI技术与模型

## 板块归类

AI技术与模型

## 时间线

### 自动提取时间线

- 2026-04-02 — > 设计者：白起 | 日期：2026-04-25（来源：[S1] `macraw/ai/system-architecture/internal/wiki-emergency-manual-design` (AI Wiki 应急手册 (Emergency Manual) 设计方案)）

## 关联知识

### 自动交叉链接

- 领域索引: [[ai/index|AI 知识库索引]]
<!-- AUTO-GENERATED:WIKI-MANAGER END -->

## Manual Notes

