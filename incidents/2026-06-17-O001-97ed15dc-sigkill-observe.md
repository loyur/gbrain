---
type: observe
status: open
created: 2026-06-17
target_job: 97ed15dc-c3c7-4617-84ed-433c7228e8aa
wrapper: scripts/cron/no_agent/97ed15dc-c3c7-4617-84ed-433c7228e8aa.sh
fingerprint: 家族A-0字节run_log+启动期SIGKILL+cmd_file残留
fingerprint_count: 2
upgrade_threshold: 3
decision: 不立项，观察 06-18/06-19
---

# 97ed15dc 每日信息汇总-20:30 SIGKILL 观察

## 事实链
- 06-17 20:30:28 定时触发 → 家族 A SIGKILL（log 0 字节 + cmd_file 143B 残留）
- 06-17 20:37 → 20:42:12 手动补跑 1 → ✅ 飞书日报已发
- 06-17 20:43 手动补跑 2 → ❌ 家族 A SIGKILL（同 fingerprint）

## 排除项
- ❌ mktemp 字面路径坑（8a）：wrapper 模板 `...97ed15dc-c3c7-4617-84ed-433c7228e8aa.XXXXXX`，X 在末尾无后缀，**合法**
- ❌ silent 误报：补跑 1 飞书卡片已发、compiled 25KB 已写入、last_status=ok
- ❌ wrapper 模板：标准变种 A，符合项目 invariant（pitfall 15）

## 候选根因
- R1 launchd/RunningBoard 机会性 SIGKILL
- R2 启动期瞬时资源压力

## 观察期
- 起算：2026-06-17 20:43
- 截止：2026-06-19 23:59
- 跟踪机制：cron-heal-watcher 每 6h 自动捕获；大象 06-20 复盘

## 触发条件（任一即升级立项派朱雀）
- 06-18 或 06-19 `97ed15dc` 出现家族 A SIGKILL（0 字节 run_log + cmd_file 残留）→ 第 3 次命中
- 累计达到 3 次后 → 大象立项 I-NNN-97ed15dc-sigkill-zhuque-plan，派朱雀出 R1/R2 治理方案

## 收口条件（满足任一即 status=closed）
- 06-18 20:30 跑成功（非 0 字节 log + 飞书已发）→ 观察继续至 06-19
- 06-19 20:30 跑成功 → status=closed
- 06-19 仍未跑成功 → 升级立项派朱雀

## 当前不变量
- 大象不修不 commit（仅观察、仅写草稿）
- cron-heal-watcher 自动巡检是主防线
- 升级不变量遵循 skill 8a/8b 阈值（≥3 次 / 一周）
