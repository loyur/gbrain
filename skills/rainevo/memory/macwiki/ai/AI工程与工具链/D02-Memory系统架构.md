---
title: Memory系统架构
type: compiled
domain: ai
category: AI工程与工具链
sources: []
provenance:
  compiled_at: '2026-06-30T05:08:00+00:00'
  final_compile: llm
  final_compiler_role: wiki_manager_llm
  llm_attempts:
  - error: 'local provider failed; falling back: HTTP 429: {"error": "HTTP 429", "detail":
      "{\"type\":\"error\",\"error\":{\"type\":\"rate_limit_error\",\"code\":\"1302\",\"message\":\"[1302][您的账户已达到速率限制，请您控制请求频率][20260630130750e28e5a1a6d7641ee]\"},\"request_id\":\"20260630130750e28e5a1a6d7641ee\"}"}'
    latency_ms: 789.41
    model: glm-4.7
    ok: false
    provider: zai
  - error: ''
    latency_ms: 10063.09
    model: deepseek-v4-flash
    ok: true
    provider: deepseek
  llm_provider: deepseek
  raw_file: macraw/ai/ai-engineering-toolchain/D02-Memory系统架构.md
  workflow: wiki_manager.compile
created: '2026-04-23'
updated: '2026-06-30'
status: published
confidence: medium
generated_by: wiki_manager
source:
- MEMORY.md
- skills/memevo/SKILL.md
- lossless-claw documentation
tags:
- ai
- wiki
- memory
- memevo
- lossless-claw
---
<!-- AUTO-GENERATED:WIKI-MANAGER START -->
# Memory系统架构

## 摘要

Memory系统是OpenClaw平台中的多层记忆架构，涵盖当前会话历史管理、跨会话长期知识沉淀以及知识制品编译。系统由lossless-claw（上下文管理）、memory-core（记忆整合）、mem0+memevo（长期知识治理）、MEMORY.md（全局规则层）、memory/*.md（原始来源层）和wiki（知识制品层）组成，各层职责分明，通过DAG摘要、语义检索、候选队列等机制实现从原始记录到可浏览知识页面的完整链路。

## 关键信息

### 架构分层与职责

Memory系统由六层组成，每层有明确职责：

- **lossless-claw（平台层-内核插件）**：负责当前会话内对话历史的压缩与回溯，使用SQLite DAG持久化，工具包括lcm_grep、lcm_describe、lcm_expand_query，数据库位于~/.openclaw/lcm.db。
- **memory-core（平台层-OpenClaw插件）**：负责dreaming和记忆consolidation，管理short-term recall和候选staging。
- **mem0+memevo（应用层）**：负责跨会话长期知识沉淀与治理，写入路径为pending_fusion_write.jsonl→fusion_write，输出包括mem0（语义检索）和ontology（实体关系）。
- **MEMORY.md（全局规则层）**：跨任务/跨会话的稳定边界与铁律，只写长期稳定规则，不写过程状态。
- **memory/*.md（原始来源层）**：日常记录、调研过程、未提炼的原始材料，原则是先把过程和事实落到账本。
- **wiki（知识制品层）**：编译后的可浏览知识页面，流程为raw→distill→compiled。

### lossless-claw（上下文管理）配置与使用

lossless-claw替换OpenClaw内置滑动窗口压缩，使用DAG结构的SQLite持久化+摘要层管理对话历史。

**核心能力**：
- 所有消息持久化到SQLite，不丢失
- 旧消息→摘要→更高层摘要，形成有向无环图
- 可通过lcm_grep/lcm_expand搜索/回溯已压缩内容
- 随时可drill into摘要还原原始细节

**工具**：
- `lcm_grep`：全文/正则搜索已压缩历史
- `lcm_describe`：描述某个摘要节点内容
- `lcm_expand_query`：drill into摘要恢复原始细节

**内置命令**：
- `/lcm`：版本/状态
- `/lcm backup`：备份LCM SQLite数据库
- `/lcm rotate`：重写当前会话为紧凑尾格式
- `/lcm doctor`：扫描损坏的摘要
- `/lcm status`：插件+维护状态

**配置示例**：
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
          "summaryModel": "openai/gpt-5.4-mini",
          "expansionModel": "openai/gpt-5.4-mini"
        }
      }
    },
    "slots": {
      "contextEngine": "lossless-claw"
    }
  }
}
```

**使用场景**：
- 查询当前会话内的历史讨论：`lcm_grep`
- 还原某段压缩内容的完整细节：`lcm_expand_query`
- 跨会话长期知识召回：`memory_search` / `mem0`

### mem0+memevo（长期知识）数据流与约束

**数据流**：
```
memory/*.md（原始材料）
    ↓
pending_fusion_write.jsonl（候选队列）
    ↓ fusion_write
mem0（语义检索）+ ontology（实体关系）
    ↓ distill
wiki/compiled/（知识制品）
```

**关键路径**：
- Pending queue：`state/memevo/pending_fusion_write.jsonl`
- 归档文件：`state/memevo/processed_fusion_write.jsonl`
- 召回接口：`memory_search` / `memory_get`

**memevo约束**：只消费OpenClaw公开边界（MEMORY.md、memory_search/get、DREAMS.md，只读），不依赖内部实现细节。

### 层次决策指南与关键原则

**决策指南**：
| 情况 | 写到哪里 |
|------|---------|
| 当前会话内的历史讨论查询 | lcm_grep / lcm_expand_query |
| 原始过程、完整背景、未提炼材料 | memory/*.md |
| 已确认、可复用、值得长期召回的原子结论 | pending_fusion_write.jsonl → fusion_write |
| 跨会话稳定成立、影响协作方式的高层规则 | MEMORY.md |
| 需要形成可浏览知识页的内容 | wiki编译链路 |

**关键原则**：
1. 各层职责分明，不混写
2. 过程先落账本，结论再进长期
3. 召回按场景选择工具（lossless-claw vs memory_search）
4. memevo只读公开边界，不侵入内部实现

## 来源锚点

- [S1] `macraw/ai/ai-engineering-toolchain/D02-Memory系统架构` (Memory系统架构) — `macraw/ai/ai-engineering-toolchain/D02-Memory系统架构.md` — 原始分类：AI工程与工具链

## 板块归类

AI工程与工具链

## 关联知识

### 自动交叉链接

- 领域索引: [[ai/index|AI 知识库索引]]
<!-- AUTO-GENERATED:WIKI-MANAGER END -->

## Manual Notes

