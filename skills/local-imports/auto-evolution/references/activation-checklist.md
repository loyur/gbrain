# Activation Checklist（激活检查清单）

> 从 SKILL.md §Activation Checklist 独立提取。
> 每次 auto-evolution daily loop 前执行。用于激活检查流程。

## 检查步骤

1. **日期确认**：确认 run date 在 Asia/Shanghai time；选择唯一 target（偶数日→优化，奇数日→bugfix）。
2. **上次 cron 结果**：`python3 scripts/hermes_cron_lookup.py --include-crontab`
3. **排除集验证**：target 不在高后果排除集中。
4. **工具检查**：需至少有一个执行工具（`delegate_task`、`terminal`、`cronjob`、Kanban dispatcher）。无执行工具 → write-only 模式（Brief + wiki `blocked`）。
5. **Stale count preflight**：读 `~/.hermes/reports/agent_artifacts/stale_state.json`。stale_count >= 2 → auto-pivot；stale_count >= 4 → 标记 human intervention。
5b. **Direction dedup**：`python3 ~/.hermes/scripts/query_tried_directions.py --keyword <target-keyword> --days 30`
5c. **候选池新鲜度**：读 `index.md` 候选池状态。池空 >= 3 天 → wiki record 标记 `need_zhuque_replenish: true`。池空 + 无 pending bugfix + 无 cron error → 考虑 `outcome: skipped`。
5d. **Codex OAuth health**：`bash scripts/cron/no_agent/codex_health_check.sh`
5e. **Hermes binary stability**：派长 subagent 前快照 `hermes --version`。hermes 二进制替换会 SIGKILL in-flight subagent。
6. **计划写前准备**：Name allowed files, baseline, metric/repro, risk/model/review tiers。
7. **工具偏好**：优先 `init-run` scaffolds；sweep 仅当 brief 设定了 bounds 和 rollback 文件。
8. **每日新基线**：使用 `--new-run`。
9. **多轮管理**：一次 wiki entry 配 per-round summaries。
10. **路径分类**：`source`/`core_md` → review gate + commit；`wiki`/`memory`/`runtime` → no-git records。
11. **manual_multi_round preflight**：
    - 归档同日 `trace_*.json` 到 `daily_cron_HHMMSS/` 子目录
    - dry-run `scripts/review_gate.sh` 确认 GLM + Codex 200 OK
    - 任一不可用 → escalate to 朱雀；**禁止 27B self-decide**
12. **每轮假设检查**：`bash ~/.hermes/scripts/preflight_per_round_check.sh --brief <brief-file>`

## 正常运行的判断

所有步骤通过 → 可开始 daily loop。任一步骤 FAIL → 按 fail 原因走对应处理路径。

## 参考

- Dispatch strategy: `references/dispatch-strategy.md`
- Trace preflight: `references/trace-namespace-preflight-2026-06-19.md`
- Review gate playbook: `references/review-gate-outage-playbook.md`
- Pitfalls: `pitfalls/index.md`
