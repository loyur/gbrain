---
title: Wiki 场景快速入口
type: index
domain: rules
category: wiki
created: 2026-06-05
date: 2026-06-05
tags: [wiki, scenario, routing, rainevo]
---

# Wiki 场景快速入口

> 目的：把常见一句话需求映射到可执行的文件、命令和验收标准。
> 原则：先入 `raw/`，再编译到 `compiled/`，最后按需 index；`compiled/` 是输出层，不直接作为 raw 来源改写。

## 场景映射表

| 场景 | 先召回/先读 | 目标路径 | 推荐命令 | 验收标准 |
|------|-------------|----------|----------|----------|
| 处理微信文章/公众号资料入库 | [skills/rainevo/SKILL.md](../../skills/rainevo/SKILL.md) 的 “WeChat and Article Intake”；必要时 `--fetch-only --json-output` 预检 | `skills/rainevo/memory/MacClaw/<domain>/raw/`，财经公众号默认 `finance/raw/小作文/` | `python3 scripts/wechat_article_to_wiki_raw.py --url <微信URL> --compile --index` | raw 文件存在且 frontmatter 含 `sourceType: "wechat"`；目标 compiled 页更新；`python3 -m skills.rainevo.cli index --domain <domain> --incremental` 成功或脚本已完成 index |
| 处理小作文/群聊段子入库 | [MEMORY.md](../../MEMORY.md) 的 “段子 / 小作文 文档入库规则”；先查看同周/上周文件格式 | `skills/rainevo/memory/MacClaw/finance/compiled/小作文/2026-W<n>.md`；raw 仍进入 `finance/raw/小作文/` | 无专用 append 命令时，按既有周文件格式追加到 compiled 周页后执行 `python3 -m skills.rainevo.cli index --domain finance --incremental`；微信链接优先走 `python3 scripts/wechat_article_to_wiki_raw.py --url <微信URL> --compile --index` | 不再询问归类；ISO 周文件正确；保留“群聊摘录·非投顾建议”等既有声明口径；新增内容可在 finance recall/index 中搜到 |
| 查某股票/公司的 wiki 知识 | [templates/dispatch-seed-rainevo.md](../../templates/dispatch-seed-rainevo.md) 的 Canonical 入口；必要时读取目标 compiled 页 | `skills/rainevo/memory/MacClaw/finance/compiled/个股分析/`，港股/美股/台湾股在对应市场子目录 | `python3 -m skills.rainevo.cli recall "<股票代码 公司名 关键问题>"` | 回答引用 recall 结果或具体 compiled 路径；个股页遵守“一只股票一篇 canonical_stock”原则，不创建年份后缀副本 |
| 编译某领域 wiki（ai/finance/reading） | [rules/wiki/compile_prompts.md](compile_prompts.md)、[rules/wiki/page_structure.md](page_structure.md)、[templates/dispatch-seed-rainevo.md](../../templates/dispatch-seed-rainevo.md) | `skills/rainevo/memory/MacClaw/<domain>/raw/` → `skills/rainevo/memory/MacClaw/<domain>/compiled/` | `python3 -m skills.rainevo.cli wiki compile --domain <ai|finance|reading> --context-seed templates/dispatch-seed-rainevo.md`；完整流水线用 `bash skills/rainevo/cron/wiki_pipeline.sh <domain>` | compiled 页含标准 frontmatter、AUTO-GENERATED 区和必需章节；`quality gate` 通过；编译后执行 incremental index |
| lint/巡检 wiki 健康度 | [rules/wiki/quality_gates.md](quality_gates.md)；异常时再看 `logs/wiki_pipeline_<domain>_*.log` | `skills/rainevo/memory/MacClaw/<domain>/compiled/` 与 `state/rainevo/` 派生报告 | `python3 -m skills.rainevo.cli quality check --domain <domain> --json`；门禁用 `python3 -m skills.rainevo.cli quality gate --domain <domain> --threshold 5 --post-check --auto-heal --json` | error 为 0；warning 有明确处置或复核说明；auto-heal 只做保守修复，不覆盖人工备注 |
| 新增/修改 wiki 规则 | [rules/wiki/README.md](README.md) 先定位规则文件；结构变更看 [page_structure.md](page_structure.md)，质量阈值看 [quality_gates.md](quality_gates.md)，编译风格看 [compile_prompts.md](compile_prompts.md) | `rules/wiki/*.md`；派工种子同步看 `templates/dispatch-seed-rainevo.md` | 修改规则后运行 `python3 -m skills.rainevo.cli doctor`（可行时）和相关 `quality check`；代码变更还需仓库 review gate | README 索引更新；新规则有 frontmatter、来源/适用范围和验收标准；模板入口与规则不冲突 |
| 收口结晶某结论 | [skills/rainevo/SKILL.md](../../skills/rainevo/SKILL.md) 的 Write Policy；需要提交前结晶时再看 [rules/gates.md](../gates.md) | Rainevo fusion queue / 长期记忆层；不要把 `compiled/` 当 fusion source | `python3 -m skills.rainevo.cli crystallize --task "<task>" --verdict pass --conclusions "<结论1;结论2>" --domain infra` | 只写已验证结论；结晶命令成功；commit 摘要中说明结晶结果或明确本任务不需要结晶 |
| 进化治理/生命周期 | [skills/rainevo/SKILL.md](../../skills/rainevo/SKILL.md) 的 Active Context and Governance | `state/rainevo/entity_manifest.json`、`state/rainevo/lifecycle_report_latest.json`（派生报告，默认不提交） | `python3 -m skills.rainevo.cli evolve manifest --domain all --scope all`；`python3 -m skills.rainevo.cli evolve lifecycle --domain all --write-report --json`；派工上下文用 `python3 -m skills.rainevo.cli evolve seed --task "<task>"` | 输出只作为候选治理清单；不自动删除、归档或重写 wiki；后续清理需单独任务和 fresh verification |
| 处理 note/笔记 | [skills/rainevo/SKILL.md](../../skills/rainevo/SKILL.md) 的 Write Policy；先判断是否只是个人笔记 | `skills/rainevo/memory/MacClaw/note/`，视为 raw 级个人笔记 | 普通 note 保持在 `note/`；需要长期化时，手工提取关键知识写入对应 domain raw，再走 `wiki compile` 和 `index` | 不把 `note/` 自动并入编译流水线；只把稳定、可复用结论合并进对应 compiled 页 |
| 阅读/读书笔记入库 | [rules/wiki/compile_prompts.md](compile_prompts.md) 的 Reading；需要收集时看 `skills/rainevo/wiki_manager/collect_reading_sources.py` | `skills/rainevo/memory/MacClaw/reading/raw/reading_raw/` → `skills/rainevo/memory/MacClaw/reading/compiled/<分类>/` | `bash skills/rainevo/cron/wiki_pipeline.sh reading`；单次编译用 `python3 -m skills.rainevo.cli wiki compile --domain reading --context-seed templates/dispatch-seed-rainevo.md` | compiled 页落入 Reading 预定义分类；保留来源锚点；风格偏笔记和感悟，不伪造书中事实 |

## 通用约束

- `raw/` 是原始资料层，保留来源和证据；除明确清理任务外不改写历史 raw。
- `compiled/` 是 AI 整理的人机共读层；AUTO-GENERATED 区可重编译，人工备注必须保留。
- Finance 个股页必须唯一：新增事实合并到 canonical stock 页，不新建年份/事件副本。
- `state/rainevo/` 是派生治理报告和索引状态，默认不作为 canonical 知识提交。
- 涉及投资判断时，写成“基于素材的观察/风险/验证条件”，不写成买卖建议。
