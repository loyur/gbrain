# Cron Silent Failure Debug Pattern (2026-06-15)

> **触发场景**：`hermes cron` no_agent 脚本 静默 exit 1 — `run_log` 0 字节，append log 无对应时间戳条目，但 `cronjob.list` 的 `last_status` 可能已 = "ok"（自愈后）。

## 现象签名

| 证据 | 含义 |
|---|---|
| `~/.hermes/logs/cron/no_agent/<job>_<ts>.log` = 0 字节 | inner command 崩在写任何输出之前 |
| 追加日志（`>> logs/<cat>/<job>_cron.log`）无失败窗口条目 | python/zsh 都没启动起来 |
| `cronjob.list` `last_status` = "ok" | 自愈后最近一次跑成功，**不**等于"从未失败" |
| 同一 job 后续 08:01 / 08:15 都成功 | 瞬时环境问题，重跑无虞 |

## 大象只读排查（5 步 5 分钟）

```bash
# 1. 自愈判定（关键，决定要不要派工）
hermes cron list | grep -A1 <job_id>
# 看 last_status / last_run_at：已 ok + last_run_at 晚于失败时间 → 已自愈

# 2. 读 wrapper 看输出流向（distinguishes "inner never ran" vs "inner ran but no stdout"）
cat ~/.hermes/scripts/cron/no_agent/<wrapper>.sh
# 找 >"$run_log" / >> "$append_log" 模式 — 若 inner 输出全 >> 到 append，则 run_log 0 = inner 没跑

# 3. 读 append log 全文（不要只 tail）
cat ~/.hermes/logs/<cat>/<job>_cron.log
# 确认失败窗口前后无 Python traceback

# 4. macOS 系统日志查 cron/zsh 错误
log show --predicate '(process == "cron" OR eventMessage CONTAINS "zsh" OR eventMessage CONTAINS "hermes")' \
  --start "YYYY-MM-DD HH:MM:SS" --end "YYYY-MM-DD HH:MM:SS" --info --debug

# 5. /tmp 残留检查（mktemp 竞争）
ls -la /tmp/hermes-cron-<job>.* 2>/dev/null
```

## 派工 vs 大象自查 决策表

| 状态 | 动作 |
|---|---|
| `last_status=ok` 且 last_run_at 晚于失败时间 | **不派工**，只汇报"已自愈" |
| 失败持续 N 次（≥2 连续 cron 窗口都失败） | 派朱雀（根因 + patch 草案） |
| 大象只读排查能定位（mktemp 残留 / PATH 异常） | 大象自己 fix（不派工） |
| 怀疑 provider / 凭证 / wrapper 逻辑 bug | 派朱雀带 cron log + wrapper + macOS log show 输出 |

## 常见根因（按出现频率）

1. **Inner command 崩在第一行输出之前**（zsh 启动失败 / Python 解释器找不到 / mktemp 失败）
2. **Wrapper 把 stderr 分流到别处**（run_log 只看 stdout）—— 加 `2>&1` 到 wrapper 内部命令即可
3. **mktemp / TMPDIR 资源竞争**（并发 cron / /tmp 满）
4. **Cron PATH vs 交互 PATH 差异**（cron 默认 `/usr/bin:/bin` 缺 `/opt/homebrew/bin`、`/usr/local/bin`）—— 改 wrapper 用绝对路径
5. **macOS 资源压力瞬时**（Spotlight 重索引 / Time Machine 备份）—— 自愈，无须 fix

## 修法模式（patch 草案方向，不直接落）

```bash
# 1. 把 inner stderr 合并到 run_log（最常见改法）
# wrapper 第 N 行：cmd >"$run_log" 2>&1

# 2. 绝对路径化 inner 命令（防 PATH 漂移）
# /usr/bin/env python3 → /usr/bin/python3（先 which 取实际路径）

# 3. wrapper 头部加 set -x（仅调试时，事后还原）
# set -x  # 临时
# bash -x "$cmd_file"

# 4. cron schedule 错峰（如有并发证据）
# 06:30 移到 06:35 错开 cron-heal-watcher 06:20
```

## 与现有 Pitfall 的关系

- `Pitfall 8`（首次 dispatch 超时 = brief 太开放）— **不适用**，cron 失败是脚本问题不是 brief 问题
- `Pitfall 8a`（大象派工 600s timeout 后工作流）— **不适用**，那是 worker 失败的处理
- `Pitfall 12`（cron 修复派工默认 background terminal）— **适用**，决定派工载体时参考
- `Pitfall 35`（~/.hermes/ 不在任何 git 仓库）— **适用**，patch 改 wrapper 后**不**走 review_gate，仅 fresh verification

## 派工 Brief 模板（朱雀根因排查）

```markdown
## 任务
调查 cron `<job_id>` 在 `<YYYY-MM-DD HH:MM>` 静默失败的根因，给 patch 草案（不直接落库）。

## 已知事实（大象只读排查结果）
- run_log 0 字节: `<绝对路径>`
- append log 无失败窗口条目: `<grep/sed 验证结果>`
- 自愈状态: last_status=ok / last_run_at=<ts>（如已自愈）
- macOS log show 关键片段: `<3-5 行>`
- wrapper 文件: `<cat 输出 + 关键行号>`

## 边界
- 允许: log show / grep / 手动复现 ≤2 次 / 临时 set -x（事后还原）
- 禁止: 改业务脚本 / 改 cron schedule / 改 PATH（除非临时复现）

## 输出
中文两段式：
- 根因（具体环节 + 触发条件）
- patch 草案（diff 形式）
```

## 反模式

- ❌ 看到 `last_status=ok` 但延迟失败通知到达 → 立即重派（**已自愈**白浪费 token）
- ❌ 不读 wrapper 直接猜"是 Python 报错"（`0 字节 + 无 append` 通常**不**是 Python 错）
- ❌ 派青蛇跑根因（研究/根因 = 朱雀，2026-06-15 主公明确）
- ❌ wrapper 改完直接 `git add`（`~/.hermes/scripts/cron/` 不在任何 git 仓库）
- ❌ 手动 `git add -f` 强制入库（违反"gitignore 不 commit"主公 2026-06-14 明确）

## 配套引用

- `references/dispatch-carrier-decision.md` — 派工载体决策
- `references/dispatch-pitfalls-2026-06-14.md` — 派工 8 节陷阱
- `routing-dispatch-preflight` SKILL — 派工前 5 步预检
- `hermes-routing-brain` SKILL §Pitfall 12 — cron 修复派工默认 background terminal
