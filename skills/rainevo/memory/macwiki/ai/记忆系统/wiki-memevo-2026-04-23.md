---
title: "Wiki - memevo (记忆治理系统) - 2026-04-23"
type: "compiled"
domain: "ai"
category: "记忆系统"
sources:
  - "skills/memevo/SKILL.md"
  - "scripts/memory_consolidation/fusion_write.py"
  - "scripts/memory_consolidation/fusion_recall.py"
  - "MEMORY.md"
provenance: {"compiled_at": "2026-06-30T05:21:42+00:00", "final_compile": "llm", "final_compiler_role": "wiki_manager_llm",
  "llm_attempts": [{"error": "local provider failed; falling back: HTTP 429: {\"error\"\
          : \"HTTP 429\", \"detail\": \"{\\\"type\\\":\\\"error\\\",\\\"error\\\"\
          :{\\\"type\\\":\\\"rate_limit_error\\\",\\\"code\\\":\\\"1302\\\",\\\"message\\\
          \":\\\"[1302][您的账户已达到速率限制，请您控制请求频率][20260630132134314166873c0f403d]\\\"\
          },\\\"request_id\\\":\\\"20260630132134314166873c0f403d\\\"}\"}", "latency_ms": 
          537.88, "model": "glm-4.7", "ok": false, "provider": "zai"}, {"error": "",
        "latency_ms": 8044.0, "model": "deepseek-v4-flash", "ok": true, "provider": "deepseek"}],
  "llm_provider": "deepseek", "raw_file": "macraw/ai/memory-system/wiki-memevo-2026-04-23.md",
  "workflow": "wiki_manager.compile"}
created: "2026-04-23"
updated: "2026-06-30"
status: "archive"
confidence: high
generated_by: "baiqi"

<!-- AUTO-GENERATED:WIKI-MANAGER START -->
# Wiki - memevo (记忆治理系统) - 2026-04-23

## 摘要
`memevo` 是当前 workspace 中长期记忆与知识编译的**治理层**，负责可靠的双写（mem0 + ontology）、融合召回、知识编译治理与受控遗忘。它不替代原始事实记录，而是其上的增强与治理层。系统采用级联召回（Cascade Recall）模式，并设有严格的写入队列和禁止事项。

## 关键信息

### 1. 系统定位与核心模块
- **定位**：`memory/*.md` 负责落账，`memory dreaming` 负责筛选，`memevo` 负责精炼、双写与召回。
- **核心模块清单**：
  - **fusion_write**：原子记忆双写层，同步写入向量库(mem0)与知识图谱(ontology)。入口：`scripts/memory_consolidation/fusion_write.py`。**禁止**：绕过 `pending_fusion_write.jsonl` 队列直接写入；写入长段原始日志。
  - **fusion_recall / cascade_recall**：跨引擎融合召回，提供 L1(本地)/L2(评估)/L3(深度) 三层级联召回模式。入口：`scripts/memory_consolidation/fusion_recall.py`。**默认**：优先使用 `cascade-recall` 以节省 token 与响应时间。
  - **auto_crystallize**：任务收口结晶，将任务结论提炼为原子记忆并入库。入口：`scripts/memory_consolidation/auto_crystallize.py`。**禁止**：同一 `task + date` 重复写入相同结论；必须来自白起 verdict 的关键发现。
  - **active_context**：会话级活跃缓存，防止单次会话过程污染长期库。入口：`skills/memevo/active_context.py`。**流程**：消息先入此缓存，仅在任务 `pass` 收口时由卧龙决策是否 `drain_to_fusion`。
  - **memory_orchestrator**：记忆管家，负责受控遗忘(prune)与治理策略调度。入口：`scripts/memory_consolidation/memory_orchestrator.py`。**禁止**：删除 `memory/*.md` 原始来源；prune 前必须执行 `--dry-run`。
  - **query_write_back**：知识问答回填，将高质量问答增量送入 wiki 审校流程。入口：`scripts/query_write_back.py`。**禁止**：未经审校直接污染 `compiled/` 层。
  - **promotion_gate**：规则晋升判定，基于召回热度与稳定性建议将事实晋升至 `MEMORY.md`。入口：`scripts/memory_consolidation/promotion_gate.py`。**门槛**：热度 `>= 0.8` 且跨 `>= 3` 个不同 session。

### 2. 数据流与召回模式
- **数据流全景**：
  ```text
  [原始事实/会话] -> memory/*.md / skills/memevo/memory/wiki/ai/raw/*.md
        ↓
  [短期联想/候选] -> Dreaming (.dreams/*)
        ↓
  [提炼原子记忆] -> enqueue_fusion_candidate()
        ↓
  [待处理队列]   -> state/memevo/pending_fusion_write.jsonl (唯一权威队列)
        ↓
  [可靠双写层]   -> fusion_write (mem0 + ontology)
        ↓
  [召回与应用]   -> fusion_recall / wiki compile / distillation
  ```
- **Cascade Recall (级联召回) 模式**（自 2026-04-23 起）：
  - **L1 (快速层)**：`memory_l1_search` 本地索引 (<10ms)，若命中数量充足则直接返回。
  - **L2 (置信度评估)**：评估 L1 结果是否满足 `min_confidence`。
  - **L3 (深度层)**：若 L1 不足，触发完整 `fusion_recall` (mem0 + ontology)，耗时约 7-24s。

### 3. 禁止事项与原子性要求
- **严禁旁路写入**：所有写入 mem0/ontology 的操作必须经过 `pending_fusion_write.jsonl`，违规写入会被整改。
- **严禁直接同步原始文件**：不要将整篇 `memory/YYYY-MM-DD.md` 或长段文本直接塞入长期记忆。
- **严禁双轨 Pending**：只允许 JSONL 单轨队列，SQLite 仅供离线审计，禁止作为 retry 通道。
- **原子性要求**：一条记忆最好只表达一个事实或一个决策。

### 4. 快速命令索引
- **写长期记忆**：
  ```bash
  python3 scripts/memory_consolidation/fusion_write.py write "结论内容" --source-memory-id "..." --source-file "..."
  ```
- **级联召回 (推荐召回方式)**：
  ```bash
  python3 scripts/memory_consolidation/fusion_recall.py cascade-recall "查询内容" --json
  ```
- **提交知识库候选**：
  ```bash
  python3 scripts/query_write_back.py submit --domain ai --title "标题" --query "..." --answer "..."
  ```
- **任务结晶入库**：
  ```bash
  python3 scripts/auto_crystallize.py --task "任务名" --verdict "pass" --conclusions "结论1;结论2"
  ```

## 来源锚点

- [S1] `macraw/ai/memory-system/wiki-memevo-2026-04-23` (Wiki - memevo (记忆治理系统) - 2026-04-23) — `macraw/ai/memory-system/wiki-memevo-2026-04-23.md` — 原始分类：记忆系统

## 板块归类
记忆系统

## 时间线

### 自动提取时间线

- 2026-04-02 — 自 2026-04-23 起，系统采用 **Cascade Recall (级联召回)** 模式：（来源：[S1] `macraw/ai/memory-system/wiki-memevo-2026-04-23` (Wiki - memevo (记忆治理系统) - 2026-04-23)）

## 关联知识

### 自动交叉链接

- 领域索引: [[ai/index|AI 知识库索引]]
<!-- AUTO-GENERATED:WIKI-MANAGER END -->

## Manual Notes
