# Dispatcher SIGKILL — Marker-Only False Positive (2026-06-20)

## 摘要

2026-06-20 05:00:05 `auto_evolution_dispatcher.sh` 启动后被判定为 SIGKILL（**实际是 marker-only false positive**）。朱雀 L4 实证：launchd 无 hermes/qingshe/auto_evolution `exited due to SIGKILL`，Python PID 18035 在 05:00:12 启动 → 05:29:21 仍活。直接 SIGKILL 命中的是 `mdworker.shared`（由 mds[121] 杀 macOS Spotlight 索引），与 dispatcher 链路无关。

**家族分类**：其他 / marker-only false-positive + observability gap（不是家族 A/B/jettison 任何一个）

## 根因（朱雀实证 6 条）

1. **源码 line 354** `: > "$RUN_MARKER"` 设计上就是 open/truncate 0 字节文件；marker 本意是"run 已进入 run-scoped freshness marker 阶段"，**不是** SIGKILL 证据。
2. **launchd log 时间窗** `log show --predicate 'eventMessage CONTAINS "hermes-cron" OR eventMessage CONTAINS "auto_evolution"' --start "2026-06-20 04:55:00" --end "2026-06-20 05:15:00"` → **空**
3. **SIGKILL 全是 mdworker.shared**：
   ```
   2026-06-20 05:00:09.283 launchd ... com.apple.mdworker.shared... [17960]: exited due to SIGKILL | sent by mds[121]
   2026-06-20 05:01:42.316 launchd ... com.apple.mdworker.shared... [18095]: exited due to SIGKILL | sent by mds[121]
   ```
4. **Python PID 18035 反证 qingshe 启动失败**：
   ```
   2026-06-20 05:00:12.809 Python[18035] Retrieve User by ID
   ...
   2026-06-20 05:29:21.323 cfprefsd invalidated because client process pid 18035 exited
   ```
5. **postmortem pressure_level=1**（不是 OOM）
6. **commit 37c27606 prompt 让 qingshe source dispatcher**——bash source 无 main guard 是确定性递归隐患（**独立 code-level bug**）

## 修法（commit 31b3220c）

### 改动 1：消除 unsafe source 递归风险

修改 `auto_evolution_dispatcher.sh` BRIEF_PROMPT 段：
- 明确写：`Dispatcher has preallocated TRACE_NUM=${TRACE_NUM}; write trace_${TRACE_NUM}.json and sibling trace_${TRACE_NUM}.log.`
- 明确写：`Do NOT source auto_evolution_dispatcher.sh.`
- 删除 `source scripts/cron/no_agent/auto_evolution_dispatcher.sh && next_trace_number "$BRIEF_DIR"` 字样

### 改动 2：增加 runtime phase/status artifact

新增 `STATUS_FILE="${BRIEF_DIR}/${RUN_ID}.status.json"` + `write_status()` helper。

**9 个阶段写入**：
1. `marker_created`（marker 后）
2. `prewarm_start`
3. `prewarm_ok` / `prewarm_failed`
4. `qingshe_spawned`（fork 后）
5. `qingshe_wait_done`（wait 后）
6. `final_success` / `final_blocked` / `final_no_change`（print_status 前）

### Fallback gate 硬规则

禁止 marker-only 判 SIGKILL。必须满足以下任一才 fallback：

1. **cron output** 明确 `Script exited with code -9/137`；或
2. **launchd log** 有 hermes/qingshe/目标 PID `exited due to SIGKILL`；或
3. **status.json phase** 超过阈值无变化 + qpid 不存在 + trace/commit 无增长；或
4. 已超过 `QINGSHE_TIMEOUT + 60s` 仍无 final status

## 验证命令

```bash
cd /Users/loyuruan/.hermes
bash -n scripts/cron/no_agent/auto_evolution_dispatcher.sh  # exit 0
python3 - <<'PY'
from pathlib import Path
s = Path('scripts/cron/no_agent/auto_evolution_dispatcher.sh').read_text()
assert 'source scripts/cron/no_agent/auto_evolution_dispatcher.sh' not in s
assert 'trace_${TRACE_NUM}.json' in s or 'TRACE_NUM=${TRACE_NUM}' in s
for needle in ['STATUS_FILE=', 'write_status()', 'marker_created', 'qingshe_spawned', 'qingshe_wait_done']:
    assert needle in s, needle
print('PASS dispatcher static checks')
PY
```

## 实战落地

- **commit**：`31b3220c084612c8533a6870bbbf8bf572c417aa` (2026-06-20 09:13:24 +0800)
- **message**：`fix(dispatcher): avoid marker-only sigkill false positives`
- **files**：2 (auto_evolution_dispatcher.sh + dispatch-fallback-manual-delegate.md)
- **review_gate**：Tier=medium (opencode) PASSED + Crystallize done + Auto commit done
- **wiki record**：`~/.hermes/skills/rainevo/memory/MacClaw/ai/compiled/朱雀研究/2026-06-20-E3-dispatcher-sigkill.md` (15848 字节)

## 教训

1. **marker 设计上就是 0 字节**——`: > "$RUN_MARKER"` 不算 SIGKILL 证据
2. **launchd log 是 SIGKILL 唯一权威**——不能用 wrapper stdout / 业务日志推断
3. **Python PID 存活时间是反证**——qingshe 实际启动时间应≥网络活动开始时间
4. **fallback gate 必须含硬规则**——禁止 marker-only 触发 manual_single
5. **code-level 隐患要带修**——37c27606 引入的递归风险（prompt 让 qingshe source dispatcher）即使今天没爆，下次 qingshe 严格遵循 prompt 就会爆

## 与已有 Pitfall 对比

- Pitfall 8a (mktemp 字面路径陷阱) — **wrapper 早期退出** 路径
- Pitfall 8b (SIGKILL 分家族 A/B) — **SIGKILL 现象分类**
- Pitfall 18 (jettison vs bug 鉴别) — **根因排序**
- **本 reference (marker-only false positive 2026-06-20)** — **observability gap + fallback 误判**

4 个 pitfall 互补覆盖 SIGKILL 现象分类 → wrapper 早期退出 → jettison 根因 → observability gap 全周期。

## 后续验证

- **明天 05:00 自动跑**：dispatcher 启动后看 STATUS_FILE 9 阶段是否齐全（marker_created → final_*）
- **fallback gate 是否守住**：下次 daily_cron 真 SIGKILL 时 fallback 是否按硬规则触发（不再 marker-only）
- **递归隐患是否消除**：qingshe 跑 daily_cron 时不再 source dispatcher