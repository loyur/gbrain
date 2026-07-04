# AE-1: trace namespace 冲突 — manual run 覆盖 daily_cron trace（2026-06-19 实战）

## 症状

当 manual_multi_round 想要写 `trace_01.json`..`trace_05.json` 到 `~/.hermes/reports/agent_artifacts/<date>/`，而同日 daily_cron dispatcher 已经写过 `trace_01.json` / `trace_02.json`（daily_cron 在 05:00 跑），manual run 直接覆盖会丢失 daily_cron 历史。不能让 27B / 青蛇在 subagent 里 silent overwrite——这是数据丢失。

- manual run 写到 `trace_01.json`，但 daily_cron 的 `trace_01.json`（含 commit `adc008c8`）被静默覆盖
- 当日 daily_cron 报告找不到了，但 cron `last_status=ok` 报"成功"
- 月度回溯时 daily_cron 行为不可恢复

## 根因

dispatcher cron 和 manual runs 共享同一 `trace_<NN>.json` 命名空间。没有 preflight archive 步骤时，手动 run 的 trace 编号与 cron trace 冲突。

## 修法/纪律

**大象 preflight 2 步**：

1. **归档 daily_cron trace** 到 `daily_cron_<HHMMSS>/` 子目录：
   ```bash
   cd /Users/loyuruan/.hermes/reports/agent_artifacts/<date>/
   mkdir -p daily_cron_$(date +%H%M%S)
   mv trace_*.json daily_cron_*/ 2>/dev/null
   mv auto_evolution_<date>_<HHMMSS>_*.md daily_cron_*/ 2>/dev/null
   mv auto_evolution_<date>_<HHMMSS>_*.log daily_cron_*/ 2>/dev/null
   ```
2. **brief 显式写明**："本 manual run 可写 `trace_01..05.json`，已有 daily_cron trace 已归档到 `daily_cron_<HHMMSS>/`"

**brief 模板加段**：
```markdown
## Trace 冲突 preflight（已执行）
- daily_cron trace 已归档到 `daily_cron_<HHMMSS>/`
- manual run 可写 `trace_01.json`..`trace_05.json`
- **禁止** 覆盖 `daily_cron_*/` 下的任何文件
```

## 涉及文件（已修复）

- 详见 `references/trace-namespace-preflight-2026-06-19.md`（完整 incident + fix）
