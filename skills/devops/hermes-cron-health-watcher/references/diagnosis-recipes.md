# Hermes Cron 健康巡检 — 诊断命令清单

## 1. 读 jobs.json 关键字段

```bash
# 扫所有错误状态
rg -B1 -A4 '"last_status":\s*"error"' /Users/loyuruan/.hermes/cron/jobs.json

# 扫所有非空投递错误
rg -B1 -A2 '"last_delivery_error":\s*"(?:[^"\\]|\\.)+"' /Users/loyuruan/.hermes/cron/jobs.json

# 列所有 enabled job 的 id/name/last_status
python3 -c "
import json
with open('/Users/loyuruan/.hermes/cron/jobs.json') as f:
    data = json.load(f)
for j in data['jobs']:
    if j.get('enabled'):
        s = j.get('last_status', '?')
        le = (j.get('last_error') or '')[:50]
        lde = (j.get('last_delivery_error') or '')[:50]
        flag = ' ⚠️' if s == 'error' or lde else ''
        print(f\"{j['id']:50s} | {s:10s} | {le[:30]:30s} | {lde[:30]:30s}{flag}\")
"
```

## 2. 派工前去重 — 必查三件套

对每个 `last_status=error` 命中：

```bash
# (a) 脚本 git log：是否在自愈轮已修 — 用 --all 看到其它分支 commit
git -C /Users/loyuruan/.hermes log --all --oneline -10 -- scripts/cron/no_agent/<job-id>.sh
# (a.bonus) wrapper 调用了共享脚本时，也要查共享脚本的 log（参见 §7）
git -C /Users/loyuruan/.hermes log --all --oneline -10 -- <shared-script-called-by-wrapper>

# (b) heal_state：是否 suspended / total_heals / last_heal_time
rg -A20 '"<job-id>":' /Users/loyuruan/.hermes/state/cron_heal_state.json

# (c) 最近 output：实际错误与 jobs.json 摘要是否一致
ls -t /Users/loyuruan/.hermes/cron/output/<job-id>/*.md | head -1 | xargs cat
```

判定（按优先级匹配 — 详见 SKILL.md "派工前去重检查"）：

1. 共享脚本已 commit 修了根因类 + `jobs.consecutive_failures=0` + 未到下次窗口 → **不派工**
2. wrapper 已 `fix(self-heal)` + 同上 → **不派工**
3. 单次失败 + 未到下次窗口 + 无高后果风险 → **不派工**，等下次窗口
4. 涉及 provider/凭证/高后果（无 commit 修过）→ 升级朱雀研究，不要盲修青龙

## 3. 已修未验证模式（典型场景）

```text
jobs.json.last_status = "error"          # 上次 run 失败时的快照
jobs.json.last_run_at = 2026-06-13       # 失败 run 的时间
git log <script>                          # 06-14 已 commit fix(self-heal)
state/cron_heal_state.jobs[id].total_heals = 1
state/cron_heal_state.jobs[id].suspended = false
next_run_at = 2026-06-20                 # 还没到下次窗口
```

→ 报告里写"脚本 fix 已 commit，等待 2026-06-20 14:00 调度窗口验证"，**不重复派工**。

## 4. 投递层错误分级

| 错误关键词 | 性质 | 处置 |
|---|---|---|
| `iLink sendmessage rate limited` | 微信 best-effort 限速 | 不派工 |
| `cooldown active for 30.0s` | 同上 | 不派工 |
| `Weixin send failed` 但没 rate limited | 可能是网络/通道问题 | 观察下轮，再现再派 |
| `feishu auth failed` / `token expired` | 通道配置问题 | 派工青龙查 credentials；青龙失败后朱雀出方案，再交青龙 |
| `delivery channel not configured` | 配置缺失 | 派工青龙查 channel setup；青龙失败后朱雀出方案，再交青龙 |

## 5. Worked Example（2026-06-15 12:00 巡检）

**输入**：
- `jobs.json` 有 1 个 `last_status=error`（tushare-ths-member-weekly）+ 1 个非空 `last_delivery_error`（crawl-04-post-market）

**执行去重**：
```bash
$ git -C /Users/loyuruan/.hermes log --oneline -5 -- scripts/cron/no_agent/tushare-ths-member-weekly.sh
1fc1c7b feat: lightpanda fetch backend + tushare encoding fix
8003225 fix(self-heal): normalize tushare-ths-member-weekly cron output encoding

$ rg -A6 '"tushare-ths-member-weekly":' /Users/loyuruan/.hermes/state/cron_heal_state.json
    "tushare-ths-member-weekly": {
      "consecutive_failures": 0,
      "heal_attempts": [],
      "last_heal_time": "2026-05-25T04:26:59Z",
      "last_success_time": "2026-06-11T07:07:51Z",
      "suspended": false,
      "total_heals": 1
    }
```

**判定**：
- tushare-ths-member-weekly：脚本已 fix + heal_state 显示自愈历史 + 失败是 06-13 旧快照 → **不派工**，写"等待 2026-06-20 14:00 验证"
- crawl-04-post-market：投递层 WeChat rate limit，best-effort 性质 → **不派工**

**输出**：[SILENT] 或简短 Markdown 异常表，**不派青龙**。

## 6. 常见坑

- **别只读 `jobs.json.last_status`** — 它是上一次 run 的快照。脚本修了之后这个字段不会自动更新，要等下次 run 跑过才会刷成 "ok"。
- **别用 `hermes cron runs`** — 这个子命令不存在。只能从 `output/<job-id>/*.md` 读 run 产物。
- **`last_delivery_error` 不等于任务失败** — 投递 best-effort 模式下，任务跑成功但消息没发出去，照样会写 `last_delivery_error`。
- **heal_state 有两个 section** — `crontab_jobs`（系统 crontab 跟踪）和 `jobs`（Hermes cron 跟踪），新派工的是 Hermes cron 走 `jobs` 字段。
- **未提交改动要看 `git status`** — 自愈轮期间青龙的 fix 还没 commit 之前，`cron/jobs.json` 可能被 delivery 写入留下 `M cron/jobs.json` 状态，这不算异常。

## 7. 多 error job 全扫描 + 根因类修复跨 job 判定

**陷阱 1：不要只盯最显眼的 error job**

一个 watcher 周期里通常有 **多个** `last_status=error` 的 job。一次只读 `jobs.json` 的 rg 命中第一行就开始排错，会漏掉其余 4 个。**入口动作**就是用 §1 的 python 脚本跑一次完整 status 统计（`Counter(last_status)`），把全部 error / never 列出来再做去重。

实际案例（2026-06-16 06:01 巡检）：单次扫描发现 5 个 error job（f3287833 + tushare-ths-member-weekly + huben-forward-final + d2a1df47 + 97ed15dc），全部 single failure、全部未到下次调度窗口 → 全部"等下次窗口"，不派工。

**陷阱 2：`git log` 不显示其它分支的 commit**

`git log --oneline -- <wrapper>` 默认只看当前分支可达的 commit。如果青龙在某次 cron 触发后用 `fix(self-heal): ...` commit 在另一个分支、或分支还没合回 main，下次 watcher 看不到。

**始终用 `git log --all --oneline`**。Worked example §5 的命令也应改为 `--all`。

**陷阱 3：根因类修复跨 wrapper 时，wrapper 路径搜不到**

示例：f3287833 wrapper 的 error 是 UTF-8 codec，但根因在 `skills/SupremeFormless/scripts/run_tushare_group.sh` line 187（bash 3.2 吞字节）。`git log --all --oneline -- scripts/cron/no_agent/f3287833-*.sh` 只显示 `c488281`（wrapper 静默化），看不到 `94d0737`（line 187 修复）。

**判定矩阵**：

| wrapper git log | 共享脚本 git log | 共享脚本改的是当前错误根因？ | 决策 |
|---|---|---|---|
| 有 fix(self-heal) | 任意 | 任意 | 不派工，等验证 |
| 无 | 有 fix(self-heal) / fix(tushare) 修了根因类 | 是 | **不派工** |
| 无 | 有 fix | 否（修了别的根因） | 不算已修，按真实错误判定 |
| 无 | 无 | — | 派青龙（单次失败 + 未到下次窗口 + 无高后果 → 等下次窗口；provider/凭证/高后果 → 朱雀） |

**陷阱 4：jobs.json 字段是快照，heal_state 是事件流**

| 字段 | 来源 | 语义 |
|---|---|---|
| `jobs.json.last_status` / `last_error` | runner 上次 run 写回 | **快照** — 修复后下次 run 才更新 |
| `cron_heal_state.json.jobs[id].last_success_time` | heal 状态机 | **事件流** — 反映 heal 视角的"最近一次成功" |
| `cron_heal_state.json.jobs[id].consecutive_failures` | heal 状态机 | 连续失败计数，可能滞后于真实 commit |

**判定技巧**：当 `jobs.json.last_status=error` 但 `heal_state.jobs[id].last_success_time` 是修复后的时间戳、且 `consecutive_failures=0`，说明 jobs.json 是修复前的快照、修复已 commit，等下次调度窗口验证即可。

**陷阱 5：未跑过 ≠ 异常**

`last_status=None` 且无 output 的 enabled job 如果 `next_run_at` 未到（如周六 07:00 一次性新 job），不算异常，**不派工**，下个周期再看。
