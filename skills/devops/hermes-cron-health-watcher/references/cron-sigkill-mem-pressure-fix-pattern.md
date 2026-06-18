# 单 job rc=-9 SIGKILL = macOS jetsam 主动杀进程，可参照 huben 三点加固模板跨 job 移植

> 2026-06-18 06:00 巡检实战：`huben-forward-final` 已有 fix `306514ea`（三点加固），但同根因 SIGKILL 已蔓延到 `Wiki 增量路由编译窗口 05:20`（821e3498-...）和 `auto_evolution_dispatcher`（8ab3eccd-...）。本 reference 沉淀这个"单 job 命中但跨 job 共享根因"的派工模式。

## 现象（与多空日志窗口的差异）

**与 `cron-empty-log-system-pressure.md` 不同**：那个 reference 描述"同窗口 ≥ 2 个 job 都 0 字节 log + runner 早死"，根因是系统级压力，**不派工**。

本 reference 描述的是**单 job 命中**，特征：

1. `jobs.json` 中 `last_status="error"`，`last_error` 含 `Script exited with code -9` 或 `Script exited with code 1` 且 `output=(empty)`
2. `logs/cron/no_agent/<job-id>_<stamp>.log` 大小 = 0 字节
3. 但**同窗口其他 job 正常完成**（非系统级压力）
4. 业务子任务日志（如 `logs/wiki_compile_router_cron.log`、`logs/system_crontab/huben-forward-final.log`）里多个 sub-process `returncode=-9` 或 `pgrep` 路径被截断

→ 根因：**macOS jetsam 在 `kern.memorystatus_vm_pressure_level >= 4` 时主动 SIGKILL**，wrapper 在 `echo "starting"` flush 之前被杀，留下 0-byte run_log + rc=1（wrapper 路径）；sub-process 才是真凶，rc=-9。

## 共享根因 vs 隔离 bug

| 维度 | 单 job 命中（共享根因） | 多 job 命中（系统级） |
|---|---|---|
| 同窗口其他 job | 正常 | 0 字节 log 集中爆发 |
| 失败 job 数 | 1–2 个 | ≥ 3 个 |
| 业务子任务 rc | -9 / 137 集中 | -9 / timeout 混杂 |
| 处理 | 移植同类 fix | 不派工，等系统恢复 |
| 派工 | 是 | 否 |

## huben 三点加固（commit 306514ea 的 canonical 模板）

`fix(cron): huben-forward-final 3-point hardening (mem_pressure>=4 skip / SIGKILL diag / starting-line root-caused)`

```bash
# 1. preflight: 取 mem_pressure
_mem_lvl="$(sysctl -n kern.memorystatus_vm_pressure_level 2>/dev/null || echo 1)"

# 2. mem_pressure>=4: 跳过本次（jetsam 必杀，写日志+exit 0）
if [ "$_mem_lvl" -ge 4 ] 2>/dev/null; then
  echo "[$(date -Iseconds)] SKIP forward: mem_pressure=$_mem_lvl (critical) — deferring to next run" >> "$run_log"
  exit 0
fi

# 3. mem_pressure>=3: soft-degrade（限速或降 worker/limit）
if [ "$_mem_lvl" -ge 3 ] 2>/dev/null; then
  export FORWARD_ZSXQ_LIMIT=80  # 业务相关降级参数
fi

# 4. SIGKILL 诊断：rc=-9/137 时记录 mem_pressure + 业务日志 tail
if [ "$rc" -eq -9 ] || [ "$rc" -eq 137 ]; then
  _mem_lvl_now="$(sysctl -n kern.memorystatus_vm_pressure_level 2>/dev/null || echo 1)"
  echo "[$(date -Iseconds)] exit $rc (SIGKILL), diag: mem_pressure=$_mem_lvl_now, <业务日志> tail:" >> "$run_log"
  tail -5 <业务日志路径> 2>/dev/null | sed 's/^/  | /' >> "$run_log" || echo "  | (log not found)" >> "$run_log"
  echo "[$(date -Iseconds)] retrying once in 30s — forward is idempotent" >> "$run_log"
  sleep 30
  _run_forward_once   # 幂等重试
  rc=$?
fi
```

**关键点**：
- `_run_forward_once` 必须是**幂等函数**（forward 类有 `forwarded_to_huben` mark 兜底；compile 类有 `--resume <run_id>` 续跑）
- 0-byte log 不是 `>` 截断问题，**是 SIGKILL 在 write flush 前杀进程**——保留 `>`（fresh verification 验证过）
- early `echo "[...] starting" > "$run_log"` 写在 SIGKILL 之前可留痕，但本次 0-byte 表明连这步都没跑到

## 跨 job 移植（dedup 检查的新维度）

当 wrapper A 已落地 SIGKILL fix（如 `306514ea` 在 huben），wrapper B 出现同根因时：

1. **不要**为 B 写全新方案，**直接引用 A 的 fix 作为模板**
2. 在青龙 Brief 的"修复要求"段明文写：`参考 commit <A_fix_hash> 在 <A_wrapper_path> 的三点加固模式`
3. soft-degrade 参数按 B 业务调整（如 wiki_compile_router.py 的 `--workers/--max-jobs/--batch-size`，不要照搬 `FORWARD_ZSXQ_LIMIT=80`）
4. SIGKILL 诊断的"业务日志 tail"路径换 B 的实际路径

**判定何时触发跨 job 移植**：

```bash
# 1. wrapper B 的症状是 SIGKILL/rc=-9/137
rg 'last_error.*exited with code -9|last_error.*exited with code 137' /Users/loyuruan/.hermes/cron/jobs.json

# 2. 业务子任务日志有多个 returncode=-9
rg 'returncode":\s*-9' /Users/loyuruan/.hermes/logs/<业务日志>.log | wc -l
# ≥ 2 个 sub-process 命中 → 真凶是 SIGKILL

# 3. 同窗口其他 job 不空 → 非系统级
# (对比 cron-empty-log-system-pressure.md 模式)
```

→ 满足 1 + 2 + 3 即可走跨 job 移植路径。

## 实战示例（2026-06-18 06:00 巡检）

**派工目标**：`821e3498-85a2-40e3-b145-5a3b8e78c292` (Wiki 增量路由编译窗口 05:20)

**症状**：
- `2026-06-18_05-24-09.md`: `Script exited with code 1`, `output=(empty)`, `duration_seconds=213`
- `2026-06-17_05-23-54.md`: `Script exited with code -9`
- `logs/cron/no_agent/821e3498-...-20260618_052036.log`: 0 字节
- `logs/wiki_compile_router_cron.log`: 多 sub-process `returncode=-9` (parallel/high/medium tier)

**去重检查**：
```bash
$ git -C /Users/loyuruan/.hermes log --oneline -- scripts/cron/no_agent/821e3498-...sh
74f12de2 cron: 让 no_agent 脚本成功时静默
97c6f78d fix(cron): no_agent wrapper mktemp 模板根治
55b4f8ae fix(cron): wrapper success 路径 echo 状态
# 无 SIGKILL 治理类 fix → 满足派工条件

$ git -C /Users/loyuruan/.hermes log --oneline -- scripts/cron/no_agent/huben-forward-final.sh
306514ea fix(cron): huben-forward-final 3-point hardening (mem_pressure>=4 skip / SIGKILL diag / starting-line root-caused)
# huben 已有同根因 fix → 跨 job 移植模式触发
```

**Brief 关键节**（发给青龙的）：
```
## 修复方向（参考 commit 306514ea 模式）
1. preflight: sysctl kern.memorystatus_vm_pressure_level
   - >=4: SKIP + exit 0
   - >=3: soft-degrade，给 wiki_compile_router.py 传更小 --workers/--max-jobs/--batch-size
2. early echo 到 run_log: [$(date -Iseconds)] starting 821e3498 (timeout 7200s) mem_pressure=$_mem_lvl
3. SIGKILL 诊断：rc=-9/137 时记录 mem_pressure + tail 5 行 logs/wiki_compile_router_cron.log
4. 单次重试：与 huben 一致，最多重试 1 次（router 自身 idempotent / --resume 友好）

## 验收
- 干跑：KERN_MEMORYSTATUS_VM_PRESSURE_LEVEL_OVERRIDE=4 bash <wrapper>.sh
  期望：日志含 "SKIP" + exit 0
```

**结果**：`proc_f6f67f2907f4` 派工中（`notify_on_complete=true`），下个 6h watcher 周期会按回传结果复核。

## 注意事项

- **不要同时派多个同根因 job**——本次 `auto_evolution_dispatcher`（8ab3eccd-...）和 `Wiki 05:20` 共享 SIGKILL 根因，但 dispatcher 是 `hermes --profile qingshe` 子进程链路，问题模式略不同（涉及 qingshe LLM 调用），先派更典型的 Wiki 05:20 验证模板有效，dispatcher 等下轮 watcher 周期再决定是否同样移植
- **不要在 Brief 里复述 fix 完整代码**——只指路径和参数，节省青龙 LLM 上下文；青龙有自己的 read_file 工具查 git
- **不要因为 huben fix 落地就假设同根因的其它 job 也修好了**——fix 只覆盖 huben 一个 wrapper，每个 wrapper 都需要单独 fix
- **判别 cron `last_error` 里 `output=(empty)` 不等于 wrapper 早死**——wrapper 早死是 jobs.json 都没更新（last_run_at 早于 log mtime）；本模式是 jobs.json 写回了 error + log 0 字节，wrapper 自身是写完 error summary 后才被杀或被 runner 判为非零退出
