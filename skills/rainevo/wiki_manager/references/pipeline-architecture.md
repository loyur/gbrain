# Wiki 编译流水线架构

> raw → compiled 数据流全貌，标注 LLM/脚本分工，以及 LLM-first 优化后的新架构组件。
> 修改编译逻辑前必读。

## 原始流水线（24 步，2 处 LLM）

### LLM 环节（4 条路径）

1. **长文分解** (`decompose.py`) — finance 域长文 ≥8KB 或 ≥3 股票代码时，LLM 提取结构化 insights
2. **单文件核心编译** (`batch.py::_process_raw_file()`) — 所有 raw 文件必经，LLM 生成 compiled 正文
3. **多文件 batch 编译** (`batch.py::_process_raw_batch()`) — 多文件拼一次 LLM 调用，输出 JSON list
4. **个股 canonical stock merge** (`stock_merge.py::_process_stock_raw_group()`) — 已有 compiled + 历史 raw + 最近 raw 拼入 prompt，LLM 生成

### 脚本机械化处理环节（~20 步）

- 分类推断 (`_resolve_category`, `_infer_subcategory`, `_finance_concept_candidate`)
- 股票归属识别与分组 (`stock_merge.py` 关键词匹配)
- 输出规范化 (`_normalize_generated`: 正则去 code fence、去 preamble、去重复 H1)
- enrich 注入 (`_enrich_compiled_body`: 脚本重建来源锚点、时间线、交叉链接)
- 章节增量合并 (`section_merge.py`: 关键词抽 fact + 路由到 section)
- 质量检查 (`quality.py`: 仅结构检查，无语义判断)
- finance 后处理 (`finance_compiled_cleaner.py`: 正则删除)
- thesis contradiction (`thesis_tracker.py`: 正负词/风险词匹配)

## LLM-first 新架构组件（2026-06-12 新增）

### llm_stages.py — 阶段 API

见 `wiki_manager/llm_stages.py`（384 行）。

已实现 3 个 stage：
- `llm_route_raw()` — 语义路由（prompt: route.md）
- `llm_quality_gate()` — 语义质量门禁（prompt: quality_gate.md）
- `llm_repair_normalize()` — LLM 修复/规范化（prompt: repair_normalize.md）

接口骨架（待 P4/P5）：llm_compile_page, llm_incremental_merge, llm_enrich_links, llm_thesis_check

### Route Shadow Mode

环境变量 `WIKI_COMPILE_LLM_ROUTE_SHADOW=1` → 不改变写入，只记录 LLM route vs 脚本 route 差异。

接入点：
- `batch.py::_process_raw_file()` — `_resolve_category()` 后 shadow 调用
- `stock_merge.py::_process_stock_raw_group()` — loaded_files 构建后 shadow 调用

### Quality Gate 两层架构

1. **Structural gate**（脚本，保留）— frontmatter、required headings、size、finality provenance
2. **Semantic gate**（LLM，新增）— 事实忠实度、分类正确性、跨股票污染、隐私泄露、来源覆盖

三档模式：`WIKI_COMPILE_QUALITY_GATE=shadow|soft|hard`

### CompileConfig 新增字段

- per-stage model: route_model, compile_model, merge_model, repair_model, quality_model, decompose_model
- allow_fallback_for_final_compile: bool
- llm_route_shadow: bool

### 回归测试样本

`tests/fixtures/wiki_compile_cases/` — 12 个 JSON 样本（6 类型 × 2 个）

## 实施路径（P0-P7）

| 阶段 | 内容 | 角色 | 状态 |
|------|------|------|------|
| P0 | 修 finality + prompt 冲突 + 封禁 heuristic | 青蛇 | ✅ 2026-06-12 |
| P1 | 建 llm_stages.py + route shadow mode | 青龙 | ✅ 2026-06-12 |
| P2 | LLM semantic quality gate + one-shot repair | 青龙+玄武 | ⏳ API 就绪，写入路径未集成 |
| P3 | 分类推断正式切 LLM route | 青龙 | ❌ 等 shadow 数据 |
| P4 | 增量编译 LLM 化，替换 section_merge | 青龙 | ❌ |
| P5 | enrich/cleaner/thesis LLM 化 | 青蛇+玄武 | ❌ |
| P6 | 按 stage 配置模型 | 青蛇 | ✅ 2026-06-12 |
| P7 | 建立回归样本集 | 玄武 | ✅ 2026-06-12 |
