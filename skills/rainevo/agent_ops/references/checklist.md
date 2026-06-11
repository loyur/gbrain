# agent_ops 一致性检查清单

> 用于跨 Agent 运维巡检、路径漂移排查和 Rainevo/Wiki 编排前检查。

## 1. Agent 配置一致性

- [ ] `AGENTS.md` §0 目标架构列出的 `agentId` 均存在于 `~/.hermes/config.yaml` 或 `~/.hermes/cron/jobs.json`。
- [ ] `~/.hermes/cron/jobs.json` 中所有启用任务的 `agentId` 均存在。
- [ ] `~/.hermes/cron/jobs.json` 中 Wiki 任务优先绑定 `zhangjuzheng`，通用执行/自愈任务优先绑定 `xiangyu`。
- [ ] `rules/routing.md` 与 `AGENTS.md` 的角色职责无冲突。

建议命令：

```bash
python3 scripts/agents_consistency_check.py --json
```

## 2. cron job agentId 存在性

- [ ] 遍历 `~/.hermes/cron/jobs.json` 的 `jobs[*].agentId`。
- [ ] 逐项核对运行时配置中的 agent 列表。
- [ ] 缺失 agentId 时，先标记阻塞，不自动改配置。

## 3. wiki raw / compiled / state 一致性

- [ ] `skills/rainevo/memory/MacClaw/<domain>/raw/` 存在。
- [ ] `skills/rainevo/memory/MacClaw/<domain>/compiled/` 存在。
- [ ] compiled_state 可解析，sources 指向有效 raw。
- [ ] compiled 页包含标准 frontmatter 与自动生成区块。

建议命令：

```bash
python3 skills/rainevo/wiki_manager/wiki_consistency_check.py --domain all --json
```

## 4. seed 模板存在性

- [ ] `templates/dispatch-seed-rainevo.md` 存在。
- [ ] `templates/dispatch-seed-dxwx.md` 存在。
- [ ] `templates/dispatch-seed-qmt.md` 存在。
- [ ] seed 内引用路径均指向 canonical 入口或明确为模板占位路径。

## 5. 文档引用路径漂移检查

重点检查：

- [ ] `skills/rainevo/SKILL.md`
- [ ] `skills/rainevo/agent_ops/references/interface.md`
- [ ] `skills/rainevo/agent_ops/references/checklist.md`
- [ ] `templates/dispatch-seed-rainevo.md`

旧路径应替换为：

| 旧路径 | canonical 路径 |
|--------|----------------|
| `skills/rainevo/scripts/wiki_compile.py` | `skills/rainevo/scripts/wiki.py compile` |
| `skills/rainevo/scripts/wiki_compile_gate.py` | `skills/rainevo/wiki_manager/wiki_compile_gate.py` |
| `skills/rainevo/scripts/wiki_consistency_check.py` | `skills/rainevo/wiki_manager/wiki_consistency_check.py` |
| `skills/rainevo/scripts/wiki_heal_watcher.py` | `skills/rainevo/heal/wiki_heal_watcher.py` |
| `skills/rainevo/wiki_manager/wiki_heal_watcher.py` | `skills/rainevo/heal/wiki_heal_watcher.py` |
| `skills/rainevo/scripts/cron_heal_watcher.py` | `skills/rainevo/heal/cron_heal_watcher.py` |
| `skills/rainevo/scripts/system_heal.sh` | `skills/rainevo/heal/system_heal.sh` |
| `skills/rainevo/scripts/quality.py` | `skills/rainevo/wiki_manager/quality.py` |
| `skills/rainevo/llm_config.py` | `skills/rainevo/core/llm_config.py` |
| `skills/rainevo/scripts/memory_consolidation/auto_crystallize.py` | `skills/rainevo/scripts/memory_consolidation/auto_crystallize.py` |
| `skills/rainevo/scripts/memory_consolidation/skill_card_tracker.py` | `skills/rainevo/scripts/memory_consolidation/skill_card_tracker.py` |

## 6. 脚本引用路径是否存在

- [ ] shell 脚本中 `python3 <path>` / `bash <path>` 引用存在。
- [ ] cron payload 中 `exec:` 或 `Execute:` 的脚本路径存在。
- [ ] 文档中的非占位脚本路径存在。
- [ ] 不存在路径写入“待修复/阻塞”，不要静默跳过。

## 7. ~/.hermes/cron/jobs.json 中 wiki/Rainevo 相关任务路径快照（2026-05-08）

| cron job | 引用路径 | 状态 | 备注 |
|----------|----------|------|------|
| 月度 AI 前沿技术研究 | `skills/rainevo/memory/MacClaw/ai/raw/tech/ai_agent/` | 存在 | 输出文件名含日期占位，运行时生成。 |
| 每日学习轮转 | `skills/rainevo/memory/MacClaw/ai/raw/sources/github_crawler_learning/` | 存在 | 输出文件名含日期占位，运行时生成。 |
| 每日学习轮转 | `skills/rainevo/memory/MacClaw/finance/raw/auto_investing_learning/` | 存在 | 输出文件名含日期占位，运行时生成。 |
| 每日学习轮转 | `skills/rainevo/memory/MacClaw/ai/raw/sources/learnings/` | 存在 | 输出文件名含日期占位，运行时生成。 |
| wiki-review-notify | `skills/rainevo/memory/MacClaw/ai/raw/` | 存在 | 目录扫描任务。 |
| daily-news-to-knowledge | `skills/rainevo/scripts/daily_news_to_knowledge.py` | 存在 | 使用 SupremeFormless venv python。 |
| rainevo-forget-prune | `skills/rainevo/scripts/memory_consolidation/memory_orchestrator.py` | 存在 | 记忆清理。 |
| wiki-cleared-position-sync | `skills/rainevo/scripts/sync_cleared_position_to_wiki.py` | 存在 | QMT/Wiki 同步。 |
| wiki-lint-weekly | `skills/rainevo/wiki_manager/quality.py` | 存在 | 当前 cron 使用 `quality.py check --domain all --json`。 |
| wiki-maintenance-weekly | `skills/rainevo/scripts/wiki.py` | 存在 | 当前 cron 使用 `wiki.py maintain --domain all`，并追加模板/compiled 审计。 |
| linkage-wiki-sync | `skills/rainevo/scripts/sync_linkage_to_wiki.py` | 存在 | 联动结果 Wiki 回写。 |
| wiki-pipeline-finance | `skills/rainevo/cron/wiki_pipeline.sh` | 存在 | 脚本内部调用路径需单独检查。 |
| wiki-pipeline-ai | `skills/rainevo/cron/wiki_pipeline.sh` | 存在 | 同上。 |
| wiki-pipeline-reading | `skills/rainevo/cron/wiki_pipeline.sh` | 存在 | 同上。 |
| rainevo-sunday | `skills/rainevo/cron/sunday.sh` | 存在 | 脚本内部调用路径存在。 |
| rainevo-maintain | `skills/rainevo/cron/maintain.sh` | 存在 | 脚本内部调用路径存在。 |

## 8. 本轮发现的已知阻塞/漂移

- `~/.hermes/cron/jobs.json` 的 `wiki-lint-weekly` 已指向 `skills/rainevo/wiki_manager/quality.py check --domain all --json`。
- `~/.hermes/cron/jobs.json` 的 `wiki-maintenance-weekly` 已指向 `skills/rainevo/scripts/wiki.py maintain --domain all`。
- 任务输入中列出的 `skills/rainevo/wiki_manager/wiki_heal_watcher.py` 当前不存在；实际存在并采用的 canonical 路径是 `skills/rainevo/heal/wiki_heal_watcher.py`。
