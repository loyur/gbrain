# 多空日志窗口 = runner / 系统级压力，非单 job bug

## 现象
同一时间窗口（通常 1–2 小时）内，**多个不同 cron job** 的 runner 日志出现 **0 字节空文件**，且 jobs.json 中部分 job 的 `last_status` 未被更新为 error——`last_run_at` 早于空日志文件的 mtime。

## 典型信号
- `logs/cron/no_agent/<job-id>_<timestamp>.log` 大小 = 0
- jobs.json `last_run_at` < 该空日志文件的 mtime（runner 没来得及把状态写回）
- **同窗口 ≥ 2 个不同 job** 出现 0 字节 log（关键，单 job 空日志可能是别的原因）
- 同期有些 job 正常完成（确认不是系统完全崩溃）

## 根因
macOS / runner 在窗口期出现资源压力（CPU 争抢、thermal throttling、IO 阻塞、launchd throttle），部分 wrapper 在 `echo "[…] starting …"`（脚本 line 19）之前就被 SIGTERM / 超时回收。**不是单 job 代码 bug，也不是 `fix(self-heal)` 失效**。

## 与其他失败模式区分

| 模式 | log 文件 | jobs.json | 处理 |
|---|---|---|---|
| 成功静默（fix 后 `silent on success`） | 有内容（含 forwarder tail） | `last_status=ok` | 正常 |
| 脚本失败（fix 未覆盖） | 有 stderr / stdout / 错误堆栈 | `last_status=error` + `last_error` | 按 error 处理 |
| **wrapper 早死（系统压力）** | **0 字节** | **未更新**（`last_run_at` 早于 log mtime） | **观察同窗口其他 job，不重复派工** |
| 浏览器超时 | 有 `BrowserType.launch_persistent_context: Timeout` | `last_status=error` | 按 huben 类 fix 链路处理 |
| gtimeout 14400s 超时 | 有 partial 进度 + `gtimeout SIGTERM` | `last_status=error` | 拆批 / 并行优化（高后果，先 BLOCKED） |

## dedup 检查扩展

派工前除 `git log`、`heal_state`、output 之外，再做：

```bash
ls -la /Users/loyuruan/.hermes/logs/cron/no_agent/<job-id>_*.log 2>/dev/null | tail -5
# 看最近 5 个 log 的大小
```

- 若最近 log 是 0 字节 + jobs.json `last_run_at` 早于该 log mtime → wrapper 早死模式
- 若同窗口 ≥ 2 个 job 同模式 → 系统级压力，**不派工**，brief 写"系统压力窗口"

## 实战示例（2026-06-16 22:00–23:00 CST）

观察到的 0 字节日志：
- `huben-forward-final_20260616_230035.log` (0B) — jobs.json `last_run_at=17:59:28`，早 5h
- `zsxq-notebooklm-md-ingest-2200_20260616_220028.log` (0B)
- `e42b313e-..._20260616_220729.log` (0B)
- `fusion-pending-drain_20260616_230035.log` (0B)

同窗口成功对照：
- `huben-forward-regular_20260616_210020.log` (17.4K) — `api_only=true, elapsed=831s, forwarded=25, errors=[]`
- `9a016110-..._20260616_212023.log` (38B) — Wiki 增量编译

处置：未升级 `c9515db7` 修复判断（fix 在 21:44 commit，23:00 静默是 wrapper 早死，不是 fix 失败）。brief mention 系统压力窗口，给主公作为环境观察信号，等下次完整窗口验证。

## 注意事项

- **不要因为单个 0 字节 log 就怀疑刚刚 commit 的 `fix(self-heal)` 失效**——会陷入无意义的 rollback 循环。
- 同窗口多 0 字节 + 部分 job 正常 = 系统级，**不派工**。
- 持续多窗口（如连续 2–3 个调度窗口都有此模式）→ 升级青龙排查 runner / launchd / thermal，不在本 skill 处理范围内。
