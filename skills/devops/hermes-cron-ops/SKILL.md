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
7. **mktemp 修复现状不完整** — 当前已修：`huben-forward-regular.sh`（mktemp 模板 `XXXXXX"`，X 在末尾、无 `.sh` 后缀）；未修：`huben-forward-final.sh` + 其他 ~30 个 `~/.hermes/scripts/cron/no_agent/*.sh`（仍是 `.XXXXXX.sh` 旧格式，X 不在末尾）。**排查 mktemp File exists 错误时必须 `grep mktemp ~/.hermes/scripts/cron/no_agent/*.sh` 看当前 wrapper 的 mktemp 模板**，不要看历史 cron output 错误信息推断（旧 error 信息可能停留在"未修版本"格式，但实际 wrapper 已修——wrapper 改 ≠ 老进程残留文件被清）。
8. **wrapper 已修但旧错误信息仍在 cron output** — 改 wrapper mktemp 后，旧进程残留的 `...XXXXXX.sh` 文件**不会自动删除**（只 trap 当前进程的 cmd_file）；下次跑仍可能撞 File exists。**修复完必须清残留**：`ls -la ${TMPDIR:-/tmp}/hermes-cron-<job_id>.* 2>/dev/null | grep -v "^d"` 看遗留文件，手动 `rm`。
8a. **macOS BSD mktemp 在 `template.XXXXXX.suffix` 模式下不替换 X**（实测，非文档行为）— macOS `/usr/bin/mktemp` 对 `hermes-cron-<id>.XXXXXX.sh` 模板**不替换 X**，返回字面路径 + 创建字面文件名（size=0）。`XXXXXX` 在末尾（无后缀）才会正常替换为 `FrfNUz` 等随机串。这导致 ~30 个未修 wrapper 每次跑都用**完全相同的字面路径**，上一轮残留 → 下一轮 `mkstemp failed: File exists` → cmd_file="" → 整 wrapper SIGKILL。**唯一可靠的 fingerprint**：
   - `exit_code=-9`（看似 OOM/SIGKILL，实际是 wrapper 早期退出）
   - `run_log` 0 字节（wrapper 失败在 echo 之前）
   - 残留文件 `/var/folders/.../T/hermes-cron-<id>.XXXXXX.sh` **字面 X 未替换**（ls 一下就知道）
   - 文件 size = 0（未写入）或 = 293 字节（cat heredoc 写入了但 trap 没清）两种情况
   - **应急**：清残留 + `cronjob run job_id` 补跑
   - **根治**：批量改 wrapper 模板 `XXXXXX.sh` → `XXXXXX`（X 放末尾、去 .sh 后缀），立项派朱雀出方案 + 青龙执行
   - 完整 recipe 见 `references/mktemp-residual-file-exists-2026-06-17.md`
8b. **`exit -9 + 0 字节 run_log` 不一定都是 mktemp 坑** — 看到该指纹时**先 `grep mktemp wrapper.sh` 确认 wrapper 是否真用 mktemp**。如果 wrapper 不用 mktemp（直接用 `date +%Y%m%d_%H%M%S` 命名 run_log / 写 PID 文件 / 完全不创建临时文件），走另一分支：**launchd 偶发 SIGKILL**。诊断步骤：① `grep mktemp` wrapper（确认非 mktemp）→ ② `sysctl kern.memorystatus_vm_pressure_level`（1 = 正常，非 OOM）→ ③ `log show --predicate 'eventMessage CONTAINS "jetsam"' --last 1h`（空 = 非 OOM）→ ④ 手动跑同命令（确认脚本 OK）→ ⑤ `cronjob run` 补跑。**升级阈值**：同 fingerprint（一周内 exit -9 + 0 字节 run_log + wrapper 不用 mktemp）≥3 次才立项；单次/偶发不升级。完整 recipe 见 `references/launchd-sigkill-0byte-run-log-2026-06-17.md`。
9. **同一执行角色同一任务连续失败 ≥3 次 → 升级朱雀复盘**（AGENTS.md 红线 9）：虎贲连续 3 次失败（15:00 rc=127 + 17:00 rc=127 + 17:11 rc=-9 + 17:59 final rc=1）触发大象派朱雀出根因+根治方案，按 L4 特难分流。诊断到大象自己停手 → 派朱雀 → 大象派青龙执行。**完整链路模板（时间线 + 朱雀方案 A/B + 派工命令 + 2 件套）见** `references/huben-forward-rootcause-2026-06-16.md`
10. **长连接 + DB 操作的 cron → 必须先查"已发未 mark"孤儿**（2026-06-17 huben-forward-final 断连崩溃）：当 cron 流程是「外部副作用（HTTP POST） → DB mark」两步，且失败在 DB mark 阶段时，**外部副作用已经成功发出去**，但 DB 没记录。**最严重后果：下次 regular cron 会重复发**。诊断时必须并行查两源：
    - 读 forward log 找最后 N 条 "转发成功 db_id=X topic_id=Y" 的记录
    - 读 DB 查 `news_data.extended_fields->>'forwarded_to_huben'` 对这些 db_id 的状态
    - 不一致的 db_id = 孤儿，必须**先**手动 mark 防御（SQL 模板 + `forward_mark_recovered_by` 审计字段），**后**派青龙修根因。
    - 根因修复模式：mark 操作包 `_with_reconnect` helper（捕获 `psycopg.OperationalError/InterfaceError`，断连时新建短连接重试）+ 顶层 main() try/except OperationalError 兜底（标记 `partial_failure` 让 cron rc=0）。**完整模板**见 `references/huben-disconnect-recovery-2026-06-17.md`
11. **派 SF skill 脚本派工 brief 的 psycopg import 陷阱**：`forward_zsjx_to_huben.py` 等 SF 爬虫脚本里 `import psycopg` 是**各函数内部局部** import（1686/2017/2068/2186/2207 行），不是全局。brief 写 helper 代码时**不能**默认 `psycopg.OperationalError` 等符号全局可用，要在新函数内或 try 块前显式 `import psycopg`，否则 NameError。派工前先 `grep -n "^import psycopg\|^from psycopg" <target>.py` 确认 import 风格。
