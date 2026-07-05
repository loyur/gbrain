---
title: Memory系统使用指南
type: compiled
domain: ai
category: AI工程与工具链
sources: []
provenance:
  compiled_at: '2026-06-30T05:07:47+00:00'
  final_compile: llm
  final_compiler_role: wiki_manager_llm
  llm_attempts:
  - error: 'local provider failed; falling back: HTTP 429: {"error": "HTTP 429", "detail":
      "{\"type\":\"error\",\"error\":{\"type\":\"rate_limit_error\",\"code\":\"1302\",\"message\":\"[1302][您的账户已达到速率限制，请您控制请求频率][20260630130737d5b7bd682efe4943]\"},\"request_id\":\"20260630130737d5b7bd682efe4943\"}"}'
    latency_ms: 791.85
    model: glm-4.7
    ok: false
    provider: zai
  - error: ''
    latency_ms: 10367.73
    model: deepseek-v4-flash
    ok: true
    provider: deepseek
  llm_provider: deepseek
  raw_file: macraw/ai/ai-engineering-toolchain/D02-Memory系统使用指南.md
  workflow: wiki_manager.compile
created: '2026-04-16'
updated: '2026-06-30'
status: published
confidence: medium
generated_by: wiki_manager
source:
- MEMORY.md
- skills/memevo/SKILL.md
tags:
- ai
- wiki
- memory
- memevo
---
<!-- AUTO-GENERATED:WIKI-MANAGER START -->
# Memory系统使用指南

## 摘要

本指南介绍 OpenClaw 工作区中 Memory 系统的分层架构与使用规范。Memory 系统由 `MEMORY.md`、`memory/*.md`、Dreaming、fusion queue、wiki 等多层组成，各层职责分明，不混写。此外，`lossless-claw` 作为上下文管理插件，与 Memory 系统互补，分别管理会话内历史压缩与跨会话知识沉淀。

## 关键信息

### 一、Memory 系统分层架构与职责

Memory 系统由以下层次组成，每层有明确的定位：

- **`MEMORY.md`**：全局长期规则层。只保留跨任务、跨会话稳定有效的边界与铁律，如用户长期协作偏好、角色路由规则、执行与变更纪律、证据规范与写入标准。不适合写入一次性排障细节、单日状态或未验证结论。
- **`memory/*.md`**：原始来源层/原始事实账本。适合记录日常记录、会话记录、调研过程、排障经过、尚未提炼的发现、需要保留上下文的原始材料。原则是先把过程和事实落到账本，再决定哪些内容值得提炼成长期记忆。
- **Dreaming**：短期联想与候选层。负责短期联想、近期 recall 事件与候选 staging，不直接决定长期写入完成，也不直接替代 `mem0`、`ontology` 或 wiki。
- **fusion_write**：长期双写层。当内容已被压缩为可复用的原子记忆，并希望进入长期召回层时，应走 `enqueue_fusion_candidate()` 与 `fusion_write`。`memevo` 将内容双写到 `mem0`（语义检索）和 `ontology`（实体关系与结构化查询）。唯一 canonical pending queue 是 `state/memevo/pending_fusion_write.jsonl`，处理完成后的归档文件是 `state/memevo/processed_fusion_write.jsonl`。
- **wiki**：编译后的知识制品层。需要形成可浏览知识页的内容，进入 wiki 的 `review / raw / compiled` 流程。

### 二、各层更新时机

根据 `memevo` 的写入决策，判断如下：

- **原始过程、完整背景、未提炼材料** → 写 `memory/*.md`
- **已确认、可复用、值得长期召回的原子结论** → 进入 `pending_fusion_write.jsonl` 再走 `fusion_write`
- **跨会话稳定成立、影响协作方式的高层规则** → 更新 `MEMORY.md`
- **需要形成可浏览知识页的内容** → 进入 wiki 的 `review / raw / compiled` 流程

### 三、召回接口的稳定边界

`memevo` 只绑定 OpenClaw 的公开稳定接口：

- `MEMORY.md`
- `memory_search` / `memory_get`
- `DREAMS.md`（只读观察面）

Memory 系统对外的稳定召回边界，不依赖任意内部实现细节。

### 四、lossless-claw 与 Memory 系统的关系

**lossless-claw**（v0.9.2）是 OpenClaw 的上下文管理插件，2026.4.21 已安装并接管 `contextEngine` slot。

| 系统 | 层次 | 职责 |
|------|------|------|
| **lossless-claw** | 平台层（内核插件） | 管理当前会话内对话历史的压缩与回溯 |
| **memory/memevo** | 应用层 | 管理跨会话的长期知识沉淀与治理 |
| **memory-core** | 平台层（插件） | dreaming/记忆 consolidation |

**核心差异**：
- **lossless-claw** 管"这次对话我说了什么、经历了什么"
- **mem0/memevo** 管"历史上学到了什么知识、怎么固化"
- 两者互补，lossless-claw 处理原始会话压缩（SQLite DAG），memevo 基于其输出做知识提炼

**关键能力**：
- **lcm_grep**：全文/正则搜索已压缩的历史消息（比 memory_search 更精准，基于原始消息）
- **lcm_expand_query**：drill into 摘要节点恢复原始细节
- **自动后台压缩**：当 contextThreshold（默认0.75）达到时自动摘要

**配置**：
```json
{
  "plugins": {
    "entries": {
      "lossless-claw": {
        "enabled": true,
        "config": {
          "freshTailCount": 64,
          "leafChunkTokens": 80000,
          "contextThreshold": 0.75,
          "summaryModel": "openai/gpt-5.4-mini"
        }
      }
    },
    "slots": {
      "contextEngine": "lossless-claw"
    }
  }
}
```

**数据库**：
- 路径：`~/.openclaw/lcm.db`
- 状态命令：`/lcm status`
- 备份命令：`/lcm backup`

**调用建议**：
- 查询当前会话内的历史讨论 → `lcm_grep`
- 需要还原某段压缩内容的完整细节 → `lcm_expand_query`
- 跨会话长期知识召回 → 仍用 `memory_search` / `mem0`

## 来源锚点

- [S1] `macraw/ai/ai-engineering-toolchain/D02-Memory系统使用指南` (Memory系统使用指南) — `macraw/ai/ai-engineering-toolchain/D02-Memory系统使用指南.md` — 原始分类：AI工程与工具链

## 板块归类

AI工程与工具链

## 关联知识

### 自动交叉链接

- 领域索引: [[ai/index|AI 知识库索引]]
<!-- AUTO-GENERATED:WIKI-MANAGER END -->

## Manual Notes

