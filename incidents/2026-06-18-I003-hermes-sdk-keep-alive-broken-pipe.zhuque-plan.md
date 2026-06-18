---
incident_id: 2026-06-18-I003
title: "Hermes SDK httpx stale-conn Broken pipe + CLI one-shot 进程 hang 合并 incident — 朱雀方案"
created_at: 2026-06-18T08:35+08:00
created_by: 朱雀(zhuque)
status: plan_ready
severity: P1
related:
  - 2026-06-18-I002 (wiki-compile-router SIGKILL 批量修, 已落地 commit dc4604c6)
  - 2026-06-17-I001 (形态选股 SIGKILL, 已落地 commit 7e3d7857)
---

# I-003 朱雀方案 — httpx stale-conn Broken pipe + CLI one-shot hang

> 通道：方案（只研究不出手）。朱雀未改任何源码 / 未 commit / 未 kill 任何进程。

---

## ① 根因判定（含 H1-H5 逐条裁决）

### 一句话根因

**两层叠加故障**：Layer-1 = 27B `--sleep-idle-seconds 300` 睡眠后唤醒期 httpx 连接 Broken pipe（SDK 已有 keepalive+3 重试+transport recovery 仍未拦住）；Layer-2 = `hermes --cli -q` 一次性模式**无 force-exit 机制**（os._exit/SIGALRM deadman 仅 HERMES_KANBAN_TASK 激活），error 响应返回后 asyncio event loop cleanup 卡死 → 进程永久 hang。H5 zhuque 29091 **已退出 exit=130（SIGINT），非 hang，不同源**。

### 关键技术修正（brief 事实纠正）

| brief 原述 | 实测纠正 | 证据 |
|---|---|---|
| "aiohttp 连接池 keep-alive 死连接" | LLM client 用 **httpx（经 openai SDK）**，非 aiohttp。aiohttp 仅用于 WebSocket/gateway 平台层 | `__editable___hermes_agent_0_16_0_finder.py` MAPPING + `run_agent.py:3491 _build_keepalive_http_client` 用 `httpx.Client` |
| "hermes SDK 源码在 `venv/site-packages/hermes_cli/`" | **editable install**，真实源码在 `/Users/loyuruan/hermes-agent/`（独立 git 仓库 NousResearch/hermes-agent） | `.pth` finder + `git remote -v` = `github.com/NousResearch/hermes-agent.git` |
| "hermes SDK 改在 venv 里，不进入 git" | hermes-agent **是 git 仓库**，改源码会进入 git diff；venv 只是 `.pth` 指针 | `cd ~/hermes-agent && git log --oneline -3` 有 3 条 revert commit |
| "zhuque 29091 etime 6:51 跑 7h stuck" | **进程已退出 exit=130（SIGINT）**，log 50 字节（session_id + DONE exit=130），非 hang | `ps -p 29091` = not found；`/tmp/zhuque_I002_out.log` = 50B |
| "/tmp/zhuque_I002_out.log 0 字节空 log" | **50 字节**：`session_id: 20260618_081330_91973c` + `DONE exit=130` | `ls -la /tmp/zhuque_I002_out.log` = 50B |

### H1-H5 逐条裁决

#### H1（brief P=~60% → 实判 P=~50%，降级+修正）

**部分成立，但技术描述需修正**。

- **Broken pipe 路径确认**：`qingshe_raw.log` = `API call failed after 3 retries: [Errno 32] Broken pipe`（56 字节，实测）。这是 `agent/conversation_loop.py:3366` 的终态返回文本（`_final_response = f"API call failed after {max_retries} retries: {_final_summary}"`）。
- **SDK 已有的防护**（不是裸奔）：
  1. TCP keepalive 注入：`_build_keepalive_http_client` 设 `SO_KEEPALIVE=1 / TCP_KEEPIDLE=30 / TCP_KEEPINTVL=10 / TCP_KEEPCNT=3`（`run_agent.py:3496-3500`，comment 引用 issue #10324 "dead peer → agent hangs until manually killed"）
  2. 3 次重试 + 指数退避（`conversation_loop.py` retry_count 循环）
  3. transport recovery：`_try_recover_primary_transport`（`agent_runtime_helpers.py:798-876`）—— 3 次重试用尽后 close 旧 client（清 stale pool）+ rebuild + 再试 1 次
  4. "broken pipe" 字符串匹配（`chat_completion_helpers.py:2295,2391`）——但仅在 **streaming SSE partial-tool 路径**，不在 non-streaming 路径
- **为什么仍失败**（关键缺口）：
  - `_TRANSIENT_TRANSPORT_ERRORS`（`agent_runtime_helpers.py:1064-1068`）= `{ReadTimeout, ConnectTimeout, PoolTimeout, ConnectError, RemoteProtocolError, APIConnectionError, APITimeoutError}`。**不含 `WriteError` / `BrokenPipeError`**。如果 Broken pipe 被包装为 `httpx.WriteError`（而非 `APIConnectionError`），则 transport recovery **不触发** → 3 次重试用尽直接返回 error，没有 client rebuild 机会。
  - 但若被 openai SDK 包装为 `APIConnectionError`（更可能），则 recovery **会触发**，rebuild 后仍失败 → 说明 27B 端在那个时刻确实不可达（sleep 唤醒期）
- **结论**：Broken pipe 本身被 SDK 重试机制覆盖了（3 次 + 可能的 recovery），但仍失败 → **根因偏向 27B 端瞬时不可达（H1b sleep-idle），而非 SDK 连接池配置缺陷**。SDK 连接池配置本身是合理的。

#### H1b（新增，P=~25%）：27B `--sleep-idle-seconds 300` 睡眠-唤醒期不可达

- **确认**：`ps -o command -p 12840` 含 `--sleep-idle-seconds 300`
- **时间线吻合**：05:00 cron 触发时，27B 上次请求在 04:xx（health check 类），距 05:00 可能 >5min → 27B 已进入 sleep。05:00 qingshe 连接时 server 正在唤醒（重载模型/KV cache），连接被 RST → Broken pipe。
- **08:09 补跑同理**：05:00-08:09 共 3h+ 空闲（`llama-27b.log` 期间 0 聊天请求），27B 必然在 sleep。08:09 唤醒期连接不稳定。
- **但**：08:24 大象 quick check 时 27B 已健康（HTTP 200 / chat 正常）→ 说明唤醒后稳定。问题窗口在**唤醒瞬间**。

#### H2（brief P=~25% → 实判 P=~15%，证据弱化）

- **5:00 runningboardd 无 hermes 被 kill 记录**：`log show --predicate 'process == "runningboardd" AND (... "hermes" ... "killed" ...)'` 5:00 窗口只返回通用 RBAssertionManager 状态快照，无 hermes/qingshe kill 事件。
- **jetsam 无 Python 记录**：5:00 窗口 jetsam 事件全是 `metadata.mds.index`（Spotlight），非 hermes。
- **但**：family A SIGKILL（0 字节 + 启动期）fingerprint 仍匹配（`auto_evolution_2026-06-18.log` 0 字节 mtime 05:00）。launchd 机会性 SIGKILL 可能不在 runningboardd 过滤日志里（pitfall 8b 已知：log show 范围可能漏）。
- **dispatcher 已有 A1 retry**（I-001 fix, line 113-122）：exit -9 时 sleep 30 + 重试 1 次。5:00 两次都可能被杀。

#### H3（brief P=~10% → 实判 P=~0%，排除）

- `wiki_cron_heal_watcher.log`（285 行）**无 2026-06-18 auto_evolution / 8ab3eccd 相关条目**。
- `cron_heal_watcher.py` 是 wiki cron 专用 heal，不管 auto_evolution。
- **排除**：cron-heal-watcher 未自动补跑 auto_evolution。

#### H4（brief P=~5% → 实判 P=~5%，维持）

- dispatcher 用 `$()` 捕获 stdout（`QINGSHE_OUTPUT=$(... 2>>"$QINGSHE_LOG")`），命令替换会阻塞直到子进程 stdout EOF。
- raw_log 有内容（56 字节）说明 stdout 确实输出了 → stdout buffer 未阻塞。
- 但 qingshe 进程 hang（stdout 已 EOF 但进程未退）→ **不是 stdout buffer 问题，是进程生命周期问题**。
- H4 维持低概率，与 H1 Layer-2（hang）合并。

#### H5（brief P=待定 → 实判 **已退出，不同源**）

- `ps -p 29091` = PID not found（进程已消失）。
- `/tmp/zhuque_I002_out.log` = 50 字节：`session_id: 20260618_081330_91973c` + `DONE exit=130`。
- **exit=130 = 128 + SIGINT(2)**：进程被 SIGINT 终止（Ctrl+C 或 kill -2），非 asyncio hang。
- session_id 时间戳 = 08:13:30（非 brief 说的"跑了 7h"——从 08:13 到观测时刻最多 ~16min，etime "6:51" 疑为 mm:ss 格式误读或不同观测点）。
- **裁决：zhuque 29091 已退出，不需要 kill。与 qingshe hang 不同源（qingshe 是 asyncio cleanup hang，zhuque 是 SIGINT 退出）。**

### 根因排序汇总

| 假设 | 概率 | 裁决 | 关键证据 |
|---|---|---|---|
| **H1 Layer-2（hang）** | **~50%** | **成立（关键新发现）** | `os._exit`+SIGALRM 仅 HERMES_KANBAN_TASK；`--cli -q` 无 force-exit；qingshe 91 fd 0 socket-to-27B hung in cleanup |
| **H1b（27B sleep-idle）** | **~25%** | **成立（促成因子）** | `--sleep-idle-seconds 300`；05:00-08:09 共 3h 空闲；唤醒期连接不稳定 |
| **H2（launchd SIGKILL）** | ~15% | 弱成立 | family A fingerprint；runningboardd 无直接证据但 log show 可能漏 |
| H1 Layer-1（Broken pipe 本身） | ~5% | 被 SDK 重试覆盖 | SDK 已有 keepalive+3 retry+transport recovery；仍失败说明 27B 瞬时不可达 |
| H4（stdout buffer） | ~5% | 合并入 H1 Layer-2 | 非 stdout 问题，是进程生命周期问题 |
| H3（cron-heal 叠跑） | ~0% | **排除** | heal watcher 日志无 auto_evolution 条目 |
| H5（zhuque 同源） | — | **排除** | exit=130 SIGINT，进程已退出 |

### 治理方案覆盖性论证

即使根因"未 100% 确定"，A/B/C 三方案对**所有候选根因**的覆盖性：

| 候选根因 | 方案 A 覆盖 | 方案 B 覆盖 | 方案 C 覆盖 |
|---|---|---|---|
| H1 Layer-2 hang | ✓ timeout+kill 兜底 | ✓ | ✓ + SDK force-exit 根治 |
| H1b 27B sleep-idle | ✓ pre-warm 唤醒 | ✓ + 去 sleep 根治 | ✓ |
| H1 Layer-1 Broken pipe | ✓ pre-warm+retry 缓解 | ✓ | ✓ + SDK error type 扩展 |
| H2 launchd SIGKILL | ✗（已有 A1 retry，A 不动） | ✗ | ✓ dispatcher A1 已有 |
| H4 stdout buffer | ✗（非本因） | ✗ | ✗ |

**关键结论：方案 C 是唯一全覆盖方案。但方案 A 已覆盖 H1 Layer-2（hang）+ H1b（sleep-idle）这两个最关键根因。**

---

## ② A/B/C 方案（详细，含 commit 段硬约束 + 未覆盖场景）

### 共识前提

- **两个独立 git 仓库**：
  - `~/.hermes/`（业务/cron/skills/incidents）— 简称 **HERMES_REPO**
  - `~/hermes-agent/`（Hermes SDK 框架源码，NousResearch/hermes-agent）— 简称 **SDK_REPO**
- **dispatcher wrapper 路径**：`~/.hermes/scripts/cron/no_agent/auto_evolution_dispatcher.sh`（HERMES_REPO）
- **SDK 关键文件**（SDK_REPO）：
  - `cli.py`（CLI 入口 + exit 路径，13974 行）
  - `agent/conversation_loop.py`（retry 逻辑，4421 行）
  - `agent/agent_runtime_helpers.py`（`_try_recover_primary_transport` + `_TRANSIENT_TRANSPORT_ERRORS`，2595 行）
  - `run_agent.py`（`_build_keepalive_http_client` + client 构造，5461 行）

---

### 方案 A（推荐：dispatcher wrapper 级，3 段改动，~40 行 diff）

**原则**：不碰 SDK，只改 dispatcher wrapper。最小 blast radius，1 个 commit。

#### A-1：27B pre-warm（唤醒 sleep-idle server）

在 dispatcher 的 `# --- Launch qingshe ---` 段（line 97）之前插入：

```bash
# --- Pre-warm 27B (wake from --sleep-idle-seconds 300) ---
# 27B sleep 后首次连接不稳（Broken pipe #I-003），先 curl 唤醒
prewarm_27b() {
    local max_tries=3
    for i in $(seq 1 $max_tries); do
        if curl -sf --max-time 10 http://127.0.0.1:18085/health >/dev/null 2>&1; then
            # 健康后发一个 trivial chat 确认 slot 就绪
            curl -sf --max-time 30 http://127.0.0.1:18085/v1/chat/completions \
                -H "Content-Type: application/json" \
                -d '{"model":"qwen27b","messages":[{"role":"user","content":"ping"}],"max_tokens":1}' \
                >/dev/null 2>&1
            log "27B pre-warmed (try $i/$max_tries)"
            return 0
        fi
        sleep 5
    done
    log "WARN: 27B pre-warm failed after $max_tries tries, proceeding anyway"
    return 1
}
prewarm_27b
```

#### A-2：Broken pipe 检测 + 重试（A1-style，max 1 次）

在现有 A1 SIGKILL retry 段（line 113-122）之后追加：

```bash
# A1-Broken pipe retry（I-003）：检测 "Broken pipe" → pre-warm + 重试 1 次
if echo "$QINGSHE_OUTPUT" | grep -qiE 'Broken pipe|Errno 32'; then
    echo "[$(date '+%H:%M:%S')] [RETRY] Broken pipe detected, pre-warming 27B + retrying once" >> "$QINGSHE_LOG"
    prewarm_27b
    sleep 5
    QINGSHE_OUTPUT=$(HERMES_PROFILE=qingshe hermes --cli --yolo \
        -z "$BRIEF_PROMPT" \
        2>>"$QINGSHE_LOG")
    QINGSHE_EXIT=$?
fi
```

**不变量**：与 A1 SIGKILL retry 并列，但各自独立——SIGKILL retry 和 Broken pipe retry **总共最多各 1 次**，不嵌套，不 while 循环。

#### A-3：进程 timeout + kill 兜底（防 hang）

将 qingshe 调用改为 background + timeout 模式：

```bash
# A3 hang 兜底（I-003）：hermes --cli -q 无 force-exit，hang 后 timeout kill
QINGSHE_TIMEOUT="${QINGSHE_TIMEOUT:-600}"  # 10min，auto-evolution 正常 3-5min
run_qingshe_with_timeout() {
    local prompt="$1"
    local tmp_out="/tmp/qingshe_out_$$"
    HERMES_PROFILE=qingshe hermes --cli --yolo -z "$prompt" >"$tmp_out" 2>>"$QINGSHE_LOG" &
    local qpid=$!
    local elapsed=0
    while kill -0 "$qpid" 2>/dev/null; do
        if [ "$elapsed" -ge "$QINGSHE_TIMEOUT" ]; then
            echo "[$(date '+%H:%M:%S')] [TIMEOUT] qingshe PID $qpid exceeded ${QINGSHE_TIMEOUT}s, SIGTERM" >> "$QINGSHE_LOG"
            kill -TERM "$qpid" 2>/dev/null; sleep 5
            kill -9 "$qpid" 2>/dev/null  # SIGTERM 后 5s 仍不退 → SIGKILL
            break
        fi
        sleep 10
        elapsed=$((elapsed + 10))
    done
    wait "$qpid" 2>/dev/null
    local rc=$?
    cat "$tmp_out" 2>/dev/null; rm -f "$tmp_out"
    return $rc
}
```

**注意**：A-3 会改变 `$()` 的 stdout 捕获方式（改用临时文件 + cat）。青龙落地时需验证 stdout 完整性。

#### 方案 A 汇总

| 项 | 内容 |
|---|---|
| **改动文件** | `~/.hermes/scripts/cron/no_agent/auto_evolution_dispatcher.sh`（1 个文件） |
| **diff 行数** | ~40-50 行（3 段插入） |
| **commit 仓库** | HERMES_REPO（`~/.hermes/`） |
| **commit 数** | **1 个** |
| **commit message** | `fix(cron): auto_evolution dispatcher 27B pre-warm + Broken pipe retry + hang timeout (I-003)` |
| **验证命令** | `bash -n auto_evolution_dispatcher.sh` + 手动 `bash auto_evolution_dispatcher.sh` dry-run + 6/19 05:00 cron 自然触发 |
| **风险** | 低——只改 wrapper，不改 SDK/业务脚本；timeout kill 是兜底不影响正常流程 |
| **回滚** | `git revert <hash>`（1 个 commit 还原） |
| **未覆盖场景** | ① H2 launchd SIGKILL（已有 A1 retry，A 不增强）；② SDK 内部其他 hang 路径（非 Broken pipe 触发的 asyncio cleanup hang，如 OOM 后 GC hang）；③ 非 dispatcher 入口的 hang（gateway / kanban worker / 手动 hermes chat）；④ 27B 硬件故障（pre-warm 3 次失败后仍继续跑，可能再 Broken pipe） |

---

### 方案 B（A + 27B 配置：去 sleep-idle，~45 行 diff）

**在方案 A 基础上**，额外修改 27B llama-server 启动参数。

#### B-1：去除/延长 `--sleep-idle-seconds`

当前：`--sleep-idle-seconds 300`（5min idle 后睡眠）

选项（青龙二选一，朱雀建议 **B-1a**）：

- **B-1a（推荐）**：改为 `--sleep-idle-seconds 0`（永不睡眠）或删除该 flag。代价：27B 常驻显存（~15GB Q4_K_M），但本机 24h 跑 hermes，显存本就常驻。
- **B-1b（保守）**：改为 `--sleep-idle-seconds 3600`（1h idle 后睡眠）。覆盖 cron 间隔（最密 30min），大幅降低睡眠概率。
- **B-1c（替代）**：不改 27B，加一个 keepalive ping cron（每 4min curl health），等效于永不睡眠但更 explicit。

#### B-2：27B 重启

改参数后需重启 llama-server（PID 12840）。这**不在青龙 brief 范围内**（brief 禁止改 27B），需主公单独授权。

#### 方案 B 汇总

| 项 | 内容 |
|---|---|
| **改动文件** | `auto_evolution_dispatcher.sh`（方案 A 全部）+ 27B 启动脚本/launchd plist |
| **diff 行数** | ~45-50 行（A 的 40 行 + 27B 参数 1 行） |
| **commit 仓库** | HERMES_REPO（dispatcher）+ 27B 启动配置（可能不在 git，是 launchd plist 或 shell 脚本） |
| **commit 数** | 1-2 个（dispatcher 1 个 + 27B 配置视情况） |
| **commit message** | A 的 message + `perf(27b): remove sleep-idle to prevent wake-up Broken pipe (I-003)` |
| **验证命令** | A 的验证 + `curl health` 确认 27B 不再 sleep + `ps -o command -p <new_pid> \| grep sleep-idle` 确认参数生效 |
| **风险** | 中——27B 常驻显存可能影响其他 GPU 任务；重启 27B 有 ~30s 不可用窗口 |
| **回滚** | dispatcher `git revert` + 27B 参数改回 `--sleep-idle-seconds 300` |
| **未覆盖场景** | ① 方案 A 的全部未覆盖；② 27B 显存不足导致 OOM（去 sleep 后常驻 15GB）；③ 非 sleep 原因的 Broken pipe（网络抖动 / server bug） |

---

### 方案 C（A + B + SDK 根治：force-exit + error type 扩展，~70 行 diff）

**在方案 A+B 基础上**，修改 hermes-agent SDK 源码（SDK_REPO），根治 hang 根因。

#### C-1：CLI one-shot 模式加 SIGALRM deadman（根治 hang）

在 `cli.py` 的 one-shot 退出路径（atexit cleanup 之后）加 SIGALRM force-exit，**复用 kanban worker 路径的已验证模式**（line 13714-13734）：

```python
# cli.py — one-shot (-q) 退出路径，atexit 之后
# 复用 HERMES_KANBAN_TASK 的 SIGALRM deadman 模式（line 13714-13734）
# 防止 asyncio event loop cleanup hang（I-003 qingshe 91 fd 0 socket hung）
import signal as _sig_mod, os as _os_mod
if hasattr(_sig_mod, "SIGALRM"):
    def _force_exit_on_alarm(*_):
        import logging as _lg; _lg.shutdown()
        for _s in (sys.stdout, sys.stderr):
            try: _s.flush()
            except Exception: pass
        _os_mod._exit(0)
    _sig_mod.signal(_sig_mod.SIGALRM, _force_exit_on_alarm)
    _sig_mod.alarm(int(_os_mod.getenv("HERMES_CLI_EXIT_TIMEOUT", "10")))
```

**放置位置**：青龙需在 `cli.py` 中找到 one-shot `-q` 模式的最终退出点（atexit register 附近，line 13086 或 13671），在 `atexit.register(_run_cleanup)` 之后插入。SIGALRM 10s 后若进程未自然退出 → flush + `os._exit(0)`。

#### C-2：扩展 `_TRANSIENT_TRANSPORT_ERRORS`（让 Broken pipe 触发 transport recovery）

在 `agent/agent_runtime_helpers.py:1064-1068` 扩展：

```python
_TRANSIENT_TRANSPORT_ERRORS = frozenset({
    "ReadTimeout", "ConnectTimeout", "PoolTimeout",
    "ConnectError", "RemoteProtocolError",
    "APIConnectionError", "APITimeoutError",
    # I-003: Broken pipe / write error 也应触发 client rebuild
    "WriteError",           # httpx.WriteError
    "WriteTimeout",         # httpx.WriteTimeout
})
```

**注意**：`BrokenPipeError`（Python 内置）的 `type().__name__` = `"BrokenPipeError"`，也应加入。但需确认 openai SDK 是否将其包装为 `APIConnectionError`——若是，则已被覆盖，无需加。青龙落地前需在 `conversation_loop.py` retry catch 处加 `type(api_error).__name__` 日志确认实际类型。

#### C-3：retry 日志增强（诊断用，A2-style）

在 `conversation_loop.py` 的 retry catch 段加 error type 日志：

```python
# 在 except Exception as api_error: 之后
logger.warning(
    "%sAPI error type=%s msg=%s retry=%s/%s",
    agent.log_prefix, type(api_error).__name__, str(api_error)[:200],
    retry_count, max_retries,
)
```

下次 Broken pipe 时能从日志确认实际 error type，验证 C-2 是否必要。

#### 方案 C 汇总

| 项 | 内容 |
|---|---|
| **改动文件** | A 的 dispatcher（1 文件）+ B 的 27B 配置 + SDK：`cli.py`（C-1）+ `agent/agent_runtime_helpers.py`（C-2）+ `agent/conversation_loop.py`（C-3） |
| **diff 行数** | ~70-80 行 |
| **commit 仓库** | HERMES_REPO（dispatcher）+ SDK_REPO（`~/hermes-agent/`，3 个文件） |
| **commit 数** | **2 个**（HERMES_REPO 1 个 = 方案 A；SDK_REPO 1 个 = C-1+C-2+C-3） |
| **commit message** | HERMES: `fix(cron): auto_evolution dispatcher 27B pre-warm + Broken pipe retry + hang timeout (I-003)`<br>SDK: `fix(cli): add SIGALRM force-exit to one-shot mode + extend transient transport errors (I-003)` |
| **验证命令** | A 的验证 + `python3 -c "import ast; ast.parse(open('cli.py').read())"` + 启动一个孤立 `hermes --cli -q "ping"` 确认 10s 内退出 + `grep WriteError agent_runtime_helpers.py` 确认扩展 |
| **风险** | 中——SDK 改动影响**所有 profile**（全局）；SIGALRM 可能截断正常的长退出（但 10s 足够，kanban 路径用 2s）；`os._exit(0)` 跳过 atexit（但 flush 已做） |
| **回滚** | HERMES_REPO `git revert`（1 commit）+ SDK_REPO `git revert`（1 commit）。SDK 可直接 `git checkout -- cli.py agent/conversation_loop.py agent_runtime_helpers.py` |
| **未覆盖场景** | ① 方案 A+B 的全部未覆盖；② SIGALRM 在无 SIGALRM 的平台（Windows）无效——但本任务 macOS only；③ 10s 内退出但 atexit cleanup 未完成（session 持久化可能丢失——但 session 已在 loop 内 persist）；④ SDK `hermes update` 会覆盖本地改动（需 stash 或 fork） |

---

### 方案选择建议（朱雀推荐）

| 维度 | 方案 A | 方案 B | 方案 C |
|---|---|---|---|
| 覆盖根因 | H1 Layer-2(hang) ✓ + H1b(sleep) ✓ | A + H1b 根治 | A+B + H1 Layer-1 根治 |
| 改动范围 | 1 文件 / 1 repo | 2 配置 / 1-2 repo | 4 文件 / 2 repo |
| 风险 | 低 | 中（显存常驻） | 中（SDK 全局） |
| 回滚复杂度 | 1 revert | 1-2 revert | 2 revert |
| 验证周期 | 1 周 | 1 周 | 1 周 + SDK 回归 |

**朱雀建议主公选 A**：dispatcher wrapper 级，blast radius 最小，已覆盖两个最关键根因（hang + sleep-idle）。方案 B/C 作为二期增强（观察 A 一周后决定）。

若主公要根治 hang（SDK 层），**选 C**，但需接受 SDK 全局影响 + `hermes update` 覆盖风险。

---

## ③ 验证设计

### V-1：即时验证（青龙落地后，<5min）

```bash
# 1. dispatcher 语法
bash -n ~/.hermes/scripts/cron/no_agent/auto_evolution_dispatcher.sh

# 2. pre-warm 函数独立测试（不跑 qingshe）
source <(sed -n '/^prewarm_27b/,/^}/p' ~/.hermes/scripts/cron/no_agent/auto_evolution_dispatcher.sh)
prewarm_27b  # 应输出 "27B pre-warmed"

# 3. timeout 机制验证（注入 sleep 999 模拟 hang）
# 青龙写一个 /tmp/test_hang.sh 内容为 "sleep 999"
# 改 QINGSHE_TIMEOUT=15 跑 dispatcher，确认 15s 后 SIGTERM+SIGKILL

# 4.（方案 C only）SDK 语法
cd ~/hermes-agent
python3 -c "import ast; ast.parse(open('cli.py').read())"
python3 -c "import ast; ast.parse(open('agent/agent_runtime_helpers.py').read())"
python3 -c "import ast; ast.parse(open('agent/conversation_loop.py').read())"

# 5.（方案 C only）one-shot force-exit 验证
# 启动 hermes --cli -q "ping"，确认正常情况下 <10s 退出（SIGALRM 不误触发）
time hermes --profile qingshe --cli --yolo -q "ping" --cli -Q 2>/dev/null
# 期望：exit 0，<10s
```

### V-2：孤立复现实验（验证 hang 是否被修）

```bash
# 在修之前先复现 hang（确认 hang 存在）—— 但朱雀禁止启动 qingshe，此项由青龙在落地时做
# 方法：先让 27B sleep（等待 5min 无请求），再启动 qingshe
# hermes --profile qingshe --cli --yolo -q "ping" &
# QPID=$!
# sleep 180  # 等 3min
# ps -p $QPID  # 若仍 alive → hang 复现
# kill $QPID

# 修复后重复：确认 timeout kill 在 QINGSHE_TIMEOUT 内触发（方案 A）
# 或确认 SIGALRM 在 10s 内 force-exit（方案 C）
```

### V-3：launchd 5:00 SIGKILL 补查（H2，非阻塞验证）

```bash
# 更宽窗口的 runningboardd 查询（5:00 前后各 10min）
log show --predicate 'eventMessage CONTAINS "hermes" OR eventMessage CONTAINS "qingshe"' \
    --start "2026-06-18 04:50:00" --end "2026-06-18 05:10:00" 2>/dev/null | head -50

# 若仍空 → H2 证据更弱，依赖 dispatcher 已有 A1 retry 兜底
```

### V-4：6/19 05:00 cron 自然触发（pitfall 19 第 3 次观察铁律）

```bash
# 6/19 05:00 后检查
ls -la ~/.hermes/run/auto_evolution_2026-06-19.log  # 非 0 字节 = dispatcher 启动
cat ~/.hermes/reports/agent_artifacts/2026-06-19/qingshe_raw.log  # 有内容 = qingshe 跑了
cat ~/.hermes/reports/agent_artifacts/2026-06-19/brief.md | grep Outcome  # 非 no_change = 真产出
# 确认无残留 qingshe 进程
ps aux | grep "[q]ingshe" | head  # 应为空（dispatcher timeout kill 生效）
```

### V-5：1 周观察期标准（成功标志）

满足**全部**条件 → incident 可 closed：

1. ≥3 次 05:00 cron 自然触发，0 次 exit=-9（SIGKILL）
2. 0 次 qingshe_raw.log 含 "Broken pipe"
3. 0 次 qingshe 进程残留 > QINGSHE_TIMEOUT（hang 被 timeout kill 兜底 = 不算失败，但需记录）
4. ≥1 次 auto_evolution 真实产出（brief.md Outcome ≠ no_change）
5.（方案 C only）0 次 `hermes --cli -q` 进程 >10s 不退出

### V-6：H5 zhuque 验证（已确定，无需进一步验证）

- PID 29091 已退出（exit=130 SIGINT）
- **不需要 kill**（进程已不存在）
- 不需要 py-spy / sample（进程已消失）
- 与 qingshe hang **不同源**（SIGINT 退出 vs asyncio hang）

---

## ④ 派青龙清单（自包含 brief，青龙不需读 incidents/）

### 青龙 Brief 草稿

以下 brief 可直接由大象 `hermes --profile qinglong chat -q "$(cat ...)"` 派发。青龙读完即可执行，不需读 incidents/ 立项文档。

---

```markdown
# 派工 Brief — I-003 auto_evolution dispatcher 韧性加固

## 任务

修 `~/.hermes/scripts/cron/no_agent/auto_evolution_dispatcher.sh`，加 3 段韧性加固：
1. 27B pre-warm（唤醒 --sleep-idle-seconds 300 的 server）
2. Broken pipe 检测 + 重试 1 次（A1-style）
3. 进程 timeout + kill 兜底（防 hermes --cli -q hang）

## 背景

- 2026-06-18 05:00 auto_evolution cron 失败：qingshe 得到 "API call failed after 3 retries: [Errno 32] Broken pipe" 后进程 hang（不退出）
- 根因：27B `--sleep-idle-seconds 300` 睡眠后唤醒期连接不稳 + hermes --cli -q 无 force-exit 导致 hang
- 27B 后端健康（HTTP 200，PID 12840 稳定运行）
- dispatcher 已有 A1 SIGKILL retry（line 113-122，I-001 fix），本次在其后追加 Broken pipe retry + timeout

## 改动文件（仅 1 个）

`~/.hermes/scripts/cron/no_agent/auto_evolution_dispatcher.sh`

## 改动内容（3 段，按顺序插入）

### 段 1：prewarm_27b 函数（插入 `# --- Launch qingshe ---` 之前，约 line 97）

```bash
prewarm_27b() {
    local max_tries=3
    for i in $(seq 1 $max_tries); do
        if curl -sf --max-time 10 http://127.0.0.1:18085/health >/dev/null 2>&1; then
            curl -sf --max-time 30 http://127.0.0.1:18085/v1/chat/completions \
                -H "Content-Type: application/json" \
                -d '{"model":"qwen27b","messages":[{"role":"user","content":"ping"}],"max_tokens":1}' \
                >/dev/null 2>&1
            log "27B pre-warmed (try $i/$max_tries)"
            return 0
        fi
        sleep 5
    done
    log "WARN: 27B pre-warm failed after $max_tries tries, proceeding anyway"
    return 1
}
prewarm_27b
```

### 段 2：Broken pipe retry（插入现有 A1 SIGKILL retry 段之后，约 line 123）

```bash
if echo "$QINGSHE_OUTPUT" | grep -qiE 'Broken pipe|Errno 32'; then
    echo "[$(date '+%H:%M:%S')] [RETRY] Broken pipe detected, pre-warming + retrying once" >> "$QINGSHE_LOG"
    prewarm_27b
    sleep 5
    QINGSHE_OUTPUT=$(HERMES_PROFILE=qingshe hermes --cli --yolo \
        -z "$BRIEF_PROMPT" \
        2>>"$QINGSHE_LOG")
    QINGSHE_EXIT=$?
fi
```

### 段 3：timeout + kill 兜底（替换现有 `QINGSHE_OUTPUT=$(...)` 调用为 background+timeout 模式）

将 line 107-109 的：
```bash
QINGSHE_OUTPUT=$(HERMES_PROFILE=qingshe hermes --cli --yolo \
    -z "$BRIEF_PROMPT" \
    2>>"$QINGSHE_LOG")
QINGSHE_EXIT=$?
```

改为：
```bash
QINGSHE_TIMEOUT="${QINGSHE_TIMEOUT:-600}"
_tmp_qout="/tmp/qingshe_out_$$_$(date +%s)"
HERMES_PROFILE=qingshe hermes --cli --yolo -z "$BRIEF_PROMPT" \
    >"$_tmp_qout" 2>>"$QINGSHE_LOG" &
_qpid=$!
_elapsed=0
while kill -0 "$_qpid" 2>/dev/null; do
    if [ "$_elapsed" -ge "$QINGSHE_TIMEOUT" ]; then
        echo "[$(date '+%H:%M:%S')] [TIMEOUT] qingshe PID $_qpid >${QINGSHE_TIMEOUT}s, SIGTERM" >> "$QINGSHE_LOG"
        kill -TERM "$_qpid" 2>/dev/null; sleep 5
        kill -9 "$_qpid" 2>/dev/null
        break
    fi
    sleep 10
    _elapsed=$((_elapsed + 10))
done
wait "$_qpid" 2>/dev/null
QINGSHE_EXIT=$?
QINGSHE_OUTPUT=$(cat "$_tmp_qout" 2>/dev/null; rm -f "$_tmp_qout")
```

**同样对 A1 SIGKILL retry 段（line 119-121）和 Broken pipe retry 段的 hermes 调用做相同改造**（用同一个 timeout 循环 helper 或内联）。

## 关键陷阱

1. **hermes-agent 是独立 git 仓库**（`~/hermes-agent/`，NousResearch/hermes-agent），**不在 venv 里**。本次只改 `~/.hermes/` repo，不碰 SDK。
2. **dispatcher 的 `-z` flag**：现有 wrapper 用 `hermes --cli --yolo -z "$BRIEF_PROMPT"`。确认青龙不改 flag。
3. **timeout kill 后 stdout 捕获**：`$_tmp_qout` 可能在 kill 时不完整。dispatcher 后续 grep `$QINGSHE_OUTPUT` 时对空/部分内容容错（已有 `if [ -n "$QINGSHE_OUTPUT" ]` 保护）。
4. **A1 SIGKILL retry 段的 hermes 调用也需 timeout 改造**——否则 SIGKILL retry 仍可能 hang。青龙需对 **3 处** hermes 调用（原始 + SIGKILL retry + Broken pipe retry）统一用 timeout 模式。建议提取一个 `run_qingshe_with_timeout()` 函数避免重复。
5. **禁止 `git add -A`**：只 `git add scripts/cron/no_agent/auto_evolution_dispatcher.sh`。
6. **macOS `ru_maxrss` 单位是 KB**（不是 MB）——本次不涉及，但若加 A2 RSS 日志注意。
7. **commit 段硬约束**：**1 个 commit**。
8. **zhuque 29091 已退出**（exit=130 SIGINT），**不需要 kill**，不要去找这个 PID。

## 收口要求

1. `bash -n auto_evolution_dispatcher.sh` 语法通过
2. `bash scripts/review_gate.sh`（如该 job 路径下有 review gate）
3. 手动跑 `prewarm_27b` 函数确认输出 "27B pre-warmed"
4. timeout 机制验证（注入 `sleep 999` 模拟 hang，确认 QINGSHE_TIMEOUT 内 kill）
5. commit 后 `git log --oneline -1` 确认 SHA
6. `git show --stat HEAD` 确认只改 1 个文件
7. 汇报大象：commit SHA + 验证结果 + 遗留事项

## 派工边界

### 可做
- 改 `~/.hermes/scripts/cron/no_agent/auto_evolution_dispatcher.sh`
- 在 `~/.hermes/` repo commit（1 个）
- 跑 `bash -n` / `review_gate.sh` / prewarm 验证

### 不可做
- 改 hermes-agent SDK 源码（`~/hermes-agent/`）——二期方案 C
- 改 27B 启动参数（`--sleep-idle-seconds`）——二期方案 B
- 改 jobs.json / launchd plist
- kill 任何进程（27B / gateway / 现有 hermes）
- `git add -A`
- 改其他 cron wrapper（仅 auto_evolution_dispatcher.sh）

### 允许改动路径
- `~/.hermes/scripts/cron/no_agent/auto_evolution_dispatcher.sh`

### 禁止改动路径
- `~/hermes-agent/`（SDK repo）
- `~/.hermes/cron/jobs.json`
- `~/.hermes/scripts/cron/no_agent/*.sh`（除 auto_evolution_dispatcher.sh 外）
- 任何 launchd plist
- 27B 启动脚本/参数

## 输出格式

完成后汇报大象：
- commit hash
- 验证结果（bash -n PASS / prewarm PASS / timeout kill PASS）
- 遗留事项（如 A1 SIGKILL retry 段 timeout 改造是否完成）
- 下一步建议（方案 B/C 是否需要二期）
```

---

## ⑤ 大象收口指引（朱雀不用做）

1. **方案选择**：主公选 A（朱雀推荐）→ 大象按上方青龙 brief 派工
2. **青龙执行**：1 commit in HERMES_REPO → `fix(cron): auto_evolution dispatcher 27B pre-warm + Broken pipe retry + hang timeout (I-003)`
3. **大象 2 件套验收**：
   - `git log --oneline -1` + `git show --stat HEAD` 确认 1 文件 1 commit
   - `bash -n` + prewarm + timeout 验证
   - path 抽查：`git diff HEAD~1 --name-only` 确认只有 `auto_evolution_dispatcher.sh`
4. **Crystallize**：domain=infra，5 条结论含根因（httpx stale conn + CLI 无 force-exit）+ 治理（dispatcher 韧性三件套）+ 推广条件（其他 dispatcher-style wrapper）
5. **观察期**：1 周 / ≥3 次 05:00 cron / 0 SIGKILL + 0 Broken pipe + 0 hang → status=closed
6. **二期触发条件**：
   - 方案 A 观察 1 周后仍有 hang → 升级方案 C（SDK force-exit）
   - 27B sleep-idle 导致 pre-warm 频繁失败 → 升级方案 B（去 sleep）
7. **zhuque 29091**：已退出 exit=130，**无需处理**

PLAN_READY
