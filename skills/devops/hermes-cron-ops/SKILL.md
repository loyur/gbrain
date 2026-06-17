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
- **快速任务**（爬虫、简单脚本）：等 15-30s 后检查新 output
- **长任务**（虎贲转发有 3000s/12600s 超时）：需要主公知道任务在跑，出结果后飞书推送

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

## 重要陷阱

1. **no_agent 静默退出=成功** — `silent (empty output)` 不是失败，是正常行为。成功时不发推送，失败才报。
2. **cronjob(action='run') 立即返回** — 不会等待任务跑完。核验需等一段时间后检查 output 目录。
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
