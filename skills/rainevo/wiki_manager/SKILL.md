---
name: wiki_manager
description: Wiki Manager module — compilation, indexing, health, path management for Finance Wiki (MacClaw vault).
tags: [wiki, compilation, finance, rainevo]
---

# Wiki Manager Module Note

`skills/rainevo/wiki_manager` is the Wiki compilation and health module for Rainevo.
Wiki maintenance and compilation are also documented in the project `README.md`.

## Obsidian Vault 文件体积与内容约束（2026-06-08）

以下约束适用于所有写入 MacClaw vault 目录（Obsidian 知识库）的操作：

1. **角色 session 日志/transcript/trajectory 不直接入知识库**：必须经脚本（`archive_main_session_logs.py`）或玄武提取、清洗、摘要化后才可写入 AI Wiki。
2. **入 vault 的 compiled 文件体积上限 50KB**：编译产物超过 50KB 时必须拆分为多个子文件，或存到 vault 外目录（如 `~/.hermes/state/wiki-archive/`）。
3. **编译流水线体积门禁**：`compile` 和 `pipeline` 命令在写入 compiled 文件前检查体积，超限自动拆分或拒绝写入并告警。
4. **原因**：大文件导致 Obsidian 白屏（2026-06-08 已发生 quarantine 隔离事件，涉及 2.2MB 的 `半导体行业分析.md`）。
5. **已有超大文件处理**：存量超过 50KB 的 compiled 文件需按优先级逐步拆分或迁移出 vault。

## 编译精准摘取铁律（2026-06-10）

所有 Wiki 编译（个股、板块、专题等）必须遵守以下规则：

1. **精准摘取**：只摘取与编译主题直接相关的段落/数据/观点，不要整篇 raw 照搬。综合性 raw（一篇覆盖多只股票、一篇板块周观点提到多只股票）只提取与目标主题直接关联的部分，无关内容必须过滤掉。
2. **去冗余**：同一数据点不要在投资摘要、财务、增长驱动力等多处反复出现；口径标注（「会议纪要口径」「研报预测口径」等）统一收拢到数据冲突章节。
3. **Frontmatter 精简**：compiled 页面的 provenance/raw_sources 只保留统计信息和关键溯源元数据，不列完整文件路径清单。

违反以上规则的 compiled 页面视为不合格，需重新编译。

## Pipeline Path Reference

- **每日信息汇总编译管线路径审计点**：见 `references/daily-info-pipeline-paths.md`。当需要迁移 compiled 输出目录、修改知识库根路径、或排查编译路径问题时必须参考。覆盖 6+ 硬编码路径文件、3 个 cron job prompt、1 个缺失的周六清理脚本。

## Module Entry Points

```bash
python3 -m skills.rainevo.wiki_manager --help
python3 skills/rainevo/scripts/wiki.py --help
python3 -m skills.rainevo.cli wiki --help
```
