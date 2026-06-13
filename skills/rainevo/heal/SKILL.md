---
name: rainevo-heal
description: cron 失败自愈、系统错误诊断修复、或自愈策略配置时使用。
---

# Heal 自愈模块

Rainevo/Hermes 自愈模块负责发现 cron 和系统错误，并调用 Codex CLI 修复问题、跑 review gate、commit。模块自身先做巡检、证据汇总和低风险 retry；需要修复时交给 `codex exec` 完成最小修复、验证、门禁和提交。

## 架构

| 层级 | 入口 | 执行角色 | 调度 | 行为 |
|---|---|---|---|---|
| watcher | `cron_heal_watcher.py` | 玄武巡检 -> Codex 修复 | `0 */6 * * *` | 扫描 Hermes cron output/jobs metadata -> 低风险 retry -> 调用 Codex 修复 -> 本地 verify -> automation 层跑 review gate -> commit |
| 轻量 | `cron_heal_light.sh` | Codex | `*/6` 点（0/6/12/18） | 汇总即时 cron 失败报告 -> `codex exec` -> review gate -> commit |
| 重度 | `system_heal.sh` | Codex | 4 点 | 汇总 24h 未修复错误 -> `codex exec` -> review gate -> commit |

## 规则

- 不使用 `hermes cron runs`；当前 Hermes CLI 没有该子命令。
- 运行证据优先来自 `~/.hermes/cron/output/<job-id>/*.md` 和 `~/.hermes/cron/jobs.json`。
- 自愈模块自己不直接修改代码、配置、权限、密钥、provider、SQL、迁移、删除/清理、重启、实盘或对外发送。
- 发现需修复问题时调用 Codex CLI；Codex Brief 必须要求最小修复、fresh verification、`scripts/review_gate.sh --uncommitted` 和 commit。
- Codex 返回后，automation 层仍必须执行本地验收：watcher 至少跑 `verify_job_run(job_id)`，所有入口都要执行 `scripts/review_gate.sh --uncommitted`，失败即 fail closed。
- 高后果项由 Codex 先 `BLOCKED` 并说明所需确认，不得直接执行。
- `review_gate` 失败时必须修复后重跑，不允许跳过。

## Codex Brief 必填

- 问题对象：job name、job id、最近 output 路径、错误摘要。
- 任务边界：只修复该问题，保护无关未提交改动。
- 验收方式：fresh verification 命令与期望结果。
- 门禁：`scripts/review_gate.sh --uncommitted`；必要时设置 `CODEX_REVIEW_PATHS` / `CODEX_REVIEW_AUTO_COMMIT_PATHS` 限定本次改动文件。
- 提交：gate 通过后 commit；回传 `DONE` / `DONE_WITH_CONCERNS` / `BLOCKED`，包含 diff 摘要、验证、review gate 结果、commit hash 或未提交原因。

## 验证

```bash
python3 -m py_compile skills/rainevo/heal/cron_heal_watcher.py scripts/cron_heal_watcher.py
bash -n skills/rainevo/heal/cron_heal_light.sh skills/rainevo/heal/system_heal.sh
python3 scripts/cron_heal_watcher.py --dry-run
```
