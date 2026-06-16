# rainevo 能力变更日志

## 2026-06-06

### WikiOps 模块收敛
- `skills/rainevo/wiki_manager/SKILL.md` 降级为兼容指针，不再承载 skill 调度规则。
- 新增 `skills/rainevo/wiki_manager/README.md` 作为 WikiOps 模块说明。
- `python3 -m skills.rainevo.wiki_manager ...` 补齐 `collect/gate/quality/index/cleanup/pipeline` 等薄适配命令面。
- `skills/rainevo/scripts/wiki.py` 继续作为兼容入口，转发到 WikiOps 模块。
- `wiki_pipeline.sh` 保留 cron 锁、日志、状态包装，文档归属 WikiOps 模块 pipeline。

### WikiOps 第二阶段收编
- `wiki_compile.py`、`wiki_maintenance.py`、`wiki_notify_review.py` 保留旧路径但声明 deprecated，并转向模块命令。
- `wiki_maintenance.py --domain/--wiki ...` 转发 `python3 -m skills.rainevo.wiki_manager maintain ...`；无 domain 时保留旧 ai+finance 行为。
- `wiki_finance_health_report.py` 修正 finance quality gate 调用路径，继续保留 legacy 实现。
- 文档标记 `wiki_cross_references.py`、`wiki_health_check.py`、`wiki_finance_quality_gate.py`、`index_wiki.py` 等非等价脚本为待 parity 后迁移。

### WikiOps 第三阶段专项入口收口
- `semantic-crossref` / `crossref-suggest` 统一承接旧 `wiki_cross_references.py` LLM 语义关联引擎。
- `health-check` 统一承接旧 `wiki_health_check.py` 健康度报告。
- `finance-quality-gate` 统一承接旧 `wiki_finance_quality_gate.py`，保留 `--dry-run` / `--archive` 语义。
- `vault-index` / `hot-index` 统一承接旧 `index_wiki.py` 的 `_index.md` / `hot.md` 生成。
- `add-internal-links` / `linking` 统一承接旧 `wiki_add_internal_links.py`，保留 `--dry-run` 写入预览。
- `finance-link-builder` 统一承接旧 `wiki_finance_link_builder.py`，保留 `--dry-run` / `--apply` 语义。
- 本阶段只新增 legacy-backed 模块命令，不搬迁核心算法、不删除旧脚本。

### WikiOps parity 迁移
- 将 `wiki_health_check.py` 核心实现迁入 `wiki_manager/health_check.py`，旧脚本改为 deprecated wrapper。
- 将 `wiki_finance_quality_gate.py` 核心实现迁入 `wiki_manager/finance_quality_gate.py`，保留 `--dry-run` / `--archive` 行为。
- 将 `index_wiki.py` 核心实现迁入 `wiki_manager/vault_index.py`，旧脚本改为 wrapper；该命令仍与 `build-index` 保持职责区分。
- 将 `wiki_add_internal_links.py` 核心实现迁入 `wiki_manager/internal_links.py`，保留 `--dry-run` 预览和默认写入语义。
- 将 `wiki_finance_link_builder.py` 核心实现迁入 `wiki_manager/finance_link_builder.py`，保留 `--dry-run` / `--apply` 行为。
- `wiki_cross_references.py` 暂保留 legacy-backed：该脚本会调用 LLM 并写入 `## 关联知识`，需要单独 parity 和写入样本验证。

## 2026-05-06

### 架构精简
- 移除 ontology/ 子系统（graph.jsonl, extractor, ops）— gbrain 内置 auto_link 替代
- 移除 obsidian_wiki_export.py — ontology 依赖已不存在
- 移除 rainevo_weekly_workflow.py — 仅含 ontology + obsidian 步骤
- 统一质量 CLI：`quality.py gate|check|heal` 替代分散的三个脚本入口
- 统一编译 CLI：`wiki.py compile|lint|maintain|build-index|notify-review`
- cron_heal_watcher.py 移入 skills/rainevo/scripts/

### 代码清理
- llm_config.py：删除 _call_legacy_llm 死代码路径、_get_api_key、_get_base_url
- core.py：infer_category() 从 75 行减至 25 行，复用 CATEGORY_RULES
- 合并薄包装：wiki_compile.py + wiki_maintenance.py + wiki_notify_review.py → wiki.py
- 删除外部一次性脚本：wiki_lint.py、recompile_batch.py、recompile_failed.py、wiki_phase3_continue.py、wiki_knowledge_extract.py
- 删除死文件：SKILL.md.bak、news_knowledge_extractor.py.bak、__pycache__/

## 历史

### 2026-04-05
- Procedure Memory + Failure-Driven Evolution
- 召回热度追踪 (recall_frequency_scorer.py)
- Cognitive Profile 生成 (generate_profile.py)
- Karpathy LLM Wiki Schema
