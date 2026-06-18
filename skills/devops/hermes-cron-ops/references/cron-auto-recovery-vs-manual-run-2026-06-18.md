# Cron Auto-Recovery vs Manual Run 决策树（2026-06-18 12:19 实战）

> 12:19 macOS 整机重启后盘点 4 个任务时，**有的自动补跑了、有的没自动补跑、有的跑了但失败**——大象在 5 秒内必须分清，否则重复补跑浪费 token，或漏掉真漏跑。

## 三种模式（**5 秒决策必走**）

| 模式 | 指纹 | 大象动作 |
|---|---|---|
| **A. Auto-recovery 已发生** | `last_run_at` 在重启后被更新 + `last_status=ok` | **不**补跑，记入"已自愈" |
| **B. 漏跑但 scheduler 未补** | `last_run_at` 仍停在重启前时间 + 已过 schedule 触发点 | 手动 `cronjob action=run job_id` |
| **C. 跑了但失败** | `last_run_at` 在重启后被更新 + `last_status=error` | **先**读错误 .md 看根因再决定 |

## 5 秒决策法

```bash
# 1. 列出所有 cron job
cronjob(action='list')

# 2. 对每个 today 排班但 last_run 早于重启时间的 job 标记为 B 模式
# 重启时间点定位（不知道时用）：
uptime
ps -o pid,etime -p 1   # launchd etime = 系统启动时间

# 3. 对每个 last_run 在重启后但 status=error 的 job 标记为 C 模式
# 读最新 .md 看 exit code 和根因

# 4. 对每个 last_run 在重启后且 status=ok 的 job 标记为 A 模式（不动作）

# 5. 输出分诊清单给主公（A/B/C 各几项 + 各自原因 + 大象建议）
```

## 实战案例（2026-06-18 12:19-12:30 完整链路）

| 任务 ID | 计划时间 | last_run_at | last_status | 模式 | 大象动作 |
|---|---|---|---|---|---|
| `d2a1df47-...` 每日信息汇总 12:25 | 12:25 | **06-18 12:36:27** | ok | **A** | 不补跑（已自愈） |
| `68f17d30-...` 每日信息汇总 08:45 | 08:45 | **06-17 08:54:39** | ok | **B** | 手动 `cronjob run`（漏跑） |
| `8ab3eccd-...` 自动进化 dispatcher | 05:00 | 06-18 08:25:12 | error | **C** | 读 .md → write-only blocked → **不**补跑（持续故障） |
| `821e3498-...` Wiki 05:20 编译 | 05:20 | 06-18 07:58:06 | error | **C** | 读 .md → SIGKILL 家族 → 建议试补跑（syspolicyd 干净） |

**关键观察**：

- d2a1df47 和 68f17d30 都是玄武增量（同一 skill 同一 wrapper 模板），但**行为不同**：
  - d2a1df47 schedule=12:25 → 12:19 重启后系统有 6 min 启动时间 → 12:25 cron scheduler 触发时已就绪 → 12:36 跑完
  - 68f17d30 schedule=08:45 → 12:19 重启时已过去 3.5h → scheduler 不会回溯补跑 → 永远漏掉
- **结论**：scheduler **只补当前 schedule 窗口 + 短延迟**，**不**回溯补过去错过的窗口

## 何时 scheduler 会 auto-recover（**实测规律**）

| 场景 | 是否 auto-recover | 原因 |
|---|---|---|
| 重启时间 < schedule 触发点 + 启动够快 | ✅ 是 | scheduler 醒来后触发 schedule 窗口 |
| 重启时间 > schedule 触发点 + 已过窗口 | ❌ 否 | scheduler 不回溯 |
| 重启时间 < schedule 触发点 + 启动太慢（> 触发点 + 5 min） | ⚠️ 看情况 | 部分 scheduler 会带 grace 触发，部分不会 |
| 高频任务（`*/30` `*/5`） | ✅ 大概率是 | 下次窗口在 5-30 min 内会覆盖 |
| 每天 1 次的低频任务（`45 8 * * *`） | ❌ 几乎不会 | 错过就是错过 |

## 重启时间点定位法

```bash
# 方法 1: uptime（最简单，最常用）
uptime
# 输出: 12:30 up 11 mins, 2 users, load averages: 30.00 12.00 5.00
# ↑ 11 mins 前重启

# 方法 2: launchd 启动时间 = 系统启动时间
ps -o pid,etime -p 1
# ↑ etime 列 = 系统运行时间

# 方法 3: kernel 启动日志（最权威）
log show --predicate 'eventMessage CONTAINS "BOOT_TIME"' --last 24h --style compact 2>/dev/null | tail -3

# 方法 4: launchd.log 第一条记录
head -1 /var/log/com.apple.xpc.launchd/launchd.log

# 方法 5: DiagnosticReports 第一个 crash 时间（如果是 crash 重启）
ls -lat ~/Library/Logs/DiagnosticReports/ | tail -1
```

## 跟"我自己来查"工作流 pivot 配合（pitfall 25 同步）

主公说"我自己来查"或类似信号时，**立即停止**深挖根因，转为列清单/执行模式：

1. **立即停手**：不再 `log show` / `ps aux` / 查 kernel panic / 查 launchd 日志
2. **切换**：列漏跑清单 / 逐项补跑 / 给主公 A/B/C 选项
3. **不**回嘴"我建议再查一下 X"或"也许还应该看 Y"——主公意图明确，让出调查权
4. **不**再 commit 任何诊断性改动

## 跟"背景长任务并行查日志"配合（pitfall 25 同步）

`cronjob action=run` 启动长任务（5-15 min LLM compile）后，**不**傻等：

1. 启动后立即返回
2. **不**盲 `sleep 60` 轮询
3. **应该**立即并行做：
   - 查其他漏跑项的 error 日志（read_file 读最新 .md）
   - 评估是否值得补跑
   - 给主公分诊建议
4. 等到主公问"那个跑完没"或下一个汇报节点，再用 `ls -lat <output_dir> | head -3` 查产出文件

## 关键不变量

1. **scheduler auto-recover 只覆盖当前 schedule 窗口 + 短延迟**，**不**回溯补过去错过的窗口
2. **last_run_at 在重启后** = scheduler 跑过 = 不要再派自然触发窗口的任务
3. **last_run_at 停在重启前** = scheduler 漏跑 = 手动补跑
4. **手动 `cronjob action=run` 不更新 last_run_at**（pitfall 20 已记录）—— 核验补跑结果看产物文件，**不**看 jobs.json
5. **"我自己来查" = 立即停止诊断**，列出清单等主公下指令

## 反例信号（命中其一就是踩坑）

- scheduler 漏跑后，**不**检查 last_run_at 是否在重启后被更新就盲目 `cronjob action=run` → **可能重复补跑**（已 auto-recover 的也补一遍）
- 看到 `last_status=error` 立即派补跑 → **可能不值得**（持续故障重跑也 fail）
- 背景长任务跑时盲 `sleep 60` 轮询 → **浪费 token**
- 主公说"我自己来查"后继续 `log show` 找根因 → **错**（让出调查权）
- 用 jobs.json 的 last_run_at 判断手动 `cronjob run` 是否成功 → **错**（不会更新，看产物文件）

## 联动 pitfall

- **Pitfall 20**：手动 `cronjob run` 不更新 jobs.json 元数据
- **Pitfall 25**：auto-recovery vs manual run 决策 + 用户 pivot + 背景长任务并行查（本 reference 的源头 pitfall）
- **Pitfall 26**：重启根因可能由 syspolicyd 触发的强假设（auto-recover 需求场景的常见触发原因）
