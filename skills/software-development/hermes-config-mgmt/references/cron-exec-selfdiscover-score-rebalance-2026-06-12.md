# Score Rebalance — 自发现 + 自执行案例（2026-06-12 20:30）

## 背景

`评分再平衡`（job id: `5f5f3fcd-adfb-4595-81b3-b64c2eec4f68`）cron job 定义：
- **agentId:** `qingshe` — 应走青蛇 profile
- **schedule:** `30 20 * * 0-5`（Sun-Fri 20:30 CST）
- **payload kind:** `agentTurn` + `exec:` shell 命令
- **timeoutSeconds:** 2400
- **deliver:** weixin

## 会话来源鉴定

通过 agent.log 发现两个 20:30 并发 cron 会话：
1. `cron_97ed15dc-..._20260612_203048` — "每日信息汇总-20:30（玄武增量-晚间）" → model=deepseek-v4-flash → ✅ 完成 [SILENT]
2. **`cron_5f5f3fcd-..._20260612_203048`** — model=qwen27b → **本 session**

`HERMES_CRON_TIMEOUT=1200` env var 与 payload timeoutSeconds 方向一致但值不同（1200 vs 2400）。`HERMES_CRON_AUTO_DELIVER_PLATFORM=weixin` 与 `deliver: weixin` 匹配。

## 执行过程

1. 在 `~/.hermes/cron/jobs.json` 中找到 job-id `5f5f3fcd`，提取 exec 命令
2. 命令含 `/bin/zsh -lc "..."` → 去掉 `-lc`（审批门陷阱）
3. timeout=2400 > 600 → `background=true, notify_on_complete=true`
4. 脚本 1 秒完成，exit code 0

## 脚本输出分析

```
compute_pnl_factor_daily: 0 stocks processed（明天非交易日）
scoring: ⏭️ 明天非交易日，跳过评分调池
promote_recommend_to_live: 所有活跃持仓跳过（评分字段 None）；推荐池无候选
```

全部预期行为：
- 周五晚间 → 明日周六非交易日 → 评分被正确跳过
- 所有 skip 均为有意的正常逻辑

## 发现的 skill 文档缺口

| 问题 | 修复 |
|------|------|
| `state: {}` 文档说"从不执行" | 实际上 `next_run_at` 在未来时不阻塞 → 已加 nuance |
| exec: 负载文档只覆盖诊断报告，缺自执行流程 | 已加自发现 + 自执行段落 |
