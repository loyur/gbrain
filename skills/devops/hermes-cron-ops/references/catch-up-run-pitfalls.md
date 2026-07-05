# 手动补跑 cron 的实战踩坑（2026-06-24 auto-evolution dispatcher 实战）

主公说"修复并补跑"→ 大象最容易踩的 5 个坑，附实战 trace。

## 坑 1：`hermes cron run` / `cronjob action='run'` 不立即触发补跑

**症状**：调用返回 `success`，但几分钟后 dispatcher 还没起来——`last_status` 仍 `error`，`next_run_at` 被推到下个 tick 时间。

**根因**：hermes scheduler 把 `run` 当成 "enqueue 给下个 tick" 处理。下个 tick 才会真执行脚本，间隔可达几分钟（实测 8min：08:20 enqueue → 08:20:39 tick 处理）。

**正确做法（立刻补跑）**：

不要走 scheduler。直接后台跑 dispatcher 脚本（脚本本身是 no_agent，前台 + `&` 完全可控）：

```bash
nohup bash /Users/loyuruan/.hermes/scripts/cron/no_agent/auto_evolution_dispatcher.sh \
    > /tmp/auto_evolution_catchup.log 2>&1 &
disown
```

- `nohup ... &` → wrapper shell 立即 fork dispatcher 后台跑 hermes baihu
- `disown` → wrapper 立即脱离会话（不被 SIGHUP 带走）
- stdout/stderr 重定向到 `/tmp/..._catchup.log`，**额外**保留（脚本内部有自己的 `BAIHU_LOG` / `RAW_LOG`）

**验证**：`ls -lat ~/.hermes/reports/agent_artifacts/<TODAY>/*.start` 看是否有新 `.start` 文件（脚本第 388-394 行写 marker）。

## 坑 2：`nohup &` wrapper 立即 exit → `process wait` 返回假完成

**症状**：用 `terminal(background=true, notify_on_complete=true)` 跑 wrapper shell，wrapper 3 秒后 exit → notify 立刻触发 → 你以为补跑完成，实际 baihu 还在跑。

**根因**：wrapper bash 脚本 `nohup ... &` 把 dispatcher 进程扔后台后立刻 exit（nohup wrapper 自己只 sleep 3 看 PID 就退）。

**正确做法**：别用 `process wait` 监控 wrapper。直接 ps 监控真正的子进程 PID：

```bash
# 启动后立刻拿到 dispatcher wrapper PID 和 baihu PID
sleep 8
ps -ef | grep 'hermes.*baihu|hermes --cli.*-z' | grep -v grep
```

跟踪 hermes baihu 子进程直到它自然 exit。`process wait session_id` 不适用于此场景（session_id 绑的是 wrapper）。

## 坑 3：TRACE_NUM 竞态（两个 dispatcher 同时跑 → 都写 trace_01.json）

**症状**：补跑触发后 dispatcher 启动，**几秒后**又冒出第二个 dispatcher，两个都拿到 `TRACE_NUM=01`（脚本第 151 行 preallocate 时 BRIEF_DIR 还没有 trace 文件）。

**根因**：
- 大象 `hermes cron run` enqueue 的副本在 scheduler 下个 tick 被处理（坑 1）
- 大象用 nohup 直接跑的副本在 8 秒后 baihu_spawned
- 两者时间窗口重叠，**两个** dispatcher 同时启动 baihu

**TRACE_NUM 冲突后果**：两个 baihu 都说"写 trace_01.json"（脚本 BRIEF_PROMPT 嵌入 TRACE_NUM=01）→ 后写覆盖前写。但 status.json / raw_log / wiki 是按 RUN_ID 命名（含 timestamp），所以这三个不冲突。

**正确做法**：

1. **先杀一个**。用 ps 看进程链：
   - 082117 (手动跑的)：dispatcher bash wrapper → dispatcher 脚本 → baihu hermes
   - 082129 (scheduler 触发的)：scheduler (PPID=3410 或 1) → dispatcher 脚本 → baihu hermes
2. **保留大象手动跑的**（语义上是"补跑"，scheduler 那个是 enqueue 误触发的副本）
3. **kill scheduler 那条链**：
   ```bash
   kill -TERM <scheduler_dispatcher_pid> <scheduler_baihu_pid>
   sleep 3
   kill -9 <scheduler_dispatcher_pid> <scheduler_baihu_pid>  # 兜底
   ```
4. **清理残留文件**（避免后续 grep 误判）：
   ```bash
   rm -f ~/.hermes/reports/agent_artifacts/<TODAY>/auto_evolution_<TS>_scheduler_run_id.start
   rm -f ~/.hermes/reports/agent_artifacts/<TODAY>/auto_evolution_<TS>_scheduler_run_id.status.json
   ```

## 坑 4：baihu 输出 "DONE: NO_CHANGE" 被脚本 grep 误判为 success

**症状**：status.json 显示 `outcome=success`、`baihu_exit=0`、commit=none，wiki 里 `target=` 字段是 `DONE: NO_CHANGE — auto-evolution 优化日 (...)`——但 git log 没有 commit。

**根因**：脚本 `parse_baihu_output` 第 335-340 行：
```bash
if echo "$BAIHU_OUTPUT" | grep -qE '(^|[^a-zA-Z0-9_])DONE_WITH_CONCERNS($|[^a-zA-Z0-9_])'; then
    OUTCOME="success"
elif echo "$BAIHU_OUTPUT" | grep -qE '(^|[^a-zA-Z0-9_])DONE($|[^a-zA-Z0-9_])'; then
    OUTCOME="success"   # ← "DONE: NO_CHANGE" 在这里匹配
```

DONE 比 NO_CHANGE 先匹配（elif 链）→ outcome=success。但实际上 baihu 选了 NO_CHANGE（没有 source 变更）。

**核验正确性的方法**：

```bash
# 1. 看 wiki target 字段是否含 "NO_CHANGE"
grep -i 'NO_CHANGE' ~/.hermes/skills/rainevo/memory/macwiki/ai/自动进化/<TODAY>.md
# 2. 看 git log 是否有 auto-evolution 相关 commit
cd ~/.hermes && git log --oneline --since='<TODAY> 00:00' | grep -iE 'auto-evolution|自动进化'
# 3. source_changes 字段应为 none / no_commit_reason: none
```

**结论是 NO_CHANGE，不是真"DONE 改了 source"**——汇报时要明确说出"NO_CHANGE，无 source 变更"避免主公误解。

## 坑 6：cron_guard mem_preflight 静默跳过补跑 → 0 字节日志 + 无任何通知

**症状**：`cronjob action='run'` 返回 success，jobs.json 出现 `fire_claim` 记录（scheduler 确认接手），但补跑日志文件是 0 字节，`last_run_at` 未更新，没有任何通知推送到飞书——既无成功、也无失败。

**根因**：no_agent wrapper 脚本入口调用 `cron_guard::mem_preflight` 检查内存压力。如果压力 ≥4（critical），该函数返回非零 exit code，脚本 `exit 0` 静默跳过，不执行实际任务。这是故意的防护行为（避免在内存压力下再 fork 进程触发 jetsam SIGKILL），但对 dispatcher 透明——`cronjob action='run'` 返回了 success，调度器也设了 fire_claim，但任务从未启动。

**诊断路径**（区分 cron_guard skip vs SIGKILL vs mktemp）：

```bash
# 1. 确认 fire_claim 存在（scheduler 接手了）
python3 -c "import json; d=json.load(open('cron/jobs.json')); j=d.get('jobs',{}).get('<job_id>'); print(j.get('fire_claim','none'))"
# fire_claim 不存在 → 坑 1（只 enqueue 了）

# 2. 查 cron_guard 日志（搜索对应时间段）
ls -lt ~/.hermes/logs/cron/cron_guard*.log 2>/dev/null | head -3

# 3. 查 /tmp 下 mktemp 残留
ls /tmp/hermes-cron-<job_id>.XXXXXX 2>/dev/null

# 4. 最终确认：直接手动补跑（绕过 cron_guard）
cd ~/.hermes && source .env && bash scripts/cron/no_agent/<job_script>.sh
```

**处理**：

1. 如果当前内存压力仍高：等 1-2 分钟后重试
2. 如果内存压力已恢复：直接手动补跑（不走 cronjob API，用上方的 `bash <script>.sh` 方式）
3. 如果 cron_guard 日志显示持续高压：考虑排查内存泄漏源（syspolicyd / Chrome / Codex 等）

**关键区别**（与家族 A SIGKILL 的区分）：

| 特征 | cron_guard 跳过 | SIGKILL（家族 A） | mktemp File exists |
|---|---|---|---|
| 日志大小 | 0 字节 | 0 字节 | 0 字节或小 |
| fire_claim | ✅ 存在 | ✅ 存在 | ✅ 存在 |
| cron_guard 日志 | 有 mem_preflight skip 记录 | 无（脚本已启动） | 无 |
| /tmp 残留 | 无 | 可能 | ✅ 有残留 .XXXXXX 文件 |
| 直接跑脚本 | 正常跑 | 可能也 SIGKILL | 正常跑（clean 后） |

**2026-07-05 实战**：每日信息汇总晚间补跑（job_id: `97ed15dc`），`cronjob action='run'` 触发 → fire_claim 记录 `21:16:20` → 日志 0 字节 → 用户无任何通知。大象以为补跑正在跑，实际 cron_guard 静默跳过了。用户问\"怎么没汇报\"时才被发现。

**防御**：补跑后必做两件事：
1. 查日志大小（`ls -la ~/.hermes/logs/cron/no_agent/<job_id>_*.log \| head -1`）→ >0 才继续
2. 查 `fire_claim` 确认 scheduler 拾取了 + 查产出文件确认真跑了
3. **直接向主公汇报补跑状态**——不要等 cron delivery。成功静默政策下，成功补跑不会自动推送

## 坑 5：jobs.json `last_status` 不更新（hermes scheduler 看不见手动补跑）

**症状**：补跑成功后 dispatcher 写 wiki DONE、status.json success——但 `cronjob action='list'` 仍显示 `last_status: error`、`last_run_at: 05:01`。

**根因**：jobs.json 的 last_* 字段由 hermes scheduler 在执行脚本后写入。手动后台跑脚本不走 scheduler → 这字段不会更新。

**处理建议**：
- **不要手改 jobs.json**！按 AGENTS.md 红线 + jobs.json 写入红线："禁止带 last_run_at / last_status / last_error / last_delivery_error / state 等字段"。改了会触发 review_gate fail 或污染 cron 健康巡检。
- **接受 last_status 落后**——下个自然窗口（明天 05:00）scheduler 自然会写新 last_status = ok。
- 如果主公想要 jobs.json 立刻反映补跑结果，派青龙 L1 走 hermes-self-rules-mutation 流程（涉及元规则变更，按 AGENTS.md 必须走），不要大象直接改。

## 实战 trace（2026-06-24 auto-evolution dispatcher）

| 时间 | 事件 |
|---|---|
| 05:00:58 | cron 触发，dispatcher 启动，27B pre-warm 启动 |
| 05:01:14 | prewarm_27b 3 次失败 → BLOCKED 退出 1，wiki 写 BLOCKED 记录 |
| 08:20:39 | 大象 `cronjob run` enqueue（错误路径） |
| 08:21:14 | 大象 `bash localmodel_start_llama.sh chat` 启动 27B，healthy |
| 08:21:17 | 大象 `nohup bash auto_evolution_dispatcher.sh` → 082117 wrapper 3s 后 exit |
| 08:21:29 | scheduler tick 处理 enqueue → 082129 dispatcher 启动，TRACE_NUM=01 |
| 08:21:19 / 08:21:29 | 两个 dispatcher 都到 baihu_spawned 阶段 |
| 08:22:xx | 大象识别竞态，kill 082129 整链（53468+53502）保留 082117（53442 orphan 但仍跑） |
| 08:22:xx | 清理 082129 .start + .status.json |
| 08:21:19 → 08:28:35 | 082117 baihu 跑 7 分钟，phase=final_success, outcome=success（脚本语义），commit=none（NO_CHANGE） |
| 08:28:35 | 082117 写 wiki 2026-06-24.md（覆盖旧 BLOCKED）+ trace_01.json + raw_log + index.md |

## 标准补跑模板（聚合以上 5 个坑）

```bash
# 1. 启动依赖服务（如果挂了；幂等，有健康检查就自动 return 0）
bash /Users/loyuruan/.hermes/scripts/localmodel_start_llama.sh chat

# 2. 后台跑 dispatcher（不走 scheduler，立刻执行）
cd /Users/loyuruan/.hermes
nohup bash scripts/cron/no_agent/auto_evolution_dispatcher.sh \
    > /tmp/auto_evolution_$(date +%Y-%m-%d)_catchup.log 2>&1 &
disown

# 3. 等 8 秒看是否产生竞态
sleep 8
ls -lat ~/.hermes/reports/agent_artifacts/$(date +%Y-%m-%d)/*.start

# 4. 如果出现 2 个 .start，按 TRACE_NUM 杀多余实例 + 清理残留
# （竞态识别: baihu PID PPID 链是 init/1 = 大象手动；scheduler PID PPID 链是 hermes daemon）
# 保留大象手动跑的，杀 scheduler 触发的 + 清理其 .start 和 .status.json

# 5. 监控 baihu 完成（直接 ps 看 hermes 进程消失）
while pgrep -f 'hermes.*baihu|hermes --cli.*-z' >/dev/null; do
    sleep 30
done

# 6. 核验（看 wiki / status.json / trace 文件）
TODAY=$(TZ=Asia/Shanghai date +%Y-%m-%d)
cat ~/.hermes/skills/rainevo/memory/macwiki/ai/自动进化/${TODAY}.md
ls ~/.hermes/reports/agent_artifacts/${TODAY}/trace_*.{json,log} 2>/dev/null
cd ~/.hermes && git log --oneline --since="${TODAY} 00:00" | grep -iE 'auto-evolution|自动进化'

# 7. 汇报（区分 DONE / NO_CHANGE，jobs.json last_status 故意不更新）
```