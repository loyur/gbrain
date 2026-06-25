# Cron Ops 陷阱 32~33：流式超时与 cron tick（2026-06-25 从 SKILL.md 外迁）

> DeepSeek API 流式超时 Broken pipe 与 `hermes cron tick` 系统繁忙超时两个
> 较大陷阱，含分诊表与修法对比。

---

### 32. **DeepSeek API 流式超时 → Broken pipe（与 Pitfall 21 SDK aiohttp 死连接不同）**（2026-06-21 实战新增）—— 当 agent-driven cron job 报 `RuntimeError: [Errno 32] Broken pipe` 时，**两个根因必须分诊后再决定修法方向**：

| 维度 | Pitfall 21（aiohttp keep-alive 死连接） | **本 Pitfall 32（API 流式超时）** |
|---|---|---|
| **根因** | 客户端 aiohttp 连接池 keep-alive 死连接，复用时间歇 SIGPIPE | DeepSeek API 服务端流式响应中断 ≥180s (stream stale threshold) |
| **核心症状** | `stream stale for 180-240s — no chunks received. model=deepseek-v4-flash` | **同**（就是 stream stale）|
| **后续错误** | `[Errno 32] Broken pipe` | `[Errno 32] Broken pipe` |
| **LLM 后端健康** | curl quick chat 正常（死连接在客户端 SDK） | 重试时可能正常（API 间歇性超时） |
| **诊断** | `lsof -p <pid>` 看 client fd 不在 LLM endpoint | gateway.error.log 看 `Stream stale for Ns` 行 + `model=deepseek-v4-flash` |
| **修复** | 改 hermes SDK aiohttp 连接池参数 | **补跑用其他模型**（MiniMax-M3 / GLM 换 provider）或**等下次调度窗口**（间歇性，下一轮可能自愈） |

**诊断 3 步**（看到 Broken pipe + deepseek 模型时必跑，避免误套 Pitfall 21 修法）：

```bash
# 1. 看 gateway.error.log 找 stream stale 行（最权威）
grep -i "stream stale\|broken pipe" ~/.hermes/logs/gateway.error.log | tail -10
# 期望命中: "Stream stale for 180s — no chunks received. model=deepseek-v4-flash"

# 2. 看 LLM 后端是否可到达（如果 stream stale 是 API 端问题）
curl -sS -m 10 -X POST https://api.deepseek.com/v1/chat/completions \
  -H "Content-Type: application/json" \
  -d '{"model":"deepseek-chat","messages":[{"role":"user","content":"ping"}],"max_tokens":4}' \
  -w "\nHTTP=%{http_code} time=%{time_total}s" | tail -3

# 3. 如果 stream stale 且 API 可到达 → 是 DeepSeek API 间歇超时，不是本地问题
```

**根因机理**：
- DeepSeek API 流式生成的 chunk 间隔偶尔超过 Hermes 的 `stream_stale_threshold`（默认 180s / 240s）
- 超时后 gateway 关闭连接 → aiohttp 报 `[Errno 32] Broken pipe`
- 与 Pitfall 21（客户端 SDK 连接池死连接）是**同症状、不同根因**
- **区分关键是**：Pitfall 21 是客户端问题（`lsof` 看 fd 不在 LLM），Pitfall 32 是 API 服务端问题（stream stale gateway log 为证）

**修法**（按优先级）：
- **A 补跑用其他模型**（推荐）：`hermes chat -q "<prompt>"` 换个 provider（如 minimax / zai），绕过 deepseek-v4-flash 的间歇超时
- **B 等下次调度窗口**（可接受）：cron-heal-watcher 记录显示 DeepSeek broken pipe 间歇性出现，下一次 6h 窗口大概率自愈
- **C 不改**：单次偶发不用修；连续 3+ 次才需立项

**反例信号**（命中其一就是踩坑）：
- 看到 Broken pipe + deepseek 模型，直接套 Pitfall 21（aiohttp 死连接）修法 → 错！先去 gateway.error.log 看有没有 stream stale
- `cronjob run` 立即补跑 → 错！DeepSeek 间歇超时在短时间内可能再触发；换模型重试才是正解
- 派朱雀修 DeepSeek API 后端 → 错！这是 API 服务端间歇问题，不是本地配置

**实战案例**（2026-06-21 12:03）：
- cron-heal-watcher + rainees-provider-quick-check 同时 Broken pipe
- gateway.error.log: `Stream stale for 240s — no chunks received. model=deepseek-v4-flash` + `Stream stale for 180s — no chunks received. model=deepseek-v4-flash`
- 用 MiniMax-M3 (delegate_task) 直接跑 rainees-provider-quick-check → 21s 完成 ✅
- 证明：根因不是本地 infra，是 DeepSeek API 模型级间歇超时

**与已有 Pitfall 对比**：
- Pitfall 21 = "Broken pipe 误判 LLM 后端——客户端 SDK aiohttp 死连接"（**客户端 SDK 层**）
- **本 Pitfall 32 = "DeepSeek API 流式超时 → Broken pipe"**（**API 服务端超时层**）
- 两者同症状但不同根因，必须先分诊再修

### 33. **`hermes cron tick` 在系统繁忙时超时——`hermes chat -q` 是更可靠的直跑方式**（2026-06-21 实战新增）—— 当需要立即执行 cron job（不等调度窗口）时，`hermes cron tick` 在系统负载高时可能超时；`hermes cron run` 仅排程不立跑；最可靠的模式是 `delegate_task` 或 `hermes chat -q` 直接执行任务内容。

**3 种立即执行模式对比**：

| 模式 | 可靠性 | 是否走 scheduler | 适用 |
|---|---|---|---|
| `cronjob(action='run', job_id='<id>')` | ✅ 排程成功 | 排队等下一 tick | 快速脚本、no_agent 任务 |
| `hermes cron tick --accept-hooks` | ⚠️ 系统忙时超时 | 立即扫全部 due job | 多 job 批量触发 |
| `delegate_task(goal='...', context='...', toolsets=[...])` | ✅ 最可靠 | 不走 scheduler，直接 clone agent | agent-driven 任务、健康检查、短查询 |
| `hermes chat -q "<prompt>" --yolo` | ✅ 可靠 | 不走 scheduler | 单次任务、短 prompt、检查 |

**实战案例**（2026-06-21 12:03-12:12）：
- `hermes cron run 3676c1c8c9c3` → 成功排程但走 scheduler tick → 新 output 仍 Broken pipe（DeepSeek API 超时未恢复）
- `hermes cron tick --accept-hooks` → 超时 60s exit 124
- `delegate_task` 直接执行检查命令 → **21s 完成**（MiniMax-M3 无 DeepSeek 超时问题）

**不变量**：
- `hermes cron run` 只排程，不保证执行时机
- `hermes cron tick` 在高负载下可能超时
- 需要立即验证/补跑时，`delegate_task` 或 `hermes chat -q` 是更可靠的选择

    **坑**：dispatcher 启动后 wrapper 视角"成功"但 qingshe 实际未跑通，fallback 误把 0 字节 `.start` marker 当 SIGKILL 充分证据，每天走 fallback 浪费 30-40 min。同时存在独立的 code-level bug（commit 37c27606 prompt 让 qingshe `source dispatcher` 无 main guard → 递归隐患）。

    **症状对**（2026-06-20 05:00:05 实战）：
    - `last_status="ok"` + `last_run_at=05:29:06`（wrapper 视角成功）+ 0 字节 start marker + **无产物**（brief/raw_log/wiki 全没写）
    - launchd log 时间窗 `hermes-cron` / `auto_evolution` 过滤 → **空**（hermes/qingshe 实际无 SIGKILL）
    - SIGKILL 命中的是 `com.apple.mdworker.shared`，由 mds[121] 杀（macOS Spotlight 内部）
    - Python PID 18035 在 05:00:12 启动 → 05:29:21 仍活（**反证 qingshe 启动失败**）
    - `kern.memorystatus_vm_pressure_level=1`（不是 OOM）

    **家族分类**（新增）：**其他 / marker-only false-positive + observability gap**——不是家族 A（启动期 0 字节 kill）、不是家族 B（运行中段 `Killed: 9`）、不是 jettison（无 hermes/qingshe SIGKILL）。

    **根因**：
    - `: > "$RUN_MARKER"` 设计上就是 open/truncate 0 字节（marker 本意是"run 已进入 phase"，**不是** SIGKILL 证据）
    - dispatcher 没写 phase/status/qpid 心跳——只看 marker 无法区分 5 种状态：
      1. 刚启动，仍在 prewarm
      2. qingshe 已启动并仍在跑
      3. parent shell 已死但 qingshe orphan 仍在跑
      4. 真 SIGKILL
      5. qingshe 已产出 trace 但 dispatcher stdout 未收口
    - fallback playbook 没要求用 launchd SIGKILL / qpid / trace growth 三者之一作为硬证据

    **独立 code-level bug**：commit 37c27606 prompt 让 qingshe 执行 `source scripts/cron/no_agent/auto_evolution_dispatcher.sh && next_trace_number "$BRIEF_DIR"`——bash source 无 main guard 会执行全脚本 main path，是**确定性递归隐患**（今天日志没证明已触发，但下次 qingshe 严格执行 prompt 必爆）。

    **修法**（**已 commit `31b3220c`**）：
    1. dispatcher.sh BRIEF_PROMPT 改：
       - 删 `source dispatcher && next_trace_number` 字样
       - 明确写 `Dispatcher has preallocated TRACE_NUM=${TRACE_NUM}`
       - 明确写 `Do NOT source auto_evolution_dispatcher.sh`
    2. 新增 `STATUS_FILE="${BRIEF_DIR}/${RUN_ID}.status.json"` + `write_status()` helper（runtime artifact 不入 git）
    3. 9 个阶段写入：marker_created / prewarm_start / prewarm_ok / prewarm_failed / qingshe_spawned / qingshe_wait_done / final_success / final_blocked / final_no_change
    4. fallback gate 加硬规则——禁止 marker-only 判 SIGKILL，必须满足以下任一：
       - cron output 明确 `Script exited with code -9/137`
       - launchd log 有 hermes/qingshe/目标 PID `exited due to SIGKILL`
       - status.json phase 超阈值无变化 + qpid 不存在 + trace/commit 无增长
       - 超过 QINGSHE_TIMEOUT + 60s 仍无 final status

    **不修后果**：
    - daily_cron 每天 5:00 都可能 SIGKILL 误判 → fallback 路径浪费 30-40 min/天
    - qingshe 严格遵循 37c27606 prompt → 下次递归 dispatcher 链路
    - wrapper 视角"成功"但产物全无 → 大象反复误派 manual_single

    **诊断 5 步**（任何 dispatcher SIGKILL 必跑）：
    ```bash
    # 1. start marker 字节数（0 字节不充分）
    ls -la /Users/loyuruan/.hermes/reports/agent_artifacts/<date>/auto_evolution_<date>_*.start

    # 2. launchd hermes/qingshe 过滤
    log show --predicate 'eventMessage CONTAINS "hermes-cron" OR eventMessage CONTAINS "auto_evolution"' --start "<window>" --end "<window>" --style compact

    # 3. SIGKILL 全量（看是不是 mdworker 等无关进程）
    log show --predicate 'eventMessage CONTAINS "exited due to SIGKILL"' --start "<window>" --end "<window>" --style compact

    # 4. 反证：Python PID 存活时间
    log show --predicate 'process == "Python" AND eventMessage CONTAINS "Retrieve User"' --start "<window>" --end "<window>"

    # 5. postmortem pressure（辅助）
    sysctl kern.memorystatus_vm_pressure_level
    ```

    **实战案例**：2026-06-20 E3 朱雀研究完整时间线 + 修法 + 验证见 `skills/local-imports/auto-evolution/references/dispatcher-sigkill-marker-only-false-positive-2026-06-20.md`（15848 字节 wiki + commit `31b3220c`）。

    **与已有 Pitfall 对比**：
    - Pitfall 8a (mktemp 字面路径) — wrapper 早期退出
    - Pitfall 8b (SIGKILL 分家族 A/B) — SIGKILL 现象分类
    - Pitfall 18 (jettison vs bug 鉴别) — 根因排序
    - Pitfall 19 (wiki-compile-router 集群) — 集群 SIGKILL
    - Pitfall 27 (同业务类型 wrapper 治理扩散) — 业务扩散
    - **本 Pitfall 30 (marker-only false-positive 2026-06-20)** — **observability gap + fallback 误判 + prompt 递归隐患**

    6 个 pitfall 互补覆盖 SIGKILL 现象分类 → wrapper 早期退出 → jettison 根因 → 集群模式 → 业务扩散 → observability gap 全周期。

    **反例信号**（命中其一就是踩坑）：
    - 看到 0 字节 `.start` marker 直接判 dispatcher SIGKILL → **错**（marker 设计上 0 字节）
    - fallback 触发后只查 wrapper stdout / 业务日志 → **错**（权威指针是 launchd log + status.json）
    - 不验证 status.json 9 阶段是否齐全就改 dispatcher → **错**（必须先看现有 observability 状态）
    - prompt 含 `source <dispatcher>` 字样没察觉 → **下次递归隐患**
