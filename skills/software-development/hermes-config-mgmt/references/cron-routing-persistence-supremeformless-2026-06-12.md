# Cron 路由修复未生效 — supremeformless-four-dimension-evening (2026-06-12)

## 概述

修复 commit `09795fb`（`fix(cron): honor agentId profile routing in scheduler`）之后，`supremeformless-four-dimension-evening` 作业仍然被路由到 main profile 而非 qingshe。

**作业**: `3387f249-b906-4486-ba55-e230aa627aa5`
**名称**: supremeformless-four-dimension-evening (大象无形 完整版报告-晚间)
**配置**: `agentId: qingshe`, `payload.kind: agentTurn`, `payload.message: exec:/bin/zsh ... evening_report_fused.py --email`
**调度**: `0 21 * * 0-5` (21:00 CST 周一到六)
**sessionTarget**: `isolated`

## 证据

1. **会话被路由到 main profile** — 本会话在大象（default profile）上执行，而非 qingshe
2. **日志文件不存在** — `~/.hermes/logs/supremeformless/evening_report_20260612.log` 不存在，确认脚本未被调用
3. **previous cron output** — 上一个同类会话（21:01 触发）的 output 文件 `2026-06-12_21-01-14.md` 显示 `[SILENT]`，未执行任何操作
4. **jobs.json 确认 payload** — payload 包含 `toolsAllow: ["exec"]` 和 `lightContext: true`，但 main profile 的大象不会执行 exec: 指令

## 诊断

### 可能原因

| 原因 | 优先级 | 排查方法 |
|------|--------|----------|
| gateway 未重启（最常见） | ⭐⭐⭐ | `ps aux | grep gateway` 检查上次重启时间；cf. commit 09795fb 的修改是否生效 |
| scheduler 代码修改未完全覆盖 `agentTurn` + `exec:` 组合路径 | ⭐⭐ | 检查 scheduler.py L1618-1639 的 `_deep_merge` 是否对 `toolsAllow`/`lightContext` payload 正确处理 |
| profile 级 `.env` 或 config.yaml 缺失导致回退 main | ⭐ | 检查 qingshe profile 的 `.env` 是否有正确的 provider 和模型配置 |

### 首推排查步骤

```bash
# 1. 确认 gateway 进程启动时间
ps aux | grep "hermes_cli.main gateway" | grep -v grep
# Expected after fix restart: Jun 12 20:xx or later

# 2. 检查 scheduler.py 修复代码是否加载
grep -n "_deep_merge" ~/.hermes/hermes-agent/cron/scheduler.py
# 如果返回空行 → 修复代码未加载，gateway 用的是老版本

# 3. 替代方案：手动从 qingshe profile 执行
hermes --profile qingshe exec 'cd /Users/loyuruan/.hermes/skills/SupremeFormless && venv/bin/python sentiment/evening_report_fused.py --email'
```

## 影响

- 2026-06-12 周五晚间的四维评分晚间报告**未生成、未邮件发送**
- 如果明早（周六）需要这份报告，需要手动执行
- 工作日如果没有及时发现，可能导致连续多日晚间报告缺失

## 参考

- `references/cron-routing-rootcause-agentId-decorative-2026-06-12.md` — 根因分析
- `references/cron-routing-fix-commit-09795fb-2026-06-12.md` — 修复 commit
- `references/cron-routing-misroute-case-healwatcher-2026-06-12.md` — 相同模式的不同 case

## 从本 case 得出的模式

当一个 cron 路由修复 commit 声称解决了问题后，需要额外的验证步骤：

1. **确认 gateway 已重启** — scheduler 代码热挂载，启动时加载。gateway 不重启则老代码继续运行
2. **等待一个完整的调度周期** — 等 cron job 实际触发一次
3. **验证实际执行证据** — 检查目标日志、输出文件，而非依赖 `last_status`（该字段可能显示 "ok" 但实际是空跑）
4. **确认修复后三次连续正常** — 才可标注为"已验证"
