---
title: "knowledge e01 memevo架构总览"
type: "compiled"
domain: "ai"
category: "AI技术与模型"
sources: []
provenance: {"compiled_at": "2026-06-30T03:53:34+00:00", "final_compile": "llm", "final_compiler_role": "wiki_manager_llm",
  "llm_attempts": [{"error": "local provider failed; falling back: RemoteDisconnected:
          Remote end closed connection without response", "latency_ms": 25160.29,
        "model": "glm-4.7", "ok": false, "provider": "zai"}, {"error": "", "latency_ms": 
          6507.9, "model": "deepseek-v4-flash", "ok": true, "provider": "deepseek"}],
  "llm_provider": "deepseek", "raw_file": "macraw/ai/knowledge-e01-memevo架构总览.md", "workflow": "wiki_manager.compile"}
created: "2026-06-30"
updated: "2026-06-30"
status: "published"
confidence: "medium"
generated_by: "wiki_manager"
id: "source.knowledge-e01-memevo架构总览"
ingestedAt: "2026-04-23 01:03:22.324000+00:00"
pageType: "source"
sourcePath: "/Users/loyu/.openclaw/workspace/memory/obsidian-export/wiki/ai/compiled/knowledge-e01-memevo架构总览.md"
sourceType: "local-file"
updatedAt: "2026-04-23 01:03:22.324000+00:00"

<!-- AUTO-GENERATED:WIKI-MANAGER START -->
# knowledge e01 memevo架构总览

## 摘要

Memevo是一个工作区级别的长期记忆治理框架，旨在将原始记录、短期联想、长期双写、Wiki编译和治理审校整合为统一流水线。该架构采用五层递进式设计，从Raw sources经过Dreaming候选阶段、Fusion长期双写、Compiled Wiki编译，最终到达Lint/Review/遗忘治理层。Memevo的核心定位是治理层而非独立系统，明确划定了与Dreaming、Wiki等功能组件的职责边界，通过双写同步机制确保高价值原子记忆的可靠持久化，同时通过治理动作实现受控增长与受控遗忘。

## 关键信息

### 1. 架构定位：治理层而非独立记忆系统

Memevo的定位明确为“当前workspace中长期记忆与知识编译的治理层”，而非另一套独立记忆系统。这一角色决定了其核心功能是连接与协调，而非替代现有组件。依据SKILL.md定义，Memevo负责把原始记录、Dreaming、长期双写和Wiki编译这些层级接成一条可靠链路，其价值在于治理能力而非存储能力。

支撑论据：文档明确指出“它不替代Dreaming，也不把wiki当成长期向量库”，并强调wiki“不是原始笔记堆，也不是mem0的替代品”。这一定位确保了各组件的功能专一性，避免架构耦合。

### 2. 五层流水线结构与职责划分

Memevo架构呈现清晰的分层递进结构，从底层到顶层依次为：
- **Raw sources**（原始记录层）：保存事实与上下文
- **Dreaming**（候选staging层）：处理短期联想
- **Fusion long-term write**（长期双写层）：负责持久化
- **Compiled wiki**（知识制品层）：负责知识整理
- **Governance**（治理层）：执行审校与清理

各层职责边界明确，层与层之间形成单向依赖关系。这种设计确保了数据流的透明性与可追溯性。

### 3. Dreaming层的过渡特性与运行态标识

Dreaming作为“短期联想与候选staging层”，已启用但不属于长期库，亦不直接表示长期写入完成。文档明确列出了当前至少存在的四种运行态文件：
- short-term-recall.json
- events.jsonl
- pending_fusion_write.jsonl
- processed_fusion_write.jsonl

这些文件的存在表明Dreaming层具备独立的生命周期管理，但其内容最终应通过Fusion层进入长期存储。文档强调Dreaming“不是长期库”，并将其定性为“candidate staging”，表明该层的功能是临时暂存与筛选，而非持久保存。

### 4. Fusion双写机制与分工协同

长期双写层由fusion_write负责，将高价值原子记忆同步写入两个目标系统：
- **mem0**：承担语义检索功能
- **ontology**：承担结构化关系与图谱推理功能

这种双写设计确保了同一信息可从语义相似度和结构化关系两个维度进行访问，支撑检索与推理两种使用场景。文档强调fusion_write负责“可靠写入”，暗示该层具备重试、幂等等可靠性保障机制。

### 5. Memevo职责边界的明确界定

依据SKILL.md，Memevo的核心职责包括：
- 长期原子记忆双写
- 队列与幂等与处理锁与重试与审计
- fusion_recall
- weekly distill与procedure memory与pattern detection等治理动作
- wiki的review/raw/compiled边界维护
- 低价值旧记忆的受控遗忘

其职责边界明确：不替代Dreaming、不将Wiki作为长期向量库、不直接生产原始事实。这一边界划分确保了Memevo专注于治理而非生产。

### 6. 治理层的多维职能

最上层的治理职能涵盖四个维度：
- **Lint**：格式与质量检查
- **Review**：人工审核
- **Weekly distill**：定期提炼
- **遗忘治理**：低价值旧记忆的清理

这一设计体现了Memevo对知识资产全生命周期管理的关注，不仅追求知识的积累，也关注知识的质量与时效性。文档将治理描述为“审校、受控增长、重试、审计与清理”，表明治理是一个持续过程而非一次性动作。

## 来源锚点

- [S1] `macraw/ai/knowledge-e01-memevo架构总览` (knowledge e01 memevo架构总览) — `macraw/ai/knowledge-e01-memevo架构总览.md` — 原始分类：AI技术与模型

## 板块归类

- AI技术与模型

## 时间线

### 自动提取时间线

- 2026-04-01 — created: 2026-04-18（来源：[S1] `macraw/ai/knowledge-e01-memevo架构总览` (knowledge e01 memevo架构总览)）
- 2026-04-01 — updated: 2026-04-18（来源：[S1] `macraw/ai/knowledge-e01-memevo架构总览` (knowledge e01 memevo架构总览)）
- 2026-04-02 — Updated: 2026-04-23T01:03:22.324Z（来源：[S1] `macraw/ai/knowledge-e01-memevo架构总览` (knowledge e01 memevo架构总览)）

## 关联知识

### 自动交叉链接

- 领域索引: [[ai/index|AI 知识库索引]]
<!-- AUTO-GENERATED:WIKI-MANAGER END -->

## Manual Notes
