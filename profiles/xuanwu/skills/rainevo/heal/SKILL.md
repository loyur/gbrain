---
name: rainevo-heal
description: 当需要处理 cron 失败自愈、系统错误诊断修复、或自愈策略配置时使用。
---

# Heal 自愈模块

rainevo 的双层自愈系统，轻量版处理即时 cron 失败，重度版处理 24h 未修复的深层错误。

## 架构

| 层级 | 入口 | CLI | 频率 | 策略 |
|---|---|---|---|---|
| 轻量 | `cron_heal_light.sh` | opencode | `*/3` 点（0/3/6/9/12/15/18/21） | 扫描 cron 失败→retry→必要时 opencode repair→opencode review→suspend |
| 重度 | `system_heal.sh` | opencode | 4 点 | 收集 24h 未修复错误→AI 诊断→opencode review |

`OPENCODE_HEAL_MODEL` 可用于指定自愈使用的 opencode 模型；未设置时使用 opencode 默认模型。

## 轻量自愈 (`cron_heal_light.sh` + `cron_heal_watcher.py`)

流程：
1. 检查 OpenClaw cron 运行历史，并以 `~/.hermes/cron/jobs.json` 为任务登记入口
2. 对 `exec:` payload 额外解析 `>> log 2>&1` 日志路径，检查业务日志尾部；即使 OpenClaw run history 显示 `ok`，日志中的核心错误也按失败处理
3. 分类错误类型：network_transient / rate_limit / model_error / script_bug / FileNotFoundError / CommandNotFound
4. 可恢复错误：先执行 retry（`openclaw cron run <id>`），验证结果
5. retry 未修复且未超过自动修复次数时，调用 opencode CLI：`opencode run --dangerously-skip-permissions ...`
6. 连续失败 ≥3 次：挂起，等重度自愈处理
7. 状态持久化到 `state/cron_heal_state.json`

`exec:` 日志检查规则：
- 识别 `can't open file` / `No such file or directory` / `ModuleNotFoundError` / `ImportError` / `command not found` / 普通 `Traceback`
- 忽略 `/dev/null`
- 支持 `$(date ...)` 这类日期日志路径
- 当前 payload 已更新时，忽略旧日志中的过期错误，避免修复后被历史 tail 误触发
- `SyntaxError`、配置解析错误、认证/权限错误只告警，不自动修复

系统 crontab 任务已迁移到 OpenClaw cron；轻量自愈以 `~/.hermes/cron/jobs.json` 与
OpenClaw run history 为准检查任务状态，不再依赖历史 `任务管理.md`。

## 重度自愈 (`system_heal.sh`)

流程：
1. Python 收集过去 24h 未修复错误摘要
2. 只处理轻量版修不了的问题（consecutive_failures > 0、已挂起）
3. 新 Traceback/ERROR 行去重
4. 调用 `opencode run` 深度诊断修复
5. 修复后调用 `scripts/opencode_review_gate.sh`

## 规则

- 轻量版不重试已挂起的 job
- 轻量版默认先 retry；只有可恢复错误 retry 后仍失败时，才允许 opencode CLI 做一次聚焦修复
- 自愈修复与 review 均只调用 opencode；opencode CLI 不可用时直接失败，不再使用其他 CLI fallback
- opencode 修复阶段不得提交 commit；修复完成后必须由 `scripts/opencode_review_gate.sh` 给出 review 结果
- 重度版不重复修轻量版已修的问题
- 外部依赖问题（网络/API key）标注 SKIP_EXTERNAL
- 状态文件损坏时自动备份并重置

## Check

- [ ] 确认轻量版状态文件中无新的连续失败
- [ ] 确认重度版报告中 24h 内无累积的未修复错误
- [ ] 自愈日志写入 `logs/` 目录
