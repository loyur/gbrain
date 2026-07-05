---
title: Session Crystallization 2026-06-23
type: compiled
domain: ai
category: Agent运行经验
sources: []
provenance:
  compiled_at: '2026-06-30T03:54:50+00:00'
  final_compile: llm
  final_compiler_role: wiki_manager_llm
  llm_attempts:
  - error: 'local provider failed; falling back: RemoteDisconnected: Remote end closed
      connection without response'
    latency_ms: 25156.0
    model: glm-4.7
    ok: false
    provider: zai
  - error: ''
    latency_ms: 16083.3
    model: deepseek-v4-flash
    ok: true
    provider: deepseek
  llm_provider: deepseek
  raw_file: macraw/ai/hermes-session/2026-06-23/crystallization-20260623_083.md
  workflow: wiki_manager.compile
created: '2026-06-30'
updated: '2026-06-30'
status: published
confidence: medium
generated_by: wiki_manager
captured_at: '2026-06-23T03:30:03.204Z'
captured_via: capture-cli
ingested_at: '2026-06-23T03:30:11.234Z'
ingested_via: put_page
source_kind: put_page
---
<!-- AUTO-GENERATED:WIKI-MANAGER START -->
# Session Crystallization 2026-06-23

## 摘要

本次 Session 围绕两个核心任务展开：一是对 Hermes 的核心记忆来源 Rainevo（GBrain）进行全面的记忆健康度体检与修复；二是处理主公的持仓操作录入与修正。体检发现 Rainevo 的工具层健康（90/100）但内容层严重偏低（54/100），主要问题为孤儿页过多、link/timeline 覆盖度低。通过多轮并行派工（白虎、玄武），完成了 autopilot 调度恢复、back-link 注入、dream 全 cycle 运行等 7 项任务，脑健康分从 90 降至 70（暴露更多问题），graph_signals_coverage 从 11.1% 提升至 19.1%。持仓操作方面，完成了高测股份融资平仓、信维通信多笔买入及融资标记修正，最终账户融资负债大幅下降。

## 关键信息

### 1. Rainevo 记忆架构与健康度体检

- **Rainevo 是 Hermes 的核心知识记忆来源，但非唯一记忆。** 核心知识记忆（投资笔记、研报、复盘等）通过 `rainevo_query` / `gbrain` 语义检索；程序化记忆（角色路由、派工铁律等）仍存储在本地 `memory` + `USER.md` + `AGENTS.md/rules` 中。
- **首次体检报告（2026-06-23）**：
  - Doctor 工具健康分：90/100（良好 ✅）
  - Brain 内容健康分：54/100（偏低 ⚠️）
  - Schema 包一致性：100% 覆盖（完美 ✅）
  - Sync 新鲜度：fresh（6/22 01:32 last，良好 ✅）
  - **核心矛盾**：ops 层正常，但内容层被“孤儿页”和“link/timeline 覆盖度低”严重拉低分。
- **后续复查变化**：Doctor 脑健康分从 90 降至 70，暴露更多问题（如 pack 升级可用、extract_atoms backlog 1724、embed_staleness 936），但 brain_score 仍为 54/100。

### 2. 体检修复派工与执行结果

- **派工模式**：按 SOUL.md 规范，白虎（代码/文件修复）与玄武（后台数据处理）可并行派工。Wave 1 启动玄武 P0 reindex + 白虎 P2/P3，后续根据结果调整方案。
- **关键执行记录**：
  - **P0 reindex 取消**：运行 21 分钟仅完成 0.5%，按此速度需 67 小时，效率不可行，abort 改方案。
  - **P0' 替代方案**：改为玄武跑 `dream`（覆盖 embed/extract/orphans），白虎修复 autopilot。
  - **白虎 L1 autopilot 修复**：成功恢复，`installed: true`，launchd 进程运行中，周期 150s，commit `9121b748`。
  - **玄武 dream 执行**：EXIT=0，orphan 从 29039 降至 14475（跌 50%），但实际只扫描未修改（links created 0, embedded 0）。
  - **玄武 P1 back-link 注入**：30/30 link 成功，graph_signals_coverage 从 11.1% 提升至 19.1%（+8pp）。
  - **P3/P3.5 超时问题**：多次因 600s timeout 或 max_iterations 截断导致 subagent 报告未完整写出，需手动补写 JSON 或调整方案。
- **最终收口**：7 项任务完成（5 派工 + 2 变体），1 项取消（P0 reindex）。brain_score 仍为 54/100，结构性问题（仅 30/29039 orphan 解，timeline_coverage 低）待后续 P1 back-link 注入解决。

### 3. 持仓操作录入与修正

- **高测股份**：134231 股清仓，操作类型改为 `margin-sell`（融资平仓），2 笔交易录入成功。其中 trade #2 realized_pnl=None（pending_close，15:00 后自动确认）。
- **信维通信**：新建仓，初始录入 5 笔（1 笔自有买入 + 4 笔融资买入），后修正为第一笔 5500 股为 `buy`（自有），后续 5 笔为 `margin-buy`（融资买入），并追加 1 笔 93.62×500 的 margin-buy。
- **修正策略**：修订 4 笔 fund_source（self → margin），追加 1 笔新交易。修正后持仓 10000 股 @ 加权成本 95.5186，现价 93.9，浮亏 -1.69%。
- **最终账户快照（2026-06-23 10:55）**：
  - 总资产：2,067,070.3
  - 融资负债：从 1,644,911 降至 476,907（-71%）
  - 可用现金：1,111,953.66（主公确认数据）
  - 可用保证金：968,700.73
  - 总负责（应为总负债）：477,239.29

> [!contradiction] 素材中“总负责477239.29”与最终快照中的“融资负债476,907”存在微小差异（约332元），可能为计算口径或时间点不同所致。

### 4. 派工链路与工具使用经验

- **派工链路**：采用三通道 + 五角色模式，白虎与玄武可并行派工。派工载体选择上，MCP 工具用于 read-only 体检，gbrain CLI 用于大数据处理（避免 MCP 超时）。
- **超时与重试经验**：
  - P3 任务因 41 API call 卡在 MCP 工具导致 600s timeout，后续改为 gbrain CLI 提速。
  - P3.5 子任务 3/3 反复超时，最终由主进程手动生成 JSON 并派玄武执行。
  - P0 reindex 因效率不可行（67h）被 abort，改为 dream 方案。
- **工具使用**：`doctor` 用于健康检查，`dream` 用于扫描/修复孤儿页和 stale chunks，`gbrain reindex` 因速度过慢被弃用。`sync phase` 失败（Not a git repository: MacClaw）需额外修复。

## 来源锚点

- [S1] `macraw/ai/hermes-session/2026-06-23/crystallization-20260623_083` (Session Crystallization 2026-06-23) — `macraw/ai/hermes-session/2026-06-23/crystallization-20260623_083.md` — 原始分类：Agent运行经验

## 板块归类

- **板块**：Agent运行经验
- **domain**: ai
- **category**: agent-runtime-experience

## 时间线

### 自动提取时间线

- 2026-06-01 — 主公 2026-06-18 落地的 Finance 读取端（rainevo_reading）把财经 reading 端也迁过去了（来源：[S1] `macraw/ai/hermes-session/2026-06-23/crystallization-20260623_083` (Session Crystallization 2026-06-23)）
- 2026-06-02 — # Session Crystallization 2026-06-23（来源：[S1] `macraw/ai/hermes-session/2026-06-23/crystallization-20260623_083` (Session Crystallization 2026-06-23)）
- 2026-06-02 — ## 最终账务快照（query_portfolio 2026-06-23 10:55）（来源：[S1] `macraw/ai/hermes-session/2026-06-23/crystallization-20260623_083` (Session Crystallization 2026-06-23)）
- 2026-06-02 — **生成时间**：2026-06-23 · **执行者**：大象（直接调用 read-only MCP 端点，未派工）（来源：[S1] `macraw/ai/hermes-session/2026-06-23/crystallization-20260623_083` (Session Crystallization 2026-06-23)）
- 2026-06-02 — 2026年6月23日，93.62买入 信维通信 500股（来源：[S1] `macraw/ai/hermes-session/2026-06-23/crystallization-20260623_083` (Session Crystallization 2026-06-23)）

## 关联知识

### 自动交叉链接

- 领域索引: [[ai/index|AI 知识库索引]]

## 冲突与待核实

- 正文包含风险词，建议人工核实并记录。
<!-- AUTO-GENERATED:WIKI-MANAGER END -->

## Manual Notes

