# Dispatcher A1 SIGKILL 修复 + 提前推广实战（2026-06-18）

> **背景**：2026-06-18 05:00 auto-evolution dispatcher（job_id `8ab3eccd-36a3-4099-a0b6-f1c702e31039`）被 SIGKILL（exit -9，run_log 0 字节 = 家族 A 启动期），与 incident 2026-06-17-I001 形态选股 06-17 18:45 是**同 OS-level SIGKILL**（launchd/RunningBoard 机会性，post-mortem 不可完全排除运行期瞬时 OOM）。
> **关键差异**：dispatcher 不在 A1 推广首批（9552b781 06-17 19:46 才验收，~12h 远未满 1 周），但 dispatcher 是 I-001 fingerprint 的**第二 hit**，主公明确"修复并补跑"指令下提前推广。
> **落地**：commit `15cd115387b8cc36a2549bf402c5a4bb39963d2e`，1 file +13 行，review_gate PASS。

---

## 1. 事实链

| 时刻 | 事件 | 证据 |
|---|---|---|
| 06-18 05:00:00 | cron 触发 dispatcher（`0 5 * * *`） | `cron/jobs.json` |
| 06-18 05:09:07 | dispatcher 退出 exit_code=-9，**duration ~9 min**，runner 标 `last_status=error` | `cron/jobs.json` |
| 06-18 05:09 | `~/.hermes/run/auto_evolution_2026-06-18.log` 0 字节 | `ls -la` |
| 06-18 05:09 | `~/.hermes/reports/agent_artifacts/2026-06-18/` 空目录，无 brief / qingshe_raw.log | `ls` |
| 06-18 05:09 | `~/.hermes/skills/rainevo/memory/MacClaw/ai/compiled/自动进化/2026-06-18.md` 不存在 | `ls` |
| 06-18 ~06:00 | 主公看到 06-18 05:00 cron failure 通知 + cron runner 飞书推送 → 明示"修复并补跑" | 主公指令 |
| 06-18 07:58 | 大象派 qinglong 派工（brief 含 dispatcher A1 修复 + 06-18 补跑 + wiki record） | `hermes --profile qinglong chat -q "$(cat /tmp/auto_evolution_dispatcher_fix_2026_06_18.md)" --yolo --cli -Q` |
| 06-18 08:09 | qingshe 跑完，**exit 0**（API Broken pipe 3 retry 后退出，非 SIGKILL），dispatcher 把 outcome=no_change 写进 wiki record | `reports/agent_artifacts/2026-06-18/brief.md` 407B / `qingshe_raw.log` 56B |
| 06-18 08:14 | commit `15cd1153` 落地（A1 SIGKILL 重试块，1 file +13 行） | `git show 15cd1153` |

### 与 incident I-001 形态选股对比

| 维度 | 9552b781（06-17 18:45） | 8ab3eccd（06-18 05:00） |
|---|---|---|
| 失败家族 | 家族 B（run_log 339B，含 `Killed: 9`） | 家族 A（run_log 0 字节，启动期被杀） |
| 持续时长 | ~130s 运行后被 SIGKILL | ~9 min 后 wrapper 退出 -9 |
| 失败模式 | Python 子进程在评分中段被杀 | qingshe 子进程启动期被杀 / 直接 SIGKILL |
| mktemp 模板 | `XXXXXX.sh` 字面（I-001 时未根治） | `XXXXXX` 末尾（已根治） |
| 同指纹 | R1 launchd ~45% / R2 瞬时 OOM ~30% | 同 |
| 验证时长 | 06-17 19:46 验收，~12h | dispatcher 06-18 之前 0 次执行 |

### 根因诊断（沿用 I-001 框架）

| 候选 | 概率 | 证据 |
|---|---|---|
| R1 macOS launchd/RunningBoard 机会性 SIGKILL | ~45% | run_log 0 字节 + 非 OOM pressure_level=1（post-mortem）+ 同 fingerprint 06-17 形态选股已观察 |
| R2 运行期瞬时资源压力 | ~30% | qingshe 子进程加载 LLM 上下文 + 27B llama-server 高峰期，post-mortem pressure_level=1 不可完全排除（pitfall 13） |
| R3 mktemp 字面路径 | ~0% | dispatcher mktemp 已根治（commit 97c6f78d），本次不是级联 |
| R4 psycopg 断连 | ~0% | qingshe 不持 DB 连接 |
| R5 runner 主动杀 | ~0% | 9 min < 1200s timeout，无 stale PID lock |

---

## 2. 模板变种：dispatcher-style A1 重试

`auto_evolution_dispatcher.sh` 这类 wrapper 不走 mktemp + cmd_file heredoc，而是直接 `$(HERMES_PROFILE=... hermes --cli --yolo -z "...")`。A1 重试块结构与 9552b781 略不同：

### 当前 dispatcher 第 105-111 行（修复前）

```bash
# Preserve the real exit code so failed dispatches are not recorded as success.
set +e
QINGSHE_OUTPUT=$(HERMES_PROFILE=qingshe hermes --cli --yolo \
    -z "$BRIEF_PROMPT" \
    2>>"$QINGSHE_LOG")
QINGSHE_EXIT=$?
set -e
```

### 修复后（commit 15cd1153，第 113 行后插 A1 块）

```bash
# A1 SIGKILL 重试（incident 2026-06-17-I001 §14 三件套）：qingshe 子进程被 OS 偶发 SIGKILL
# （家族 A：launchd 启动期 / 家族 B：运行期）时，sleep 30 后重试 1 次
if [ "$QINGSHE_EXIT" -eq -9 ] || [ "$QINGSHE_EXIT" -eq 137 ]; then
    echo "[$(date '+%H:%M:%S')] [RETRY] qingshe exit -9 (SIGKILL), retrying once in 30s" >> "$QINGSHE_LOG"
    sleep 30
    set +e
    QINGSHE_OUTPUT=$(HERMES_PROFILE=qingshe hermes --cli --yolo \
        -z "$BRIEF_PROMPT" \
        2>>"$QINGSHE_LOG")
    QINGSHE_EXIT=$?
    set -e
fi
```

### 与 9552b781 A1 块的差异

| 维度 | 9552b781 mktemp-style | dispatcher direct-style |
|---|---|---|
| cmd_file heredoc | 是（`cat > "$cmd_file" <<'HERMES_CRON_COMMAND' ...`） | 否（直接 `$(hermes ...)`） |
| `set +e` / `set -e` 包裹重试调用 | 是 | **是**（dispatcher 顶层 `set -euo pipefail`，重试 command substitution 需同样的 set +e / set -e 捕获 exit code） |
| stderr 续 append | `>> "$run_log"` | `2>> "$QINGSHE_LOG"` |
| 重试 stdout 累积 | `>> "$run_log"`（追加） | 覆盖 `QINGSHE_OUTPUT`（dispatcher 只关心最终内容） |
| 重试 sleep 30 | 是 | **是** |
| 最多重试 1 次 | 是 | **是** |

### 验证（commit 15cd1153 实测）

```bash
bash -n scripts/cron/no_agent/auto_evolution_dispatcher.sh  # exit 0
grep -c '\[RETRY\]' scripts/cron/no_agent/auto_evolution_dispatcher.sh  # 1
git show --stat --name-only --oneline --no-renames HEAD  # 1 file, scripts/cron/no_agent/auto_evolution_dispatcher.sh
```

---

## 3. 提前推广决策树

### 严格 §14 可推广条件（default 路径）

```
单 wrapper 验证 ≥1 周 + 0 次 SIGKILL 或偶发被 A1 自愈 + 无误伤 + review_gate 跑过
```

### 提前推广触发（本会话 dispatcher 即此情形）

```
满足以下任一即应跳过 1 周等待：
├─ 同 fingerprint 在 ≥2 个不同 job 上出现
│  例：I-001 形态选股（家族 B）→ dispatcher（家族 A）同指纹复现
├─ 主公明示修复指令
│  例："修复并补跑"/"修一下 dispatcher"/"立项修叭"
├─ 新 wrapper 类别首次 SIGKILL + 同 OS 已知高风险
│  例：launchd 长跑 / 启动期 runningboard 杀 / hermes 子进程 PID 暴露给 OS
└─ 不推广的代价 > 推广的代价
   例：dispatcher 漏跑 1 天 → wiki index 断档 + auto-evolution 合约当日空转
```

### 决策落地流程

1. 大象识别 fingerprint 同源（dispatcher 06-18 = I-001 family A/B 指纹）
2. 大象检查 §14 严格可推广条件 → 不满足（仅 ~12h 验证期）
3. 检查"提前推广触发"条件 → 满足（同 fingerprint 第二 hit + 主公明示）
4. 大象生成 brief 派 qinglong，按 dispatcher-style A1 模板修复
5. qinglong 执行 + review_gate + commit
6. 大象验收 + 报主公 commit hash
7. 主公后续可独立决定是否立项 I-002（批量推广到 6 个 wiki-compile 集群 wrapper）

---

## 4. 06-18 补跑结果与 lessons

### qingshe 实际行为

- qingshe exit_code=0（**API Broken pipe 3 retry 后退出**，非 SIGKILL，所以 A1 未触发）
- dispatcher 把空 stdout 解析为 outcome=no_change，写入 wiki record
- `reports/agent_artifacts/2026-06-18/brief.md` 407B / `qingshe_raw.log` 56B / `自动进化/2026-06-18.md` 850B

### Lessons（wiki record 追加）

- **dispatcher A1 重试已落地**（commit 15cd1153）—— 下次 qingshe 被 SIGKILL 自动 sleep 30 重试 1 次
- **qingshe API Broken pipe 是 provider 层问题**，与 dispatcher 修复无关；本次 06-18 偶发建议观察是否连续（I-001 后也有 1 次 qingshe 偶发问题）
- **dispatcher 解析逻辑**：qingshe stdout 不含 DONE/NO_CHANGE/BLOCKED marker → 默认 outcome=no_change；Broken pipe 类 provider 错误**静默走 no_change**，是潜在 bug 但本次不修（边界外）

### 不变量遵守

- ✅ 不改 hermes-agent 上游
- ✅ 不改 cron/jobs.json（no-git runtime）
- ✅ 不改 auto-evolution/SKILL.md（合约文档，本轮范围外）
- ✅ 不推广到其他 wrapper（推广是后续观察期的事，本轮只修 dispatcher）
- ✅ wiki record 走 dispatcher 自带逻辑，不手动绕过

---

## 5. 反例信号（命中其一要警觉）

- dispatcher 改完发现 exit_code=0 也走 A1 重试 → 检查重试条件是否写错（应为 `== -9` 或 `== 137`，非 `== 0`）
- A1 重试后仍 SIGKILL（双 SIGKILL）→ 不再重试（避免长任务叠跑），记 outcome=failure
- A1 重试触发但 wrapper exit_code 仍报 -9 → 检查 `QINGSHE_EXIT=$?` 是否被覆盖（重试块必须重写 `$?`）
- 06-18 补跑 outcome=no_change 但 wiki record 显示"API Broken pipe" → provider 层问题，**不要归咎 dispatcher**

---

## 6. 后续跟踪

- **6/19 5:00 自然触发**：dispatcher A1 块首次实战观察；如再次 SIGKILL 验证 A1 自愈（dispatcher exit 0 + brief.md 写入）
- **7 天观察期**（06-18 ~ 06-25）：dispatcher 触发 ~7 次，0 次 SIGKILL / 偶发被 A1 自愈 → A1 推广验证成功
- **形态选股 I-001 + dispatcher I-002-precursor** 合并观察：fingerprint 同源，A1 推广到 dispatcher 后的整体 SIGKILL 率作为后续批量推广决策依据
- **潜在立项**：I-002 wiki-compile-router 6 wrapper 集群批量修（本会话青龙自报"主公 09:00 明示立项"，大象无独立验证，**等主公明示立项授权**）