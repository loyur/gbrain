---
incident_id: 2026-06-18-I005
plan_author: 朱雀(zhuque, glm-5.2 / provider zai)
plan_created_at: 2026-06-18T13:20+08:00
plan_status: READY_FOR_DAXIANG_DISPATCH
target_executor: 青龙(qinglong) — 由大象(main)派工
job_id: huben-forward-regular
job_name: 虎贲发帖-常规轮
wrapper: /Users/loyuruan/.hermes/scripts/cron/no_agent/huben-forward-regular.sh
recommended_plan: A（最小补丁，3 模块）
---

# huben-forward-regular cron SIGKILL — 朱雀根因 + 治理方案

> 本文档是朱雀（研究/方案角色）的产出，**不含任何已执行的改动**。所有 diff 方向供青龙落地，每项均含验证标准与回滚路径。
> 立项依据：`incidents/2026-06-18-I005-huben-forward-regular-sigkill.md`（大象 13:08 立项）；治理范式：`huben-forward-final.sh` commit `306514ea`（6-18 00:53 三件套加固）；结构范本：`incidents/2026-06-17-I001-pattern-selector-sigkill.zhuque-plan.md`。

---

## 0. 结论速览（TL;DR）

1. **本次 SIGKILL 是 macOS 系统级外部杀进程**（`Killed: 9` / exit 137、`duration_seconds=0` 启动期被杀、无 Python traceback、09:00 同脚本同数据成功、17 日全天 8 轮成功），**不是脚本 bug，不是 mktemp，不是 syspolicyd 5GB+ 阈值**。最可能归因：**高系统内存负载下（load avg ~6.7、syspolicyd 4.4–5.1GB + Codex/ToDesk/WindowServer 等重进程）macOS memorystatus 在 forward.py 启动期（import psycopg + settings + llm_preprocess + 开 DB 连接 = RSS 突增）对该新进程发了 SIGKILL**。即 §8b 经典指纹"launchd 偶发 SIGKILL + 0字节 run_log + mem_pressure=1 + 无 jetsam 日志"的又一变体，本次落在**启动期**（13:00 run_log 225 字节单行 `Killed: 9`；11:00 0 字节）。
2. **"系统性内存压力整族"被精确反证削弱**：`kern.memorystatus.kill_on_sustained_pressure_count = 0`（内核**未**因持续压力杀过任何进程），统一日志在 11:00/13:00 ±窗口**无** forward.py 被杀记录。→ 不是"持续压力 jetsam"，而是**band-jetsam 选中单个新高 RSS 进程**（§8b 明确：jetsam 触发比 `vm_pressure_level=1` 采样更早更敏感，且可能不记入默认日志）。
3. **H6（wrapper 缺防护）是"为何暴露成 cron 失败"的直接原因，但不是"为何被杀"的原因**。`huben-forward-regular.sh` 缺 final 的 SIGKILL 重试块 + forward.log 诊断；且**新发现**：regular line 51 `gtimeout ... >"$run_log"` 用 `>`（截断）覆盖了 line 20/25 写的 `starting`/`mem_pressure` 早期诊断（final line 64 用 `>>` 追加，不覆盖）—— 这正是为何 09:00 成功 run_log 首行是 `[INFO] Rate limiter` 而不是 `starting huben-forward-regular`（铁证）。
4. **6-16 15:00/17:00 的 39 字节失败是另一根因**（`/bin/bash: : No such file or directory` = 空 cmd_file），已被 mktemp X-at-end（commit `7f3db5dc`）修复，**与 6-18 SIGKILL 不同家族**。
5. **推荐方案 A（最小补丁，3 模块）**：①SIGKILL 重试块（rc -9/137 → sleep 30 → 重跑 1 次，幂等安全）②forward.log tail 5 行诊断（SIGKILL 时捕获）③line 51 `>` → `>>`（保留早期诊断）。**明确排除** gtimeout 124→0 normalization（regular 是有界 25 条 ×30s ≈12min，3000s 预算 4 倍余量，124=真挂起，不应掩盖；与 final drain-all 语义不同）。**无法承诺 SIGKILL 100% 消除**——目标是用"重试自愈 + 诊断 + 早期诊断保留"把单次偶发降到"自愈、可观测、不影响当日产出"。

---

## 1. 根因诊断（按可能性排序）

### 候选 R1：macOS memorystatus/launchd 选中 forward.py 启动期 SIGKILL（H7+H8 合并）— 似然 ~60% ★ 主因

**支持证据（朱雀实测，超出 brief evidence pack）**
- 指纹：exit 137 + 13:00 run_log 225 字节单行 `run_forward_zsjx.sh: line 94: 32751 Killed: 9`（PID 32751 = forward.py）+ 11:00 run_log 0 字节 + 无 Python traceback + 09:00 同脚本成功。
- **`jobs.json` last_error `duration_seconds=0`**：13:00:44 start → 13:00:44 finish，**同一秒内被杀**（health_check OK 通过后，gtimeout child forward.py 在启动期即被杀）。→ 排除"运行中段因积压被杀"，锁定**启动期**。
- forward.py import 链（静态读 `forward_zsjx_to_huben.py` head）：`psycopg.rows` + `skills.SupremeFormless.core.settings.get_db_url`（DB 连接）+ `data.crawlers.llm_preprocess.clean_text_for_forwarding` + argparse/main → 启动期有 DB 连接 + 多模块加载的 RSS 突增（H8 机制成立）。
- 系统态：load avg `{6.73 7.31 6.72}`（高）、syspolicyd RSS 5,185,600 KB ≈ 4.94GB（13:03 实测 4.4GB，现在略升）、并发重进程（Codex Renderer 591MB + Service 168MB + codex 266MB、ToDesk 344MB+146MB、WindowServer 120MB）→ 内存"挤"，但**未到持续压力**。
- §8b 经典指纹完全吻合（mem_pressure=1 + 无 jetsam 日志 + 0字节 + 偶发 + 重跑即好），且 §8b 明确"jetsam 触发条件比 vm_pressure_level=1 更早更敏感 / 资源竞争时 launchd 主动杀低优先级进程"。

**反驳证据 / 不确定点**
- `kern.memorystatus.kill_on_sustained_pressure_count: 0`：内核未因**持续**压力杀进程 → 排除"持续压力 jetsam"，但**不排除**"band-jetsam 选中单进程"（band/HWM 模式不递增此计数器）。
- 统一日志 10:55–13:05 全程 + 13:00:44±2min 窄窗口**均无** forward.py/`Killed`/`signal` 记录（仅见 mDNSResponder 的 pid 662 Python DNS 查询、mds 杀 mdworker、mlhostd memorystatus_convert 22 噪声）。→ 无法在不复现下锁定精确发送者（需 dtrace/audit，见验证设计）。这与 §8b/jetsam"可能漏记瞬时事件"一致。

**验证方法（复现锁定）**
- 在 11:00 或 13:00 时段手动 `cd ~/.hermes && PYTHONPATH=~/.hermes ~/.hermes/venvs/hermes-runtime/bin/python skills/SupremeFormless/scripts/crawling/forward_zsjx_to_huben.py --help`（仅启动到 import+argparse，不实际转发，**不跑业务**）并行 `sudo dtrace -n 'proc:::signal-send /args[1]->pr_pid==<pid>/ {printf("sender=%s sig=%d",execname,args[2])}'`，锁定 signal 发送者是否 = kernel/jetsamd。
- 或 `log stream --predicate 'sender == "kernel" OR sender == "RunningBoard"' --info` 在该时段捕获。

---

### 候选 R2：H6 wrapper 缺防护 → 偶发 SIGKILL 直接报 cron 失败 — 似然 100%（作为"放大器/暴露器"，非"杀手"）

**事实（朱雀逐行对比 final vs regular）**
| 防护 | `huben-forward-final.sh`（commit `306514ea`，已治理） | `huben-forward-regular.sh`（当前，git clean = HEAD `fc1be9b0`） |
|---|---|---|
| `set -m` + 进程组 kill（`kill -KILL -$_grp`） | ✅ line 56-76 `_run_forward_once` | ❌ line 50-55 内联 gtimeout，无进程组 kill |
| SIGKILL 重试块（rc -9/137 → sleep 30 → 再跑 1 次） | ✅ line 85-93 | ❌ |
| gtimeout 124→0 normalization | ✅ line 97-100（drain-all 语义，partial=success） | ❌（**且不应加**，见下） |
| forward.log tail 5 行诊断 | ✅ line 87-88 | ❌ |
| mem_pressure level≥4 skip / level≥3 cap | ✅ line 37-44 | ✅ line 28-35 |
| run_log 重定向 | `>>"$run_log"`（line 64，追加，保留早期诊断） | **`>"$run_log"`（line 51，截断，覆盖 line 20/25 早期诊断）** ❌ 新发现 |

**为何 R2 必修（即使不是杀手）**
- regular 缺 SIGKILL 重试 → **一次偶发启动期 SIGKILL 直接 exit 137 → cron error → 飞书告警**。加上 final 已有的重试块后，幂等的转发会在 sleep 30 后重跑一次（已 mark 的记录跳过，从断点续），**自愈**，cron 不再报失败。
- regular line 51 `>` 截断早期诊断 → 失败 run_log 只剩 `Killed: 9`（13:00）或 0 字节（11:00），**无法看到 mem_pressure_level / starting 时间戳**，诊断盲点。

**反驳证据**
- H6 不是"被杀"原因（09:00 成功证明 wrapper 本身能跑通）；是"暴露成失败"的原因。

**验证方法**：`kill -9 <forward_pid>` 模拟 SIGKILL → 改后 run_log 应出现 `[RETRY]` + 重跑成功；且 run_log 首行应保留 `starting`/`mem_pressure_level`。

---

### 候选 R3：syspolicyd 5GB+ 内存泄漏治理未触发（H2）— 似然 ~10%（基本排除作为直接因）

**证据**
- syspolicyd RSS 现 4.94GB（13:03 实测 4.4GB），**低于 5GB+ 治理阈值**，治理未触发。
- 即便 syspolicyd 偏高（4-5GB），它是"内存挤"的**贡献者之一**，不是 SIGKILL 的**发送者**（发送者是 memorystatus/launchd）。
- `kill_on_sustained_pressure_count=0` 进一步说明系统未到"因压力主动杀"的持续态。

**结论**：syspolicyd 偏高是背景负载的一部分（与 Codex/ToDesk 共同推高 load avg ~6.7），是 R1 的**环境共谋**之一，但单独不构成主因。深度治理（C 方案）作为独立 infra 议题，不在本 incident 必做项。

---

### 候选 R4：wrapper `>$run_log` 早期 flush 失败致 0 字节（H9）— 作为"诊断盲点"似然 100%，作为"杀手"似然 0%

**事实**
- final.sh line 19-22 注释（commit `306514ea` Fresh-verified）明确："`>` 和 `tee -a` 对非预存文件等价，两者在 SIGKILL 前未 flush 都留 0 字节；6-17 23:00 0 字节根因是启动期 jetsam SIGKILL，**不是** `>` 截断。" → 正确。
- **但** regular 的额外问题：line 20 用 `>` 写 `starting`（文件变 ~70B），line 25 `>>` 写 `mem_pressure`（~140B），**line 51 `gtimeout ... >"$run_log"` 又把文件截断回 0**，再写 gtimeout child 输出。→ 早期诊断**确定性地**被 line 51 清空（即使不被 SIGKILL 也会清空，09:00 成功 run_log 首行是 `[INFO] Rate limiter` 而非 `starting` = 铁证）。

**结论**：`>` 不是 0 字节的**杀手**（杀手是 SIGKILL），但 line 51 的 `>` 是**早期诊断被吞**的结构性原因。修法：line 51 改 `>>"$run_log"`，与 final line 64 对齐。

---

### 候选 R5：6-16 15:00/17:00 同模式吗？（brief 交付①追问）— **否，不同根因**

**证据（朱雀实测 6-16 日志）**
- 6-16 15:00 / 17:00 run_log 各 39 字节，内容 = `/bin/bash: : No such file or directory`（**空 cmd_file** → bash 试图执行空命令 → 报错）。
- 这是 mktemp 字面模板（`...XXXXXX.sh` 不替换 X）致 cmd_file 碰撞残留的**经典坑**，已被 commit `7f3db5dc`（mktemp X-at-end，去 `.sh` 后缀）修复。regular.sh 现已用 `${TMPDIR:-/tmp}/hermes-cron-huben-forward-regular.XXXXXX`（line 15，正确）。
- 6-18 的 0/225 字节是 `Killed: 9`（SIGKILL），**完全不同**。
- 6-16 17:55-17:59 三次重跑成功 → 偶发自愈，与 mktemp 坑修复后不再复现一致。

**结论**：6-16 是 mktemp 坑（已修），6-18 是 SIGKILL（本次治理），**不是同模式**。

---

## 2. 治理方案 A / B / C（明确取舍）

### 方案 A — 最小补丁（3 模块，低风险）★ 推荐【必做】

| 模块 | 做法 | 解决什么 | 参考 | 风险 |
|---|---|---|---|---|
| **A1 SIGKILL 重试块** | 在 gtimeout 调用后判断 `rc == -9 \|\| rc == 137`，则 `echo [RETRY]` + `sleep 30` + 重跑 1 次，覆盖 rc；最多 1 次（不写 while 避免长任务叠跑） | 偶发启动期 SIGKILL **自愈**（转发幂等，已 mark 跳过），cron 不再报失败 | final line 85-93 | 极低（几行 bash） |
| **A2 forward.log tail 5 行诊断** | SIGKILL 分支内 `tail -5 system_crontab/huben-forward-regular.log` 写入 run_log（带 mem_pressure_now） | 下次失败能定位被杀在 forward 哪一步 | final line 86-88 | 极低 |
| **A3 line 51 重定向 `>` → `>>`** | `gtimeout ... >"$run_log"` 改 `>>"$run_log"`（与 final line 64 对齐） | **保留** line 20/25 的 `starting`/`mem_pressure_level` 早期诊断，消除诊断盲点 | final line 64 | 极低（1 字符） |

**A 能解决**：偶发 SIGKILL 后自动重试自愈（覆盖 ~80% 场景）+ 失败有 forward.log 末尾诊断 + run_log 保留早期诊断。
**A 不能解决**：不能阻止 SIGKILL 本身发生；若重试时仍被杀则失败暴露（概率为单次²，极低）。

**关于 124→0 normalization 的明确排除（重要技术决策）**
- brief/立项表把"124→0"列为 regular 待补项之一，但朱雀**反对**对 regular 加 124→0，理由：
  - regular 是**有界轮**（`FORWARD_ZSXQ_LIMIT=25` × `DELAY=30s` ≈ 12min；09:00 实测 elapsed=731s≈12min），hard-timeout = 3000s（50min）= **4 倍余量**。
  - gtimeout rc=124 = **真挂起**（forward 卡死/网络死锁），对 regular 应**报失败告警**，不应掩盖成 success。
  - final 的 124→0 语义是 **drain-all**（`FORWARD_DRAIN_ALL=1`，partial forward 在预算内 = 设计预期，剩余由 regular 轮捡）—— regular 不具备此语义。
- → regular **不加** 124→0。如需 final 完全对齐，列为可选 A+（不推荐）。

---

### 方案 B — 中度加固（A + mem_pressure level≥3 skip + wall-clock early-exit）△ 不推荐本期

- 在 A 基础上：①mem_pressure level≥3 从"cap LIMIT=80"升级为"**skip 本轮**"；②加 wall-clock early-exit 防止 startup 阻塞（如 health_check 后若已过 X 秒则跳过）。
- **反对理由**：本次 SIGKILL 发生在 **mem_pressure=1**（level=1，normal）时 → level≥3 预检**对该失败模式无预测力**（§8b / I-001 plan 均指出 pre-flight 对"瞬时、事后回落"的 band-jetsam 预测力有限）。升级 level≥3→skip 会**误杀正常轮次**（level=3 warn 在本机并不罕见），收益 < 误伤风险。
- wall-clock early-exit 针对的是 startup 阻塞，但本次 `duration_seconds=0` 不是阻塞（是被杀），early-exit 无的放矢。

---

### 方案 C — 深度治理（B + syspolicyd 5GB+ 自动治理 daemon）△ 不推荐本期

- 每 30min 检查 syspolicyd RSS，超 5GB 自动 `kill -HUP syspolicyd` 降内存。
- **反对理由**：syspolicyd 现 4.94GB（未触发阈值），且**不是本次 SIGKILL 发送者**（发送者是 memorystatus/launchd）。C 引入新 daemon + 改系统进程行为，**高复杂度、与本次根因弱相关**。可作为独立 infra 议题另立项（属"降本机整体内存压力"的长线治理），不绑 I-005。

---

## 3. 推荐执行组合与理由

**本期落地 = 方案 A（全部 3 模块）**；B、C 列为观察期后再评估。

理由：
- A1（SIGKILL 重试）是对"不可阻止的 OS 级 SIGKILL"最直接、最低风险的韧性手段——偶发一次就自愈，当日产出不受影响。转发幂等（`forwarded_to_huben` mark + 幂等查询）保证重试安全。
- A2（forward.log 诊断）+ A3（`>`→`>>`）补齐诊断盲点，满足不变量"可观测 / 可验证"，且为后续若仍频发时区分 R1 vs 环境压力提供数据。
- 三模块均**单文件、低风险、可回滚**（regular.sh 已 git 管控，`git checkout` 即还原）。
- B/C 的核心手段（mem_pressure 阈值升级、syspolicyd 治理）对本次 level=1 时的 SIGKILL **无直接因果干预力**，留作观察期。

**预期效果**：单次偶发启动期 SIGKILL → wrapper 自动 sleep 30 + 重跑成功 → cron 静默 ok → 当日产出正常 → 主公无感。run_log 保留 `starting`/`mem_pressure`/`[RETRY]`/forward.log tail 全链诊断。

---

## 4. 验证设计

### 4.1 回归（A 上线后，必做）
- **A1 重试**：人为 `kill -9 <forward_pid>`（在 forward.py 跑起来后）模拟 SIGKILL → run_log 应出现 `[RETRY] exit 137, retrying once in 30s` + 重跑后转发正常 → cron output `status=ok`（无错误投递飞书）。
- **A3 重定向**：正常成功轮次 run_log **首行**应为 `[<iso>] starting huben-forward-regular (timeout 3000s)` + 第二行 `[<iso>] mem_pressure_level=<n>`，其后才是 forward.py 输出（证明 `>>` 保留了早期诊断）。
- **A2 诊断**：`kill -9` 后 run_log 应含 `forward.log tail:` + 5 行 forward.log 末尾。

### 4.2 复现锁定根因（可选，需主公机器 sudo）
- 11:00 或 13:00 时段手动启动 forward.py 到 import 阶段（`--help`，不跑业务），并行 `sudo dtrace -n 'proc:::signal-send /args[1]->pr_pid==<pid>/ {printf("sender=%s sig=%d",execname,args[2])}'`。
- **判定**：若复现 SIGKILL 且 dtrace 显示 sender=kernel/jetsamd → 坐实 R1；若复现时 RSS 飙升 → R1 的 H8 机制确认。

### 4.3 24h 观察指标（收口门槛）
- 6-19 起 24h（覆盖 7/9/11/13/15/17/19/21 共 ≥8 轮）：
  - exit 137 / `Killed: 9` / 0 字节 run_log 各 **0 次**（或偶发被 A1 自愈，run_log 含 `[RETRY]` + 最终 ok）。
  - 若仍出现未被自愈的 137 → 升级二期（B/C 评估）。

### 4.4 单元/复现脚本（建议青龙产出，可选）
- `scripts/test_huben_forward_regular_sigkill.sh`：用 `gtimeout --signal=KILL 2 sleep 60` 模拟子进程被 SIGKILL，验证 wrapper 重试块逻辑（不跑真实 forward.py）。

---

## 5. 派青龙执行清单（朱雀只出 brief，不派工）

> 朱雀不执行、不 commit、不派青龙。以下为青龙落地清单（由大象按 `rules/routing.md` L4 通道派 qinglong）。

### 派工 — 青龙

**任务**
按朱雀方案 A（最小补丁，3 模块）实施 `huben-forward-regular.sh` 加固。

**目标 profile / agentId**：qinglong（jobs.json `agentId: qinglong`）

**改动路径（仅 1 文件）**
- 允许改：`/Users/loyuruan/.hermes/scripts/cron/no_agent/huben-forward-regular.sh`
- 禁止改：其他 wrapper（含 `huben-forward-final.sh`）、`run_forward_zsjx.sh`、`forward_zsjx_to_huben.py`、`jobs.json`、`jobs.config.json`、任何 skill、`~/hermes-agent/**`

**模块清单**
- **模块 A1（SIGKILL 重试块）**：参考 `huben-forward-final.sh` line 78-93 的 `_run_forward_once` + 重试结构。将 regular line 50-56 的内联 gtimeout 重构为可重试调用；在首次 rc 后判断 `rc == -9 || rc == 137`，则 `echo "[<iso>] exit $rc (SIGKILL), diag: mem_pressure=<lvl>, forward.log tail:" >>"$run_log"` + `tail -5 system_crontab/huben-forward-regular.log`（这同时实现 A2 诊断）+ `echo retrying once in 30s` + `sleep 30` + 重跑 1 次，覆盖 rc。最多 1 次（不写 while）。
- **模块 A3（重定向 `>` → `>>`）**：regular line 51 `gtimeout --kill-after=60 3000 /bin/bash "$cmd_file" >"$run_log" 2>&1` 改为 `>>"$run_log" 2>&1`（与 final line 64 对齐）。
- **模块 A2（forward.log 诊断）**：已并入 A1 重试块（SIGKILL 分支内 tail -5）。若 rc 非 SIGKILL 失败也可顺带 tail，但非必须。

**关键陷阱（青龙必读）**
- **不加** gtimeout 124→0 normalization（regular 4 倍余量，124=真挂起；与 final drain-all 语义不同）—— 朱雀明确排除，勿照搬 final line 97-100。
- **不改** mem_pressure 阈值（保持 level≥4 skip / level≥3 cap；本次 SIGKILL 在 level=1，阈值升级无预测力且误伤）。
- **不改** `gtimeout --kill-after=60 3000` 的超时数值。
- **保留** wrapper line 20 `echo "starting..." > "$run_log"`（早期输出，A3 的 `>>` 才让它存活）+ line 25 `mem_pressure_level` + line 41 health_check。
- **不**改 `FORWARD_ZSXQ_LIMIT=25` / `DELAY=30` 等业务参数（line 44 cmd_file 内容不动）。
- 路径拼写：HOME=`/Users/loyuruan`（**非** `loyuran`），写文件/引用一律用 `$HERMES_HOME` 或 `~/.hermes`，勿 hard-code 拼写（I-005 实战教训 #1）。

**收口要求（按 `rules/gates.md`）**
- **fresh verification**：改后 `bash -n huben-forward-regular.sh` 语法检查 + 手动 `kill -9` 模拟验证 A1 重试块生效（run_log 出现 `[RETRY]` + 重跑 ok）。
- **review_gate**：`scripts/review_gate.sh`（执行角色按 `rules/gates.md` 跑）。
- **实跑验证**：等 cron 15:00（`next_run_at: 2026-06-18T15:00:00+08:00`）自然触发，或 `hermes cron run huben-forward-regular`，看 run_log 首行 = `starting` + `mem_pressure_level`（A3 生效）+ 转发成功。
- **crystallize**：domain=infra / verdict=pass / 5 条结论（见下）。
- **commit message**：`fix(cron): huben-forward-regular SIGKILL 重试 + forward.log 诊断 + run_log 追加（A3 方案 A，I-005）`
- **回滚**：`git checkout HEAD -- scripts/cron/no_agent/huben-forward-regular.sh`（regular.sh 已 git 管控，HEAD=`fc1be9b0`）。

**输出（青龙回传大象）**
- commit hash + 主题 + 文件数（应=1）+ tier + verdict
- run_log 路径 + 15:00 cron 实跑成功证据（首行 starting/mem_pressure + 转发记录）
- `kill -9` 模拟的 `[RETRY]` 自愈证据
- crystallize 命令输出
- 24h 观察承诺（6-19 起每轮 13:00 检查 run_log）

**同业务类型 wrapper 治理扩散检查（pitfall 27）**
- 青龙落地时**必须** grep 4 件套状态确认：`huben-forward-final.sh`（已治理，commit `306514ea`）vs `huben-forward-regular.sh`（本次）。本次仅 regular 1 个 vulnerable，无需扩散到其他 wrapper。

---

## 6. 剩余风险与不变量声明

**剩余风险（无法 100% 消除）**
1. **OS 级 SIGKILL 本身无法阻止**：R1 是本机已观察的固有行为（§8b），A 只能"自愈+观测+诊断保留"，不能保证零发生。
2. **A1 重试若在 30s 窗口内再次被杀**：仍会失败暴露（概率 ≈ 单次²，极低；且幂等保证重跑不重复发帖）。
3. **精确 signal 发送者未锁定**：复现实验需主公 sudo + dtrace；若不可获，R1 的"持续压力 vs band-jetsam"只能靠 `kill_on_sustained_pressure_count=0` + 诊断日志间接区分（当前证据已偏 band-jetsam）。
4. **syspolicyd 缓慢爬升**：现 4.94GB 接近 5GB 阈值，若未来持续 >5GB 触发治理，是独立议题（C 方案），不绑 I-005。

**不变量遵守（5 项）**
1. ✅ 朱雀不改文件 / 不 commit / 不派青龙（本文档为唯一产出，仅方案）。
2. ✅ 方案可执行（明确 patch 路径 `huben-forward-regular.sh` + 派青龙 brief）。
3. ✅ 方案可回滚（`git checkout HEAD -- <file>`，HEAD=`fc1be9b0`）。
4. ✅ 方案可验证（24h 观察 + `kill -9` 复现路径 + run_log 首行诊断）。
5. ✅ 不假设 100% 修复 SIGKILL（目标"偶发 SIGKILL 不再报 failed"，非"消除 SIGKILL"）。

**建议观察期**：A 上线后观察 24h（≥8 轮）：
- 0 次 SIGKILL 或偶发被 A1 自愈 → 收口。
- 若仍多次未被自愈的 137 → 二期评估 B（mem_pressure 阈值，谨慎）/ C（syspolicyd 治理，独立立项）。

---

## 7. 五条结论（待 crystallize）

1. **根因**：huben-forward-regular 6-18 11:00/13:00 连续 SIGKILL 是 macOS memorystatus/launchd 在高系统内存负载（load avg ~6.7、syspolicyd ~4.9GB + 多重进程）下，于 forward.py **启动期**（import psycopg/settings/llm_preprocess + 开 DB 连接的 RSS 突增）对其发的 SIGKILL（exit 137，`duration_seconds=0`）；属 §8b 经典"launchd 偶发 SIGKILL + 0字节 run_log + mem_pressure=1 + 无 jetsam 日志"指纹的启动期变体，`kill_on_sustained_pressure_count=0` 排除持续压力、指向 band-jetsam 选中新高 RSS 进程。
2. **次因（暴露器）**：regular wrapper 缺 final（commit `306514ea`）的 SIGKILL 重试块 + forward.log 诊断，且 line 51 `>"$run_log"` 截断了 line 20/25 的早期诊断（final 用 `>>`）—— 使一次偶发 SIGKILL 直接报 cron 失败且诊断盲点。
3. **方案**：推荐方案 A（最小补丁 3 模块）—— A1 SIGKILL 重试块（rc -9/137 → sleep 30 → 重跑 1 次，幂等自愈）+ A2 forward.log tail 诊断 + A3 line 51 `>`→`>>`（保留早期诊断）；**明确排除** 124→0（regular 4 倍预算余量，124=真挂起，与 final drain-all 语义不同）；B/C 对 level=1 时的 SIGKILL 无直接因果干预力，列为观察期后评估。
4. **验证**：`kill -9` 模拟 SIGKILL → run_log 出现 `[RETRY]` + 重跑成功 + cron ok；正常轮 run_log 首行保留 `starting`/`mem_pressure_level`（A3 生效）；24h ≥8 轮 exit 137/0字节/Killed:9 各 0 次（或偶发被自愈）。
5. **不变量**：朱雀只研究不执行（本文档唯一产出）；方案可执行（1 文件 patch）/可回滚（`git checkout HEAD`）/可验证（复现+24h 观察）；不假设 100% 消除 SIGKILL（OS 级固有行为，目标降级为"自愈+可观测+不影响产出"）；6-16 15/17:00 失败（`/bin/bash: : No such file`，mktemp 坑，已修）与 6-18 SIGKILL 不同家族。

---

## 参考链接

- 大象立项：`incidents/2026-06-18-I005-huben-forward-regular-sigkill.md`
- 治理范式：`huben-forward-final.sh` commit `306514ea`（6-18 00:53 三件套）
- 结构范本：`incidents/2026-06-17-I001-pattern-selector-sigkill.zhuque-plan.md`
- 经典指纹：`skills/devops/hermes-cron-ops/references/launchd-sigkill-0byte-run-log-2026-06-17.md`（§8b）
- 当前 wrapper：`scripts/cron/no_agent/huben-forward-regular.sh`（HEAD=`fc1be9b0`，git clean）

PLAN_READY
