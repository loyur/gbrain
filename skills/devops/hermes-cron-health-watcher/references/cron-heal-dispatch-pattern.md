# Cron Heal Watcher 派工 Pattern（terminal(background=true) 模式）

> 当 cron prompt 强制派青龙时使用的执行模板。覆盖运行时约束、命令结构、启动验证、报告用语。

## 何时用本模式

- cron prompt 明文写"首次修复派青龙(qinglong)执行"或类似
- 不能用 main session 的同步派工（会撞 watcher 自身 900s timeout）
- 不能用 Brief + 报告（prompt 已强制）

## 运行时硬约束（违反会被 runtime 拒）

1. **绝对禁用 shell 级 background wrapper**：
   - `nohup ... &`
   - `... > log 2>&1 &; disown`
   - `setsid ... &`

   Hermes runtime 会拒绝执行并报 `Foreground command uses shell-level background wrappers (nohup/disown/setsid). Use terminal(background=true)`。

2. **必须用 `terminal(background=true, notify_on_complete=true)`**：
   - `background=true` 让 Hermes 跟踪进程生命周期
   - `notify_on_complete=true` 让 watcher 收到退出通知（bounded task 必备）
   - 不用 `notify_on_complete` 就是 silent 模式，watcher 收不到完成信号

## 派工命令结构

```bash
hermes --profile qinglong --cli --yolo -z "<Brief text>"
```

Brief 必须用 `templates/qinglong-brief.md` 模板，包含：
- 问题对象（job id / schedule / 最近 output 路径）
- 证据（jobs.json 摘要、output md 内容、git log 输出）
- 任务边界（只修目标、保护无关未提交改动、不动 SQL/凭证/provider）
- 验收命令（fresh verification + review_gate）
- 提交要求（commit message `fix(self-heal): <job-id> ...`）
- 回传格式（DONE / DONE_WITH_CONCERNS / BLOCKED + 根因 + diff + 验证 + gate + commit hash）

## 启动验证（dispatch 后立即执行）

派工后必须验证子进程已启动，不能只看 exit code：

```bash
sleep 3
ps -p $PID -o pid,etime,command 2>&1 | head -3
ps aux | grep "hermes --profile qinglong" | grep -v grep | head -5
```

判定：
- 看到 `hermes --profile qinglong --cli --yolo -z ...` 在 ETIME 累加 → 派工成功
- PID 不在 / log 空 / 命令立即退出 → 派工失败，降级为落 Brief + 报告

## 报告用语

派工后报告必须用以下状态词（不要写"已修复"或"修复成功"）：

| 阶段 | 用语 |
|---|---|
| 派工完成，子进程在跑 | 已派青龙 / 等青龙回传 |
| 青龙回传 DONE 但未到下次调度窗口 | 已修复 / 等待下轮验证 |
| 青龙回传 DONE_WITH_CONCERNS | 已修复 / 存关切 / 待主公确认 |
| 青龙回传 BLOCKED | BLOCKED / 等主公裁决 |
| 青龙超时 / 无回传 | 升级朱雀研究 / 等朱雀方案 |
| 朱雀方案已出 | 等青龙按方案落地 |

**绝不能用**：
- "已修复"（在 fresh verification 跑过之前）
- "青龙在修"（避免误导，promote 用"已派青龙 / 等回传"）
- "正在执行"（"指业务任务"在 SOUL.md 红线列表）

## 实战（2026-06-18 00:08 巡检）

**候选异常（2 个）**：
1. `huben-forward-final` (rc=-9 SIGKILL，连续 4 次失败) — 高后果
2. `tushare-ths-member-weekly` (utf-8 byte 0xbc decode error) — 中后果

**去重检查**（全部不命中"已自愈轮"）：
```bash
$ git -C /Users/loyuruan/.hermes log --oneline -- cron/no_agent/huben-forward-final.sh
$ git -C /Users/loyuruan/.hermes log --oneline -- cron/no_agent/tushare-ths-member-weekly.sh
# 两个 wrapper 都无 fix(self-heal) commit → 派工

$ rg -A6 '"huben-forward-final":' /Users/loyuruan/.hermes/state/cron_heal_state.json
# 命中 jobs section: consecutive_failures=0, total_heals=0
# 但 jobs.json 显示 last_status=error，heal_state 已 stale（mtime 2026-06-15）
# → 以 jobs.json 为准
```

**派工命令**（两个 terminal(background=true) 并行）：

```bash
# huben-forward-final
hermes --profile qinglong --cli --yolo -z "[self-heal | huben-forward-final] ...
## 问题 / 证据 / 任务边界 / 修复要求 / 验收 / 提交 / 回传 ..."

# tushare-ths-member-weekly
hermes --profile qinglong --cli --yolo -z "[self-heal | tushare-ths-member-weekly] ...
## 问题 / 证据 / 任务边界 / 修复要求 / 验收 / 提交 / 回传 ..."
```

**首次失败的命令形式（被 runtime 拒）**：
```bash
# ❌ 错误：用 nohup 派工
nohup bash -c "hermes --profile qinglong --cli --yolo -z '...'" > /tmp/log 2>&1 &
# → "Foreground command uses shell-level background wrappers (nohup/disown/setsid). 
#    Use terminal(background=true)"
```

**正确形式**：
```bash
# ✅ 用 terminal(background=true) 而非 shell wrapper
# terminal(background=true, notify_on_complete=true) hermes --profile qinglong --cli --yolo -z "<Brief>"
```

**启动验证**：
```bash
$ ps -p 24866 -o pid,etime,command
  PID ELAPSED COMMAND
24866   00:18 /bin/bash -lic set +m; hermes --profile qinglong --cli --yolo -z "[self-heal | huben-forward-final] ..."

$ ps aux | grep "hermes --profile qinglong" | grep -v grep
# 24978 ... hermes --profile qinglong --cli --yolo -z [self-heal | huben-forward-final] ...
# 31826 ... hermes --profile qinglong --cli --yolo -z [self-heal | tushare-ths-member-weekly] ...
```

两个 hermes 子进程在跑，派工成功。

**报告状态词使用**：
- 异常表：用 `last_status=error` 列明事实
- 派工表：注明 `运行中（约 18s）`、`session_id` 和 `PID`
- 等待项：`等青龙回传 / 等 huben-forward-final 下次调度窗口 2026-06-18 23:00 验证修复后状态`
- 末尾总结：`未确认实际修复成功；状态记为"已派青龙 / 等待青龙回传 / 等待下轮验证"`

## Pitfall：派工后不要立刻 polling 等回传

watcher 自身有 900s timeout。青龙修复 + fresh verification + review_gate + commit 全流程可能需要 10-20 分钟。派工完成后 watcher 应该：

1. `sleep 3` 验证启动 → 写报告 → 退出
2. **不要** `process(action='wait')` 等青龙回传（撞 watcher timeout）
3. 青龙回传走独立 notify 通道（`notify_on_complete=true` 已设）
4. 下个 6h watcher 周期自然会复核（git log + jobs.json 二次确认）

## Pitfall：process(action='poll') 偶尔用到

如果下个 watcher 周期要查上次派工的回传结果，可对 session_id 用 `process(action='poll')`：
```bash
process(action='poll', session_id='proc_68ec4cc21bbd', timeout=5)
```
但只用于"轻量复核"，不要在 watcher 主体循环里轮询。