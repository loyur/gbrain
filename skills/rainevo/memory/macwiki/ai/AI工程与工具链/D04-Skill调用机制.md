---
title: Skill调用机制
type: compiled
domain: ai
category: AI工程与工具链
sources: []
provenance:
  compiled_at: '2026-06-30T05:08:43+00:00'
  final_compile: llm
  final_compiler_role: wiki_manager_llm
  llm_attempts:
  - error: 'local provider failed; falling back: HTTP 429: {"error": "HTTP 429", "detail":
      "{\"type\":\"error\",\"error\":{\"type\":\"rate_limit_error\",\"code\":\"1302\",\"message\":\"[1302][您的账户已达到速率限制，请您控制请求频率][202606301308361f20f48cbecc4a24]\"},\"request_id\":\"202606301308361f20f48cbecc4a24\"}"}'
    latency_ms: 707.41
    model: glm-4.7
    ok: false
    provider: zai
  - error: ''
    latency_ms: 6926.27
    model: deepseek-v4-flash
    ok: true
    provider: deepseek
  llm_provider: deepseek
  raw_file: macraw/ai/ai-engineering-toolchain/D04-Skill调用机制.md
  workflow: wiki_manager.compile
created: '2026-04-16'
updated: '2026-06-30'
status: published
confidence: medium
generated_by: wiki_manager
source:
- skills/memevo/SKILL.md
- skills/ai-wiki/SKILL.md
- skills/dxwx/SKILL.md
- skills/dayinxisheng/SKILL.md
tags:
- ai
- wiki
- skill
- 调用机制
---
<!-- AUTO-GENERATED:WIKI-MANAGER START -->
# Skill调用机制

## 摘要

Skill 调用机制是当前多个 `SKILL.md` 文件中体现的一套任务分配与执行规范。其核心流程为：先根据“何时激活”判断任务归属，进入对应 skill 后先执行 Recall Gate 回忆域内规则，再严格遵循该 skill 的职责边界和固定流程执行操作，避免跨域混用规则。

## 关键信息

### 一、激活条件：任务归类是第一入口

每个 `SKILL.md` 在开头明确声明“什么任务该进入这个 skill”，作为任务归类的首要依据。例如：

- `memevo`：处理长期记忆写入、fusion recall、weekly distill、wiki 编译治理、遗忘清理时激活
- `ai-wiki`：处理 AI Wiki 或 Finance Wiki 的编译维护、raw/素材管理、compiled/页面生成、索引更新、lint 检查与修复时激活
- `dxwx`：处理大盘散户情绪扫描、新闻情绪分析、评分、爬虫、数据源状态监控时激活
- `dayinxisheng`：处理持仓分析、盈亏计算、交易记录、QMT 实盘委托、表格输出时激活

部分 skill 还会在正文中进一步细化适用范围，将激活条件扩展为具体业务边界。

### 二、Recall Gate：激活后先回忆域内规则

`memevo`、`dxwx`、`dayinxisheng` 等 skill 均包含 Recall Gate 段落，其共同结构为：

1. 默认先查 `MEMORY.md`
2. 再查当前 `SKILL.md`
3. 仅在特定冲突、风险或历史问题追溯场景下，才扩展到第 3 层来源

这表明 Skill 调用不是“进入后马上做事”，而是先回忆本域稳定规则，再决定动作。

### 三、职责边界：每个 Skill 声明自己的领域

Skill 的核心价值之一是将职责边界写死，避免跨域操作：

- `memevo` 负责长期记忆治理，不替代 Dreaming
- `ai-wiki` 负责 wiki 编译维护、schema 与 lint
- `dxwx` 是数据与信息基础设施，不自己下单交易
- `dayinxisheng` 依赖 dxwx 数据，负责持仓分析、账务与 QMT 相关操作

### 四、域内固定流程：进入后按规程执行

进入 skill 后，文件会直接给出本域的标准流程或关键命令，例如：

- `memevo` 规定 `pending_fusion_write.jsonl` 是唯一 canonical pending queue
- `ai-wiki` 给出 `wiki_compile.py`、`wiki_maintenance.py`、`wiki_lint.py` 等维护入口
- `dayinxisheng` 规定账务写入必须通过 `record_trade.py`

Skill 不只是说明书，也是域内操作规程。

### 五、一句话总结

现有 `SKILL.md` 体现出的 Skill 调用机制可以概括为：先看激活条件，确认任务属于哪个领域；进入该 skill 后先过 Recall Gate，再按其职责边界和固定流程执行，而不是跨域混用规则。

## 来源锚点

- [S1] `macraw/ai/ai-engineering-toolchain/D04-Skill调用机制` (Skill调用机制) — `macraw/ai/ai-engineering-toolchain/D04-Skill调用机制.md` — 原始分类：AI工程与工具链

## 板块归类

- **板块**：AI工程与工具链

## 关联知识

### 自动交叉链接

- 领域索引: [[ai/index|AI 知识库索引]]

## 冲突与待核实

- 正文包含风险词，建议人工核实并记录。
<!-- AUTO-GENERATED:WIKI-MANAGER END -->

## Manual Notes

