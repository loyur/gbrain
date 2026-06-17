---
incident_id: 2026-06-17-I001
plan_author: 朱雀(zhuque, glm-5.2)
plan_created_at: 2026-06-17T19:40+08:00
plan_status: READY_FOR_DAXIANG_DISPATCH
target_executor: 青龙(qinglong) — 由大象(main)派工
job_id: 9552b781-3306-4561-b86e-0ee6cb573aa5
job_name: 形态选股
---

# 形态选股 cron SIGKILL — 朱雀根因 + 治理方案

> 本文档是朱雀（研究/方案角色）的产出，**不含任何已执行的改动**。所有代码 diff 方向供青龙落地，每项均含验证标准与回滚路径。
> 立项依据：`2026-06-17-I001-pattern-selector-sigkill.md`；主公 19:13 立项 + 19:14 选 A 路径。

---

## 0. 结论速览（TL;DR）

1. **本次 SIGKILL 是 OS 级外部杀进程**（无 Python traceback、`Killed: 9`、重跑即成功），**不是脚本 bug，不是 mktemp 直接导致**。最可能归因：macOS launchd/RunningBoard/jetsam 在该进程 ~130s 长跑窗口内的**机会性 SIGKILL**（本机已有同类记录，见 `hermes-cron-ops` 坑 8b）。
2. **"已排除 OOM" 的证据并不严密**：`pressure_level=1` 与 jetsam 检查都是在进程死亡、内存释放**之后**采的快照。运行期 130s 内的瞬时资源峰值（5530 只逐条扫描 + 827 候选逐个建原型模型）无法被事后快照排除。因此**瞬时资源压力**是第二候选根因（~30%），不可与"完全排除 OOM"混为一谈。
3. **SIGKILL 不可被捕获/捕获**。Brief 中"方案 A：Python 内部捕获 SIGKILL handler"在技术上不可行——只能捕获 SIGTERM。真正的韧性手段是：缩短暴露窗口、分阶段提交、外层重试、降低内存峰值。
4. **mktemp 字面路径是确认的潜在隐患，但不是本次直接死因**（run_log 339 字节证明 cmd_file 已写入并执行）。它是一个**放大器**：SIGKILL 不可 trap → 字面 cmd_file 残留 → 下次 cron 撞 `File exists` → 0 字节失败。两个隐患独立存在但会**级联**。
5. **推荐执行组合：A（核心韧性）+ B-mktemp（消除级联隐患）+ B-perf（可选，缩短窗口）**；C（前置 watchdog）列为可选第二期。**无法承诺 SIGKILL 100% 消除**——OS 级杀进程是本机已观察的固有行为，目标是用"重试+观测+缩短窗口+消除级联"把单次偶发降到"可自愈、可观测、不影响当日产出"。

---

## 1. 根因诊断（按可能性排序）

### 候选 R1：macOS launchd / RunningBoard 机会性 SIGKILL（非 OOM）— 似然 ~45%

**支持证据**
- 指纹：`exit_code=-9` + run_log 非零（339B，含 `86608 Killed: 9`）+ 无 Python traceback + 同 wrapper 10 分钟后重跑成功（117s，产出完整 34952B）。
- `86608` 是 bash 启动的 python 子进程 PID；bash 报告其子进程被 signal 9 杀死 = **外部进程对 PID 86608 发了 SIGKILL**。
- 本机同类记录：`hermes-cron-ops/references/launchd-sigkill-0byte-run-log-2026-06-17.md`（retail-sentiment 等多个 job 在 06-16/06-17 出现 launchd 偶发 SIGKILL，memory_pressure=1，重跑即好）。
- 与"启动期 0 字节 SIGKILL"是同一家族的变体：本例在运行 ~130s 后被杀（接近正常完成时刻 117s）。

**反驳证据 / 不确定点**
- launchd-sigkill 文档案例多为 0 字节 run_log（启动期即被杀）；本例是运行 130s 后被杀，模式略不同——更像是"运行中被 OS 选中"而非"启动期冲突"。
- 无法在不重现的情况下 100% 锁定发送者（需 dtrace/audit 捕获 18:47:24 的 signal 源）。

**验证方法**
- 在 18:45 时段手动跑 `pattern_selector.py`，同时 `sudo dtrace -n 'proc:::signal-send /args[1]->pr_pid==<pid>/ {trace(...)}`' 或 `log stream --predicate 'eventMessage CONTAINS "86608"'` 捕获 signal 发送者。
- 查 18:47:24 ±30s 的 `log show --predicate 'sender == "kernel" OR sender == "RunningBoard"'`。

---

### 候选 R2：运行期瞬时资源压力（事后快照无法排除）— 似然 ~30%

**支持证据**
- 脚本固有运行时长 ~117–130s（实测两次），窗口内资源占用持续偏高：
  - `pattern_selector.py` 对 **5530 只股票逐条** `SELECT ... WHERE ts_code=%s LIMIT 5`（5530 次往返）；
  - 827 个候选每个调 `calc_pnl_score` → `calc_pnl_score_detail`，其中 `_build_prototype_model(conn)` **每个候选都重建一次原型模型**（重复计算）；
  - 候选的 `get_stock_name`/`get_symbol` 又是 827×2 次单条查询。
- macOS jetsam 触发条件比 `kern.memorystatus_vm_pressure_level` 采样更敏感、更早；bursty 内存模式（一次性载入大量查询结果）可触发 jetsam 而事后 pressure 回落到 1。
- jetsam 日志"无 Python 记录"不完全等于"未被 jetsam 杀"——jetsam 日志记录策略/采样窗口可能漏掉瞬时事件。

**反驳证据**
- 事后 `vm_stat` 显示 ~13GB free；`pressure_level=1`。
- 重跑用同样数据同样代码成功，未复现 OOM。

**验证方法**
- 复现时在脚本各阶段 `print(os.environ...)` 或写 `resource.getrusage(RUSAGE_SELF).ru_maxrss)` 到 cron.log，绘制 RSS 随时间曲线；看 130s 时段峰值。
- 复现时并行 `memory_pressure` 轮询 + `log stream jetsam`。

---

### 候选 R3：mktemp 字面路径（潜在隐患，非本次直接死因）— 作为"级联放大器"似然 100% 存在，但作为"本次直接 SIGKILL 原因"似然 ~10%

**事实**
- wrapper 第 13 行 `mktemp "...<id>.XXXXXX.sh"`：macOS BSD mktemp 对 `template.XXXXXX.suffix` **不替换 X**（实测，见 `hermes-cron-ops` 坑 8a），返回字面路径。
- 全仓 ~43 个 wrapper 中：**仅 2 个已修**（`huben-forward-regular.sh`、`huben-forward-final.sh`，X 在末尾、无 `.sh` 后缀）；**其余 ~41 个仍是旧模板**（含本次 `9552b781...sh`）。
- 本次 run_log 339 字节、含 `Killed: 9` → **cmd_file 已被 cat heredoc 写入并执行**，证明 mktemp 本身**没有**在本次失败（不是经典 `File exists`→cmd_file 空→0 字节）。

**为何仍要修（级联链）**
- SIGKILL 不可被 trap 捕获 → `trap cleanup EXIT` 在被 SIGKILL 时**不执行** → 字面 cmd_file `...XXXXXX.sh` 残留 → **下次 cron 启动** `mktemp` 撞 `mkstemp failed: File exists` → cmd_file="" → wrapper 早退 → 0 字节失败（经典坑）。
- 即：R1/R2 的偶发 SIGKILL 会**必然触发** R3 的确定性二次失败。修 R3 切断级联。

**验证方法**
- `ls -la /var/folders/*/T/hermes-cron-9552b781*.sh 2>/dev/null` 看是否残留字面文件（本次 SIGKILL 后极可能残留）。
- 改模板后 `mktemp -u "...XXXXXX"` 应返回随机串（如 `FrfNUz`）而非字面 X。

---

### 候选 R4：psycopg 连接被强制断开 — 似然 ~5%（基本排除）

**证据**
- pattern_selector.py 用 `psycopg.connect(DB_DSN)` 开一条主连接，全程持有；`calc_pnl_score` 走 `get_conn()/put_conn()` 连接池（单线程顺序复用，非连接风暴）。
- DB 断连会抛 `psycopg.OperationalError` → 产生 Python traceback，而非 bash `Killed: 9`。本例无 traceback。
- wrapper timeout=1200s，130s 被杀不符合任何 idle/超时模式。

**结论**：不可能是直接死因。但长连接持有 130s 仍值得关注（见 R2 资源压力）。

### 候选 R5：Hermes cron runner 主动杀进程 — 似然 ~5%

**证据**
- runner timeout=1200s（jobs.json 实测），130s 远未超时，不应主动杀。
- runner 有 stale-PID lock 机制（`HERMES_CRON_STALE_PID ... cleaning`），但那是 wrapper 级报错，与"python 子进程被 signal 9"指纹不符。

**验证方法**：查 runner 源码是否有进程组 SIGKILL 逻辑；查 18:45 是否有同 job_id 重叠 PID。

---

## 2. 治理方案 A / B / C（明确取舍）

### 方案 A — 核心韧性（最小改动，低风险）★ 推荐【必做】

| 子项 | 做法 | 解决什么 | 风险 |
|---|---|---|---|
| A1 wrapper 外层重试 | wrapper 在 `/bin/bash "$cmd_file"` 后判断 `rc==-9`（或 `-9`/`137`），自动 sleep 30s 后重试 1 次，仍失败才退出非零 | 偶发 SIGKILL 自愈，MTTR→0 | 极低；仅加几行 bash |
| A2 分阶段观测日志 | pattern_selector.py 在扫描/评分/写入三段开头各写 `print(f"[STAGE] ... rss={ru_maxrss}KB t={elapsed}s")` 到 cron.log | 下次失败能定位被杀在哪个阶段；证伪/证实 R2 | 极低；纯 print |
| A3 SIGTERM 优雅退出 | pattern_selector.py 注册 `signal.signal(SIGTERM, handler)`：收到 SIGTERM 时 flush 日志、写 `[KILLED] stage=... by SIGTERM` 标记后退出 | **若实际是 SIGTERM（而非 SIGKILL）可捕获**；即便对 SIGKILL 无效，也无害 | 低；handler 只做 flush+标记 |
| A4 失败分级告警 | cron job delivery 已是 `mode=errors`（jobs.json 实测），确认飞书通道对 `-9` 触发告警；无需改 | 主公及时知情 | 无 |

**A 能解决**：偶发 SIGKILL 后**自动重试自愈**（覆盖 ~80% 场景）+ 下次有诊断数据。
**A 不能解决**：不能阻止 SIGKILL 本身发生；若重试时仍被杀则失败暴露。
**关键纠正**：A3 对 **SIGKILL 无效**（SIGKILL 不可捕获），仅对 SIGTERM 有效。Brief 原"A 捕获 SIGKILL"表述需更正。

---

### 方案 B — 结构性修复（中等改动）★ 推荐拆分为 B-mktemp【必做】+ B-perf【可选】

#### B-mktemp — 批量修 wrapper mktemp 模板（机械、可回滚、高价值）★ 必做

- 对 ~41 个仍是 `...XXXXXX.sh` 的 wrapper，统一改为 `...XXXXXX`（X 放末尾、去 `.sh` 后缀），与已修的 `huben-forward-regular.sh` 对齐。
- **解决**：切断"SIGKILL → 字面残留 → 下次 File exists → 0 字节"级联（R3）。这是**确定性隐患**，与本次 SIGKILL 是否由 mktemp 引起无关——只要偶发 SIGKILL 存在，R3 必然被触发。
- **风险**：低。改动机械（每文件 1 行），`/bin/bash "$cmd_file"` 不依赖 `.sh` 后缀。需清残留 + 逐个 `cronjob run` 回归。
- **范围**：仅改 `~/.hermes/scripts/cron/no_agent/*.sh` 第 13 行附近，不动 hermes 源码、不动 jobs.json。

#### B-perf — 缩短 SIGKILL 暴露窗口（逻辑改动，中风险）★ 可选（建议作为第二期）

- 目标：把 ~117–130s 运行窗口缩短，减小被 OS 选中的概率窗口。
- 候选优化（按收益/风险排序）：
  1. **缓存原型模型**：`_build_prototype_model(conn)` 结果对所有候选相同，改为构建一次传参复用（需改 `calc_pnl_score_detail` 签名加可选 `prototype_model=None`，向后兼容）。
  2. **批量扫描**：5530 只逐条 `get_recent_daily` 改为一次性 `SELECT ... WHERE trade_date <= %s ORDER BY ts_code, trade_date DESC` 后内存分组（最大收益，但内存占用上升——需与 R2 权衡）。
  3. **批量 name/symbol**：候选的 `get_stock_name`/`get_symbol`（1654 次查询）合并进 `enrich_candidates_with_sector` 已有的 `stock_basic` 批查。
- **注意（重要兼容性陷阱）**：pattern_selector.py 用 **psycopg v3**（`import psycopg`），而 `calc_pnl_score_detail` 期望 **psycopg2** 连接（类型标注 `psycopg2.extensions.connection`）。**不要**贸然把主连接 `conn` 透传给 `calc_pnl_score`——版本/类型不兼容，需青龙先验证或维持各自连接路径。原型模型缓存、批量扫描**不跨越此边界**，较安全。
- **风险**：逻辑改动需 dry-run 对比入选结果一致；批量扫描会增加内存峰值（与 R2 相悖，需测 RSS）。
- **回滚**：git revert 单文件。

---

### 方案 C — 兜底 watchdog（高复杂度）△ 列为可选第二期，本期不做

- 前置 pre-flight：cron 启动前检测 `pressure_level`、RunningBoard 状态，压力高则延迟启动。
- 后置 auto-retry daemon：cron-heal-watcher 增强，自动补跑 exit=-9 的 job。
- 飞书告警分级：单次失败→静默补跑；连续失败→告警主公。
- **不推荐本期做**的原因：A1 的 wrapper 内重试已覆盖大部分"自动自愈"需求；C 引入新 daemon/新逻辑，复杂度与收益不匹配，且 pre-flight 检测对"瞬时、事后回落"的 R1/R2 无预测力。

---

## 3. 推荐执行组合与理由

**本期落地 = A（全部）+ B-mktemp（全部）**；B-perf 与 C 列为观察期后再定。

理由：
- A1（wrapper 重试）是对"不可阻止的 OS 级 SIGKILL"最直接、最低风险的韧性手段——偶发一次就自愈，当日产出不受影响。
- B-mktemp 切断确定性级联隐患，改动机械、可回滚，与 A 互不依赖。
- 两者都满足"低风险、可回滚、可验证"不变量，且**组合后即使 R1/R2 再次发生，表现也降级为"重试一次即恢复、无二次 File-exists 失败、有阶段日志可查"**。
- B-perf 涉及跨 psycopg 版本边界与逻辑改动，留作观察期数据（A2 的 RSS/阶段日志）出来后再评估，避免本期引入新风险。

**预期效果**：单次偶发 SIGKILL → wrapper 自动重试成功 → 当日产出正常 → 主公无感。剩余风险见第 6 节。

---

## 4. 验证设计

### 4.1 复现（确认根因归属）
- 在 **18:45 时段**手动跑：`cd ~/.hermes && PYTHONPATH=~/.hermes skills/SupremeFormless/venv/bin/python skills/SupremeFormless/stock_pool/pattern_selector.py`。
- 并行监控：
  - `log stream --predicate 'eventMessage CONTAINS "jetsam" OR sender == "RunningBoard"' --info`（捕获 OS 杀进程事件）
  - `sudo dtrace -n 'proc:::signal-send /args[1]->pr_pid == <python_pid>/ { printf("sender=%s signal=%d", execname, args[2]); }'`（锁定 signal 发送者——若可获 sudo）
  - 脚本内每阶段 `ru_maxrss` 输出（证伪/证实 R2 瞬时压力）
- **判定**：若复现 SIGKILL 且 dtrace 显示 sender=kernel/jetsamd → 坐实 R1/R2；若 RSS 在被杀时刻飙升 → 偏向 R2。

### 4.2 证伪（逐假设排除）
- **R3 mktemp 直接致因**：已证伪（run_log 339B 非零）。改模板后跑一周，预期 SIGKILL 仍可能偶发（因 R1/R2 是 OS 级）→ 证明 mktemp 非直接因。
- **R2 瞬时 OOM**：加 A2 阶段 RSS 日志后，若多次运行 RSS 峰值远低于物理内存阈值且仍偶发 SIGKILL → 倾向 R1；反之倾向 R2。
- **R5 runner 杀进程**：查 runner 源码无进程组 SIGKILL 逻辑 + 130s < 1200s timeout → 排除。

### 4.3 回归（A + B-mktemp 上线后）
- **A1 重试**：人为 `kill -9 <python_pid>` 模拟 SIGKILL，观察 wrapper 是否自动重试并最终 `HERMES_CRON_OK`。
- **B-mktemp 批量**：改完每个 wrapper 后 `mktemp -u "...XXXXXX"` 返回随机串（非字面 X）；`find /var/folders -name "hermes-cron-*.XXXXXX.sh"` 无新残留。
- **一周统计**：记录形态选股及受影响 wrapper 的 exit_code / duration 分布；目标：无 0 字节 File-exists 失败；偶发 SIGKILL 被 A1 自愈（cron output 仍 ok）。

---

## 5. 派青龙执行清单（按推荐组合 A + B-mktemp）

> 朱雀不执行。以下为青龙落地清单。每项含：改哪个文件 / diff 方向 / 验证 / 回滚。

### 模块 A1 — wrapper 外层重试（文件：本次 1 个，可推广）

**文件**：`~/.hermes/scripts/cron/no_agent/9552b781-3306-4561-b86e-0ee6cb573aa5.sh`

**diff 方向**（不写完整代码，只指方向）：
- 第 23–26 行 `/bin/bash "$cmd_file" >"$run_log" 2>&1; rc=$?` 之后，插入重试块：**当 `rc` 等于 `-9`（或十进制 137）时**，`echo "[RETRY] exit -9, retrying once in 30s" >> "$run_log"`，`sleep 30`，重新执行同一条 `/bin/bash "$cmd_file"`，覆盖 `rc` 与 `elapsed`。最多重试 1 次（避免长任务叠跑）。
- **不要**对 `rc==0` 或正常业务错误码（非 -9）重试。
- 推广建议：此重试块可作为通用片段，但本期**只先上形态选股 1 个**验证一周，确认无误伤后再批量推广（避免一次性改 ~41 个 wrapper 引入回归）。

**验证**：`kill -9` 模拟 → wrapper 日志出现 `[RETRY]` 且最终 `HERMES_CRON_OK pattern-selector` → cron output status=ok。

**回滚**：`git checkout` 该单文件，或删除插入的重试块。

---

### 模块 A2 — 分阶段观测日志（文件：1 个）

**文件**：`~/.hermes/skills/SupremeFormless/stock_pool/pattern_selector.py`

**diff 方向**：
- 在 `run()` 函数内三处关键点各加一行 print（写 stdout → 被 `>> cron.log` 捕获）：
  1. 扫描循环开始前（`# 1. 全市场扫描` 之前）：`[STAGE] scan_start rss={ru_maxrss}KB`
  2. 评分循环开始前（`# 2. 全量补算` 之前）：`[STAGE] score_start n_candidates={len} rss=... elapsed=...`
  3. 写入前（`# 4. 写入` 之前）：`[STAGE] write_start rss=... elapsed=...`
- `ru_maxrss` 取法：`import resource; resource.getrusage(resource.RUSAGE_SELF).ru_maxrss`（macOS 单位 KB）。
- **不改任何业务逻辑**，仅插 print。

**验证**：跑一次，`tail logs/pattern_selector/cron.log` 应见三行 `[STAGE]`；下次若再 SIGKILL，最后一行 `[STAGE]` 即被杀阶段。

**回滚**：删除新增 print 行。

---

### 模块 A3 — SIGTERM 优雅标记（文件：1 个，同 A2）

**文件**：`~/.hermes/skills/SupremeFormless/stock_pool/pattern_selector.py`

**diff 方向**：
- 在 `run()` 顶部注册 `signal.signal(signal.SIGTERM, lambda *_: (print("[KILLED] by SIGTERM", flush=True), sys.exit(130)))`。
- **明确注释**：此 handler 对 SIGKILL 无效（SIGKILL 不可捕获）；仅覆盖"若是 SIGTERM"的情境并留痕。
- 不注册 SIGKILL（无意义）。

**验证**：`kill -TERM <pid>` 时 cron.log 出现 `[KILLED] by SIGTERM`。

**回滚**：删除 signal 注册行。

---

### 模块 B-mktemp — 批量修 wrapper 模板（文件：~41 个）

**目标文件集**：`grep -lE 'mktemp.*\.XXXXXX\.sh' ~/.hermes/scripts/cron/no_agent/*.sh` 列出的全部（排除已修的 huben-forward-regular / huben-forward-final）。

**diff 方向**（每文件 1 行）：
- 将 `mktemp "${TMPDIR:-/tmp}/hermes-cron-<token>.XXXXXX.sh"` 中末尾的 `XXXXXX.sh` 改为 `XXXXXX`（即去掉 `.sh` 后缀、保证 6 个 X 在模板最末尾）。
- 与 `huben-forward-regular.sh` 第 13–15 行已验证的写法对齐（可加同样注释 `# macOS mktemp requires X's at end of template; .sh suffix breaks randomization`）。

**前置清理（重要）**：批量改之前先清所有字面残留：
```
find /var/folders -name "hermes-cron-*.XXXXXX.sh" -type f 2>/dev/null
# 确认无误后 rm -f 这些字面文件
```
（SIGKILL 不可 trap，本次失败极可能已留下 `hermes-cron-9552b781...XXXXXX.sh` 残留，必须清掉。）

**验证**（每文件）：
- `mktemp -u "${TMPDIR:-/tmp}/hermes-cron-<token>.XXXXXX"` 返回随机串（如 `aB3xY9`），**不含字面 X**。
- 改完后 `grep -lE 'mktemp.*\.XXXXXX\.sh' ~/.hermes/scripts/cron/no_agent/*.sh` 应**无输出**。
- 抽样对形态选股 + 2–3 个其他 job `cronjob action=run job_id=<id>` 补跑，确认 `silent/ok` + `find /var/folders -name "hermes-cron-*"` 无 `.XXXXXX.sh` 残留（trap 正常清理）。

**回滚**：`git checkout ~/.hermes/scripts/cron/no_agent/`（这些 wrapper 应已在 git 管控下；若否，改前先 `cp -r` 备份到 `incidents/2026-06-17-I001-wrapper-backup/`）。

**注意**：B-mktemp 与 A1 推广互不依赖，可并行；但建议 B-mktemp 先全量上线（切断级联），A1 推广观察一周后再扩。

---

## 6. 剩余风险与不变量声明

**剩余风险（无法 100% 消除）**
1. **OS 级 SIGKILL 本身无法阻止**：R1/R2 是本机已观察的固有行为，A+B 只能"自愈+观测+缩短窗口+切断级联"，不能保证零发生。
2. **A1 重试若在重试窗口内再次被杀**：仍会失败暴露（但概率为单次²，极低）。
3. **B-perf 未做**：~117s 长窗口仍在；若后续 A2 日志显示 RSS 峰值高（偏 R2），应在第二期做 B-perf 缩窗。
4. **dtrace 需 sudo**：复现实验若主公机器无 sudo，无法锁定 signal 精确发送者，R1 vs R2 只能靠 RSS 日志间接区分。

**不变量遵守**
- 朱雀不执行：本文档无任何已落地改动，全部为方案。
- 可验证：每模块均给出客观判定标准（mktemp 返回随机串、`[STAGE]` 日志、`[RETRY]` 自愈、cron output ok）。
- 可回滚：每模块均为单文件/单行改动，git checkout 或备份还原。
- 低风险优先：A > B-mktemp > B-perf > C，本期只做 A + B-mktemp。
- 不假设 100% 修复：已在第 6 节明确剩余风险。

**建议观察期**：A + B-mktemp 上线后观察 1 周（≥5 个交易日形态选股执行）：
- 若 0 次 SIGKILL 或偶发被 A1 自愈 → 收口。
- 若仍多次 SIGKILL 且 A2 日志显示 RSS 飙升 → 第二期做 B-perf（原型模型缓存 + 批量扫描）。
- 若复现实验锁定 sender=kernel/jetsamd → 第二期评估 C 的 pre-flight（但对瞬时压力预测力有限，可能仍不划算）。

PLAN_READY
