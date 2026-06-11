# 大象被 cron 唤醒且无具体任务 — 正常间隙诊断

> 2026-06-11 21:02 会话实录

## 场景

大象（main/default）被 Hermes cron tick 唤醒，但 prompt 仅包含通用 cron header（`[IMPORTANT: You are running as a scheduled cron job...]`），无具体 payload 指令。所有该时段 cron job 均已按各自 `agentId` 正确执行。

## 与路由异常的区别

| 维度 | 路由异常 | 正常间隙 |
|------|---------|---------|
| 触发条件 | 任务 `agentId` 非 main 但路由到大象 | 无任务在大象时间槽，或所有任务已正确路由到各自 agent |
| jobs.json 印证 | 找到 job id，agentId != main | 找到 job id，agentId 正确，有 `last_run_at` 且状态 ok |
| 历史输出 | 输出目录有之前错误路由的记录 | 输出目录正常，各 job 输出文件完整 |
| 处理 | 报告诊断 / 派工 / 标记 | [SILENT] |

## 诊断流程

### Step 1 — 获取当前时间

```bash
TZ='Asia/Shanghai' date '+%Y-%m-%d %H:%M:%S %A'
```

### Step 2 — 列出所有 cron 及最近运行状态

```bash
hermes cron list
```

关注：每个 job 的 `Next run`、`Last run`、`Last status`。

### Step 3 — 比对时间窗口

对当前时间 ±5 分钟内的 job：
- 检查 `last_status` 是否为 `ok`
- 检查 `last_run_at` 是否在本轮窗口
- **⚠️ 陷阱：`last_status: "ok"` 在 agentId 不匹配时不保证执行**。如果某个 job 的 `agentId` 不是 `main`/`default`，即使 `last_status` 为 `"ok"`，实际 payload 可能根本没执行（大象无法调用 exec，脚本未运行）。此时**必须额外验证产出物**：
  ```bash
  # 对 wiki 编译任务：检查计划文件和日志
  ls -la ~/.hermes/state/compile_plans/wiki-route-*-$(TZ=Asia/Shanghai date +%Y%m%d)-*.json 2>/dev/null
  ls -la ~/.hermes/logs/wiki_compile_router_cron.log 2>/dev/null
  
  # 对 shell 脚本任务：检查日志文件和 pid
  ls -lt ~/.hermes/logs/system_crontab/<job-name>.log 2>/dev/null
  
  # 通用方法：检查 cron 输出目录
  ls -lt ~/.hermes/cron/output/<job-id>/ 2>/dev/null
  ```
- 若以上产出物缺失 → **路由异常，即使 `last_status: "ok"`**

若全部正常，进入 Step 4。

### Step 4 — 检查输出目录 (可选)

```bash
ls -lt ~/.hermes/cron/output/ | head -10
```

若输出目录时间戳与 cron list 的 `last_run_at` 匹配且状态正常，则无异常。

### Step 5 — 决策

| 结论 | 动作 |
|------|------|
| 所有 job 已按计划执行，无异常 | [SILENT] |
| 某 job 状态非 ok / 未按时运行 | 产生诊断报告 |
| 某 job 路由异常 (agentId != main 但到达大象) | 按路由异常诊断流程处理 |

## 本会话验证

2026-06-11 21:02，比对结果：

| Job | 计划 | 实际运行 | 状态 |
|-----|------|---------|------|
| supremeformless-four-dimension-evening | 21:00 | 21:02:06 | ✅ ok |
| 每日信息汇总-20:30 | 20:30 | 20:32:34 | ✅ ok |
| 评分再平衡 | 20:30 | 20:47:47 | ✅ ok |

下一批 job 均在 21:20 之后，当前窗口无待执行任务 → [SILENT]。