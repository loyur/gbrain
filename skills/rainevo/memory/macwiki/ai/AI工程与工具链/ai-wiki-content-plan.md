---
title: "AI Wiki 内容体系规划"
type: "compiled"
domain: "ai"
category: "AI工程与工具链"
sources: []
provenance: {"compiled_at": "2026-06-30T05:13:31+00:00", "final_compile": "llm", "final_compiler_role": "wiki_manager_llm",
  "generated_by": "baiqi-research", "llm_attempts": [], "llm_provider": "deepseek",
  "raw_file": "macraw/ai/ai-engineering-toolchain/ai-wiki-content-plan.md", "source_type": "manual",
  "workflow": "wiki_manager.compile"}
created: "2026-04-16"
updated: "2026-06-30"
status: "archive"
confidence: "high"
generated_by: "wiki_manager"
source_memory_id: "knowledge:ai-wiki-content-plan"
source_memory_ids: []

<!-- AUTO-GENERATED:WIKI-MANAGER START -->
# AI Wiki 内容体系规划

## 摘要

本文档是 AI Wiki 内容体系的总体规划，定义了 6 个一级分类（系统架构与角色、工作流与操作规程、Prompt 与模型技巧、工具使用指南、记忆系统、实战经验库），并规划了 22 个具体页面的标题、来源、优先级和内容大纲。其中 5 个 P0 页面（卧龙系统总览、角色职责定义、任务路由规则、任务派发标准流程、白起复核回路）被列为最高优先级，可直接从现有配置文件提取生成。

## 关键信息

### 一、一级分类体系

AI Wiki 按 6 个一级分类组织，覆盖系统架构、工作流、Prompt、工具、记忆和经验六大领域：

| 编号 | 分类 | 说明 |
|------|------|------|
| A | 系统架构与角色 | OpenClaw 配置架构、角色定义、路由规则 |
| B | 工作流与操作规程 | 已验证有效的标准操作流程、playbook |
| C | Prompt 与模型技巧 | Prompt engineering、模型选型、调参经验 |
| D | 工具使用指南 | OpenClaw 工具链（memory、session、skill、wiki 等） |
| E | 记忆系统 | Memevo 架构、记忆分层、写入规则、遗忘治理 |
| F | 实战经验库 | Learnings 提炼、踩坑总结、模式识别 |

### 二、P0 页面规划（5 个最高优先级）

| 页面标题 | 来源 | 预估字数 | 核心内容 |
|----------|------|----------|----------|
| A01-卧龙系统总览 | AGENTS.md §0-1、SOUL.md、IDENTITY.md | 800-1200 | 1 主会话+3 角色 agent 架构、调度权与执行权分离原则、三大使命 |
| A02-角色职责定义 | AGENTS.md §1、各角色 SOUL.md | 1000-1500 | 卧龙/项羽/张良/白起职责边界、禁止事项、核心信条、「不串位」原则 |
| A03-任务路由规则 | AGENTS.md §2、MEMORY.md §2 | 600-900 | 任务分类→执行角色映射决策树、特殊预审触发条件 |
| B01-任务派发标准流程 | 已有 compiled/knowledge-wolong-dispatch-timeout-playbook.md + AGENTS.md §6A | 800-1000 | 三问前置审查、四段式拆解、派工模板、Recall Gate |
| B03-白起复核回路 | AGENTS.md §4-6、MEMORY.md §2 verdict 段 | 800-1000 | 证据包门禁、verdict 四档判定、打回修正流程、知识闭环门禁 |

### 三、完整页面规划表

#### A. 系统架构与角色

| 页面标题 | 来源 | 优先级 | 说明 |
|----------|------|--------|------|
| A01-卧龙系统总览 | 新写（提取 AGENTS.md + SOUL.md + IDENTITY.md） | **P0** | 整体架构：1 主会话 + 3 角色 agent 的设计理念与协作关系 |
| A02-角色职责定义 | 新写（提取 AGENTS.md + 各角色 SOUL.md） | **P0** | 卧龙/项羽/张良/白起四角色的职责边界、禁止事项、核心信条 |
| A03-任务路由规则 | 新写（提取 AGENTS.md §2 + MEMORY.md §2） | **P0** | 任务分类→执行角色的映射表 + 路由决策树 |
| A04-核心配置文件说明 | 新写（提取 TOOLS.md + AGENTS.md 配置段） | P1 | AGENTS.md/SOUL.md/USER.md/TOOLS.md/MEMORY.md 各文件定位与维护规范 |
| A05-模型配置与选型 | 新写（提取 memory/2026-04-16-model-config-update-agents.md + TOOLS.md） | P1 | 各角色当前模型、fallback 链、选型依据 |
| A06-三大使命与战略目标 | 新写（提取 IDENTITY.md） | P1 | 进化/自养/共生三大使命的内涵与当前进展 |

#### B. 工作流与操作规程

| 页面标题 | 来源 | 优先级 | 说明 |
|----------|------|--------|------|
| B01-任务派发标准流程 | 已有 compiled（卧龙调度超时 playbook） | **P0** | 三问前置审查 + 四段式拆解 + 派工模板 |
| B02-超时管理与升级策略 | 已有 compiled（卧龙调度超时 playbook 提取） | P1 | 分级超时矩阵 + 升级三选一策略 |
| B03-白起复核回路 | 新写（提取 AGENTS.md §4-5 + MEMORY.md §2 verdict 段） | **P0** | 证据包门禁 + verdict 四档闭环 + 复核流程 |
| B04-证据包规范 | 新写（提取 AGENTS.md §4） | P1 | execution_receipt 目录结构与缺件处理 |
| B05-Git 操作规范 | 新写（提取 mid-term.md Git 段） | P1 | commit 纪律、init 状态管理、执行后 git 操作 |
| B06-Cron 任务管理规范 | 新写（提取 MEMORY.md §3 + TOOLS.md cron 段） | P1 | isolated session 模式、配置变更验证、不绑定 agentId |

#### C. Prompt 与模型技巧

| 页面标题 | 来源 | 优先级 | 说明 |
|----------|------|--------|------|
| C01-Prompt 技巧合集 | 新写（需日常积累） | P1 | 各场景下验证有效的 prompt 模板与技巧 |
| C02-模型能力边界与适配 | 新写（需日常积累） | P1 | 各模型擅长领域、已知局限、成本考量 |
| C03-Reasoning 模式调优 | 新写（提取 model 配置经验） | P1 | thinking=high/medium/off 的使用场景 |

#### D. 工具使用指南

| 页面标题 | 来源 | 优先级 | 说明 |
|----------|------|--------|------|
| D01-OpenClaw 工具链总览 | 新写 | P1 | exec/read/write/edit/memory_search/web_fetch 等核心工具用法 |
| D02-Memory 系统使用指南 | 新写（提取 memevo SKILL.md + MEMORY.md） | P1 | memory_search/get 的使用场景与召回策略 |
| D03-Session 管理与子 Agent | 新写（提取 TOOLS.md 派工模板） | P1 | sessions_spawn 参数、超时设置、上下文传递 |
| D04-Skill 调用机制 | 新写（提取各 SKILL.md 的 activation 段） | P1 | Skill 自动加载机制、可用 skill 列表、自定义 skill |
| D05-飞书集成与通知 | 新写（提取 dxwx SKILL.md 中飞书相关段） | P1 | 飞书消息发送、webhook 配置、消息格式 |

#### E. 记忆系统

| 页面标题 | 来源 | 优先级 | 说明 |
|----------|------|--------|------|
| E01-Memevo 架构总览 | 新写（提取 memevo SKILL.md §0） | P1 | Raw → Dreaming → Fusion → Compiled → Governance 五层架构 |
| E02-记忆分层写入规则 | 新写（提取 memevo SKILL.md 写入决策段） | P1 | 何时写 MEMORY.md / memory/*.md / wiki / fusion_write |
| E03-Wiki 编译工作流 | 已有 ai-wiki SKILL.md | P1 | raw → compiled 编译流程、lint 检查、索引维护 |
| E04-遗忘与治理机制 | 新写（提取 memevo SKILL.md 治理段） | P1 | weekly distill、stale 清理、confidence 校准 |

#### F. 实战经验库

| 页面标题 | 来源 | 优先级 | 说明 |
|----------|------|--------|------|
| F01-常见问题与踩坑集 | 新写（提取 .learnings/LEARNINGS.md 系列内容） | P1 | 按类别整理的高频问题与解决方案 |
| F02-QMT 实盘经验集 | 新写（提取 .learnings/2026-04-11/ 系列） | P1 | xtquant 自动化、止盈止损、午盘+复盘闭环 |
| F03-模型配置踩坑记录 | 新写（提取 memory/ 中模型相关条目） | P1 | 模型切换、fallback 配置、rate limit 应对 |

### 四、P0 页面内容大纲（5 个）

#### A01-卧龙系统总览

> 介绍 OpenClaw 驱动的卧龙系统整体架构：1 个主会话（卧龙）+ 3 个角色 agent（项羽/张良/白起）的设计哲学、协作关系和信息流。包括「调度权与执行权分离」的核心原则，以及主公赋予的三大使命（进化/自养/共生）。

**来源**：AGENTS.md §0-1、SOUL.md、IDENTITY.md
**预估字数**：800-1200 字

#### A02-角色职责定义

> 四个角色（卧龙、项羽、张良、白起）各自的职责边界、禁止事项、核心信条。强调「不串位」原则：卧龙不执行、项羽不写代码、张良只写代码、白起只审查研究。每个角色附一句话定位和 SOUL.md 核心引用。

**来源**：AGENTS.md §1、各角色 SOUL.md
**预估字数**：1000-1500 字

#### A03-任务路由规则

> 完整的任务分类→执行角色映射决策树。覆盖：快速问答→卧龙、非代码执行→项羽、复杂编程→张良、研究/复核→白起四条主线，以及特殊预审触发条件（cron/配置/部署/实盘操作须白起预审）。附路由流程图文字描述。

**来源**：AGENTS.md §2、MEMORY.md §2
**预估字数**：600-900 字

#### B01-任务派发标准流程

> **已有 compiled 页面（卧龙调度超时 playbook），需拆分/重组为独立的「派发流程」页面。** 三问前置审查（交付物/风险点/验收标准）、四段式拆解方法（目标/边界/验证/超时）、派工模板格式。派发前的 Recall Gate（先回忆再执行）也纳入此页面。

**来源**：已有 compiled/knowledge-wolong-dispatch-timeout-playbook.md + AGENTS.md §6A
**预估字数**：800-1000 字

#### B03-白起复核回路

> 从任务提交到白起复核的完整闭环：证据包门禁（缺件或 exit_code≠0 直接 fail）、verdict 四档判定（pass/fail/pass-with-note/pass-with-risk）、打回修正流程、知识闭环门禁（pass 时提炼原子结论写入 pending_fusion_write.jsonl）。附 verdict 判定流程图文字描述。

**来源**：AGENTS.md §4-6、MEMORY.md §2 verdict 段
**预估字数**：800-1000 字

### 五、来源分类统计

| 来源类型 | 页面数 | 说明 |
|----------|--------|------|
| 从现有 workspace 文件提取 | 14 | 主要从 AGENTS.md、SOUL.md、MEMORY.md、TOOLS.md、IDENTITY.md、各角色 SOUL.md 提取 |
| 从已有 wiki compiled 重组 | 2 | 卧龙调度超时 playbook 拆分复用 |
| 需新写（依赖日常积累） | 6 | Prompt 技巧、模型适配、经验集等需持续积累 |
| **合计** | **22** | |

### 六、实施建议

1. **P0 页面（5 个）一次性写入 raw/ 并编译**：内容来源充分，可直接从现有配置文件提取精华
2. **P1 页面分批填充**：按「系统架构→工作流→工具→记忆→经验」顺序逐步补充
3. **定期维护**：配合 memevo weekly distill 周期，同步检查 AI Wiki 页面时效性
4. **index.md 更新**：每新增页面后同步更新 AI 知识库索引

## 来源锚点

- [S1] `macraw/ai/ai-engineering-toolchain/ai-wiki-content-plan` (AI Wiki 内容体系规划) — `macraw/ai/ai-engineering-toolchain/ai-wiki-content-plan.md` — 原始分类：AI工程与工具链

## 板块归类

AI工程与工具链

## 时间线

### 自动提取时间线

- 2026-04-01 — A05-模型配置与选型 | 新写（提取 memory/2026-04-16-model-config-update-agents.md + TOOLS.md） | P1 | 各角色当前模型、fallback 链、选型依据（来源：[S1] `macraw/ai/ai-engineering-toolchain/ai-wiki-content-plan` (AI Wiki 内容体系规划)）
- 2026-04-01 — F02-QMT 实盘经验集 | 新写（提取 .learnings/2026-04-11/ 系列） | P1 | xtquant 自动化、止盈止损、午盘+复盘闭环（来源：[S1] `macraw/ai/ai-engineering-toolchain/ai-wiki-content-plan` (AI Wiki 内容体系规划)）

## 关联知识

### 自动交叉链接

- 领域索引: [[ai/index|AI 知识库索引]]
<!-- AUTO-GENERATED:WIKI-MANAGER END -->

## Manual Notes
<!-- AUTO-GENERATED:WIKI-MANAGER END -->

## Manual Notes
