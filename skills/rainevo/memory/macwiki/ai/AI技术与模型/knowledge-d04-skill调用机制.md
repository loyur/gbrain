---
title: "knowledge d04 skill调用机制"
type: "compiled"
domain: "ai"
category: "AI技术与模型"
sources: []
provenance: {"compiled_at": "2026-06-30T03:36:56+00:00", "final_compile": "llm", "final_compiler_role": "wiki_manager_llm",
  "llm_attempts": [{"error": "local provider failed; falling back: RemoteDisconnected:
          Remote end closed connection without response", "latency_ms": 25173.03,
        "model": "glm-4.7", "ok": false, "provider": "zai"}, {"error": "", "latency_ms": 
          6336.48, "model": "deepseek-v4-flash", "ok": true, "provider": "deepseek"}],
  "llm_provider": "deepseek", "raw_file": "macraw/ai/knowledge-d04-skill调用机制.md", "workflow": "wiki_manager.compile"}
created: "2026-06-30"
updated: "2026-06-30"
status: "published"
confidence: "medium"
generated_by: "wiki_manager"
id: "source.knowledge-d04-skill调用机制"
ingestedAt: "2026-04-23 01:03:15.675000+00:00"
pageType: "source"
sourcePath: "/Users/loyu/.openclaw/workspace/memory/obsidian-export/wiki/ai/compiled/knowledge-d04-skill调用机制.md"
sourceType: "local-file"
updatedAt: "2026-04-23 01:03:15.675000+00:00"

<!-- AUTO-GENERATED:WIKI-MANAGER START -->
# knowledge d04 skill调用机制

## 摘要

Skill调用机制是AI/LLM领域知识库管理中的核心编排范式，其本质是一套“按域进入、按边界执行”的任务路由系统。该机制强调先根据激活条件进行任务归类，再通过Recall Gate机制确保遵循本域稳定规则后方可执行动作。各Skill文件通过明确声明职责边界和固定流程，将域内操作规程固化为可执行标准。这一机制的实现依赖于SKILL.md文件中的多层结构化设计，包括顶部激活描述、Recall Gate段落、边界声明和标准化命令入口。

## 关键信息

### 1. 激活条件作为入口判断机制

Skill调用的第一步是任务归类而非直接执行命令，激活条件构成了进入特定Skill域的判断依据。现有SKILL.md文件均在开头提供activation描述段落，用以说明何种任务应激活该Skill。例如：
- **memevo**：在处理长期记忆写入、fusion recall、weekly distill、wiki编译治理、遗忘清理等场景时激活。
- **ai-wiki**：负责AI Wiki或Finance Wiki的编译维护、raw/素材管理、compiled/页面生成、索引更新、lint检查与修复等任务。
- **dxwx**：处理大盘散户情绪扫描、新闻情绪分析、评分、爬虫、数据源状态监控等数据采集相关工作。
- **dayinxisheng**：处理持仓分析、盈亏计算、交易记录、QMT实盘委托、表格输出等交易账务场景。

除顶部description外，Skill正文通常会进一步细化激活条件，将frontmatter中的激活条件扩展为具体业务边界说明。例如dayinxisheng明确列出持仓分析、买卖记录、每日交易计划预览、QMT实盘委托等具体适用场景；dxwx则说明自身负责数据采集与评分，不承担交易执行职责。

### 2. Recall Gate的分层查询机制

进入Skill后需先通过Recall Gate，遵循“先回忆后执行”的原则，而非立即执行具体操作。memevo、dxwx、dayinxisheng等Skill均设有Recall Gate段落，其共同结构为：
- **第一层**：默认查询MEMORY.md
- **第二层**：查询当前SKILL.md
- **第三层**：仅在特定冲突、风险或历史问题追溯场景下才扩展至其他来源

这一机制确保执行动作前先回顾本域稳定规则，形成规则先行的规范化流程。

### 3. 边界声明与固定流程的职责隔离

每个Skill通过明确声明边界来实现职责隔离，防止跨域混用规则和越权操作：
- **memevo**：负责长期记忆治理，不替代Dreaming
- **ai-wiki**：负责wiki编译维护、schema与lint
- **dxwx**：是数据与信息基础设施，不自己下单交易
- **dayinxisheng**：依赖dxwx数据，负责持仓分析、账务与QMT相关操作

Skill不仅是说明书，更通过固定流程和命令入口将域内操作规程标准化：
- **memevo**：规定`pending_fusion_write.jsonl`是唯一canonical pending queue
- **ai-wiki**：给出`wiki_compile.py`、`wiki_maintenance.py`、`wiki_lint.py`等维护入口
- **dayinxisheng**：规定账务写入必须通过`record_trade.py`

### 4. 机制总结：按域进入、按边界执行

Skill调用机制可概括为“按域进入、按边界执行”的双重约束体系。激活条件判断确保任务路由至正确领域，Recall Gate确保遵循本域规则后再执行，边界声明防止职责混乱，固定流程确保操作标准化。这一机制通过结构化设计实现了知识库治理的规范化。

## 来源锚点

- [S1] `macraw/ai/knowledge-d04-skill调用机制` (knowledge d04 skill调用机制) — `macraw/ai/knowledge-d04-skill调用机制.md` — 原始分类：AI技术与模型

## 板块归类

AI技术与模型

## 时间线

### 自动提取时间线

- 2026-04-01 — created: 2026-04-18（来源：[S1] `macraw/ai/knowledge-d04-skill调用机制` (knowledge d04 skill调用机制)）
- 2026-04-01 — updated: 2026-04-18（来源：[S1] `macraw/ai/knowledge-d04-skill调用机制` (knowledge d04 skill调用机制)）
- 2026-04-02 — Updated: 2026-04-23T01:03:15.675Z（来源：[S1] `macraw/ai/knowledge-d04-skill调用机制` (knowledge d04 skill调用机制)）

## 关联知识

### 自动交叉链接

- 领域索引: [[ai/index|AI 知识库索引]]

## 冲突与待核实

- 正文包含风险词，建议人工核实并记录。
<!-- AUTO-GENERATED:WIKI-MANAGER END -->

## Manual Notes
