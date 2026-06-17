---
name: hermes-cron-ops
description: 大象手动⽇常 cron 运维——故障排查、补跑、产出核验。与玄武的自动愈合不同，本 skill 是面对主公直接指令、主动按需执行的诊断-修复-验证闭环。覆盖场景：主公问"今天哪些未正常跑的补跑一次"、主公问"今天爬虫跑了多少数据"。
---

# Hermes Cron Ops — 大象手动运维

## 角色边界

你是大象(main)，主公开口后才动手。不做自动巡检（那是玄武的事），不做代码修复（那是青龙/朱雀的事），不做 Wiki 编译（那是玄武的事）。

你只做三件事：

1. **诊断** — 查出哪些任务今天出错、为什么错、可否直接补跑
2. **补跑** — 用 `cronjob(action='run')` 直接跑一遍失败的任务
3. **核验** — 确认补跑结果，以及回答"今天爬虫/任务产出如何"

## 触发条件

主公明确问以下任何一类问题即加载本 skill：

- "今天有哪些未正常跑的任务而且没补跑过的，补跑一次"
- "今天爬虫运行正常吗？分别爬了多少"
- "今天 XX 任务跑成功没"
- "检查下今天的 cron 运行情况"

## 工作流：诊断 + 补跑

### 1. 列出所有 cron job，定位今天失败的

```bash
cronjob(action='list')
```

筛选条件（人工判断）：
- `last_status="error"` AND
- `last_run_at` 在今天日期范围内 AND
- `enabled=true`（已禁用的不用管）
- 排除定时任务正常未到时间的（今天还没跑到点的不算失败）

### 2. 检查是否已补跑

每个失败任务检查 cron output 目录：

```bash
ls -lt ~/.hermes/cron/output/<job_id>/*.md | head -2
```

- 如果今天有多于一条记录（首条是原始失败，第二条是补跑），需看第二条的状态
- 如果只有一条记录 → 未补跑过

### 3. 分析失败原因

读 cron output 的最新 .md 文件：

```
Status: script failed
Script exited with code N
--- output_tail ---
<实际错误信息>
```

常见错误类型及处理：

| 错误 | 含义 | 处理 |
|---|---|---|
| `exit_code=2` + `can't open file '...scripts/crawlers/xxx.py'` | no_agent 相对路径陷阱 | 加 `cd "$HERMES_HOME"` 后补跑（但补跑前先试 `cronjob run` 确认是否自动修复了） |
| `HERMES_CRON_STALE_PID ... cleaning` + `exit_code=1` | 残留 pid lock | 直接补跑即可（launcher 会清 stale pid） |
| `exit_code=-9` + `CDP 端口未监听` | 浏览器 fallback 不可用 + 进程被 SIGKILL | 补跑试试（可能是偶发超时） |
| `exit_code=-9` + **run_log 0 字节** + **`/var/folders/.../T/hermes-cron-<job_id>.XXXXXX.sh` 残留** | **mktemp `template.XXXXXX.sh` 撞 File exists → cmd_file 失效 → 整链路 SIGKILL** | 详见下方「mktemp File exists 坑」+ `references/mktemp-residual-file-exists-2026-06-17.md`：清残留 + 补跑 |
| `exit_code=-9` + **run_log 0 字节** + **wrapper 不用 mktemp**（用 `date +%Y%m%d_%H%M%S` 或类似） | **macOS launchd 偶发 SIGKILL**（非 OOM，memory_pressure 正常；Python 启动期被 launchd 杀） | 手动跑同命令确认脚本 OK → 直接补跑；详见 `references/launchd-sigkill-0byte-run-log-2026-06-17.md`；同 fingerprint 一周 ≥3 次再立项 |
| `exit_code=-9` + **run_log 非零字节**（通常 200-500 字节，单行 bash 报 `<pid> Killed: 9`）+ **wrapper 用了 mktemp 且 X 未替换**（路径中字面出现 `XXXXXX`） | **wrapper mktemp 字面路径陷阱的第三种失败模式**（2026-06-17 形态选股 I001）：cmd_file 内容已成功 cat heredoc 写入并执行，但 Python 子进程在执行中被 SIGKILL；log 显示 bash 报告 `Killed: 9`（pid 来自 cmd_file 启动的 python） | **不是 mktemp File exists**（run_log 非空证明 cmd_file 写入成功）；先排除 OOM（`sysctl kern.memorystatus_vm_pressure_level=1` 即正常）；再判断是否 launchd 偶发 SIGKILL；同 fingerprint 立项阈值同上一行；**坑 8a 描述的"X 未替换 → File exists → cmd_file 空"只是该 fingerprint 的一种失败模式，不应作为唯一判定依据** |
| `exit_code=1` + `compile (rc=1)` + 审计未通过 | LLM 流水线编译失败 | 补跑重试（provider 临时问题可能自愈） |
| `Script timed out after Xs` | 超时 | 补跑试试（原耗时超限可能是偶发） |
| `exit_code=78` + health check FAILED | 健康检查红线过严 | 需青龙/朱雀修，不适合直接补跑 |

### 4. 补跑

```bash
cronjob(action='run', job_id='<job-id>')
```

- 对 no_agent 脚本，cron runner 会在后台启动
- 补跑结果会写入新的 output .md 文件
- **核验节奏（不要盲 sleep-then-check）**：用 log 大小判断任务状态，比单 sleep 更可靠
  ```bash
  # 0 字节 = wrapper 启动期被 SIGKILL（家族 A）或 mktemp 坑
  # > 0 字节且持续增长 = 任务在跑
  # 大小稳定 + output 目录新 .md = 任务完成
  ls -lt ~/.hermes/logs/cron/no_agent/<job_id>*.log | head -1
  ```
- **任务耗时估算（决定等多久再核验）**：
  - 快速任务（爬虫、cron 状态写库、简单脚本）：**等 30-60s**
  - 中等任务（每日信息汇总类，5min 量级，如 `daily_info_daily_cron.py`）：**等 3-5 min**——这步踩坑：30s+60s 看不到 output 容易误判
  - 长任务（虎贲转发 3000s/12600s）：派工后等飞书推送，不要等 output
- **长任务补跑铁律**：派 1 次补跑后**至少等 10 min** 再考虑派第 2 次——家族 A SIGKILL 会在短窗口内连发，连派反而全失败（详见 pitfall 2a）
- 详细 recipe：`references/task-state-polling-replay-2026-06-17.md`

### 5. 核验补跑结果

```bash
cat ~/.hermes/cron/output/<job_id>/<newest-file>.md
```

"silent (empty output)" = **成功**（no_agent 脚本成功时静默退出，失败才报错）

"script failed" = 仍然失败，需要升级。

### 6. 汇总报告

给主公的格式：表格列出每个任务 + 状态（✅成功/🔴失败/🔄运行中）+ 原始失败原因 + 备注。

## 工作流：回答爬虫运行状况与数据量

这是独立的子任务。当主公问"今天爬虫运行正常吗？爬了多少"时，需要查多个数据源。

### 爬虫分类

```
综合爬虫（统一引擎, crawl-01~06）：superformless 爬虫
专题爬虫：
  - 散户情绪午间 (retail-sentiment-a-share-1210)
  - 散户情绪晚间 (retail-sentiment-a-share-1700)
  - GitHub AI热点 (github-ai-hotspots-1520)
  - 星选资讯分析 (9cc9f901-...)
```

### 数据源

| 爬虫类型 | 数据源 | 查找方法 |
|---|---|---|
| 综合爬虫 | `~/.hermes/logs/system_crontab/crawl-XX-XXX.log` | `grep -oE '入库 [[:digit:]]+ 条'` 去重后求和 |
| 散户情绪 | Wiki编译: `.../finance/compiled/散户情绪/YYYY-MM-DD.md` | 看 head 的"数据范围"行 |
| 散户情绪原始数据 | `.../finance/raw/散户情绪/YYYY-MM-DD_<window>.json` | `python3 -c "import json; d=json.load(open(f)); ..."` 遍历 keys |
| GitHub AI热点 | Wiki编译: `.../ai/compiled/09-AI热点与信息/YYYY-MM-DD.md` | 文件存在 = 有产出；0 行 = 可能今日无数据 |
| 星选资讯分析 | cron output .md（silent = 成功） | |

### 入库量去重

no_agent wrapper 的输出日志中的"入库"字样会出现两次（阶段日志 + wrapper 尾部 summary），需要 `sort -u` 后求和。

```bash
grep -oE '入库 [[:digit:]]+' <logfile> | grep -oE '[0-9]+' | sort -u | paste -sd+ - | bc
```

### 汇总格式

给主公的表格：
- 爬虫名称 + 时段
- ✅/❌/⏳ 状态
- 入库条数（纯数字 + 单位"条"）
- 备注（如"补跑写入/待晚间运行"）

## 工作流: Incident 完整生命周期（立项 → 派朱雀 → 派青龙 → 验收 → Crystallize 收口）

当单次 cron 故障升级为需要结构化治理的事件（连续失败 / OOM / 不可恢复 / 主公明示立项），按"大象立项 → 朱雀方案 → 青龙执行 → 大象验收 → Crystallize 收口"链式治理。完整模板见 `references/incident-lifecycle-2026-06-17.md`。

### 何时升级为 Incident

满足以下任一即升级：

1. **主公明示"立项"**（最优先信号，主公意图明确）
2. **同执行角色同任务连续失败 ≥3 次**（AGENTS.md 红线 9 → 派朱雀复盘）
3. **根因不清 + 跨模块（cron + 业务脚本 + DB + 飞书）**
4. **修复涉及 ~10+ 文件批量改动**（结构性变更）
5. **同 fingerprint 一周 ≥3 次偶发**（按各陷阱升级阈值）

### 链式治理四步

| 步 | 角色 | 任务 | 产出 |
|---|---|---|---|
| 1. 立项 | 大象 | 事实勘察（不修不 commit） | `incidents/YYYY-MM-DD-I<NNN>-<short-name>.md`（事实链 + 已排除 + 待评估 + Brief + 不变量 + 下一步）|
| 2. 方案 | 朱雀 | 根因 + 治理 A/B/C + 验证 + 派青龙清单 | `incidents/...zhuque-plan.md`（末行 `PLAN_READY`）|
| 3. 执行 | 青龙 | 按清单落地 + review_gate + commit | N 个 commit（按方案拆 commit）|
| 4. 验收 | 大象 | git log 对账 + grep 验证 + 识别超规改动 + Crystallize | 立项文档 status=closed（满足关闭条件后）|

### 大象验收 checklist（必做）

```bash
# 1. 静态检查
bash -n <改的 wrapper>
python3 -c "import ast; ast.parse(open('<改的 .py>').read())"

# 2. grep 验证（按方案 §验证 项）
grep -L 'XXX' ~/.hermes/scripts/cron/no_agent/*.sh   # 应为空
grep 'XXX' ~/.hermes/.../file                        # 应有命中

# 3. 抽样回归
cronjob action=run job_id=<job_id>
ls -lt ~/.hermes/cron/output/<job_id>/*.md | head -2  # 看 silent/ok

# 4. commit 对账（关键：识别超规改动）
git log --oneline -<N>                                # 看 N 个 commit 是否都在 brief 范围内
```

**超规改动处理**：发现 brief 之外 commit → 明确标出 → 报主公决策（A 接受 / B 回滚 / C 不处置）。不要默认吞下——2026-06-17 I-001 实测：青龙顺带修 cron-heal-watcher 死引用（合理）但应先报大象。

### Crystallize 收口（链式治理硬步骤，不可跳）

按主公 2026-06-15 决策"每次任务无论成败都结晶"——立项执行后必须 Crystallize，分三步走：

```bash
# 步 1: 写知识 atoms（domain 三选一：supremeformless / process / infra）
python3 -m skills.rainevo.cli crystallize \
  --task "I-NNN <短描述>：<主要改动 1> + <主要改动 2>" \
  --verdict pass \
  --conclusions "1.<关键认知 1>;2.<关键认知 2>;3.<关键认知 3>;4.<关键认知 4>;5.<关键认知 5>" \
  --domain infra

# 步 2 + 3: auto_confirm + retry_pending（routing-brain Pitfall 54 三步管道）
python3 -m skills.rainevo.cli auto_confirm
python3 -m skills.rainevo.cli retry_pending
```

`--conclusions` 应包含：①根因核心认知 ②已根治 commit ref ③防范/治理措施 ④剩余风险 ⑤可推广条件。5 条以内，每条 <100 字符，semicolon 分隔。

**SKILL 状态过期检查**（Crystallize C2/C3 类型必做）：

```bash
# 查找过时描述（落地后这些"未修 / 待修 / 立项派"应改成"已根治 / 已修 / 已落地"）
grep -nE '未修|立项派|待修|haven.t been' <skill>.md

# 悬空引用检查（reference 文件指针是否真实存在）
grep -nE 'references/.+\.md' <skill>.md | xargs -I{} test -f {}
```

**立项文档收口**（C5 类型）：在 `incidents/...md` 末尾追加 §9-§12：
- §9 执行回执（commit 清单 + 验证结果）
- §10 观察期（起算 + 截止 + 跟踪机制 + 大象巡检节点）
- §11 关闭条件（5 项全满足才改 status=closed）
- §12 本次未做但需跟踪的事项（B-perf / A1 推广 / C watchdog 等触发条件 + 升级路径）

### 关键不变量

- **大象不修不 commit** — 立项 + 验收 + 收口 + 派工是核心
- **朱雀不执行** — 根因 + 方案是核心；config.yaml 已禁用 execution/delegation/messaging/computer_use/cronjob/memory
- **青龙按清单落地** — 不超规，发现新问题先停报大象
- **Crystallize 是硬步骤** — 不可跳过；不结晶 = 知识库漏
- **观察期内不关 incident** — 5 项关闭条件全满足才 status=closed
- **立项文档 frontmatter status: open**（观察期内不改）

---

## 重要陷阱

1. **no_agent 静默退出=成功** — `silent (empty output)` 不是失败，是正常行为。成功时不发推送，失败才报。
2. **cronjob(action='run') 立即返回** — 不会等待任务跑完。核验用 **log 大小轮询**（见 §4 补跑节奏）+ output 目录变化判断，**不要盲 sleep-then-check-output**。中等任务（5min 量级）必须等 3-5 min。
2a. **不要在 < 10 min 内派同 job 多次补跑**（2026-06-17 每日信息汇总 20:30 实战）— 第一次补跑仍在跑（脚本 5min 耗时）时，30s+60s 看到 log 0 字节就误判"没跑"派第二次。后果：
   - 第二次补跑撞家族 A SIGKILL（launchd 偶发杀）
   - 残留 cmd_file 增多
   - 飞书可能收到冗余摘要
   - **修复节奏**：用 log 大小 polling（0 字节=未启动/> 0 字节=在跑/稳定+output 目录新 .md=完成），不要只 sleep。如果 log 持续 0 字节 > 5 min 才考虑派第 2 次，且派前先清残留 cmd_file 防级联（pitfall 8a R3）
3. **cron 常有多条记录在同一天** — huben-forward-regular 每 2h 跑一次，只看最新那条的 `last_status`。
4. **虎贲类任务超时正常** — huben-forward-regular 超时 3000s，huben-forward-final 超时 12600s，部分转发超时是设计行为（`rc=124` 被 normalize 为 0）。
5. **补跑时不要同时起多个同类型长任务** — huben-forward-regular 已有 17:00 定时任务在跑，17:55 再补跑一版，两个进程可能冲突。
6. **爬虫入库量查证顺序** — 先看 cron output status → 再看 system log → 最后查数据文件。cron output silent 不代表无产出，要看日志 detail。
7. **mktemp 模板已全仓根治**（commit 97c6f78d, 2026-06-17）：全仓 43 个 no_agent wrapper（41 个本次修 + 2 个 huben 之前修）已统一为 `XXXXXX` 末尾模板。排查 mktemp File exists 错误时仍需 `grep mktemp ~/.hermes/scripts/cron/no_agent/*.sh` 确认当前状态——但预期不再有 `.XXXXXX.sh` 旧模板。残留文件清理仍需手动（trap 不清上轮残留）。
8. **wrapper 已修但旧错误信息仍在 cron output** — 改 wrapper mktemp 后，旧进程残留的 `...XXXXXX.sh` 文件**不会自动删除**（只 trap 当前进程的 cmd_file）；下次跑仍可能撞 File exists。**修复完必须清残留**：`ls -la ${TMPDIR:-/tmp}/hermes-cron-<job_id>.* 2>/dev/null | grep -v "^d"` 看遗留文件，手动 `rm`。
8a. **macOS BSD mktemp 在 `template.XXXXXX.suffix` 模式下不替换 X**（实测，非文档行为）— macOS `/usr/bin/mktemp` 对 `hermes-cron-<id>.XXXXXX.sh` 模板**不替换 X**，返回字面路径 + 创建字面文件名（size=0）。`XXXXXX` 在末尾（无后缀）才会正常替换为 `FrfNUz` 等随机串。这导致 ~30 个未修 wrapper 每次跑都用**完全相同的字面路径**，上一轮残留 → 下一轮 `mkstemp failed: File exists` → cmd_file="" → 整 wrapper SIGKILL。**唯一可靠的 fingerprint**：
   - `exit_code=-9`（看似 OOM/SIGKILL，实际是 wrapper 早期退出）
   - `run_log` 0 字节（wrapper 失败在 echo 之前）
   - 残留文件 `/var/folders/.../T/hermes-cron-<id>.XXXXXX.sh` **字面 X 未替换**（ls 一下就知道）
   - 文件 size = 0（未写入）或 = 293 字节（cat heredoc 写入了但 trap 没清）两种情况
   - **应急**：清残留 + `cronjob run job_id` 补跑
   - **根治**：批量改 wrapper 模板 `XXXXXX.sh` → `XXXXXX`（X 放末尾、去 .sh 后缀），**已根治**（commit 97c6f78d, 2026-06-17）：全仓 41 个 wrapper 统一修为 `XXXXXX` 末尾模板，实测新格式每次生成唯一随机路径
   - 完整 recipe 见 `references/mktemp-residual-file-exists-2026-06-17.md`
   - **R3 级联放大器机理**（2026-06-17 I-001 实战新增）：mktemp 字面路径是**双重身份**——
     1. **直接死因**（~10%）：`mktemp File exists` → cmd_file 空 → wrapper 早退 → 0 字节失败
     2. **级联放大器**（~100% 触发率）：**SIGKILL 不可 trap**（家族 A/B 都触发）→ `trap cleanup EXIT` 不执行 → 字面 cmd_file `...XXXXXX.sh` 残留 → **下次 cron 启动** `mktemp` 撞 `mkstemp failed: File exists` → cmd_file=\"\" → wrapper 早退 → 0 字节失败（确定性的二次失败）
     - 即：家族 A/B 的偶发 SIGKILL（launchd / OOM）会**必然触发**家族 C 的确定性二次失败
     - **不修 R3 的后果**：A1 wrapper 重试只解决家族 A/B 的一次自愈；如果重试时仍被杀 → 残留字面文件 → 下次 cron 启动必撞 File exists → 0 字节失败
     - **修 R3 的策略**：批量改 `XXXXXX.sh` → `XXXXXX`（X 末尾、去后缀），**所有 cron 一次性根治**（2026-06-17 I-001 一次改 41 个 wrapper）→ 切断级联
     - **不变量**：A1（重试）+ R3 修 mktemp 必须**组合**——只做 A1 不做 R3 = 仍然级联失败；只做 R3 不做 A1 = 单次 SIGKILL 仍会暴露
     - **实战案例**：`references/incidents-2026-06-17-I001-pattern-selector-sigkill.md` §0.4 / §R3 / §B-mktemp
   - **2026-06-17 每日信息汇总边界澄清**：如果 wrapper mktemp 模板是 `prefix.XXXXXX`（**X 在末尾无后缀**，合法模板），且残留 cmd_file 后缀是 `0gl2i9`/`XIw2J7` 等**真随机串**（不是字面 `XXXXXX`），则**不是 mktemp 坑 8a**，而是家族 A launchd 偶发 SIGKILL。修法是 wrapper 加 A1 retry（pitfall 14）+ 清残留，**不要改 mktemp 模板**。判别指纹：log 0 字节 + 残留 cmd_file 字节数 = heredoc 实际命令长度（如 143 字节）→ wrapper 在 cat heredoc 完成后被 SIGKILL；这正是家族 A 在合法 mktemp 模板下的特征。
   - **2026-06-17 形态选股 I001 补充**：`X 未替换` 不只导致 File exists 一种失败模式，另一种是 cmd_file 内容已 cat heredoc 写入并执行，但 cmd_file 启动的 Python 子进程被 SIGKILL（log 200-500 字节含 bash `Killed: 9`）。诊断时不能只凭"X 未替换"就判定为 mktemp File exists 坑——必须先看 run_log 大小再分诊。详见诊断表对应行。
8b. **`exit -9` 分两家族：A = 0 字节 + 启动期被杀；B = 非零字节 + 运行中段被杀** — 看到 `Killed: 9` 指纹时**先看 run_log 字节数**：
   - **家族 A：0 字节 + 启动期被杀**（经典 launchd-sigkill 案例）→ 先 `grep mktemp wrapper.sh` 确认 wrapper 是否真用 mktemp。如果不用 mktemp（直接用 `date +%Y%m%d_%H%M%S` 命名 run_log / 写 PID 文件 / 完全不创建临时文件），走另一分支：**launchd 偶发 SIGKILL**。诊断步骤：① `grep mktemp` wrapper（确认非 mktemp）→ ② `sysctl kern.memorystatus_vm_pressure_level`（1 = 正常，非 OOM）→ ③ `log show --predicate 'eventMessage CONTAINS "jetsam"' --last 1h`（空 = 非 OOM）→ ④ 手动跑同命令（确认脚本 OK）→ ⑤ `cronjob run` 补跑。**升级阈值**：同 fingerprint（一周内 exit -9 + 0 字节 run_log + wrapper 不用 mktemp）≥3 次才立项；单次/偶发不升级。完整 recipe 见 `references/launchd-sigkill-0byte-run-log-2026-06-17.md`。
   - **家族 B：非零字节 + 运行中段被杀**（2026-06-17 I-001 形态选股 130s SIGKILL 实战新增）→ run_log 有 `Killed: 9` + bash 报子进程 PID 被 signal 9 杀（339 字节典型）+ 无 Python traceback + 同 wrapper 重跑即好 = **OS 级外部杀进程**。根因三候选：
     - **R1 launchd/RunningBoard 机会性 SIGKILL（~45%）**：本机已观察 `is not RunningBoard jetsam managed` 记录；非 OOM 的 kill 路径
     - **R2 运行期瞬时资源压力（~30%）**：见坑 13 — post-mortem 快照不能完全排除
     - **R3 mktemp 字面路径（~10% 直接 / 100% 级联放大器）**：见坑 8a 强化段
   - **诊断步骤（家族 B）**：① `grep "Killed: 9" <run_log>` 确认 bash 报告的子进程 PID（=被外部杀的 python）→ ② `log show --predicate 'eventMessage CONTAINS "<pid>"' --last 1h` 找 signal 源 → ③ `dtrace -n 'proc:::signal-send /args[1]->pr_pid==<pid>/ {...}'` 需 sudo 锁定 sender → ④ 复现时在脚本各阶段写 `ru_maxrss`（macOS 单位 KB）到 cron.log，看 130s 时段 RSS 峰值
   - **升级阈值**：家族 B 单次偶发不升级；同 fingerprint 一周 ≥3 次 + 候选根因未排清 → 立项派朱雀出 R1/R2 治理方案
   - **实战案例**：`references/incidents-2026-06-17-I001-pattern-selector-sigkill.md`（完整时间线 + R1/R2/R3 根因排序 + 4 模块治理清单 + 派工链）
9. **同一执行角色同一任务连续失败 ≥3 次 → 升级朱雀复盘**（AGENTS.md 红线 9）：虎贲连续 3 次失败（15:00 rc=127 + 17:00 rc=127 + 17:11 rc=-9 + 17:59 final rc=1）触发大象派朱雀出根因+根治方案，按 L4 特难分流。诊断到大象自己停手 → 派朱雀 → 大象派青龙执行。**完整链路模板（时间线 + 朱雀方案 A/B + 派工命令 + 2 件套）见** `references/huben-forward-rootcause-2026-06-16.md`
10. **长连接 + DB 操作的 cron → 必须先查"已发未 mark"孤儿**（2026-06-17 huben-forward-final 断连崩溃）：当 cron 流程是「外部副作用（HTTP POST） → DB mark」两步，且失败在 DB mark 阶段时，**外部副作用已经成功发出去**，但 DB 没记录。**最严重后果：下次 regular cron 会重复发**。诊断时必须并行查两源：
    - 读 forward log 找最后 N 条 "转发成功 db_id=X topic_id=Y" 的记录
    - 读 DB 查 `news_data.extended_fields->>'forwarded_to_huben'` 对这些 db_id 的状态
    - 不一致的 db_id = 孤儿，必须**先**手动 mark 防御（SQL 模板 + `forward_mark_recovered_by` 审计字段），**后**派青龙修根因。
    - 根因修复模式：mark 操作包 `_with_reconnect` helper（捕获 `psycopg.OperationalError/InterfaceError`，断连时新建短连接重试）+ 顶层 main() try/except OperationalError 兜底（标记 `partial_failure` 让 cron rc=0）。**完整模板**见 `references/huben-disconnect-recovery-2026-06-17.md`
11. **派 SF skill 脚本派工 brief 的 psycopg import 陷阱**：`forward_zsjx_to_huben.py` 等 SF 爬虫脚本里 `import psycopg` 是**各函数内部局部** import（1686/2017/2068/2186/2207 行），不是全局。brief 写 helper 代码时**不能**默认 `psycopg.OperationalError` 等符号全局可用，要在新函数内或 try 块前显式 `import psycopg`，否则 NameError。派工前先 `grep -n "^import psycopg\|^from psycopg" <target>.py` 确认 import 风格。
12. **silent (empty output) 状态文件可能是误报**（2026-06-17 实战，每日信息汇总 + 散户情绪同时踩坑）：
    - **症状**：no_agent 任务 status file 写 `silent (empty output)`，主公怀疑任务没跑。
    - **真相**：任务**实际跑成功了**——只是把内容写到 `stderr`（飞书卡片 JSON）+ 实际产出文件（wiki compiled / raw / state），**stdout 是空的**，所以 cron runner 标 silent。
    - **真实案例**：
      - `retail-sentiment-a-share-1700`：stdout 空，但 stderr 有 `{"ok": true, "raw_path": ..., "compiled_path": ..., "llm_ok": true}`，compiled 文件 50 KB 已写入
      - `d2a1df47-...`（每日信息汇总 12:25）：stdout 空，但 stderr 有完整飞书卡片 JSON（含 12 章节 + 完整日报路径），compiled 37 KB 已写入
      - 两个任务 `last_delivery_error: null`（飞书投递无错）但 `status: silent (empty output)`（runner 误报）
    - **排查流程**（silent 时**先**走这个，不要直接判失败）：
      1. **查实际产出文件**：wiki compiled 路径 `~/.hermes/skills/rainevo/memory/MacClaw/finance/compiled/<category>/YYYY-MM-DD.md`（散户情绪/每日信息汇总/...）存在 + mtime 合理 = 任务成功
      2. **查 `last_delivery_error`**：从 `~/.hermes/cron/jobs.json` 读，null = 飞书已发；非 null = 投递失败
      3. **查 stderr/run_log**：`~/.hermes/logs/cron/no_agent/<job_id>_<timestamp>.log` 的 stderr 段（飞书卡片 JSON / `{"ok": true, ...}`）
      4. **查 raw 数据**：`~/.hermes/skills/rainevo/memory/MacClaw/finance/raw/<category>/YYYY-MM-DD_<window>.json` 看 `ok/llm_ok/compiled_path` 字段
    - **修复建议**（**升级立项前不要直接改**）：
      - cron runner 改 status file 判定：检查 `stderr` 内容 + `delivery.error` + 产出文件存在 + `last_delivery_error == null`，综合判定 silent vs error
      - 立项派朱雀出 cron runner 改进方案（涉及 runner 逻辑 + 兼容性测试 + 5 profile cron 输出格式统一）
    - **wrapper 层缓解已落地**（commit 55b4f8ae, 2026-06-17）：全仓 45 个 no_agent wrapper 在 success 路径（rc==0）echo `status=ok` + output_tail。这使大部分 no_agent 任务成功时 cron runner 标 `status=ok` 而非 silent。但 wrapper 本身崩溃（SIGKILL / 语法错）时仍 silent——runner 层综合判定（stderr + delivery + 产出文件）仍推荐做，二者互补。
    - **升级阈值**：silent 误报一周 ≥3 次主公反馈 → 立项；单次/偶发只排查 + 解释，不升级
    - 完整实战记录：`references/silent-status-false-positive-2026-06-17.md`
13. **post-mortem 快照（`pressure_level=1` / `vm_stat` free）不能完全排除运行期瞬时 OOM**（2026-06-17 I-001 实战新增）— 大象初始判断"已排除 OOM"被朱雀纠正。这是 R2 资源压力 vs R1 launchd 机会性 SIGKILL 区分的关键认知陷阱：
    - **坑**：进程 SIGKILL 死后，OS 立刻释放内存 → `vm_stat` 显示 free pages 充足、`pressure_level=1`（正常）、`log show --predicate jetsam` 无 Python 相关记录 → 大象**倾向判 R1 launchd**，忽略 R2 资源压力
    - **真相**：这些快照都是**进程死后、内存释放后**采的；运行期 130s 窗口内的瞬时内存峰值（bursty 模式：一次载入 5530 条查询结果 + 827 个候选逐个重建原型模型）已不可见
    - **R2 实证支持**（I-001 形态选股）：
      - 5530 只逐条 `SELECT ... WHERE ts_code=%s LIMIT 5`（5530 次往返）+ 827 候选 × 2 字段单条查询 = 多次 round-trip
      - 827 候选每个调 `calc_pnl_score` → `_build_prototype_model(conn)` **每个候选都重建一次原型模型**（重复计算可优化）
      - macOS jetsam 触发条件比 `kern.memorystatus_vm_pressure_level` 采样更敏感、更早；bursty 内存模式可触发 jetsam 而事后 pressure 回落到 1
    - **修法**（诊断时必跑）：**复现时在脚本各阶段写 `ru_maxrss` 到 cron.log**（`import resource; resource.getrusage(resource.RUSAGE_SELF).ru_maxrss`，macOS 单位 KB）→ 绘制 RSS 随时间曲线 → 看 130s 时段峰值
    - **修法**（治理）：A2 三处 `[STAGE] rss=...KB elapsed=...s` 日志（见 I-001 §A2）→ 下次失败能定位被杀阶段 + 留 RSS 数据 → 一周后从日志数据区分 R1 vs R2
    - **不变量**：
      - "已排除 OOM" 必须写明证据采集时点（事前/事中/事后）+ 持续时间窗口
      - 事后快照 = **不能完全排除**运行期瞬时 OOM，仅能排除"事后仍 OOM"
      - jetsam 日志"无 Python 记录" ≠ "未被 jetsam 杀"（jetsam 日志记录策略/采样窗口可能漏掉瞬时事件）
    - **反例信号**（命中其一就要警觉 + 改判 R2 候选）：
      - 大象在勘察报告写 "已排除 OOM" 但未说明证据采集时点
      - post-mortem 快照离 SIGKILL 时间 > 进程死亡 + 5s
      - `log show jetsam` 时间窗 < 1h（覆盖范围不够）
      - 脚本运行时长 > 60s 且涉及大批量数据加载（bursty 内存模式概率高）
    - **实战案例**：`references/incidents-2026-06-17-I001-pattern-selector-sigkill.md` §1 R2 / §3 A2 / §4.1 复现设计
14. **SIGKILL 三件套修法（A1 + A2 + A3，2026-06-17 I-001 实战新增）** — cron 任务遇到家族 A/B SIGKILL（launchd / 运行期 OOM）时，**通用修法模式**可直接复用：
    - **A1 wrapper 外层重试**（最小改动、低风险）：
      ```bash
      # /bin/bash "$cmd_file" >"$run_log" 2>&1
      # rc=$?
      # 之后插入 ↓
      if [ "$rc" -eq -9 ] || [ "$rc" -eq 137 ]; then
        echo "[RETRY] exit -9 (SIGKILL), retrying once in 30s" >> "$run_log"
        sleep 30
        start=$SECONDS
        /bin/bash "$cmd_file" >>"$run_log" 2>&1
        rc=$?
        elapsed=$((SECONDS - start))
      fi
      ```
      - **触发条件**：`rc == -9`（bash 把子进程被 signal 9 杀报为 -9）或 `rc == 137`（128+9 兼容写法）
      - **不触发**：rc == 0 或正常业务错误码（非 -9）—— 避免误伤
      - **最多 1 次**：避免长任务叠跑；不写 `while` 循环
      - **sleep 30**：给 OS 资源压力时间回落；不要太长（避免 cron 下一窗口冲突）
    - **A2 分阶段 RSS 日志**（极低风险、纯 print）：
      - 脚本三处关键点各加：`print(f"[STAGE] <name>_start rss={resource.getrusage(resource.RUSAGE_SELF).ru_maxrss}KB elapsed={time.time() - _start:.1f}s")`
      - 必加 `import resource, time`（macOS `ru_maxrss` 单位 KB，不是 MB）
      - 三处建议点：扫描循环开始 / 评分循环开始 / 写入前
      - 下次 SIGKILL 时**最后一行 [STAGE] 即被杀阶段**——能定位 R2 是否在评分/扫描峰值
    - **A3 SIGTERM 优雅标记**（低风险）：
      ```python
      # 注意：此 handler 对 SIGKILL 无效（SIGKILL 不可捕获）；
      # 仅覆盖"若是 SIGTERM（而非 SIGKILL）"的情境并留痕。
      signal.signal(signal.SIGTERM, lambda *_: (print("[KILLED] by SIGTERM", flush=True), sys.exit(130)))
      ```
      - **SIGKILL 不可捕获**（系统级硬限制）—— A3 仅覆盖"若是 SIGTERM"的情境
      - exit code 130 = 128 + SIGTERM(15)
    - **不变量**：
      - A1 + A2 + A3 是**三件套**，不是可选项；只做 A1 不做 A2 = 下次失败仍不知阶段
      - A1 推广应**先单点验证 1 周**（避免一次性改 N 个 wrapper 引入回归），主公 2026-06-17 决策"仅形态选股 1 个先观察"
      - 不写 wrapper `while` 循环（防叠跑）
      - 不可在 A3 写 SIGKILL handler（无意义 + 误导后人）
    - **可推广条件**（满足任一即应推广 A1 到同家族其他 wrapper）：
      - 当前单 wrapper 验证 ≥1 周（≥5 个交易日 cron 执行）
      - 0 次 SIGKILL 或偶发被 A1 自愈 + 无误伤
      - review_gate 跑过（按 `rules/gates.md`）
    - **反例信号**（命中其一就要警觉 + 检查 A1 推广策略）：
      - 单 wrapper 验证期内出现 A1 误伤（rc==0 被重试）
      - A2 日志显示 RSS 持续飙升 → A1 解决不了，需第二期 B-perf（缩窗）
      - A3 handler 误捕获 SIGKILL（违反 OS 限制，必为代码错）
    - **实战案例**：`references/incidents-2026-06-17-I001-pattern-selector-sigkill.md` §2 方案 A / §5 派青龙清单
15. **no_agent 投递规则铁律：成功静默、失败推送 = 项目级 invariant，与上游 scheduler 规则有冲突**（2026-06-17 雪球独立窗口 20:00 推送实战新增，**2026-06-17 20:20 根治 commit `74f12de2`（47/48 wrapper），48/48 类型 D `68f17d30-5b09-471a-94bd-9087b67428e8.sh` 二次重构 commit `04f28fa9`（20:43，13+/13-）**）：
    - **根治状态**：✅ **47 wrapper** 已根治（commit `74f12de2`，47 files / +51 / -595，message `cron: 让 no_agent 脚本成功时静默`）。✅ **48/48 类型 D `68f17d30-...`** 二次重构已 commit（`04f28fa9`，started_at 变量 + rc 分流公共 echo，diff 13+/13-，独立验证 rc==0 (true) → stdout 0 字节 / rc!=0 (false) → stdout 356 字节 11 行 status=failed 完整摘要 PASS）。
    - **类型 D 二次重构 diff 模板**（**2026-06-17 20:35 实战新增，68f17d30-... 二次根治**）— 把 11 行公共 echo 按 rc 分流、提取 `started_at` 变量保留精确时刻：
      ```bash
      # 原：执行前 echo 5 行 + 执行后 echo 3 行（共 8 行公共，不分 rc 都输出）
      echo "job_id=$JOB_ID"      # 公共
      echo "job_name=$JOB_NAME"  # 公共
      echo "mode=no_agent"       # 公共
      echo "log=$run_log"        # 公共
      echo "started_at=$(date -Iseconds)"  # 公共
      start=$SECONDS
      /bin/bash "$cmd_file" >"$run_log" 2>&1
      rc=$?
      elapsed=$((SECONDS - start))
      echo "finished_at=$(date -Iseconds)"  # 公共
      echo "duration_seconds=$elapsed"     # 公共
      if [ "$rc" -eq 0 ]; then
        exit 0
      else
        echo "status=failed"
        echo "exit_code=$rc"
      fi
      if [ -s "$run_log" ]; then
        echo "--- output_tail ---"
        tail -n "${HERMES_CRON_TAIL_LINES:-80}" "$run_log"
      else
        echo "output=(empty)"
      fi
      exit "$rc"

      # 改后：started_at 提取变量 + 所有 echo 进 rc!=0 分支 + rc==0 直接 exit 0
      started_at="$(date -Iseconds)"   # 提前存变量
      start=$SECONDS
      /bin/bash "$cmd_file" >"$run_log" 2>&1
      rc=$?
      elapsed=$((SECONDS - start))

      if [ "$rc" -eq 0 ]; then
        exit 0      # stdout 空 → scheduler 静默
      fi

      # rc!=0: 投递完整摘要
      echo "job_id=$JOB_ID"
      echo "job_name=$JOB_NAME"
      echo "mode=no_agent"
      echo "log=$run_log"
      echo "started_at=$started_at"   # ← 用变量保留原开始时刻
      echo "finished_at=$(date -Iseconds)"
      echo "duration_seconds=$elapsed"
      echo "status=failed"
      echo "exit_code=$rc"
      if [ -s "$run_log" ]; then
        echo "--- output_tail ---"
        tail -n "${HERMES_CRON_TAIL_LINES:-80}" "$run_log"
      else
        echo "output=(empty)"
      fi
      exit "$rc"
      ```
    - **类型 D 独立验证 recipe**（**2026-06-17 20:38 实战**）— 不能用原 COMMAND（会真跑业务脚本），复制副本到 /tmp + 注入 `true`/`false` 验证：
      ```bash
      # 1. 复制副本（不动原文件）
      cp ~/.hermes/scripts/cron/no_agent/<id>.sh /tmp/test_<id>.sh
      chmod +x /tmp/test_<id>.sh

      # 2. python3 改 heredoc COMMAND 块（避免 shell 替换踩坑）
      python3 << PYEOF
      p='/tmp/test_<id>.sh'
      s=open(p).read()
      # 整个 heredoc 替换为 `true` 或 `false`
      s=s.replace('<<<HERMES_CRON_COMMAND\n<原 COMMAND>\nHERMES_CRON_COMMAND>>>',
                  '<<<HERMES_CRON_COMMAND\ntrue\nHERMES_CRON_COMMAND>>>')
      open(p,'w').write(s)
      PYEOF

      # 3. 跑 rc==0 路径（注入 true）
      bash /tmp/test_<id>_ok.sh >/tmp/stdout_ok.txt 2>/tmp/stderr_ok.txt
      echo "exit=$? stdout=$(wc -c </tmp/stdout_ok.txt) stderr=$(wc -c </tmp/stderr_ok.txt)"
      # 期望: exit=0, stdout=0 字节, stderr=0 字节

      # 4. 跑 rc!=0 路径（注入 false）
      bash /tmp/test_<id>_fail.sh >/tmp/stdout_fail.txt 2>/tmp/stderr_fail.txt
      cat /tmp/stdout_fail.txt   # 期望: 11 行 status=failed 摘要
      # 期望: exit=1, stdout ~350 字节, 11 行

      # 5. 清理
      rm -f /tmp/test_<id>*.sh /tmp/stdout_*.txt /tmp/stderr_*.txt
      ```
    - **patch 工具踩坑（实测 2026-06-17 20:35）**：用 `sed 's/<substr>/<new>/'` 替换 COMMAND 行时（如 `s/daily_info_daily_cron.py --window morning 2>&1/true 2>&1/`）会**部分替换**导致 COMMAND 变成 `python scripts/true 2>&1` → Python 找不到 scripts/true 文件 → rc=2 + Python can't open file。**正确做法**：用 python3 整体替换 heredoc 块（`cat > "$cmd_file" <<'HERMES_CRON_COMMAND'\n...\nHERMES_CRON_COMMAND` 整个块），不要逐字符/逐 substring 替换 COMMAND 内部。
    - **项目 invariant（主公明确、memory 已记）**：no_agent cron `rc==0` → 飞书不推送；`rc!=0` → 飞书推送 status+log_tail 摘要。
    - **上游 scheduler 投递规则**（`hermes-agent/cron/scheduler.py:1398`）：`if not output.strip(): silent` —— **按 stdout 是否为空判断，不看 exit code**。stdout 非空 = 投递，stdout 空 = 静默。
    - **本地上一轮 fix 的反作用**（commit 55b4f8ae, 2026-06-17）：为治理 silent 误报（pitfall 12），全仓 45 个 no_agent wrapper 在 `rc==0` 路径 `echo "status=ok" + output_tail`。**这直接违反 invariant #15** —— 成功时 stdout 非空 → scheduler 投递 → 飞书收到 `Cronjob Response: job_id=... status=ok ... output_tail=...` 噪音。
    - **冲突判定**：pitfall 12 的"silent 误报"治理 + pitfall 15 的"成功静默"invariants **互斥**。同一 wrapper 模板不能同时满足"成功时不标 silent"和"成功时不投递"，因为两者的触发条件都是 stdout 是否非空。
    - **统一设计（朱雀建议方案 A）**：
      - **wrapper rc==0 分支**：把 status 元数据 **只写到 log 文件**（`echo ... >> "$run_log"`），**不写 stdout** → scheduler 看到 stdout 空 → 标 silent → **不投递**。审计/排查从 `~/.hermes/logs/cron/no_agent/<job_id>_<timestamp>.log` 读。
      - **wrapper rc!=0 分支**：维持现状，`echo` 到 stdout → scheduler 投递 → 飞书收到失败摘要。
      - **runner 层补强（可选、长期）**：runner 综合 `last_delivery_error` + 产出文件存在 + stderr 内容判定"实际成功 vs 假 silent"，替代单纯按 stdout 判定。但这要改 hermes 上游，本地无法控制。
    - **诊断路径**（主公问"为什么成功也推送？"时按此走）：
      1. `cronjob(action='list', job_id=...)` 看 `last_status` 和 `last_delivery_error`。`last_status="ok"` + 飞书收到摘要 = **本 pitfall** 命中。
      2. `cat ~/.hermes/logs/cron/no_agent/<job_id>_<timestamp>.log | head -20` 看 wrapper 是否在 `status=ok` 前 echo 了元数据。
      3. `grep -l 'echo "status=ok"' ~/.hermes/scripts/cron/no_agent/*.sh | wc -l` 量化受 55b4f8ae 影响的 wrapper 数（应=45 左右）。
      4. **不要改 hermes 上游**（scheduler 规则是"通用设计"，改上游牵涉所有用户；本地模板是我自维护，改本地即可）。
    - **修法落地**（朱雀建议，**已执行 commit `74f12de2`**）：
      - 派工 brief 写明：47 个 wrapper 模板指纹（标准 12 行 echo + `tail -20` + `exit 0`）+ 改后模板（`{ ... } >> "$run_log"` 全部 echo 追加到 log 文件、stdout 留空）+ rc!=0 维持原样
      - **不要**用裸 sed（多行大括号/嵌套易错），推荐 python re.sub 或手工 patch；本轮用 patch 工具逐文件改
      - **不要**改 hermes-agent 上游（scheduler 规则是通用设计，跨用户影响）
      - **修后立刻跑一次 0b1d13eceee1.sh** 验证：`exit_code=0` / `stdout=0 字节` / 本地 log 完整写入
    - **wrapper 4 种结构变种**（**2026-06-17 修 48 wrapper 实战发现**）— 找/修 no_agent wrapper 时**必须**先 ls 一遍确认属于哪种：
      | 类型 | 数量 | 指纹 | 修法 |
      |---|---|---|---|
      | A. 标准模板 | ~43 | `if [ "$rc" -eq 0 ]; then\n  echo "job_id=..."\n  ...\n  echo "--- output_tail ---"\n  tail -n 20 "$run_log"\n  exit 0\nfi` | 直接清空 if 块留 `exit 0` |
      | B. huben 变种 | 2 (`huben-forward-final.sh`, `huben-forward-regular.sh`) | 同 A 但 `tail -80` + **缺 `exit 0`** | 清空 if 块 + **补 `exit 0`** |
      | C. fusion-pending-drain | 1 | if 块只有 1 行 `echo "confirmed=...=...=...=..."` + `exit 0` | 清空 echo 留 `exit 0` |
      | D. 68f17d30 异常结构 | 1 (`68f17d30-5b09-471a-94bd-9087b67428e8.sh`) | **11 行公共 echo 在 if 块之外**（job_id/name/mode/log/started_at + 收尾 finished_at/duration/log_tail），if 块内仅 2 行 `status=ok` + `HERMES_CRON_OK` | **不能只动 if 块**——必须把前后公共 echo 也按 rc 分流到两个分支（**当前未根治**）|
      - **auto_evolution_dispatcher.sh 不是 no_agent 模板**（是 wrapper 入口），跳过
    - **派工-验证 闭环**（**2026-06-17 20:00-20:22 实战总结**）— 派 brief 后**大象必须独立验证 subagent self-report**，不要直接转发给主公：
      1. **commit 验证**：`cd ~/.hermes && git log --oneline -1` → SHA 与 brief 报告一致；`git show --stat HEAD` → 文件数与 brief 一致
      2. **抽样文件验证**：`sed -n '50,90p' <改的 wrapper>` → if 块内容确实变成 `exit 0`（或目标模板）
      3. **运行时验证**：手动跑一个低风险 wrapper `bash ~/.hermes/scripts/cron/no_agent/<id>.sh >/tmp/stdout.txt 2>/tmp/stderr.txt` → `stdout bytes=0` 且 `local log` 写入；模拟失败 → `stdout` 有 status=failed
      4. **报告**给主公时附：commit SHA + 独立验证 stdout/stderr 字节数 + log 文件路径
      - **不验证 = 让 subagent 的 self-report 蒙混**——历史实战 2026-06-17 20:20 修 47 wrapper 时报告 5 项全过，大象独立验证发现 1 项边界 case D（68f17d30）未达标
    - **不变量**：
      - wrapper rc==0 → stdout 必空（哪怕内部有详细元数据，也只能 `>> "$run_log"` 写日志，不能进 stdout）
      - wrapper rc!=0 → stdout 必非空（status+log_tail 是主公唯一能看到的失败线索）
      - 同一 wrapper 模板不能混用："成功 echo 到 log、失败 echo 到 stdout" 是**唯一允许**的组合
      - 派工 brief 写"修 no_agent wrapper 静默"时，**禁止**用"让 cron runner 改判定逻辑"为解决方案（改上游不可控），只走 wrapper 层修复
    - **反例信号**（命中其一就是踩坑）：
      - wrapper 改完发现 rc==0 飞书还收 → 检查 `echo "status=ok"` 是否还残留在 stdout
      - rc!=0 飞书收不到 → 检查失败分支是否 `exit "$rc"` 而非 `exit 0`（误把失败也吞了）
      - 静默生效但主公看不到审计 → 提醒主公从 `logs/cron/no_agent/*.log` 查（不是从飞书）
    - **实战案例**：`references/no-agent-silent-vs-noise-2026-06-17.md`（含 scheduler.py:1398 完整规则、wrapper 模板 fingerprint、55b4f8ae commit 反向分析、统一设计 sed 模板、批量修法清单）
16. **one-shot 巡检脚本的 output 路径过滤陷阱（日期子目录 vs 时间戳文件命名）**（2026-06-17 22:10 实战新增）— 大象派 one-shot 临时巡检 cron（如 `zbx_zsxq_nb_lm_2200_check_2026_06_17.sh`）核验某个 target job 跑没跑时，**必须先 `ls <target_output>/` 看实际命名模式**再决定过滤逻辑。两种模式：
    - **模式 A：日期子目录**（少数 job）：`output/<job_id>/2026-06-17/00-19-59.md` → 用 `if [ -d "${OUT_BASE}/${DATE}" ]`
    - **模式 B：时间戳文件**（大多数 no_agent wrapper，pitfall 15 落地后）：`output/<job_id>/2026-06-17_22-06-16.md` → 用 `ls -lt "${OUT_BASE}/" | grep "^.*${DATE}"` 或 `ls "${OUT_BASE}/${DATE}_"*.md 2>/dev/null`
    - **实战案例**：2026-06-17 22:10 派 `zbx_zsxq_nb_lm_2200_check_2026_06_17.sh` 巡检 `zsxq-notebooklm-md-ingest-2200` 是否 22:00 跑完。脚本按"日期子目录"过滤（模式 A），但 wrapper 实际是模式 B → 误报"❌ 今日目录不存在"。实际：last_status=ok、output .md 198 字节（silent，pitfall 15 落地后预期）、爬虫日志 4570 字节 status=success、4 个新文件入库（AI算力 ×2 + 个股分析 ×2）、编译 14624 源、质量 95-100、hot_index 已更新。
    - **坑的根因**：大象派 one-shot 时**默认走"日期子目录"模板**（直觉），未验证目标 wrapper 的实际命名模式 → 写死 `if [ -d ${OUT_BASE}/${DATE} ]` → 误报。
    - **修法**（one-shot 派工前 5 秒必做）：
      1. `ls -lt <target_output>/ | head -5` → 看实际文件命名（投入 5s）
      2. 按实际模式选过滤：
         - 时间戳文件 → `ls "${OUT_BASE}/${DATE}_"*.md 2>/dev/null | head -3` 或 `ls -lt "${OUT_BASE}/" | awk -v d="${DATE}" '$NF ~ "^"d`
         - 日期子目录 → `if [ -d "${OUT_BASE}/${DATE}" ]; then ls -la "${OUT_BASE}/${DATE}/"; fi`
      3. **禁止**写死 `if [ -d "${OUT_BASE}/${DATE}" ]` 作为默认模板
    - **不变量**：
      - one-shot 巡检脚本 = 临时 + 一次性 + 写完即跑 = 错就错、无回滚
      - **派工前花 5 秒 `ls` 实际目录 > 跑完误报后花 10 分钟查证**
      - 若想"通用化"巡检逻辑，写 helper 函数同时支持两种模式（探测方式：看 `ls` 输出首行是否有 `_HH-MM-SS.md` 命名）
    - **反例信号**（命中其一就是踩坑）：
      - one-shot 巡检脚本里出现 `if [ -d "${OUT_BASE}/${DATE}" ]` → 默认假设 = 误报源
      - 写完 one-shot **没先 `ls` 实际目录**就直接 `cronjob create` 派工
      - one-shot 跑出"❌ 目录不存在"→ **别先派修复**，先 `ls` 实际目录确认真实模式 + 读最新 .md 内容
    - **实战脚本参考**（**不修**：一次性 + 已跑完 + 不再触发）：`scripts/zbx_zsxq_nb_lm_2200_check_2026_06_17.sh` line 38-42。正确版本应为 `ls "${OUT_BASE}/${DATE}_"*.md 2>/dev/null`。经验已结晶到此 pitfall。
17. **one-shot 巡检 cron 跑完自动清理——`cronjob remove` 报 "not found" 是预期，无需手动清理**（2026-06-17 22:10 实战新增）：当大象通过 `cronjob(action='create', schedule='<ISO timestamp>')` 创建一个 one-shot 巡检任务（`repeat=once`）时，**任务跑完 1 次后会被 scheduler 自动从 job list 中清理**（`cronjob list` 中消失），不需要大象手动 `cronjob remove`。
    - **症状**：派工后大象主动 `cronjob(action='remove', job_id='<id>')` 收口 → 报 `"Job with ID or name '<id>' not found. Use cronjob(action='list') to inspect jobs."` → 大象误以为 scheduler 错乱
    - **真相**：scheduler 跑完 1 次后自动清理（one-shot 模式设计如此），是**预期行为**。`cronjob list` 验证：job 数量从 N → N-1 = 跑完清理成功
    - **实战案例**（2026-06-17 22:10 大象派 `zbx_zsxq_nb_lm_2200_check_2026_06_17.sh` 22:10 check）：
      - 大象创建 `job_id=23240f43c0c3` + `schedule=2026-06-17T22:10:00` + `repeat=once` + `no_agent=true` + `deliver=origin`（飞书当前 chat）
      - 22:10 任务跑完（投递到飞书 origin channel）
      - 主公 22:50 选 A 收口时大象 `cronjob remove job_id=23240f43c0c3` → 报 "not found"
      - `cronjob list` 确认 job 数 = 55（无 23240f43c0c3）= 已被自动清理
    - **修法**：
      1. 大象收口 one-shot 任务**不**需要 `cronjob remove`——默认 scheduler 自动清
      2. 主动清理**仅**在任务需提前取消时（`cronjob(action='update', job_id=..., enabled=False)` 或 `remove` 但**先 `list` 确认在**）
      3. **`cronjob remove` 报 not found** → 立即 `cronjob list` 确认清理状态，**不**重试、**不**flag scheduler 错乱
    - **不变量**：
      - one-shot 任务（`repeat=once` 或 ISO timestamp schedule）= 自动清理
      - 长期任务（`repeat=forever` / cron `* * *` schedule）= 不自动清理，需要 `enabled=False` 或 `remove` 显式停止
      - scheduler 自动清理 ≠ scheduler 静默失败（清理是设计行为，silent 是投递规则——pitfall 15）
    - **反例信号**（命中其一就要警觉 + 不要重试 remove）：
      - `cronjob(action='remove', job_id='<id>')` 报 "Job not found"
      - 创建后 1 小时内 `cronjob list` 找不到该 job
      - 任务**没有**跑过（last_run_at=null）也消失 → scheduler 在 schedule 之前就清理（罕见，需立项查 scheduler bug）
    - **scheduler 自动清理的副作用**（2026-06-17 22:10 实战发现）：
      - 任务跑完后**`cronjob list` 中找不到该 job_id**——无法用 job_id 查历史
      - **历史查证**改用：jobs.json 看同类型 job 的 `last_run_at` / `last_status`（jobs.json 中的 job_id 是稳定不变）—— 一次性 cron 不在 jobs.json 中
      - **核验任务结果**改用：`/tmp/<script>.log`（no_agent 模式 stdout 写文件）+ `cron/output/<job_id>/<timestamp>.md`（pitfall 16 命名的产物）
    - **与已有 Pitfall 对比**：
      - pitfall 15 = "no_agent 投递规则铁律：成功静默、失败推送"（**投递层**）
      - pitfall 16 = "one-shot 巡检脚本的 output 路径过滤陷阱"（**巡检脚本输出层**）
      - **本 pitfall 17 = "one-shot cron 跑完自动清理"**（**scheduler 任务生命周期层**）—— 三者互补覆盖 one-shot cron 派工-监控-收口全周期
    - **大象 one-shot 派工-收口 5 步模板**（**2026-06-17 实战**）：
      1. 派工：`cronjob(action='create', schedule='<ISO timestamp>', no_agent=True, script='<name>.sh', deliver='origin')`（脚本路径相对 `~/.hermes/scripts/`）
      2. 收口：**不**做 `cronjob remove`（one-shot 自动清）
      3. 验证清理：`cronjob(action='list')` 看 job 数 N-1
      4. 查任务结果：`cat /tmp/<script>.log`（no_agent stdout 投递到飞书；本地 log 也写）+ `ls -lat <target_output>/*<DATE>*`（pitfall 16 模式 B 命名）
      5. 报主公：状态行 + 关键数字 + scheduler 自动清理已确认（**不**追加"已 remove job"）

18. **macOS jettison 23:09 SIGKILL 风暴 vs 脚本 bug 鉴别模式**（2026-06-17 23:09 huben-forward-final 实战新增）—— cron job 突然 exit -9 + run_log 0 字节时，**OS 级 jettison 风暴**和**脚本 bug** 是两个最常见根因，必须先鉴别再决定修法方向。**修法方向完全相反**：jettison 风暴修 wrapper（加重试 / mem_pressure skip / 改时间窗）；脚本 bug 修业务代码（断连重连 / 编码兼容 / 资源清理）。
    - **症状对（jettison 风暴典型）**：
      - `exit_code=-9`（SIGKILL）
      - run_log 0 字节（OS 杀进程时 stdout/stderr 不 flush）
      - forward.log / 业务日志**内容完整**到某条戛然而止（说明业务脚本本身没 bug，是 OS 在 sleep / IO 等待时杀的）
      - SIGKILL 时间窗 ±60s 内 launchd log 有 `Ignoring jetsam update because this process is not memory-managed` + `service inactive: <hermes service>` × N + `Kernel call to get coalition roles ... failed: ret -1, errno 2`
      - `kern.memorystatus_vm_pressure_level` post-mortem = 1（**不能**凭此排除运行期 OOM；压力峰值在 SIGKILL 期间，post-mortem 已回落）
      - 同时间段多个 hermes 服务（`com.hermes.gbrain.reembed1536` / `ai.hermes.intraday-price-guard`）也被 `service inactive`
    - **症状对（脚本 bug 典型）**：
      - `exit_code=1` / `exit_code=2`（非 -9）
      - run_log 有内容（业务脚本正常退出 + 写日志）
      - 末尾有 Python traceback / `OperationalError` / `ModuleNotFoundError` / 编码报错
      - SIGKILL 前后 1h launchd log **无** jettism 事件
      - **手动重跑同命令**复现
    - **5 步诊断流程**（SIGKILL 0 字节 run_log 必跑）：
      1. 查 run_log 字节数（0 vs 非 0）
      2. 查 forward.log / 业务日志**完整内容**到哪条戛然而止（看是不是 sleep / IO 等待时被杀）
      3. 查 `kern.memorystatus_vm_pressure_level` + `vm_stat`（post-mortem 必然回落，仅作辅助）
      4. 查 `log show --predicate 'eventMessage CONTAINS "jetsam" OR (process == "runningboardd" AND eventMessage CONTAINS "Ignoring jetsam")'` 在 SIGKILL 时间窗 ±60s 内的事件
      5. 查 `service inactive: <hermes service>` 在同窗口的事件（gbrain reembed / intraday-price-guard / intraday-kuaixun-monitor 是高频参考信号）
    - **鉴别信号命中即确认 jettison**（不必再深挖）：
      - `Ignoring jetsam update because this process is not memory-managed` × N（同一分钟 ≥3）
      - `service inactive: <hermes service>` × N（同一分钟 ≥2）
      - `JETSAM_REASON_MEMORY_IDLE_EXIT` × N
      - `Kernel call to get coalition roles ... failed: ret -1, errno 2` × N
    - **修法方向**（按实战采用度排序）：
      - **A2 mem_pressure level≥4 skip**（大象 2026-06-17 23:09 复盘后采用）：level=4 时主动 exit 0 放弃 = 避免 OS 杀；level=3 时 cap LIMIT=80 软降级（已有 79c7a78f）
      - **A1 SIGKILL 重试**（已有 79c7a78f）：30s 后重试 1 次；**注意**：OS 风暴持续可能让重试再被杀
      - **A3 改 cron 时间窗**（核选项）：23:00 窗口固定撞风暴 → 改 schedule（如 22:50 跑），避开 jettison 窗口
      - **A4 macOS 重启 / 升级**（不推荐）：副作用大；仅在长期 jettison 频繁时考虑
    - **实战背景**（2026-06-17 23:09 huben-forward-final）：
      - 23:08:46 forward 转发 db_id=118844 成功 + 等 45s
      - 23:09 launchd memory management 风暴：4 次 `service inactive: com.hermes.gbrain.reembed1536` 连发（间隔 10s）+ 多 cache extension `Ignoring jetsam update`
      - 23:09 SIGKILL 杀 forward cron shell；run_log 0 字节（OS 杀时不 flush）
      - forward.log 内容**完整**到 db_id=118844 戛然而止 → 业务脚本本身没 bug
      - 大象初勘按 `vm_stat` free pages + `pressure_level=1` 判"非 OOM"是错的（post-mortem 已回落）
      - 真因：23:09 launchd jettison 风暴 → 修正修法方向 = A2 mem_pressure skip（不是改业务代码）
    - **根因排序参考**（23:09 实战）：
      | 候选 | 概率 | 证据 |
      |---|---|---|
      | **R1 macOS jettison 风暴** | **~70%** | 23:09 launchd 事件密度高 + service inactive 连发 + 22:32 历史暴风 |
      | R2 资源瞬时压力 | ~20% | post-mortem pressure_level=1（不能完全排除运行期 OOM） |
      | R3 launchd 机会性 SIGKILL | ~5% | runningboardd 持续 Ignoring jetsam update |
      | R4 脚本 bug | ~0% | forward 跑到 db_id=118844 成功 + 23:00 23:08 一切正常 |
      | R5 mktemp 陷阱 | ~0% | 79c7a78f 已根治 wrapper（`mktemp .XXXXXX` 末尾无后缀） |
    - **复发阈值**（避免过度升级）：
      - 同 job 1 周内 SIGKILL 0 字节 ≥3 次 → 立项派朱雀出 OS jettison 治理方案
      - 单次 / 偶发不升级（当前 1 次 = 仅加固 wrapper）
    - **完整实战记录**（含所有 log show 实证）：`references/macos-jettison-sigkill-23-09-launchd-memory-storm-2026-06-17.md`
    - **反例信号**（命中其一就要警觉 + 立即应用 5 步诊断）：
      - cron 突然 exit -9 + run_log 0 字节 → 不要直接派青龙改业务代码（jettison vs bug 修法方向相反）
      - post-mortem 看到 `pressure_level=1` 就判"非 OOM"→ 大象 2026-06-17 23:09 初勘踩坑；必须看 SIGKILL 时间窗的 launchd 事件密度
      - 业务日志戛然而止在某条 sleep / IO 等待 → 强 jettison 信号（OS 在等待时杀）
      - 修法 A1 重试后再次 SIGKILL → jettison 风暴持续，A2 skip 是更优解
    - **与已有 Pitfall 对比**：
      - Pitfall 8b = "exit -9 分家族 A/B"（**SIGKILL 现象分类**层）
      - Pitfall 13 = "post-mortem 快照不能完全排除运行期瞬时 OOM"（**证据采集**层）
      - Pitfall 14 = "SIGKILL 三件套 A1/A2/A3 修法"（**修法模板**层）
      - **本 Pitfall 18 = "jettison vs bug 鉴别 + 修法方向"**（**根因排序**层）—— 4 个 pitfall 互补覆盖 SIGKILL 全周期（现象→证据→根因→修法）
