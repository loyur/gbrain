---
title: "knowledge wolong role config"
type: "compiled"
domain: "ai"
category: "AI技术与模型"
sources: []
provenance: {"compiled_at": "2026-06-30T03:55:07+00:00", "final_compile": "llm", "final_compiler_role": "wiki_manager_llm",
  "llm_attempts": [{"error": "local provider failed; falling back: RemoteDisconnected:
          Remote end closed connection without response", "latency_ms": 25158.7, "model": "glm-4.7",
        "ok": false, "provider": "zai"}, {"error": "", "latency_ms": 11492.09, "model": "deepseek-v4-flash",
        "ok": true, "provider": "deepseek"}], "llm_provider": "deepseek", "raw_file": "macraw/ai/knowledge-wolong-role-config.md",
  "workflow": "wiki_manager.compile"}
created: "2026-06-30"
updated: "2026-06-30"
status: "published"
confidence: "medium"
generated_by: "wiki_manager"
id: "source.knowledge-wolong-role-config"
ingestedAt: "2026-04-23 01:05:02.350000+00:00"
pageType: "source"
sourcePath: "/Users/loyu/.openclaw/workspace/memory/obsidian-export/wiki/ai/compiled/knowledge-wolong-role-config.md"
sourceType: "local-file"
updatedAt: "2026-04-23 01:05:02.350000+00:00"

<!-- AUTO-GENERATED:WIKI-MANAGER START -->
# 卧龙角色专属配置参数

## 摘要

本文档详细记录了卧龙系统五个角色（卧龙、项羽、张良、白起、张居正）在 `openclaw.json` 中的配置参数，包括模型选择、思考强度、沙箱权限、技能绑定与工具策略。每个角色的参数选择均与其职责定位对齐：卧龙追求快速响应，项羽兼顾执行与安全，张良启用高思考强度以应对复杂代码，白起作为高质量审查者采用独立模型体系，张居正专职 Wiki 维护与记忆整理。本文档同时阐述了 capability isolation 设计——通过工具 deny list 和技能绑定实现角色能力隔离。

## 关键信息

### 一、Agent 参数参考

| 参数 | 类型 | 说明 |
|------|------|------|
| `model` | string 或 object | 主模型标识（string）或含 primary/fallbacks 的对象 |
| `params.thinking` | string | 思考强度：`low`/`medium`/`high` |
| `sandbox.workspaceAccess` | string | 沙箱工作区权限：`rw`（读写） |
| `tools.deny` | list | 工具禁用列表 |
| `tools.exec.security` | string | exec 安全模式：`full`/`deny`/`allowlist` |
| `tools.exec.ask` | string | exec 确认模式：`off`/`on-miss`/`always` |
| `skills` | list | 绑定的 skill 列表 |
| `subagents.allowAgents` | list | 允许派发的子 agent ID 列表 |

### 二、五角色配置详解

**1. 卧龙（main）**

| 参数 | 值 | 设计意图 |
|------|-----|----------|
| model.primary | `deepseek/deepseek-v4-flash` | DeepSeek 快速模型，追求低延迟响应 |
| model.fallbacks | `zhipu/glm-5-turbo` | 智谱 GLM 作为备选 |
| thinking | `off` | 路由任务无需深度推理，追求速度 |
| tools.deny | `write`, `edit`, `apply_patch` | **禁止卧龙直接写文件**，强制只做路由不执行 |
| exec.security | `full` | exec 权限全开（用于派发管理命令） |
| exec.ask | `off` | 不弹确认框 |
| skills | 17 个（含 feishu 系列、dxwx、memevo 等） | 拥有全部 skill 的读取与路由权限 |
| subagents | xiangyu, baiqi, zhangliang | 允许派发三个子 agent |

**2. 项羽（xiangyu）**

| 参数 | 值 | 设计意图 |
|------|-----|----------|
| model.primary | `kimi/kimi-for-coding` | Kimi 编程模型，兼顾执行与代码理解 |
| model.fallbacks | `deepseek/deepseek-v4-pro` | DeepSeek Pro 作为备选 |
| thinking | `off` | 执行类任务追求速度，不启用深度推理 |
| workspace | `/Users/loyu/.openclaw/workspace` | 独立工作区 |
| agentDir | `agents/xiangyu/agent` | 独立 agent 配置目录 |
| sandbox | `workspaceAccess: rw` | 工作区读写权限 |
| skills | dayinxisheng, dxwx, memevo, session-logs | 绑定交易、情绪、记忆、日志四大 skill |

**3. 张良（zhangliang）**

| 参数 | 值 | 设计意图 |
|------|-----|----------|
| model.primary | `openai-codex/gpt-5.5` | OpenAI 代码模型，擅长复杂编程 |
| model.fallbacks | `[]`（空） | 无 fallback，锁定唯一模型 |
| thinking | **`high`** | **唯一启用高思考强度的角色**，复杂代码需要深度推理 |
| sandbox | `workspaceAccess: rw` | 需要读写源代码 |
| skills | coding-agent, session-logs | 仅绑定编程和日志 skill，专注代码任务 |

**4. 白起（baiqi）**

| 参数 | 值 | 设计意图 |
|------|-----|----------|
| model.primary | `google-gemini-cli/gemini-3.1-pro-preview` | Google Gemini 3.1 Pro，擅长审查与研究 |
| model.fallbacks | `google-gemini-cli/gemini-3-flash-preview`, `zhipu/glm-5-turbo` | Gemini Flash 和 GLM 双备选 |
| thinking | `medium` | 审查任务 medium 足够 |
| sandbox | `workspaceAccess: rw` | 需要读取 evidence 包 |
| skills | dayinxisheng, dxwx, memevo, session-logs | 与项羽相同的 skill 绑定（共享领域知识） |

**5. 张居正（zhangjuzheng）**

| 参数 | 值 | 设计意图 |
|------|-----|----------|
| model.primary | `kimi/kimi-for-coding` | Kimi 编程模型，适合文档维护与整理 |
| model.fallbacks | `zhipu/glm-5-turbo` | 智谱 GLM 作为备选 |
| thinking | `medium`（建议） | Wiki 维护 + 日志整理需要适度推理 |
| 定位 | Wiki 维护 + Memory/日志整理专员 | 负责知识库结构维护、日志轮转、gbrain 脏数据清理 |

> **注**：张居正是 2026-04 新增角色，专职负责 Wiki 目录结构维护、从会话/知识中提炼信息写入 wiki raw 目录、编译产物管理、定期整理 `memory/*.md`、定期清理日志文件、定期检查 gbrain 脏数据。详见 AGENTS.md §1。

### 三、安全与沙箱配置

**工具隔离策略**：
- **卧龙**：通过 `tools.deny: [write, edit, apply_patch]` 实现写权限隔离，确保"只路由不执行"的红线在配置层面强制执行
- **子 agent**：无显式 tools.deny，拥有完整的工具集（write/edit/exec 均可用），因为执行者需要实际操作文件

**exec 安全模型**：
- 卧龙 `exec.security: full` + `exec.ask: off`：允许执行任意命令（用于 session 管理），但写权限被 deny list 拦截
- 子 agent 继承默认 exec 策略，可通过 `execution_receipt/` 证据包进行事后审计

**沙箱隔离**：
- 每个子 agent 拥有独立的 `agentDir`（如 `agents/xiangyu/agent`），支持角色专属的 agent prompt 和配置覆盖
- 工作区统一指向 `/Users/loyu/.openclaw/workspace`，确保所有角色操作同一代码库

### 四、能力隔离设计（Capability Isolation）

角色能力通过三个维度实现隔离：

**1. Skill 绑定隔离**
- 卧龙：17 个 skill（全量），但只用于路由判断
- 项羽：4 个 skill（dayinxisheng, dxwx, memevo, session-logs）——交易、情绪、记忆、日志
- 张良：2 个 skill（coding-agent, session-logs）——编程与日志，不绑定领域 skill
- 白起：4 个 skill（与项羽相同）——共享领域知识用于审查

**2. 工具权限隔离**
- 卧龙：写工具被 deny，只能通过子 agent 间接执行写操作
- 子 agent：完整工具集，但受证据包审计约束

**3. 模型能力隔离**
- 卧龙：快速响应模型（DeepSeek-v4-flash），不适合深度推理
- 项羽：通用编程模型（Kimi-for-coding），适合执行但不适合复杂代码
- 张良：代码专用模型（GPT-5.5）+ high thinking，专精编程
- 白起：审查专用模型（Gemini-3.1-Pro），擅长研究与审核
- 张居正：通用编程模型（Kimi-for-coding）+ medium thinking，专精 Wiki 维护与日志整理

**设计哲学**：每个角色只在最需要的维度上分配最强能力，其余维度适度弱化，通过互补实现整体最优。

## 来源锚点

- [S1] `macraw/ai/knowledge-wolong-role-config` (knowledge wolong role config) — `macraw/ai/knowledge-wolong-role-config.md` — 原始分类：AI技术与模型

## 板块归类

AI技术与模型

## 时间线

### 自动提取时间线

- 2026-04-01 — created: 2026-04-18（来源：[S1] `macraw/ai/knowledge-wolong-role-config` (knowledge wolong role config)）
- 2026-04-01 — provenance: wiki-gap-fill-2026-04-18（来源：[S1] `macraw/ai/knowledge-wolong-role-config` (knowledge wolong role config)）
- 2026-04-02 — Updated: 2026-04-23T01:05:02.350Z（来源：[S1] `macraw/ai/knowledge-wolong-role-config` (knowledge wolong role config)）
- 2026-04-02 — updated: 2026-04-28（来源：[S1] `macraw/ai/knowledge-wolong-role-config` (knowledge wolong role config)）

## 关联知识

### 自动交叉链接

- 领域索引: [[ai/index|AI 知识库索引]]
<!-- AUTO-GENERATED:WIKI-MANAGER END -->

## Manual Notes
