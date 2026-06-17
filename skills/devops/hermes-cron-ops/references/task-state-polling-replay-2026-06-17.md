# Task State Polling 补跑核验节奏（2026-06-17 实战）

> 大象手动 cron 运维的核验方法：**用 log 文件大小轮询判断任务状态**，不要盲 sleep-then-check-output。
> 触发场景：派完补跑后想确认任务到底跑了没有 / 还在跑 / 跑完了 / 被杀了。

## 核心问题

`cronjob(action='run')` 立即返回（fire-and-forget）。skill 之前只说"等一段时间后检查 output 目录"，但**没有定义等多久** + **没有给"任务还在跑"的诊断方法**。

实际后果（2026-06-17 20:30 每日信息汇总 补跑实战）：
1. 派补跑
2. sleep 30s → 检查 output 目录无新 .md → 误判为"没跑"
3. sleep 60s → 还是没有 → 误判为"真的没跑"
4. 派第 2 次补跑 → 撞家族 A SIGKILL → log 0 字节 + 残留 cmd_file
5. 实际第 1 次补跑**还在跑**（脚本 5min 量级），等 5 min 后才出 output

## 解决方案：log 大小轮询

```bash
JOB_ID=97ed15dc-c3c7-4617-84ed-433c7228e8aa  # 替换为目标 job_id

# 1. 看 log 文件大小（最新一条）
ls -lt ~/.hermes/logs/cron/no_agent/${JOB_ID}*.log | head -1

# 2. 看 output 目录最新一条
ls -lt ~/.hermes/cron/output/${JOB_ID}/ | head -1

# 3. 看残留 cmd_file（如果 wrapper 用 mktemp）
ls -la /var/folders/$(getconf DARWIN_USER_TEMP_DIR | xargs dirname | xargs basename)/*/T//hermes-cron-${JOB_ID}.* 2>/dev/null
# 或更简单：
ls -la ${TMPDIR:-/tmp}/hermes-cron-${JOB_ID}.* 2>/dev/null
```

## 决策表

| log 大小 | output 目录 | 残留 cmd_file | 判定 | 行动 |
|---|---|---|---|---|
| 0 字节 | 无新 .md | 有（heredoc 长度如 143 字节）| 家族 A SIGKILL（启动期被杀）| **不要立即重派**，先清残留 + 等 5-10 min 再判 |
| 0 字节 | 无新 .md | 无 | wrapper 还没启动 | sleep 5-10s 再轮询 |
| > 0 字节且持续增长 | 无新 .md | 有 | 任务在跑 | **等**，按任务耗时估算（每日信息汇总 5min，虎贲 30min+）|
| 大小稳定 + 新 .md | 有新 .md | 无（已清）| 任务完成 | 读 output 核验 status |
| 大小稳定 + 无新 .md | 无新 .md | 有 | 任务跑中段被 SIGKILL（家族 B）| 见 pitfall 8b |

## 任务耗时分类

| 类别 | 典型任务 | 派补跑后等多久 |
|---|---|---|
| 快速 | 爬虫、cron 状态写库、simple report | 30-60s |
| 中等 | `daily_info_daily_cron.py` 类（5min 量级）| 3-5 min |
| 长任务 | `huben-forward-regular`（3000s）、`huben-forward-final`（12600s）| 派工后等飞书推送，**不要等 output** |

## 长任务连派铁律

派完 1 次补跑后**至少等 10 min** 再考虑派第 2 次：

- **理由**：家族 A SIGKILL 会在短窗口内连发；连派同 job 等于在同一时间窗内启 2 个 SIGKILL 高发实例
- **第二次派前必做**：
  1. 清残留 cmd_file（防级联放大器 pitfall 8a R3）
  2. 用 `pgrep -f "python scripts/...py"` 确认前一个进程已死
  3. 检查 launcher 没有 stale pid lock
- **核验**：第二次跑成功后立即删第一次的残留

## 实战案例：2026-06-17 20:30 每日信息汇总 补跑

| 时刻 | 事件 | log 大小 | output 目录 | 判定 |
|---|---|---|---|---|
| 20:30:28 | 定时触发 | 0 字节 | 无 | 家族 A SIGKILL |
| 20:37 | 派第 1 次补跑 | （未知）| （未知）| 任务在跑 |
| 20:42:12 | 第 1 次补跑完成 | 1406 字节 | 新 .md | ✅ ok（但我没察觉，因为之前 sleep 30s+60s 时还没出）|
| 20:43 | 误派第 2 次补跑 | 0 字节 | 无 | 家族 A SIGKILL（被第一次跑占用资源？）|
| 20:43 | 清残留 cmd_file | — | — | 防级联 |

**教训**：第 1 次补跑 5min 后**才**出 output.md，但大象在 30s+60s 时就派了第 2 次。如果当时用 log 大小轮询（1406 字节已写入 = 在跑），就不会派第 2 次。

## 与 pitfall 12 silent 误报的协同

log 大小轮询 + pitfall 12 的"silent 不代表失败"流程结合用：

1. 派补跑
2. log 大小轮询判状态
3. 如果 wrapper 标 silent 但 **compiled/raw/产出文件实际写入** = 成功（pitfall 12）
4. 如果 wrapper 标 silent 且产出文件无 + 残留 cmd_file = 家族 A SIGKILL（本 reference）
5. 如果 wrapper 标 silent 且产出文件无 + 无残留 = wrapper 没启动，30s 后再查

## 不变量

- **不要盲 sleep**——用 log 大小判断状态
- **派 1 次后等 10 min 才考虑第 2 次**——防连发 SIGKILL
- **第二次派前必清残留**——防级联
- **任务耗时分类必查**——快速/中等/长任务等不同时间