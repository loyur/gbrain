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