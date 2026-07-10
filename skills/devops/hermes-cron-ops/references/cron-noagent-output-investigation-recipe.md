# Cron no_agent 产出调查食谱 — 主公问"X 任务真的跑了吗？"

当主公看到 cron 输出显示 `silent (empty output)` 或 `Status: silent (empty output)` 并问"怎么没发帖/没跑？"，走以下三步调查链路。

## 场景

- 主公直接提问某个 cron job 今天是否真正产生了业务输出
- cron 状态显示 `ok` 但输出文件内容为空（仅含骨架信息）
- 主公怀疑爬虫/内容/发帖环节出错

## 三步调查链路

### 第 1 步：检查 cron job 状态

```bash
# 确认 job 是否跑过、何时跑的
cronjob(action='list')  # 看 last_run_at, last_status
```

- `last_status=ok` + 有 `last_run_at` = ✅ 调度器正常执行
- `last_status=error` = 🟠 调度器执行报错，走故障诊断
- `last_run_at` 在目标时间附近 = ✅ 调度器没跳过

### 第 2 步：检查 cron output 目录

```bash
ls -lt ~/.hermes/cron/output/<job_id>/
cat ~/.hermes/cron/output/<job_id>/<newest>.md
```

输出文件的模式：

| 输出内容 | 含义 |
|----------|------|
| `Status: silent (empty output)` | **脚本成功执行，但按「成功静默」政策无 stdout 输出**。no_agent 脚本 rc=0 时空 stdout。这是预期行为，**不是失败**。 |
| `Status: script failed` + exit code + error tail | 确实失败 |
| 有实质内容（爬虫产出等） | 正常 |

**关键认知**：`silent (empty output)` ≠ 空跑。它是「成功静默」政策的产物。脚本是否真正做了事，要到第 3 步确认。

### 第 3 步：查运行日志（真实证据所在）

no_agent 脚本会将自己的输出重定向到本地日志文件（不混到 stdout），需查两个层：

#### 层 A — wrapper 运行日志

```bash
# 找最新日志
ls -lt ~/.hermes/logs/cron/no_agent/<job_id>_*.log | head -3

# 读日志找关键指标
cat ~/.hermes/logs/cron/no_agent/<job_id>_<latest_stamp>.log
```

对于 huben-forward-regular 类脚本，日志结尾含 JSON summary，看关键字段：

- `queued` — 本轮待处理数量
- `forwarded` — 成功转发数量
- `api_posted` — API 直发数量
- `browser_fallback` — 浏览器兜底次数（0 = 全部 API 成功）
- `elapsed_seconds` — 耗时
- `errors[]` — 错误数组（空 = 全部成功）

#### 层 B — 脚本内部重定向日志

某些脚本（如 huben-forward-regular）将详细转发日志写到独立文件：

```bash
# 对 huben-forward 类：查转发器日志
tail -200 ~/.hermes/logs/system_crontab/huben-forward-regular.log
```

此日志含每条帖子的转发记录：`db_id`、`msg_id`、`group`、成功/失败/重试状态。

## 实战案例：虎贲发帖（2026-07-10）

### 初始信号

主公问："早上虎贲发帖任务没发吗？还是内容爬虫出错了"

### 调查过程

| 步骤 | 结果 | 判断 |
|------|------|------|
| cronjob list | `huben-forward-regular`: last_status=ok, last_run_at=08:56 | ✅ 调度正常 |
| output 目录 | 两条记录：07:15 和 08:56，均 **Status: silent (empty output)** | ⚠️ 需深查 |
| wrapper 日志 07:15 | `queued: 0, forwarded: 0, elapsed: 0s` | ✅ 空跑（无待发内容），正常 |
| wrapper 日志 08:56 | `queued: 20, forwarded: 20, api_posted: 20, elapsed: 270s` | ✅ 成功转发 20 条 |
| 转发器日志 | 20 条帖子逐一记录 `ZSXQ API 转发成功`，中间有若干瞬时重试后恢复 | ✅ 全部落地 |
| 转发器日志的 07:15 轮 | `total_posts_today: 430`，当日已发完 | ✅ 解释为何 07:15 空跑 |

### 结论

- **内容爬虫正常**（crawl 和 refine 都在正常产出）
- **发帖正常**（08:56 轮 20 条全部成功推送到虎贲群）
- 07:15 空跑是正常行为（当日待发内容已在上轮发完）
- `silent (empty output)` 是成功静默政策的预期输出，非故障

## 常见误判

| 主公看到 | 实际含义 | 正确响应 |
|----------|----------|----------|
| "silent (empty output)" | 脚本成功运行且无错误 | 查 wrapper 日志确认具体产出 |
| "Status: ok" | 调度器执行成功 | 不保证业务产出——查日志确认 |
| "怎么今天 XX 点后没新帖" | 待发内容耗尽 | 查当日 DB 待转发量 + crawl 产出 |
| "怎么只有 30 条？" | 当日内容总量 = 30 | 周末/盘后 crawl 轮次少 = 正常 |
