---
name: rainevo-heal
description: cron 失败自愈、系统错误诊断修复、或自愈策略配置时使用。
---

# Heal 自愈模块

Rainevo/Hermes 自愈模块负责发现 cron 和系统错误，并调用 Codex CLI 修复问题、跑 review gate、commit。模块自身先做巡检、证据汇总和低风险 retry；需要修复时交给 `codex exec` 完成最小修复、验证、门禁和提交。

## 架构

| 层级 | 入口 | 执行角色 | 调度 | 行为 |
|---|---|---|---|---|
| watcher | cron job `cron-heal-watcher` (4ea7577b) | 白虎(baihu) 巡检 → 派青龙修复 | `0 */6 * * *` | agentTurn：扫 jobs.json + cron/output → 只读诊断/证据汇总/去重 → 派青龙修复(失败升级朱雀) → fresh verification + review gate + commit |
| 轻量 | `cron_heal_light.sh` | Codex | `*/6` 点（0/6/12/18） | 汇总即时 cron 失败报告 -> `codex exec` -> review gate -> commit |
| 重度 | `system_heal.sh` | Codex | 4 点 | 汇总 24h 未修复错误 -> `codex exec` -> review gate -> commit |

> **角色归属（2026-06-17 主公明确）**：`cron-heal-watcher` 归白虎(baihu)，职责是问题审查/风险排查/疑难验证，不归玄武（玄武只负责 Wiki 编译/索引/资产健康度）。白虎已有定时 cron 先例（「白虎日常代码审查」16:55）。
>
> **关于 `cron_heal_watcher.py`**：该 Python 脚本当前**不在生产 cron 链路上**——生产 watcher 是白虎 agentTurn。本脚本仅被 `tests/test_cron_failure_modes.py` 直接 import 作库使用，是自愈逻辑的可执行参考实现 + 测试覆盖载体，保留以便将来按需接回 cron 或作为白虎巡检的确定性兜底。

## 规则

- 不使用 `hermes cron runs`；当前 Hermes CLI 没有该子命令。
- 运行证据优先来自 `~/.hermes/cron/output/<job-id>/*.md` 和 `~/.hermes/cron/jobs.json`。
- 自愈模块自己不直接修改代码、配置、权限、密钥、provider、SQL、迁移、删除/清理、重启、实盘或对外发送。
- 发现需修复问题时调用 Codex CLI；Codex Brief 必须要求最小修复、fresh verification、`~/.hermes/scripts/review_gate.sh --uncommitted` 和 commit。
- Codex 返回后，automation 层仍必须执行本地验收：watcher 至少跑 `verify_job_run(job_id)`，所有入口都要执行 `~/.hermes/scripts/review_gate.sh --uncommitted`，失败即 fail closed。
- 高后果项由 Codex 先 `BLOCKED` 并说明所需确认，不得直接执行。
- `review_gate` 失败时必须修复后重跑，不允许跳过。

## Codex Brief 必填

- 问题对象：job name、job id、最近 output 路径、错误摘要。
- 任务边界：只修复该问题，保护无关未提交改动。
- 验收方式：fresh verification 命令与期望结果。
- 门禁：`~/.hermes/scripts/review_gate.sh --uncommitted`；必要时设置 `CODEX_REVIEW_PATHS` / `CODEX_REVIEW_AUTO_COMMIT_PATHS` 限定本次改动文件。
- 提交：gate 通过后 commit；回传 `DONE` / `DONE_WITH_CONCERNS` / `BLOCKED`，包含 diff 摘要、验证、review gate 结果、commit hash 或未提交原因。

## 验证

`cron_heal_watcher.py` 是自愈逻辑的库 + 可执行参考实现（见上方架构表注释，当前非生产 cron 入口）。下列命令验证库本身可编译、分类/巡检逻辑可空跑，作为白虎 agentTurn 巡检的确定性兜底保证：

```bash
# 编译：canonical 实现 + scripts/ 薄 redirect shim
python3 -m py_compile skills/rainevo/heal/cron_heal_watcher.py ~/.hermes/scripts/cron_heal_watcher.py
# 语法检查：轻量/重度 shell 入口
bash -n skills/rainevo/heal/cron_heal_light.sh skills/rainevo/heal/system_heal.sh
# 空跑巡检（只读，不写 state）：~/.hermes/scripts/cron_heal_watcher.py 是 redirect 到 canonical 实现
python3 ~/.hermes/scripts/cron_heal_watcher.py --dry-run
# 回归测试：分类/巡检/爬虫守卫逻辑
python3 -m pytest tests/test_cron_failure_modes.py -q
```
