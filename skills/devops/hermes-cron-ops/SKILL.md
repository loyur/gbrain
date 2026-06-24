---
name: hermes-cron-ops
description: 大象手动⽇常 cron 运维——故障排查、补跑、产出核验。与玄武的自动愈合不同，本 skill 是面对主公直接指令、主动按需执行的诊断-修复-验证闭环。覆盖场景：主公问"今天哪些未正常跑的补跑一次"、主公问"今天爬虫跑了多少数据"。
---

# Hermes Cron Ops — 大象手动运维

## 角色边界

你是大象(main)，主公开口后才动手。不做自动巡检（那是玄武的事），不做代码修复（那是青龙/朱雀的事），不做 Wiki 编译（那是玄武的事）。

你只做三件事：
你只做三件事：
1. **诊断** — 查出哪些任务今天出错、为什么错、可否直接补跑
2. **补跑** — 用 `cronjob(action='run')` 直接跑一遍失败的任务
3. **核验** — 确认补跑结果，以及回答"今天爬虫/任务产出如何"

> **立刻补跑不要走 `cronjob action='run'`**：实测只 enqueue 给下个 tick（间隔 8 min）。正确做法 + 5 个补跑实战坑（race / process wait 假完成 / jobs.json 不更新等）见 `references/catch-up-run-pitfalls.md`。

## 跨组件产出核验：cron → 落盘 → macwiki 入口

cron 跑成功 ≠ 主公能看到。脚本产物 `.md` 落到 macwiki vault 本地文件后，还要经**入口索引（index.md）+ manifest + Obsidian shoujidiannao 同步插件**三道门才能在主公面前显形。任何一道门断链都表现为"我看不到"。**完整诊断流程、finance_manifest.py 已知 bug class 修复模板、sync 验证清单、派工边界偏好见 `references/macwiki-entry-diagnosis.md`**。

## 常见故障模式

| 模式 | 症状 | exit code | 参考 |
|---|---|---|---|
| Browser Bridge 断连 | opencli 爬虫全空，`no_usable_data: true` | 3 | `references/cron-browser-bridge-disconnected.md` |

完整诊断流程见各 reference 文件。

## ⚠️ 反模式警示（2026-06-23 踩坑）

❌ **不要派 subagent（青龙/白虎）补跑 cron** — 补跑 = 大象直接执行 `cronjob action='run' job_id=...`（或 CLI `hermes cron run <id>`）的标准 CLI 操作，秒级返回，**无需派工**。
- 派 subagent 会重复勘察已经查过的脚本/路径 → 600s token 耗尽超时
- 派工发到 L2/L3 还要写 Brief、收口汇报 → 浪费时间且无价值（补跑本身不需要 LLM 推理）
- 正确边界：**大象补跑触发后**，如需 verify 才考虑派白虎审查；如发现是脚本 bug/配置错需代码修复 → 此时派青龙/朱雀，但**已经过了补跑阶段**，不是补跑本身
- 触发反模式的征兆：派 Brief 里写「青龙 L2 补跑 68f17d30 + 自检中午窗口兼容性」→ 拆解后就是「触发 1 个 CLI 调用 + 读 2 个文件」，完全在大象边界内

❌ **不要等 cron 自然窗口重试**（除非主公同意） — 主公说"立刻补跑"就立刻补跑，不要等下一个 schedule slot。补跑不会破坏自然窗口（同脚本不同 slot 逻辑独立）。

❌ **不要用 `cronjob skill` 名** — skill 名是 `cronjob`，但调用是 `cronjob action='run' job_id=...`（MCP 形式）或 `hermes cron run <job_id>`（CLI 形式）。两者都走 hermes scheduler。

❌ **看到 zai/glm-4.7 反复 TimeoutError 立刻想到 LLM call footgun** → 但**不要直接归因 LLM quota**(2026-06-23 实战,主公纠正):真实根因常是 `profile auth.json` credential_pool 选了带 `api.z.ai/api/coding/paas/v4` 的 env:GLM_API_KEY 那条,而 coding plan token 在 z.ai 平台报 1113 "余额不足"(误导性错误)。完整诊断 + 修复清单见 `references/zai-glm-endpoint-trap.md`。（2026-06-23 实战）— `call_llm(model="X", route="Y")` 在 `skills/rainevo/core/llm_config.py:652` 是 `chain = [model] if model else get_llm_route_chain(route)`，**显式 `model=` 会让 route 派生 chain 失效**，collapse 到单模型。文档串写"primary + fallback"≠ 实现有 fallback。诊断：先 `grep -rn "call_llm.*model=" ~/.hermes/skills/` 看是否硬编码。完整 recipe + 修复模式 A/B/C 见 `references/llm-call-model-route-footgun-2026-06-23.md`。

## 首要诊断步骤：两层日志读取

读 cron 失败时**永远先看两层**，不能只看 wrapper log：

1. **wrapper log** — `~/.hermes/logs/cron/no_agent/<job_id>_<YYYYMMDD_HHMMSS>.log`
   - 这是 scheduler 包的外壳写的，只有 "status=failed / exit_code / output_tail"
   - 经常是 0 bytes（本次 rainevo-maintain 失败就是这个情况）

2. **脚本自带 redirect** — 脚本内 `> ... 2>&1` 的目标文件
   - 真实错误信息在这里（`python3 ... ModuleNotFoundError` 等）
   - 找法：看 wrapper 脚本里 `> /path/to/log 2>&1` 那行；或在 `~/.hermes/logs/` 下按脚本名 grep

**坑**：wrapper log 看起来"啥也没有"不代表任务"没跑"——是脚本自己把输出吞了。先 `ls -la` 两个候选日志，再 `cat` 看真实错误。

> 完整诊断命令串、stale-import-via-orphan-shim 模式、修复方案 A/B/C 选择、`.gitignore` 阻断 commit 的处理见 `references/orphan-shim-import-failure.md`。

## 派工前预检（修复任务派工前必跑）

如果诊断结论是要派青龙/朱雀修代码，**派工前**先做：

```bash
# 1. 修复目标文件能否被 git track（避免派工后 commit 被拒）
git check-ignore -v <target_file>

# 2. 修复目标文件当前是否已 tracked
git status --short <target_file>

# 3. 受影响范围（找全部会一起被打到的脚本）
cd <repo_root> && grep -rn '<expected_import>' --include='*.py' . 2>/dev/null \
  | grep -v venv | grep -v skills.backup | grep -v __pycache__
```

**关键决策**：
- 文件在 `.gitignore`（与 `config.yaml` / `auth.json` 同类）→ 派工 Brief 里**显式说明**："如果 commit 被 .gitignore 阻断不要硬 commit，保留 working tree 等上级裁决"，并要求 subagent 列出 3 个走法
- 修复涉及 N 个调用方脚本 → 派工 Brief 里**明确划界**："只修 1 个，其他 N-1 个不重构，超范围"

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
| `exit_code=-9` + **run_log 0 字节** + **wrapper 不用 mktemp**（健康检查输出到 stderr 但 run_log 0 字节）+ **同时间另一 cron 也 SIGKILL** | **macOS 26.5.1 syspolicyd Gatekeeper 评估循环 → 17GB 内存泄漏 → 系统级 cascading SIGKILL**（**重启不能修复**——重启 2h 后复现；触发者进程如 Codex/Cursor/Chrome 反复触发评估，缓存不命中）| 详见 `references/syspolicyd-memory-leak-sigkill-2026-06-18.md`：`ps auxc | sort -k4 -rn` 确认 syspolicyd RSS >5GB → **三步根治**（spctl --master-disable + System Settings 确认 → sudo killall syspolicyd → cron 侧 mem_pressure 防护） |
| `exit_code=-9` + **run_log 0 字节** + **wrapper 不用 mktemp**（用 `date +%Y%m%d_%H%M%S` 或类似） | **macOS launchd 偶发 SIGKILL**（非 OOM，memory_pressure 正常；Python 启动期被 launchd 杀） | 手动跑同命令确认脚本 OK → 直接补跑；详见 `references/launchd-sigkill-0byte-run-log-2026-06-17.md`；同 fingerprint 一周 ≥3 次再立项 |
| `exit_code=-9` + **run_log 非零字节**（通常 200-500 字节，单行 bash 报 `<pid> Killed: 9`）+ **wrapper 用了 mktemp 且 X 未替换**（路径中字面出现 `XXXXXX`） | **wrapper mktemp 字面路径陷阱的第三种失败模式**（2026-06-17 形态选股 I001）：cmd_file 内容已成功 cat heredoc 写入并执行，但 Python 子进程在执行中被 SIGKILL；log 显示 bash 报告 `Killed: 9`（pid 来自 cmd_file 启动的 python） | **不是 mktemp File exists**（run_log 非空证明 cmd_file 写入成功）；先排除 OOM（`sysctl kern.memorystatus_vm_pressure_level=1` 即正常）；再判断是否 launchd 偶发 SIGKILL；同 fingerprint 立项阈值同上一行；**坑 8a 描述的"X 未替换 → File exists → cmd_file 空"只是该 fingerprint 的一种失败模式，不应作为唯一判定依据** |
| `exit_code=1` + `compile (rc=1)` + 审计未通过 | LLM 流水线编译失败 | 补跑重试（provider 临时问题可能自愈） |
| `Script timed out after Xs` | 超时 | 补跑试试（原耗时超限可能是偶发） |
| `exit_code=78` + `cookies 已过期`（>432000s） | huben_health_check cookie 文件 mtime 超 5 天；**health check 已内置 auto-refresh**（commit 531098f1：cookies > 4 天时自动从 Chrome 刷新），此错误应极少触发。触发时说明 browser_cookie3 不可用且 cookies 真 >5 天 | 先确认 health check 版本（grep `auto_refresh_threshold`）：新版→browser_cookie3 可能异常；旧版→手动提取（见 `references/huben-cookie-expiry-false-positive-2026-06-18.md`） |
| `exit_code=78` + `rate_state` / `zsxq-cli 不在 PATH` / 其他 health check 失败 | huben_health_check 基础设施/配置问题 | 需青龙/朱雀修，不适合直接补跑 |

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

## 工作流: Cron 通知推送后的派工跟进

一些 cron job 本身只做通知推送（如 `wiki-review-notify`），不实际执行业务任务。主公看到通知后指示对应执行角色去做。

### wiki-review-notify → 玄武审 wiki 页面

- **通知内容**：列出 >14 天未审的 wiki compiled 页面（含 content 页 + README）
- **主公信号**："让玄武去审"、"玄武 review 一下"
- **派工角色**：玄武(xuanwu)— Wiki 提炼/编译/索引/健康度
- **派工命令**：
  ```bash
  hermes --profile xuanwu --yolo chat -q "$(cat /tmp/xuanwu_wiki_review_brief.md)"
  ```
- **审查方式**：读页面内容 → 判断是否仍有效 → 有效则更新 frontmatter（`updated` + `reviewed_at`）
- **汇报格式**：每页路径 + 状态（✅已审/⚠️需更新/⏭️跳过）+ 简短理由 + 总计

### wiki-review-notify Brief 模板

```markdown
## Brief: 审查 wiki compiled 待审页面

你是玄武(xuanwu) profile。请审查以下 wiki compiled 页面，>14 天未修改（stale）。

## 待审页面
{逐条列出路径和名称}

## 审查要求
- 内容页：读内容，判断是否准确有效
  - 有效：更新 frontmatter `updated` 为今天，添加 `reviewed_at: YYYY-MM-DD`
  - 过时：标记需更新并说明原因
- README 页：快速确认，有效则标记

## 边界
- 只改 frontmatter 时间戳，不改正文
- 中文回复
- 汇报格式：每页 + 状态 + 理由 + 总计
```

- **扩展性**：未来其他只发通知不执行的 cron（如 `unified-upgrader` 等）也可按此模式——主公收到通知 → 指派角色 → 大象生成对应 Brief 派工。

### wiki-review-notify → 自动派玄武（Planned，2026-06-21 方案已确认）

**当前**：no_agent 脚本推飞书通知 → 主公看到 → 手动指示派玄武。
**计划改造**：cron 改为 agent 模式，有 stale 页面时自动 `hermes --profile xuanwu` 派玄武审+编，无 stale 则静默不推通知。
**安全边界不变**：玄武只改 frontmatter 时间戳，N>10 走 Kanban 分批。
**排队状态**：待 skill-index 落地后单独派青龙执行。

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
      1. **查实际产出文件**：wiki compiled 路径 `~/.hermes/skills/rainevo/memory/macwiki/finance/<category>/YYYY-MM-DD.md`（散户情绪/每日信息汇总/...）存在 + mtime 合理 = 任务成功
      2. **查 `last_delivery_error`**：从 `~/.hermes/cron/jobs.json` 读，null = 飞书已发；非 null = 投递失败
      3. **查 stderr/run_log**：`~/.hermes/logs/cron/no_agent/<job_id>_<timestamp>.log` 的 stderr 段（飞书卡片 JSON / `{"ok": true, ...}`）
      4. **查 raw 数据**：`~/.hermes/skills/rainevo/memory/macraw/finance/raw/<category>/YYYY-MM-DD_<window>.json` 看 `ok/llm_ok/compiled_path` 字段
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
    - **提前推广触发条件**（覆盖"单 wrapper 验证 ≥1 周"等待）：满足任一即应跳过 1 周等待，大象派工 / 主公明示修复时即推广：
      - **同 fingerprint 在 ≥2 个不同 job 上出现**：I-001 形态选股（家族 B，run_log 非零）后，dispatcher（家族 A，run_log 0 字节）06-18 05:00 同指纹复现 → 推广条件成熟，不必再等 1 周
      - **主公明示"修复并补跑"或类似修复授权**：主公信号最高优先，绕过观察期
      - **新 wrapper 类别首次 SIGKILL + 同 OS 已知高风险**：launchd 长跑 / 启动期 runningboard 杀 / hermes 子进程 PID 暴露给 OS → 默认加 A1 不必等观察期
      - **实战案例**：2026-06-18 主公授权修复 dispatcher，形态选股 ~12h 验证期未满，但 dispatcher 是 I-001 fingerprint 第二 hit → 按本规则提前推广，commit `15cd1153`。详见 `references/dispatcher-a1-sigkill-promotion-2026-06-18.md`
    - **dispatcher-style A1 重试模板**（不走 mktemp + cmd_file heredoc 的 wrapper）—— 见 `references/dispatcher-a1-sigkill-promotion-2026-06-18.md` §模板变种
    - **反例信号**（命中其一就要警觉 + 检查 A1 推广策略）：
      - 单 wrapper 验证期内出现 A1 误伤（rc==0 被重试）
      - A2 日志显示 RSS 持续飙升 → A1 解决不了，需第二期 B-perf（缩窗）
      - A3 handler 误捕获 SIGKILL（违反 OS 限制，必为代码错）
    - **实战案例**：`references/incidents-2026-06-17-I001-pattern-selector-sigkill.md` §2 方案 A / §5 派青龙清单
- **A1 提前推广 + dispatcher-style 重试模板**（2026-06-18 dispatcher 实战新增）：`references/dispatcher-a1-sigkill-promotion-2026-06-18.md`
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
    - **实战案例**：`references/macos-jettison-sigkill-23-09-launchd-memory-storm-2026-06-17.md`（含所有 log show 实证）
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

19. **wiki-compile-router 多窗口共享脚本——SIGKILL 鉴别 + 批量修立项模式**（2026-06-18 05:20 窗口实战新增）—— wiki 编译任务**不是单 cron，是 5-6 个窗口 cron 共享同一脚本**（`scripts/wiki_compile_router.py`）+ 同 wrapper 模板。当其中一个 SIGKILL 失败时，**真实信号识别 + 立项应批量修**，不要只修一个 wrapper：
    - **cron 集群识别**（5 步）：
      1. `cronjob list | grep "wiki\|wiki-compile\|wiki-route"` → 找 5-6 个 cron
      2. 多个 cron 的 `script` 字段指向**同一 .py 脚本**（`wiki_compile_router.py`）
      3. 多个 cron 的 wrapper 内容基本相同（不同 job_id 但 mktemp 模板一样：`mktemp "${TMPDIR:-/tmp}/hermes-cron-*.XXXXXX"`）
      4. schedule 不同（01:20 / 05:20 / 09:20 / 13:20 / 17:20 / 21:20 / 22:20 全等级路由窗口）
      5. 调 `--domains all --tiers all` 共享同一上游
    - **真伪产出权威指针**（SIGKILL 时必查，**不要看 run_log 字节数**）：
      - **首推**：`ls -lt skills/rainevo/memory/macwiki/finance/` 看 mtime
        - mtime 早于 cron 触发时间 = **本次任务 0 真实产出**
        - mtime 接近 cron 触发时间 = 部分成功
      - **次推**：plan_summary 字段
        - `python3 -c "import json; json.load(open(plan_path))"` → parse err = SIGKILL 在 JSON 写入中途截断
      - **不可信**：`wiki_compile_router_cron.log` 字节数（`>> file 2>&1` 累积模式，**全是历史**，新任务 SIGKILL 时本次输出 0 字节但文件 2.3MB）
      - **不可信**：`state/compile_plans/*.json` 字节数（同上累积模式，**大 ≠ 完整**）
    - **SIGKILL 截断信号**（3 类**直接**指纹 + 1 类**间接**指纹）：
      - 直接 1：`output .md` `Script exited with code -9`
      - 直接 2：state/compile_plans/*.json `json.load()` 报 `JSONDecodeError: Expecting value: line 1 column 2 (char 1)`（**最可靠**——大文件也可能 parse err）
      - 直接 3：process ps 时 `wiki_compile_router.py` PID 不在（被 SIGKILL 后进程消失）
      - 间接：finance/compiled/ mtime 早于 cron 触发时间（说明本次任务 0 文件编译完成）
    - **连派停止阈值**（2026-06-18 05:24 + 07:58 = 2 次 SIGKILL 后**不再派第 3 次补跑**）：
      - 1 次：直接补跑 + 等 5-10 min 观察
      - 2 次：停止补跑，等下一次 cron 自然触发做第 3 次观察（pitfall 2a 铁律：连派会触发 jettison 风暴级联 + wrapper 残留 cmd_file 级联）
      - 3 次：立项派朱雀出 A1 wrapper 重试方案（**必须批量**修整个 cron 集群，不是单 wrapper）
    - **批量修立项模板**（满足以下**任一**即应派朱雀出批量方案，不是只修一个 wrapper）：
      - 同 cron 集群 ≥3 次 SIGKILL 失败（**最强烈信号**）
      - 5 个 cron 共享脚本 + 相同 wrapper 模板 → 立项时 brief 写明"6 wrapper 批量修"
      - I-001 形态选股已有 A1/A2/A3 经验 → 复用 + 推广到整个集群
    - **批量修 brief 关键内容**（派朱雀出方案时必含）：
      - **目标 wrapper 列表**：`ls scripts/cron/no_agent/{job_id}.sh | grep "wiki-compile\|wiki-route\|821e3498\|715139d4\|bed995a5\|f0533c96\|9a016110\|wiki-route-22-20-final"`
      - **共享脚本**：`scripts/wiki_compile_router.py --domains all --tiers all --json`
      - **修法**：A1 wrapper 外层 SIGKILL 重试 1 次（pitfall 14 模板）
      - **验证**：`bash -n` 每个 wrapper + 抽样跑一个 + cronjob run 验证 silent
      - **观察期**：改完观察 1 周（5 个交易日 cron 执行），≥3 次 SIGKILL 0 误伤才标志"批量修成功"
    - **不修单 wrapper 的反作用**：
      - 5 cron 共享脚本 → 修 1 wrapper = 其他 4 个仍裸奔 = 下次 SIGKILL 仍会发生
      - 派青龙修单 wrapper 浪费 token，且**修了也只解决 1/5 问题**
      - 立项 brief 必须写"**批量**"，否则青龙可能按 brief 范围只修 1 个
    - **与已有 Pitfall 对比**：
      - Pitfall 2a = "不要在 < 10 min 内派同 job 多次补跑"（**节奏**层）
      - Pitfall 14 = "SIGKILL 三件套 A1/A2/A3"（**修法模板**层）
      - Pitfall 18 = "jettison vs bug 鉴别"（**根因排序**层）
      - **本 Pitfall 19 = "wiki-compile-router 集群 + 真伪产出鉴别 + 批量修立项"**（**集群模式**层）—— 4 个 pitfall 互补覆盖集群 SIGKILL 全周期（节奏→修法→根因→集群）
    - **反例信号**（命中其一就是踩坑）：
      - 看 `wiki_compile_router_cron.log` 2.3MB 就判"任务跑了不少"→ 错！那是历史累积，本次输出 0 字节
      - 看 `state/compile_plans/*.json` 文件 1.66MB 就判"plan 完成"→ 错！那是 SIGKILL 截断的破损 JSON
      - 2 次 SIGKILL 后立刻派第 3 次补跑 → 触发 jettison 风暴级联 + wrapper 残留 cmd_file
      - 立项 brief 写"修 wiki-compile 05:20 wrapper"→ 错！应写"修 wiki-compile 6 窗口 wrapper 集群"
      - 看 `pressure_level=1` 就判"非 OOM" → 同 pitfall 18，必须看 SIGKILL 时间窗 launchd 事件密度
    - **实战案例**：2026-06-18 05:20 cron SIGKILL 失败 → 07:58 补跑又 SIGKILL → 2 次后停止连派 → 等 09:20 自然触发观察（08:00 收口汇报主公）
    - **完整 reference**：`references/wiki-compile-router-cron-cluster-sigkill-2026-06-18.md`（含 6 wrapper 列表 + 真伪产出鉴别 recipe + 立项批量修 Brief 模板）
20. **手动 `cronjob(action='run')` 不更新 jobs.json 的 `last_status` / `last_run_at` 字段**（2026-06-18 08:09 实战新增）—— 大象手动补跑后,`cronjob(action='list')` 中**仍显示原 last_status / last_run_at**,不反映本次补跑结果。这是诊断陷阱：可能误判"补跑失败"或"补跑未执行",但实际补跑已成功。
    - **症状**：
      - 08:00 `cronjob list` 显示 `8ab3eccd` (auto_evolution_dispatcher) `last_status=error` / `last_run_at=2026-06-18T05:09:07`
      - 08:09 大象手动 `cronjob run` 补跑成功（dispatcher 写 wiki record / brief / qingshe_raw.log 三个产物）
      - 08:11 大象 `cronjob list` 复查:job 字段未变,**仍 `last_status=error` / `last_run_at=2026-06-18T05:09:07`**
    - **真相**:`cronjob run` 是手动派工,**绕过 cron scheduler 调度循环**——scheduler 只在定时触发自然跑任务时才更新 `jobs.json` 元数据。手动 `run` 仅同步执行 script + 投递输出,**不**回写元数据。
    - **核验真伪的 4 个权威指针**(按权威性排序):
      1. **补跑产物文件**(最权威):补跑脚本写入的文件存在 + mtime 在补跑时间窗 = 补跑成功
         - dispatcher 例子:`~/.hermes/skills/rainevo/memory/macwiki/ai/自动进化/YYYY-MM-DD.md` 存在 + mtime ≈ 08:09 = 成功
         - 爬虫例子 `~/.hermes/cron/output/<job_id>/<timestamp>.md` silent = 成功
      2. **run_log / wrapper 写的 log**:`ls -la <script_log_path>` 看 mtime + 字节数
      3. **output .md 文件**:silent (empty output) = 成功 / "Script exited with code N" = 失败
      4. **jobs.json 元数据**(不可信):`last_status` / `last_run_at` 是上次**自然触发**结果,与手动 run 无关
    - **修法(大象补跑后核验标准流程)**:
      ```bash
      # 1. 跑补跑
      cronjob(action='run', job_id='<id>')
      # 2. 等 wrapper 跑完(轮询 wrapper 的 log 字节数,见 pitfall 2)
      # 3. 核验产物(权威指针 #1):
      ls -la <产物路径>
      cat <产物路径> | head -20
      # 4. **不要**直接看 jobs.json 的 last_status——会误导
      ```
    - **什么时候 jobs.json 元数据可信?**
      - ✅ cron 自然触发(05:00 / 08:45 等 schedule 时间)→ scheduler 跑完回写
      - ❌ 大象手动 `cronjob run` → 不回写,字段保持上次自然触发值
      - ❌ qinglong 派工修 wrapper 时顺带 `cronjob run` 验证 → 同样不回写
    - **不变量**:
      - jobs.json 元数据是"自然触发历史",**不是**"补跑结果"
      - 补跑结果必须以**实际产物**为准,不是以 jobs.json 字段为准
      - 看到 `last_status=error` + 实际产物存在 = **补跑成功 + jobs.json 没更新**,不是矛盾
    - **反例信号**(命中其一就是踩坑):
      - 补跑后只看 `cronjob list` 就报主公"补跑失败" → 错!产物可能已写入
      - 主公问"XX 任务今天跑成功没"时,只看 `last_status` → 错!今日手动补跑过的任务 `last_status` 仍是 error
      - 写"补跑自动 commit 修复了 jobs.json 元数据"→ 错!这与本 pitfall 现象矛盾
    - **与已有 Pitfall 对比**:
      - Pitfall 2 = "cronjob(action='run') 立即返回"(**返回时机**层)
      - Pitfall 15 = "no_agent 投递规则铁律:成功静默、失败推送"(**投递层**)
      - Pitfall 17 = "one-shot cron 跑完自动清理"(**scheduler 任务生命周期**层)
      - **本 Pitfall 20 = "手动 cronjob run 不更新 jobs.json 元数据"**(**元数据一致性**层)—— 与 pitfall 17 互补覆盖"自然触发 vs 手动 run"两路径的 jobs.json 行为差异
21. **Broken pipe 误判为 LLM 后端问题——客户端 SDK aiohttp keep-alive 死连接才是根因**（2026-06-18 auto-evolution dispatcher 5:00 SIGKILL + 8:09 Broken pipe 实战新增, I-003 立项）—— 当 dispatcher / qingshe / 任何 hermes SDK 调 LLM 时报 "API call failed after 3 retries: [Errno 32] Broken pipe" 时,**第一反应是"LLM 后端挂了"是错的**——根因通常是客户端 hermes SDK aiohttp 连接池里 keep-alive 死连接。**LLM 后端可能完全健康**。
    - **症状对（典型）**：
      - dispatcher 跑 qingshe 后, qingshe raw_log 写 "API call failed after 3 retries: [Errno 32] Broken pipe"
      - LLM 后端（27B / qwen / GLM / openai）curl quick chat 完全健康
      - LLM 服务端 log 时间窗（SIGKILL 前后）**0 聊天请求**——根本**没触达** LLM
      - qingshe / hermes 进程 `ps -M` 显示 S 状态 0% CPU 0:01 user time
      - `lsof -p <pid>` 无 socket 与 LLM endpoint 连接, 但 fd 列表里有其他 https 端点 ESTABLISHED（如 阿里云 / 知识星球 / 飞书）
    - **症状对（反例,不是此坑）**：
      - LLM 服务端 log 有聊天请求但 5xx 错误 → 是 LLM 后端
      - LLM curl quick chat 失败（端口未 LISTEN / HTTP 5xx / 超时）→ 是 LLM 后端
      - dispatcher stderr 有 "Connection refused" + 端口错配 → 是配置问题
    - **5 步鉴别流程**（看到 Broken pipe / aiohttp / httpx / OpenAI SDK 错误时必跑, 避免误判修 LLM 后端）：
      1. **curl quick chat 到 LLM endpoint**（5 秒 health check）：
         ```bash
         curl -sS -m 5 -X POST <llm_base_url>/v1/chat/completions \
           -H "Content-Type: application/json" \
           -d '{"model":"<model>","messages":[{"role":"user","content":"ping"}],"max_tokens":4,"stream":false}' \
           -w "\nHTTP=%{http_code} time=%{time_total}s\n"
         # 健康: HTTP 200, response < 5s
         ```
      2. **看 LLM 服务端 log 时间窗**（关键权威指针, **不要只看 wrapper log**）：
         ```bash
         ls -la ~/.hermes/logs/llama/*.log   # 27B / qwen / GLM
         awk '/^YYYY-MM-DD HH:MM/{...}' ~/.hermes/logs/llama/*.log   # 拉时间窗
         grep -iE "error|closed|pipe|reset|timeout" ~/.hermes/logs/llama/*.log
         # 期望: 时间窗内 0 chat 请求 + 0 error 命中 → 客户端没触达
         ```
      3. **`lsof -p <stuck_pid>` 看 client fd**（找死连接在哪）：
         ```bash
         lsof -p <pid> | grep -E "TCP|UDP|sock"
         # 重点: 实际 ESTABLISHED 的 endpoint 是谁
         # 若 ESTABLISHED 到非 LLM endpoint（飞书 / 知识星球 / 阿里云 / 自建 https）= SDK 死连接在别处
         ```
      4. **看 wrapper / dispatcher 的 raw_log 全部内容**（不仅是错误信息）：
         ```bash
         cat <wrapper_log>
         # 看: 错误信息前有没有其他 https 调用栈? SDK 内部 hang 在哪?
         ```
      5. **综合判定**：
         - LLM 健康 + 服务端 0 请求 + client fd 不在 LLM = **客户端 SDK 病,非 LLM 后端**
         - LLM 健康 + 服务端有请求但 5xx = LLM 临时问题（补跑可自愈）
         - LLM 不健康 + 服务端 5xx = LLM 后端真挂
    - **根因机理**（**未确定, I-003 立项待朱雀定根**）：
      - hermes SDK 用 aiohttp / httpx / OpenAI SDK 长连接 LLM
      - 长时间空闲后, LLM 服务端 keep-alive timeout 关连接（5min-15min 典型）
      - SDK 客户端 keep-alive 池不知道连接已关, 下次复用时 write 触发 SIGPIPE/Broken pipe
      - 3 次重试都走同一死连接 → 3 次 Broken pipe → SDK 内部 hang / 抛错退出
    - **诊断指纹**（**4 类并存**才算命中, 单类不够）：
      - **指纹 1**: LLM curl quick chat 0 错误 < 5s
      - **指纹 2**: LLM 服务端 log 时间窗 0 chat 请求
      - **指纹 3**: client lsof 无 socket 与 LLM, 但 ESTABLISHED 到其他 https
      - **指纹 4**: 进程 S 状态 0% CPU sleep + 0 socket 与 LLM + 加载了 aiohttp/websockets 库
    - **修法方向**（**I-003 朱雀方案未到, 临时不要动手**）：
      - **A 修 hermes SDK**（推荐, 根治）：改 aiohttp TCPConnector 设 `keepalive_expiry=10` / `force_close=True` / 每次新建连接
      - **B 修 LLM 后端 keep-alive**（边缘）：调 llama-server 的 `--timeout` / `--keepalive`
      - **C dispatcher 端加 Broken pipe / hang 检测**（兜底, pitfall 14 A1/A2/A3 模板的扩展）：检测到 Broken pipe 时不调 LLM 重试, 直接 exit 0 + 写 wiki no_change
    - **不变量**：
      - **看到 Broken pipe, 先 curl 5 秒 health check, 再判方向**——不要直接修 LLM 后端
      - **lsof 看 client 实际连接的 endpoint, 不预设是 LLM**——死连接可能在飞书 / 知识星球 / 阿里云
      - **LLM 服务 log 时间窗搜索 = 唯一权威**——wrapper log 不能证明 LLM 端真的收到请求
      - **同一执行角色同任务连续 2 次不同形态失败 = 升级朱雀立项**（红线 5: 5:00 SIGKILL 家族 A + 8:09 Broken pipe SDK hang, 两形态同根 = I-003）
    - **反例信号**（命中其一就是踩坑, 会浪费时间修错方向）：
      - 看到 Broken pipe 直接 `kill <llm_pid>` 重启 LLM → 错!LLM 端可能健康
      - 报"LLM 后端挂了" 给主公 → 错!先 5 步鉴别
      - 反复 `cronjob run` 试补跑 → 错!同根因再试还是 Broken pipe, 浪费 token
      - 只看 wrapper log / raw_log 判方向 → 错!权威指针是 LLM 服务端 log
      - 派青龙修 LLM 后端配置 → 错!根因不在 LLM, 在 hermes SDK
    - **实战案例**：`references/dispatcher-broken-pipe-sdkmistake-pattern-2026-06-18.md`（I-003 立项实战 + 5 步鉴别 + 4 指纹 + 修法方向）
    - **Cross-ref to auto-evolution retry-with-backoff (E2 收口)**: 27B 稳定性三件套之一。当 27B llama-server 长期空闲后 httpx keep-alive 死连接触发的 Broken pipe, auto-evolution §Patch Loop step 8a 已实现 retry-with-backoff（sleep 30s → retry once; 2 次仍 Broken pipe → BLOCKED + 不 commit）。**本 pitfall 21 负责诊断方向（客户端 SDK 病 vs LLM 后端病）；auto-evolution §8a 负责执行侧重试策略。** 二者互补：
      - 诊断走本 pitfall 5 步鉴别（先 curl health check 排除 LLM 后端）
      - 执行侧 retry 走 auto-evolution §Patch Loop 8a
      - 持续 2 次仍 Broken pipe → auto-evolution 判 `BLOCKED`, 不 commit; 本 pitfall 表明应升级朱雀（I-003 已立项）
    - **Note**: 本 pitfall 不修改 hermes SDK（上游源码）、不修改 dispatcher（E3 已硬 commit 31b3220c）。修法方向：若诊断后确认客户端病且 auto-evolution retry 仍失败, 等朱雀方案, 临时不开工。
    - **与已有 Pitfall 对比**：
      - Pitfall 8a/8b = "mktemp 坑 + SIGKILL 分家族"（**wrapper 层**）
      - Pitfall 14 = "SIGKILL 三件套 A1/A2/A3"（**SIGKILL 修法**）
      - Pitfall 18 = "jettison vs bug 鉴别"（**根因排序**）
      - Pitfall 20 = "手动 cronjob run 不更新 jobs.json"（**元数据**）
      - **本 Pitfall 21 = "Broken pipe 误判 LLM 后端, 实际 SDK 死连接"**（**诊断方向**）—— 5 个 pitfall 互补覆盖"现象分类→修法→根因→元数据→诊断方向"全周期
22. **ps -o etime 误读陷阱**（2026-06-18 zhuque I-002 8:13 实战新增）—— 大象看到某 PID `etime=06:51` 误以为"hermes 进程卡 6h51m"时,**那可能是 bash wrapper 的 etime, 不是 hermes 进程本身**。bash wrapper 早启动了, 等 hermes 早 exit 后还在等, 看 etime 容易误判。报"X 进程卡 N 小时"前**必看 ppid + 子进程链**。
    - **典型误判链**：
      1. `cronjob run` 或 dispatcher 派 hermes → 启动 `bash -lic '... hermes --profile zhuque chat -q ... > /tmp/out.log'` (wrapper)
      2. wrapper 启动 hermes 子进程 → hermes 跑完 exit (或 9 分钟 SIGINT 死) → wrapper 写 "DONE exit=$?" → wrapper exit
      3. 但**如果 hermes 进程卡住, wrapper 会一直等**, wrapper etime 持续增长
      4. 大象看 `ps -o etime -p <wrapper_pid>` → 看到 06:51 → **误判 hermes 卡 7 小时**
      5. 实际：hermes 进程 9 分钟前就 SIGINT 死了, wrapper 在写 "DONE exit=130" 后正常 exit, 是大象看的时机不对
    - **4 步鉴别流程**（报"卡 N 小时"前必跑）：
      1. **看 ppid 和子进程链**（关键, 1 步定位）：
         ```bash
         ps -o pid,ppid,etime,stat,command -p <pid>
         # ppid = 1 → hermes 进程（被 init 接管, 父 wrapper 已死）
         # ppid = wrapper_pid → wrapper 的子进程, wrapper 还在等
         ```
      2. **找实际 hermes 进程**（不是 wrapper）：
         ```bash
         pgrep -lf "hermes --profile <profile>" | grep -v grep
         # 或: pgrep -P <wrapper_pid>  # 看 wrapper 的子进程
         ```
      3. **读 wrapper log 的时间戳**（权威指针, log 自己会记）：
         ```bash
         head -1 /tmp/<wrapper>_out.log   # session_id 启动时间
         tail -5 /tmp/<wrapper>_out.log   # "DONE exit=N" 终止时间
         # 实际 hermes 运行时间 = tail timestamp - head timestamp
         ```
      4. **如果 hermes 真卡**（ps S 0% CPU + 长 etime）→ 看 lsof 找 hang 在哪个 fd / 哪个 syscall
    - **实战案例**（2026-06-18 8:13-8:22 zhuque I-002）：
      - 大象看 `ps -o etime -p 29091` → 看到 06:51（实际 6h51m 后已 exit, 大象误读时戳）
      - 报主公"zhuque I-002 跑了 7 小时还在跑, stuck"
      - 主公选 C 派 I-003
      - 大象 8:29 复查 → `ps -p 29091` → **etime 空白 = 进程已 exit**
      - 查 `/tmp/zhuque_I002_out.log` → 50 字节 = `session_id: 20260618_081330_91973c\nDONE exit=130`
      - 实际：zhuque I-002 跑了 **9 分钟** (8:13:30 → 8:22), SIGINT 死, 没出 plan
      - 大象初判"7h stuck"是错的, 是把 bash wrapper etime 误当 hermes etime
    - **不变量**：
      - **报"X 进程卡 N 小时"前必看 ppid + 子进程链**（1 步定位, 5 秒成本）
      - **bash wrapper etime ≠ hermes 进程 etime**——不可混用
      - **/tmp/<wrapper>_out.log 末行 timestamp = hermes 实际终止时间**（最权威）
      - **"进程卡 N 小时"诊断前必跑 4 步鉴别**——避免误报 incident 升级
    - **反例信号**（命中其一就是踩坑）：
      - 看到 PID etime 长就直接报"卡 N 小时" → 错!可能是 wrapper
      - 派朱雀立项处理"卡 N 小时 stuck" → 浪费朱雀 token, 实际可能已 exit
      - 看 jobs.json 的 `last_run_at` + 当前时间算"卡多久" → 错!那是上次自然触发时间, 与本次手动 run 无关（pitfall 20）
      - `kill -9 <wrapper_pid>` 想"救活" stuck 进程 → 错!已经 SIGINT 死的进程救不活, 而且 SIGKILL 不可 trap（pitfall 14 A3）
    - **与已有 Pitfall 对比**：
      - Pitfall 2 = "cronjob action=run 立即返回"（**返回时机**）
      - Pitfall 20 = "手动 cronjob run 不更新 jobs.json"（**元数据**）
      - **本 Pitfall 22 = "ps -o etime 误读 bash wrapper 为 hermes"**(**进程身份**层)—— 3 个 pitfall 互补覆盖"调度→元数据→进程身份"手动 run 诊断全周期
      23. **bash 函数内 `set -e` + `wait` 触发非预期 exit**(2026-06-18 I-003 dispatcher A-3 函数实战新增) —— 实现 background + timeout 模式的 bash 函数时,**`wait` 必须在 `set +e` 期间**(或在 `wait ... || rc=$?` 形式下)调用,否则子进程任何非零 exit code 都会触发 set -e 立即 exit,**导致函数后续赋值语句(`QINGSHE_OUTPUT`/`QINGSHE_EXIT`/`rc`)不执行,下游 parse/translate/wiki 写入全跳**——比修复前更糟糕。
       - **症状对(典型)**:
         - 后台启动子进程后,函数体内调 `wait "$qpid" 2>/dev/null`
         - 子进程非正常退出(hermes 命令未找到 / qingshe profile 不可达 / 子进程自身退出码非 0)
         - wrapper 在 `wait` 之后**静默退出** `exit=子进程退出码`(如 127)
         - **下游全部跳过**:`$QINGSHE_OUTPUT` / `$QINGSHE_EXIT` 仍是初始空值;`if [ "$QINGSHE_EXIT" -eq -9 ]; then` 不进;`grep`/`write wiki record` 全部跳过
         - 跑完后 `$BRIEF_DIR` 空(无 raw_log / brief.md / wiki record)—— **比修复前更糟**
       - **根因机理**:bash 语义下,`set -e` 期间任何命令非零退出都触发 immediate exit(包括 `wait`)。函数继承调用者的 set 选项,不会自动重置。`local QINGSHE_OUTPUT` 之类的 local 声明也不影响 set -e 行为。
       - **修法**(3 选 1,**推荐方案 A**):
         - **A. 显式 set +e / set -e 包裹(推荐,最清晰)**:
           ```bash
           set +e
           wait "$qpid" 2>/dev/null
           local rc=$?
           set -e
           QINGSHE_OUTPUT="$(cat "$tmp_out" 2>/dev/null)"
           rm -f "$tmp_out"
           QINGSHE_EXIT=$rc
           ```
         - **B. `|| rc=$?` 兼容写法**(简洁,但 `rc` 必须是 non-local 变量):
           ```bash
           wait "$qpid" 2>/dev/null || rc=$?
           local rc=$?
           ```
           ⚠️ `|| local rc=$?` 不可用——`local` 自身非零返回会触发 set -e
         - **C. `|| true` 兜底(不推荐,丢失 rc)**:
           ```bash
           wait "$qpid" 2>/dev/null || true
           local rc=$?  # 此时 $? 是 true 的 0,不是 wait 的真实 rc
           ```
       - **5 行实证 recipe**(任何 wrapper 都能复现):
         ```bash
         bash -c '
         set -euo pipefail
         sim() {
             local tmp_out="/tmp/dry_$$"
             NONEXISTENT_BIN --cli >"$tmp_out" 2>/dev/null &
             local qpid=$!
             while kill -0 "$qpid" 2>/dev/null; do sleep 1; done
             wait "$qpid" 2>/dev/null   # ← set -e 期间,qpid 已死 → wait 拿 127 → exit
             local rc=$?                # ← 永不执行
             VAR="$(cat "$tmp_out")"    # ← 永不执行
         }
         VAR="init"
         sim
         echo "AFTER: VAR=[$VAR]"  # ← 永不执行
         '
         # 期望: exit=127 + 0 行 "AFTER" 输出
         ```
       - **关键不变量**:
         - **写新 background + timeout 函数时,wait 必须在 set +e 期间**
         - `local` 声明 ≠ 取消 set -e——函数体内 set 选项继承自 caller
         - **A1/A2/A3 三件套 + A-3 background 模式都需遵循此规则**——任何带 `wait` 的 wrapper 都中招
         - **路径 + dry-run 必跑**(`bash -n` 不够,语法 OK 但语义错,必须实证 dry-run)
       - **修法 A 的 dispatcher-style 完整 patch**:
         ```diff
              local elapsed=0
              while kill -0 "$qpid" 2>/dev/null; do
                  ...
              done
         +    set +e
              wait "$qpid" 2>/dev/null
         +    set -e
              local rc=$?
              QINGSHE_OUTPUT="$(cat "$tmp_out" 2>/dev/null)"
              rm -f "$tmp_out"
              QINGSHE_EXIT=$rc
         ```
       - **反例信号(命中其一就是踩坑)**:
         - 写完 `set -e` 函数含 `wait` 没显式 set +e → 99% 触发本 pitfall
         - 函数体内 `wait ... || true` 后立即 `local rc=$?` → rc 是 true 的 0,不是 wait 的真实 rc
         - `bash -n` 验证通过就当完成 → 错!`set -e` + `wait` 语法 OK 语义 fail,必须实证 dry-run
         - 跑 dispatch 任务出 rc=127/130/137 但**没写产物** → 立即怀疑本 pitfall
         - 修复前"OK 但不写产物"→ 修复后"OK 写产物"是退步,得看到具体产物落地才算成功
         - 派工 brief 写"修复 dispatcher A-3 hang" 但**不强调 set -e 治理** → 青龙可能再踩坑
       - **实战案例**(2026-06-18 I-003 A-3 函数 commit `15c998aa` 引入):
         - 函数体 line 134-153:`HERMES_PROFILE=qingshe hermes ... &` 后台启动 → `set -e` → `wait` 拿 127 → exit
         - 大象 2 件套验收时 dry-run 复现:`exit=1` + `$BRIEF_DIR` 空 + 无 wiki record
         - 5 行 bash 实证(NONEXISTENT_BIN)确认根因
         - 修法:在 `wait` 前后加 `set +e` / `set -e`(方案 A),1 commit
       - **全仓 wrapper 排查命令**(找所有含 `wait` 的 wrapper):
         ```bash
         grep -lE '^\s*wait ' ~/.hermes/scripts/**/*.sh ~/.hermes/scripts/*.sh ~/.hermes/scripts/cron/no_agent/*.sh 2>/dev/null
         ```
       - **派工 brief 防御段(写新 wrapper / 改旧 wrapper 必加)**:
         ```markdown
         ### set -e 治理(**Pitfall 23 强制要求**)
         - 函数内任何 `wait` 调用必须显式 set +e / set -e 包裹
         - dry-run 必跑:①正常路径 ②失败路径(注入 false / 不可达环境)—— 验证产物存在 + 全局变量已赋值
         - **不能**凭 `bash -n` 通过就当完成
         ```
       - **完整 reproduction + 4 修法变种 + dispatcher patch 模板**:`references/bash-set-e-wait-bug-2026-06-18.md`
       - **与已有 Pitfall 的对比**:
         - Pitfall 14 = "SIGKILL 三件套 A1/A2/A3"(**SIGKILL 修法**层)—— A-3 函数本身在此坑下被本 Pitfall 23 命中
         - Pitfall 22 = "ps -o etime 误读 bash wrapper 为 hermes"(**进程身份**层)
         - **本 Pitfall 23 = "bash `set -e` + `wait` 触发非预期 exit"**(**bash 语义陷阱**层)—— 3 个 Pitfall 互补覆盖 wrapper 编写期的语义陷阱(hang/身份/errexit)
24. **SIGKILL 阻断 commit 写入(commit 末端 family C, diff 落 working tree 但未 commit)收口 SOP**(2026-06-18 I-003 dispatcher A-3 fix-up 实战新增) —— **SIGKILL 反复阻断长任务末端**(commit 阶段),**不**等于失败——diff 经常已落到 working tree,仅 commit 步骤被 OS 杀。派工前**必**收口 SOP + 派**最简角色**(青蛇/青蛇极小 brief)走非 LLM 路径 / 或 LLM 健康路径。
    - **症状对(典型)**:
      - `hermes --profile <p> chat -q <brief> ... > /tmp/out.log 2>&1; echo "DONE exit=$?" >> /tmp/out.log` 返回 `exit=-9`(137)
      - 进程**不是**卡死,是被 OS SIGKILL 杀
      - `/tmp/<task>_out.log` 末尾常见 1-2 行(可能含 `DONE exit=-9` 标记)或停在 review 阶段
      - **`git status` 显示 M <brief 范围内文件>**—— diff 已落,只是没 commit
      - **`git log` 无新 commit**—— 收口被阻断
    - **根因机理**:
      - macOS jetsam 内存压力命中 → 杀长任务末端进程(commit / crystallize 阶段)
      - launchd RunningBoard 机会性 SIGKILL(launchd 觉得进程"idle"或资源占用高)
      - 子进程派生后 socket fd 失效(fork 后 pipe 断)
      - **SIGKILL 不可 trap**——一旦被 SIGKILL,任何 trap cleanup 都不执行
    - **真实案例**(2026-06-18 09:42 - 09:48 I-003 dispatcher A-3 fix-up):
      - **1st 派工**(青龙 fix-up chat): 进程 SIGKILL exit=-9,review diff hunk 已生成在 log,diff 落 working tree
      - **2nd 派工**(青龙 commit-only 极小 brief): 进程 SIGKILL exit=137(`DONE exit=137` 写入),commit 未落地
      - **3rd 派工**(青蛇 commit 走 27B): 27B 未启 + SIGKILL 阻断,仍然失败
      - **4th**(主公授权重启 27B): 27B 健康 + 派青蛇 commit,**成功**(`proc_b071e79471eb`)
    - **收口 4 步 SOP**(SIGKILL 阻断 commit 后必跑):
      1. **看 `git status` 确认 M 状态**:
         ```bash
         cd ~/.hermes && git status --short
         # 期望: M <brief 范围内文件> —— 证明 diff 已落,仅 commit 未执行
         ```
      2. **独立验证 diff 是否正确**(按 brief 核对):
         - `git diff <file>` 看实际改动
         - `git diff --stat` 看 +N -M 是否符合 brief 预期
         - 必要时手动跑 fresh verification(注入 fake rc 模拟)
      3. **派最简角色 commit**(极小 brief, <30s 完成, **按 SIGKILL 阻断程度升级**):
         - **首选 青蛇**(`qingshe` 依赖本地 27B): 极简 repo-contained 任务,不需要 subagent 推理
         - **次选 青龙**(`qinglong` 走 glm-5.2/deepseek fallback): 27B 不可用时
         - **三选 白虎**(`baihu` 走 deepseek-v4-pro/opencode-go 远程 API,**不依赖 27B**): 青龙 SIGKILL 阻断 ≥2 次 + **主公明确授权**时(2026-06-18 I-003 fix-up 实战:青龙/青蛇/朱雀 全部 SIGKILL 后主公授权白虎,白虎 commit 在 SIGKILL 前意外完成 86dd19b9)
         - **避免** 朱雀 —— 调研角色,commit 收口不在其边界
         - **升级触发条件**(满足任一即应换白虎,不等):① 青龙补 commit SIGKILL 2 次 ② 青龙+青蛇 双 SIGKILL ③ 27B 不可达且青龙 fallback 也 SIGKILL ④ 主公明示"派白虎收口"
      4. **大象不直接 commit** —— 违反 SOUL 红线 7"不写代码、不改配置、不跑业务脚本、不复核、不 commit";**不**用"大象直接 commit"作为收口路径
    - **`git commit -F msg_file` 抗 SIGKILL 模式**(2026-06-18 I-003 实战新增,**所有 SIGKILL 阻断收口必用**):
      ```bash
      # 1. 写 message 到文件(避免 heredoc 长字符串 + 减少 inline 风险)
      cat > /tmp/I003_fixup_commit_msg.txt <<'MSG_EOF'
      fix(cron): dispatcher A-3 set -e wait bug fix-up (I-003 follow-up)

      I-003 commit 15c998aa 引入 A-3 函数,set -e 期间 wait 拿非零 rc
      触发 set -e 提前 exit,导致 hermes 启动失败时 dispatcher 整体
      exit 1,wiki/raw_log/brief 全不写——比修复前更糟。

      本 fix-up 在 wait 前后各加 1 行 set +e / set -e,wait 拿的 rc
      不再触发 set -e 退出。diff +2 行无其他改动。
      MSG_EOF

      # 2. stage + commit 用 -F(不是 -m)
      git add <file>
      git commit -F /tmp/I003_fixup_commit_msg.txt

      # 3. 验证
      git log --oneline -3
      ```
      - **优势**:msg 文件预先 atomically 写好,commit 步骤本身极小,大幅降低 SIGKILL 阻断概率
      - **不写 -m "long string"**:inline 长字符串增加 heredoc 解析 + set -e 风险
      - **msg 文件路径惯例**:`/tmp/<incident>_commit_msg.txt`(incident 编号,避免冲突)
    - **27B 重启 recipe**(派青蛇前必跑,主公授权后):
      ```bash
      # 1. bootstrap plist
      launchctl bootstrap gui/501 /Users/loyuruan/.hermes/config/launch_agents/com.hermes.localmodel.llama-27b.plist
      # 2. kickstart 强制启动(plist RunAtLoad=false,需 kickstart)
      launchctl kickstart -k gui/501/com.hermes.localmodel.llama-27b
      # 3. 等待 17GB MTP 模型加载(60-120s),轮询 health
      for i in $(seq 1 10); do
          sleep 15
          h=$(curl -sf --max-time 3 http://127.0.0.1:18085/health 2>/dev/null)
          if [ -n "$h" ]; then
              echo "✅ 27B 健康 at ~$((i*15 + 60))s"
              break
          fi
      done
      # 4. 验证进程 + RSS(预期 20-21GB)
      ps -o pid,rss,command -p $(pgrep -f "llama-server.*18085" | head -1)
      ```
    - **派工 brief 极简模板**(SIGKILL 阻断收口专用):
      ```markdown
      ## 任务: dispatcher <X> commit 收口(极小, <30s 完成)
      - `git status` 当前: `M <file>`(已实测)
      - diff 预期: <+N -M 摘要>
      - 必跑: ① `bash -n <file>` ② `git diff --stat <file>` ③ `CODEX_REVIEW_PATHS=<file> bash scripts/review_gate.sh` ④ `git add <file>` + `git commit -m "<msg>"` ⑤ `git log --oneline -3` 验证
      - 必跑场景 2 dry-run(回归): `PATH=/nonexistent bash <file>; echo exit=$?` 验证 exit=0 + BRIEF_DIR 写产物
      - 边界: ❌ 禁止再改源码  ❌ 禁止 stage 其他文件  ❌ 禁止 amend 已有 commit
      - 27B 状态: <已健康 PID XXX / 未启>
      ```
    - **27B 依赖门禁**(派青蛇前必跑):
      - **派青蛇前**:`curl -sf --max-time 3 http://127.0.0.1:18085/health` 必须返回 `{"status":"ok"}`
      - **27B 未启**: 派青龙走 fallback(`glm-5.2/zai` + `deepseek-v4-flash/deepseek` 独立 provider,不受 Z.AI 401 影响)
      - **重启 27B**(主公授权后):
        ```bash
        launchctl bootstrap gui/501 /Users/loyuruan/.hermes/config/launch_agents/com.hermes.localmodel.llama-27b.plist
        launchctl kickstart -k gui/501/com.hermes.localmodel.llama-27b
        # 等 60-120s(17GB MTP 模型加载)+ 轮询 health
        for i in $(seq 1 10); do
          sleep 15
          h=$(curl -sf --max-time 3 http://127.0.0.1:18085/health)
          [ -n "$h" ] && echo "✅ 27B 健康 at $((i*15))s" && break
        done
        ```
    - **不变量**:
      - **SIGKILL 阻断 commit ≠ 失败** —— 看 `git status` M 状态确认 diff 已落,再决定收口路径
      - **大象不 commit 业务改动** —— 即使 diff 100% 验证正确,违反 SOUL 红线 7
      - **派工前必查 27B 健康** —— 青蛇 SIGKILL 概率与 27B 可达性负相关
      - **极小 brief 优先** —— SIGKILL 概率与任务长度正相关
      - **不在 SIGKILL 阻断后立即派同 profile** —— 换最简角色(青蛇)或换 LLM(fallback)
    - **反例信号**(命中其一就是踩坑):
      - SIGKILL 阻断后立即派同 profile 重做 → 几乎必再 SIGKILL(同 LLM / 同环境)
      - 大象直接 commit → 违反 SOUL 红线 7,即使 diff 正确
      - 派朱雀/白虎做 commit 收口 → 超出角色边界(朱雀=研究, 白虎=审查)
      - 派青蛇时 27B 未启 → 青蛇 SIGKILL 概率 100%
      - brief 写"重做整个修改"而非"commit 收口" → 浪费一轮派工
      - 看到 exit=137 直接放弃 → 错!看 git status M 状态,可能 diff 已落只需 commit
    - **与已有 Pitfall 对比**:
      - Pitfall 2a = "不要在 < 10 min 内派同 job 多次补跑"(**节奏**层)
      - Pitfall 14 = "SIGKILL 三件套 A1/A2/A3"(**SIGKILL 修法**层)
      - Pitfall 18 = "jettison vs bug 鉴别"(**根因**层)
      - Pitfall 20 = "手动 cronjob run 不更新 jobs.json"(**元数据**层)
      - Pitfall 23 = "bash set -e + wait 触发非预期 exit"(**bash 语义**层)
      - **本 Pitfall 24 = "SIGKILL 阻断 commit 写入收口 SOP + 27B 依赖门禁"**(**commit 收口 + LLM 健康**层)—— 6 个 Pitfall 互补覆盖 SIGKILL + 派工 + LLM 健康全周期
    - **实战案例**：2026-06-18 I-003 dispatcher A-3 fix-up 4 派工完整链路：
      - 1st 派青龙 chat fix-up（改 dispatcher 源码）：exit=-9 SIGKILL，diff 落 working tree
      - 2nd 派青龙 chat commit-only（极小 brief，不动源码）：exit=137 SIGKILL，commit 未落
      - 3rd 派青蛇 commit（27B 未启）：预期 SIGKILL（因 27B 不可达），未执行
      - 4th：主公授权重启 27B → 27B 健康（113s 加载）→ 派青蛇 commit → **成功**（`proc_b071e79471eb`）
    - **完整 reproduction + 27B 重启 recipe + 派工极小 brief 模板**：`references/sigkill-blocked-commit-recovery-recipe-2026-06-18.md`（含 4 派工实战链路 + 7 步决策树 + 白虎 commit 边界 + 27B launchctl bootstrap + kickstart 完整命令）
    25. **重启后 cron auto-recovery vs manual run 决策树 + "我自己来查"工作流 pivot + 背景长任务并行查日志**（2026-06-18 12:19-12:30 实战新增）—— 大象在补跑清单对话中遇到 3 个高频模式，必须分清：
    - **A. Auto-recovery 已发生**（d2a1df47 12:25 模式）：重启后 cron scheduler 自动补跑了错过窗口 → `last_run_at` 在重启后被更新 + `last_status=ok` → **不**手动补跑
    - **B. 漏跑但 scheduler 未补**（68f17d30 08:45 模式）：`last_run_at` 仍停在重启前时间 → 手动 `cronjob action=run` 补跑
    - **C. 跑了但失败**（8ab3eccd / 821e3498 模式）：`last_run_at` 重启后已更新 + `last_status=error` → **先**查错误根因再决定是否值得补跑（很多是持续故障，重跑也 fail）
    - **auto-recovery vs manual run 5 秒决策法**（**必跑**，避免重复补跑浪费 token / 撞家族 C 二次失败）：
    ```bash
    # 1. 看 jobs.json 的 last_run_at 是否在重启后被更新
    # 重启时间点：uptime 算，或用 launchd.log 时间戳定位
    # 例：12:19 重启，cron job 排班 12:25 自动触发 → last_run_at 应在 12:19 后
    cronjob(action='list')  # 看 last_run_at
    # 2. 分诊：
    #    last_run_at 在重启后 + status=ok → A 模式，**不**补跑
    #    last_run_at 仍停在重启前 + 未到下次 schedule → B 模式，cronjob action=run
    #    last_run_at 在重启后 + status=error → C 模式，先读错误 .md 看根因
    ```
    - **重启时间点定位法**（不知道上次重启时间时）：
    ```bash
    # 方法 1: uptime（最简单）
    uptime
    # 方法 2: launchd 启动时间 = 系统启动时间
    ps -o pid,etime -p 1
    # 方法 3: kernel 启动日志
    log show --predicate 'eventMessage CONTAINS "BOOT_TIME"' --last 24h --style compact 2>/dev/null | tail -3
    ```
    - **不变量**：
    - **last_run_at 在重启后** = scheduler 跑过（成功或失败都算）= 不要再派自然触发窗口的任务
    - **last_run_at 停在重启前** = scheduler 漏跑 = 手动补跑
    - **手动 cronjob action=run 不更新 last_run_at**（pitfall 20 已记录）—— 核验补跑结果看产物文件，**不**看 jobs.json
    - **"我自己来查"工作流 pivot**（**用户明确偏好，2026-06-18 12:24 实战**）—— 主公说"我自己来查"或类似信号时，**立即停止**深挖根因，转为列清单/执行模式：
    - 立即停手：不再 `log show` / `ps aux` / 查 kernel panic / 查 launchd 日志
    - 切换：列漏跑清单 / 逐项补跑 / 给主公 A/B/C 选项
    - **不**回嘴"我建议再查一下 X"或"也许还应该看 Y"——主公意图明确，让出调查权
    - **不**再 commit 任何诊断性改动——主公要亲自查，**不**用"我已经写了一半"绑架主公
    - **不变量**：user preference embedding 落在 SKILL.md 而非 memory（因为是"怎么做这类任务"而非"用户是谁"）
    - **反例信号**（命中其一就是没看清主公意图）：
      - 主公说"我自己来查"后还继续跑诊断命令 → 错
      - 主公说"我自己来查"后还说"我先把 X 跑完" → 错
      - 主公说"你自己做主"但没明确边界 → **应该**问边界，不是直接动手
    - **背景长任务 + 并行查其他失败日志**（**效率模式，2026-06-18 12:36 实战**）—— no_agent 长任务（5-15 min LLM compile 类）在背景跑时，**不**傻等，**不**轮询间隔太密：
    - 启动补跑 `cronjob action=run` 后立即返回（pitfall 2）
    - **不**盲 `sleep 60` 轮询（浪费 token）
    - **应该**立即并行做：①查其他漏跑项的 error 日志（read_file 读最新 .md）②评估是否值得补跑 ③给主公分诊建议
    - 等到主公问"那个跑完没"或下一个汇报节点，再用 `ls -lat <output_dir> | head -3` 查产出文件
    - **反例信号**（命中其一就是效率低下）：
      - 启动补跑后立即 `sleep 60` 然后查 log → 浪费 60s + 1 个 tool call
      - 启动补跑后什么都不做等主公问 → 浪费对话轮次
      - 在 LLM compile 类任务背景跑时尝试 `kill` 进程想加快速度 → 错！会破坏任务一致性
    - **与已有 Pitfall 对比**：
    - Pitfall 2a = "不要在 < 10 min 内派同 job 多次补跑"（**节奏**层）
    - Pitfall 14 = "SIGKILL 三件套 A1/A2/A3"（**SIGKILL 修法**层）
    - Pitfall 20 = "手动 cronjob run 不更新 jobs.json"（**元数据**层）
    - **本 Pitfall 25 = "auto-recovery vs manual run 决策 + 用户 pivot + 背景长任务并行查"**（**大象工作流效率**层）—— 4 个 pitfall 互补覆盖"补跑时机→修法→元数据→大象工作流"
    - **实战案例**（**2026-06-18 12:19-12:30 全流程**）：
    - 12:19 机器重启（根因：syspolicyd 内存压力可能触发系统看门狗）
    - 12:21 大象盘点：d2a1df47 auto-recovered (12:36) + 68f17d30 漏跑 + 8ab3eccd error + 821e3498 error
    - 12:24 主公说"我自己来查" → 大象立即停手诊断（不查 syspolicyd / 不查重启根因）
    - 12:25 大象列漏跑清单 + 主公说"开始"
    - 12:25 cronjob run 68f17d30（背景启动 LLM compile）
    - 12:25-12:30 大象并行查 #3 #4 错误 .md（不傻等）→ 报告根因（A 模式：auto-recovered 已无需补 / B 模式：68f17d30 漏跑正在补 / C 模式：8ab3eccd write-only blocked 不值得补）
    - 12:30 大象同时报告 syspolicyd 4.5GB 紧急状况 + A/B/C 选项给主公
    - 12:30+ 主公选 A（青蛇执行 sudo killall）→ 立项派工
    - **完整 reference**：`references/cron-auto-recovery-vs-manual-run-2026-06-18.md`（含三模式 5 秒决策法 + scheduler auto-recover 实测规律 + 重启时间点 5 种定位法 + 跟 pitfall 26 syspolicyd 强假设的联动）
    26. **重启根因可能由 syspolicyd 触发的强假设**（2026-06-18 12:19 实战新增，待朱雀立项验证）—— 观察 macOS 整机突然重启时，**第一嫌疑是 syspolicyd OOM 后系统看门狗强重启**：
    - **症状对**（**强信号组合**，命中 ≥3 即派朱雀验证）：
    - `uptime` < 5 min（刚重启）
    - `log show --predicate 'eventMessage CONTAINS "previous shutdown"' --last 24h` **空**（无 graceful shutdown 日志）
    - `locationd` 报 `was started after an unclean shutdown`（**强信号**——只有 OS 强杀/崩溃才报）
    - `log show --predicate 'eventMessage CONTAINS "panic"' --last 24h` **空**（不是 kernel panic）
    - 重启后 syspolicyd RSS 在 9 min 内窜到 4.5GB（**极快增长率**——之前观察 17GB in 2h 已经很快，本次 4.5GB in 9 min 表明泄漏在加速）
    - **根因机理**（**假设，未立项验证**）：
    - syspolicyd 内存泄漏到 5-17GB → kernel 内存压力 → syspolicyd 自身被杀或死锁 → 系统看门狗（kernel watchdog）判"系统异常" → 强重启
    - 不走 graceful shutdown 路径 → **没有** "previous shutdown" 日志
    - 强重启后 launchd 拉起新 syspolicyd → 循环再次开始（重启**不**是修复）
    - **鉴别 vs 正常重启**（**避免误判为软件更新触发**）：
    | 维度 | syspolicyd 强重启（假设） | 正常点菜单重启 | 软件更新触发重启 |
    |---|---|---|---|
    | previous shutdown 日志 | 空 | 有 | 有 |
    | locationd unclean shutdown | ✅ 报 | 不报 | 不报 |
    | syspolicyd RSS（重启后基线） | 80-200MB | 干净 <50MB | 干净 <50MB |
    | 启动后负载峰值 | 很高（30+） | 较低（5-15） | 中（10-20） |
    | 重启后 syspolicyd 增长速率 | **快**（9 min → 4.5GB） | 慢（稳定 <100MB） | 慢（稳定 <100MB） |
    | macOS 系统更新迹象 | 无 | 无 | 有（softwareupdated log） |
    - **大象在重启诊断时必跑 4 步**（**避免误判为软件更新触发**）：
    ```bash
    # 1. uptime（确认刚重启）
    uptime
    # 2. previous shutdown 日志（区分 graceful vs 强重启）
    log show --predicate 'eventMessage CONTAINS "previous shutdown"' --last 24h --style compact 2>/dev/null | head -5
    # 3. locationd unclean shutdown（强信号）
    log show --predicate 'eventMessage CONTAINS "unclean shutdown"' --last 24h --style compact 2>/dev/null | head -5
    # 4. syspolicyd 当前 RSS（确认根因家族）
    ps -o pid,rss,etime,command -p $(pgrep syspolicyd | head -1)
    ```
    - **立项条件**（满足任一即派朱雀验证假设）：
    - 同 fingerprint 一周 ≥ 3 次
    - 主公明示"立项查根因"
    - 重启频率明显上升（之前 1 周 0 次 → 现在 1 天 1 次）
    - syspolicyd 增长率持续加速（17GB/2h → 4.5GB/9 min）
    - **不变量**：
    - **重启后 syspolicyd RSS 80MB+ = 触发者进程重启后立刻运行**（即触发者没被禁止或没自己退出）
    - **不**仅看 `unclean shutdown` 报就下结论——这只是 OS 强杀的指纹，需要 syspolicyd RSS 数据配合
    - **不**修 syspolicyd 配置就当根治（pitfall 参考 syspolicyd 引用已记录三步根治只 reset 计数器）
    - **macOS 26.5.1 syspolicyd 三步根治不解决根因**——killall 只 reset 计数器，触发者（Codex/Cursor/Chrome）重启后立刻又跑 → 9 min 4.5GB
    - **实战案例**（2026-06-18 12:19，**未立项验证**）：
    - uptime 1 min
    - `previous shutdown` 日志空
    - `locationd was started after an unclean shutdown` 12:19:20.831 报
    - `panic` 日志空
    - 重启后 9 min syspolicyd 4.5GB（极快）—— 强假设成立
    - 主公说"我自己来查"后大象让出调查权，未立项
    - **实战案例**：`references/syspolicyd-memory-leak-sigkill-2026-06-18.md`（含三步根治不解决根因结论 + 4 步诊断法 + 与软件更新触发重启的鉴别表）
    27. **同业务类型 wrapper 治理扩散同步检查 + 多 cron 0 字节家族诊断**（2026-06-18 I-005 huben-forward-regular 实战新增）—— 当 SIGKILL 治理（如 A1/A2/A3 三件套）已落地到某 wrapper 时，**同业务类型的其他 wrapper 必须同步治理**——治理扩散是按业务类型批量做，不是按 wrapper 一个个做。同时，**多 cron 任务同 2h 段同时 0 字节 = launchd 内存压力系统性 SIGKILL 整族**，不是单点 bug。
        - **症状对（典型，I-005 13:00 告警）**：
          - `huben-forward-final.sh` 6-17 23:00 commit `79c7a78f` 治理范式（A1 SIGKILL 重试 + 124→0 normalization + mem_pressure level≥4 skip + forward.log tail 5 行 diag）
          - `huben-forward-regular.sh` 6-18 11:00 + 13:00 连续 SIGKILL 失败（exit 137 / **0B** + **225B** run_log 两种症状并存）
          - 同 2h 段 4 个 cron 任务同时 0 字节家族（huben-forward-regular 11:00 + 68f17d30 12:57 + e42b313e 12:07 + retail-sentiment-a-share-1210 12:16）
          - 11:00 0B vs 13:00 225B `Killed: 9` line 94 PID 32751 = 家族 A 启动期 vs 家族 B 运行中段（pitfall 8b 分类）的**两种 SIGKILL 症状同时出现**
          - syspolicyd RSS = 4.4GB（< 5GB 治理阈值）+ mem_pressure = 1 + load avg {6.65 6.10 5.99}（高但 jetsam 阈值不绝对）
          - SIGKILL 元凶未明（`log show jetsam` 无具体 kill 记录）
        - **根因机理**（**朱雀方案未到，定根待 I-005 收口**）：
          - 同 2h 段 4 cron 0 字节家族 = launchd 内存压力 + RunningBoard 机会性 SIGKILL 同步触发（pitfall 18 jettison 风暴模式）
          - 11:00 0B = 启动期 SIGKILL（家族 A）→ wrapper 启动后立即被 launchd 杀
          - 13:00 225B = 运行中段 SIGKILL（家族 B）→ forward_zsjx_to_huben.py 在做转发时被 OS 杀
          - **wrapper 防护不完整 = 偶发 SIGKILL 直接被报 failed**（A1 重试 + 124→0 normalize 都没有 = 治理范式没扩散到 regular）
        - **诊断 recipe（4 步 + 1 必查 grep）**：
          1. **同业务类型 wrapper 治理状态同步检查**（**必做**，避免漏修）：
             ```bash
             # 1. 找同业务类型 wrapper（grep 业务脚本引用 + 同 prefix）
             grep -l "run_forward_zsjx.sh\|forward_zsjx_to_huben" ~/.hermes/scripts/cron/no_agent/*.sh
             # 2. 对每个 wrapper grep A1/A2/A3 三件套的差异（缺一即 vulnerable）
             for f in <list>; do
               echo "=== $f ==="
               echo "  A1 SIGKILL retry: $(grep -c 'rc.*-9\|rc.*137' "$f")"
               echo "  124→0 normalize: $(grep -c '124.*0' "$f")"
               echo "  mem_pressure skip: $(grep -c 'mem_pressure\|memory_pressure' "$f")"
               echo "  forward.log diag: $(grep -c 'forward.log tail\|tail.*forward' "$f")"
             done
             # 3. 4 项任意 = 0 = vulnerable，列入改动清单
             ```
          2. **同 2h 段 0 字节家族识别**（**必做**，不要只修单 cron）：
             ```bash
             # 找 2h 窗口内所有 0 字节 run_log
             find ~/.hermes/logs/cron/no_agent/ -name "*_<window>*.log" -size 0 -mmin -120
             # 应≥3 = 系统性 SIGKILL 整族；=1 = 单点 SIGKILL（按家族 B pitfall 8b 走）
             ```
          3. **家族 A vs 家族 B 鉴别**（pitfall 8b）：
             - 0 字节 run_log = 家族 A 启动期被杀
             - 200-500 字节 + 1 行 `Killed: 9` = 家族 B 运行中段被杀
             - **两种症状同时出现** = 同一 wrapper 在不同时间点被不同 SIGKILL 路径杀
          4. **SIGKILL 元凶诊断**（`log show` 实证 + 走 pitfall 18 jettison 鉴别）：
             ```bash
             log show --predicate 'eventMessage CONTAINS "jetsam" OR eventMessage CONTAINS "Killed"' --last 1h
             log show --predicate 'process == "runningboardd" AND eventMessage CONTAINS "Ignoring jetsam"' --last 1h
             # 家族 A 强信号 = "service inactive" + "Ignoring jetsam update" × N
             # 家族 B 强信号 = "JETSAM_REASON_MEMORY_IDLE_EXIT" × N
             ```
        - **修法方向（I-005 立项派朱雀出方案，按"基线 + 增量"组织）**：
          - **A 同 wrapper 治理扩散**（必做）：把 `huben-forward-final.sh` 的 4 件套（commit `79c7a78f` 已含 A1 SIGKILL 重试 + 124→0 normalize + mem_pressure skip + forward.log tail diag）**复制**到 `huben-forward-regular.sh`（同 `run_forward_zsjx.sh` + 同 forward_zsjx_to_huben.py）
          - **B 0 字节家族根因**（按 pitfall 18 jettison vs bug 鉴别）：launchd 内存压力 SIGKILL 整族 → wrapper 修法只能"自愈 + 不报 failed"，**不**能消除 SIGKILL
          - **C 同步检查其他同 prefix wrapper**（grep 业务脚本引用 → 全部 vulnerable 列出）—— 治理扩散是按业务类型批量做
          - **D 不动的事**（**不**改 `jobs.json` / `jobs.config.json` schedule / **不**改 `run_forward_zsjx.sh` / **不**改 `forward_zsjx_to_huben.py`）—— 越界
        - **派工 brief 关键段**（**写新 wrapper SIGKILL 治理扩散工单时**）：
          ```markdown
          ### 同业务类型 wrapper 治理扩散（**Pitfall 27 强制要求**）
          - 必须列出全部同业务类型 wrapper（grep 引用 + 业务类型）
          - 必查每个 wrapper 的 A1/A2/A3 三件套状态（grep `rc.*-9\|rc.*137\|124.*0\|mem_pressure\|forward.log tail`）
          - 漏修的标 "vulnerable" 列入改动清单
          - 改后**统一**验证：3 个 wrapper 跑同一个 dry-run 场景（注入 SIGKILL / 注入 gtimeout 124）

          ### 0 字节家族诊断（**Pitfall 27 强制要求**）
          - 找 2h 段内 ≥3 个 cron 0 字节 = 系统性 SIGKILL 整族
          - **不**要按单 cron 修，按家族整修
          - **不**仅看 1 行 `Killed: 9` 就按业务 bug 修（按 pitfall 18 走 jettison 鉴别）
          ```
        - **不变量**：
          - **同业务类型 wrapper 治理必须同步扩散**——A 修了 B 没修 = 治理无效（B 失败仍报 failed）
          - **多 cron 同 2h 段 0 字节家族 = launchd 内存压力 SIGKILL 整族**——**不**是单点 bug
          - **wrapper 三件套（A1/A2/A3）+ 治理扩散必须组合**——只做三件套不做扩散 = 部分 wrapper 仍裸奔
          - **同业务脚本（run_forward_zsjx.sh / forward_zsjx_to_huben.py）多 wrapper 入口 = 治理必须**复制到每个入口**——`final` 修了 `regular` 没修 = 漏一半
          - **派工 brief 列"基线 + 增量"**——避免青龙只改单 wrapper 而漏其他同业务 wrapper
        - **反例信号**（命中其一就是踩坑）：
          - 修了 1 个 wrapper 就提交 → 业务覆盖不全（同 prefix 其他 wrapper 仍 vulnerable）
          - 看 1 个 cron 0 字节就单 cron 补跑 → 漏掉同 2h 段 SIGKILL 整族
          - 看到 1 行 `Killed: 9` 就按业务 bug 修（按 pitfall 18 走 jettison 鉴别）
          - 修 wrapper 时改 `run_forward_zsjx.sh` / `forward_zsjx_to_huben.py` → 越界（**禁止**改业务脚本）
          - 派工 brief 不列"同业务类型 wrapper 列表" → 青龙可能只改 1 个
          - 11:00 0B + 13:00 225B 当两个独立事件处理 → 错！是同一 wrapper 同 2h 段两次 SIGKILL（A/B 家族并存）
        - **实战案例**：2026-06-18 I-005 huben-forward-regular 11:00 + 13:00 连续 SIGKILL 失败：
          - 大象 13:00 收告警
          - evidence pack：jobs.json schedule `0 7-21/2 * * *`（每天 8 次） / wrapper 全文（final 治理范式 vs regular 漏修） / 4 cron 0 字节家族 / system 状态（syspolicyd 4.4GB / mem_pressure=1 / load 6.65）
          - 立项 I-005（I-001~I-004 已被占用）→ 派朱雀 PID 4004 出方案 A/B/C + 派青龙清单
          - 朱雀 PLAN_READY 待 20-40 min（本次会话派工后未闭环）
        - **完整 reference**：`references/incident-I005-huben-forward-regular-sigkill-2026-06-18.md`（I-005 立项 + 派工 + 等朱雀回填——本次会话朱雀方案未到，reference 待补全收口后写入）
        - **与已有 Pitfall 对比**：
          - Pitfall 8b = "exit -9 分家族 A/B"（**SIGKILL 现象分类**）
          - Pitfall 14 = "SIGKILL 三件套 A1/A2/A3"（**修法模板**）
          - Pitfall 18 = "jettison vs bug 鉴别"（**根因排序**）
          - Pitfall 19 = "wiki-compile-router 集群 + 真伪产出鉴别"（**集群模式**——5 cron 共享脚本批量修）
          - **本 Pitfall 27 = "同业务类型 wrapper 治理扩散 + 多 cron 0 字节家族"**（**业务治理扩散**层）—— 5 个 pitfall 互补覆盖 SIGKILL 现象→修法→根因→集群→业务扩散全周期

28. **huben_health_check cookie 过期 false positive——token 有效但文件 mtime > 5 天**（2026-06-18 实战新增；**commit 531098f1 已根治**：auto-refresh cookies > 4 天时自动从 Chrome 刷新）—— huben-forward-regular 的 health check 曾只检查 `~/.config/zsxq_cookies.json` 文件 mtime 是否在 5 天内，超期则 `exit 78` 拒绝启动转发。但 **mtime 旧 ≠ token 失效**——token 本身可能仍有效（HTTP 200）。
    - **症状对**：
      - `exit_code=78` + stderr `cookies 已过期 432056s (>432000s)` 
      - token 实际 API dry-run 返回 `HTTP 200`
      - 文件 mtime 确实 > 5 天
    - **根因**：health check 只做文件 mtime 硬上限（5 天 × 86400s），不做 HTTP dry-run 验证。
    - **修法**（大象 4 步，无需青龙/朱雀）：
      1. 安装 `browser-cookie3`（`pip3 install browser-cookie3`）—— 单次，已有则跳过
      2. 从 Chrome 提取当前 zsxq token 并写入 `~/.config/zsxq_cookies.json`
      3. 验证：`bash ~/.hermes/scripts/cron/lib/huben_health_check.sh 2>&1; echo "exit=$?"`
      4. 下次 cron 自然触发即可恢复——**不**需要手动 `cronjob run`
    - **不变量**：
      - mtime 旧 ≠ token 失效——必须先做 HTTP dry-run 确认
      - token 可能数周不过期（2026-06-18 实测：5 天前提取的 token 仍 HTTP 200）
      - 如果 token 也确实失效（HTTP 401），需主公手动在 Chrome 登录 zsxq 再提取
    - **完整 reference**：`references/huben-cookie-expiry-false-positive-2026-06-18.md`
30. **dispatcher 0 字节 start marker 误判 SIGKILL — marker-only false positive**（2026-06-20 E3 实战新增，参考 `skills/local-imports/auto-evolution/references/dispatcher-marker-only-sigkill-false-positive.md`）— 当 dispatcher cron 写 start marker（`: > "$RUN_MARKER"` truncate/create 0-byte 文件）+ 后续没立刻写产物时，fallback 路径可能误判为 SIGKILL。但 0 字节 marker 是设计的预期输出，**不是** SIGKILL 充分证据。**诊断指纹**（命中 ≥3 即 marker-only false positive）：
    1. start marker 0 字节且 mtime 等于脚本预期启动时间
    2. launchd 时间窗（SIGKILL 时刻 ±60s）无 hermes/qingshe/auto_evolution `exited due to SIGKILL`
    3. 同时段 SIGKILL 是其他无关进程（如 mdworker.shared sent by mds[121]）
    4. 有 Python/子进程 PID 在 marker mtime 附近启动并持续活动 10+ 分钟
    **修法**（dispatcher 侧 + fallback 侧组合）：
    - dispatcher 加 `STATUS_FILE="${BRIEF_DIR}/${RUN_ID}.status.json"` 心跳；write_status() helper 在 marker_created/prewarm_start/prewarm_ok/prewarm_failed/qingshe_spawned/qingshe_wait_done/final_* 9 阶段写入
    - fallback gate 加硬规则：禁止 marker-only 判 SIGKILL；必须满足 (cron output rc=-9/137) OR (launchd hermes/qingshe SIGKILL) OR (status timeout + qpid dead + no trace/commit) **三者之一**才触发 manual_single
    - BRIEF_PROMPT 显式 "DO NOT source auto_evolution_dispatcher.sh" 防递归
    **不修后果**：每天 5:00 走 fallback 浪费 30-40 min；backup manual_single 跟真 run 撞产物。
    **同 fingerprint 已发生**：2026-06-20 05:00（commit `31b3220c` 修复）；2026-06-19 22:11 dispatcher.sh 改动后同类风险。
    **反例信号**（命中其一就是踩坑）：
    - dispatcher 启动后只看到 0 字节 start marker 就报"SIGKILL"
    - cron output `last_status=ok` + 实际无产物（jobs.json 元数据 + 产物文件分离诊断）
    - 派朱雀研究"dispatcher SIGKILL"前**必**先 grep 0 字节 marker 是否设计预期（`grep ": > .*MARKER" <wrapper>`）
    - 派工 brief 写"修 dispatcher SIGKILL"但**不**要求加 STATUS_FILE 心跳 → 错过根治

30. **cronjob `script` 字段不要带 `scripts/` 前缀 — Hermes base 已是 `~/.hermes/scripts/`**（2026-06-19 rainees-finance-daily-brief 实战新增）—— 当 cron job 报 `Script not found: /Users/loyuran/.hermes/scripts/scripts/<path>` 时,根因是创建 job 时 `script` 字段多写了 `scripts/` 前缀;与同 family 的正确 job 对比即可确认。修法用 `cronjob update`,**不**手改 jobs.json。

31. **marker-only SIGKILL false-positive — 0 字节 .start marker 不是 SIGKILL 充分证据**（2026-06-20 E3 dispatcher 实战新增）—— `scripts/cron/no_agent/auto_evolution_dispatcher.sh` line `: > "$RUN_MARKER"` 设计上就是创建 0 字节文件；fallback playbook 把 0 字节 marker 当 SIGKILL 充分证据会误判，浪费 30-40 min daily_cron fallback。
    - **症状对（典型 false-positive）**：
      - dispatcher 启动 → 0 字节 .start marker 落盘
      - 无 trace / 无 wiki / 无 commit 输出
      - fallback playbook 触发 manual_single（误判 SIGKILL）
      - 实际：launchd log 04:55-05:15 时间窗内 hermes/qingshe 无 SIGKILL；Python PID 18035 启动后 29 min 仍活
    - **反例信号（命中即 false-positive）**：
      - `log show --predicate 'eventMessage CONTAINS "hermes-cron" OR eventMessage CONTAINS "auto_evolution"' --start "<window>" --end "<window>"` 输出空（hermes/qingshe 无 SIGKILL）
      - SIGKILL 命中的是 `com.apple.mdworker.shared`，由 mds[121] 发送（macOS Spotlight 内部）
      - 有 Python PID 在 .start 后 1-2 min 启动并持续活动（qingshe 实际跑通）
      - `kern.memorystatus_vm_pressure_level=1`（postmortem 正常，非 OOM）
    - **家族分类**：不是家族 A / B / jettison，是**其他 / marker-only false-positive + observability gap**
    - **修法**：
      1. dispatcher 加 `STATUS_FILE="${BRIEF_DIR}/${RUN_ID}.status.json"` + `write_status()` helper（runtime artifact，不 commit）
      2. 8 阶段写入：marker_created / prewarm_start / prewarm_ok / prewarm_failed / qingshe_spawned / qingshe_wait_done / final_success / final_blocked / final_no_change
      3. fallback gate 加硬规则：必须满足以下任一才 fallback：
         - cron output `rc -9/137`
         - launchd hermes/qingshe `exited due to SIGKILL`
         - status.json phase 超阈值无变化 + qpid 不存在 + trace/commit 无增长
         - QINGSHE_TIMEOUT + 60s 仍无 final status
      4. 同步更新 `skills/local-imports/auto-evolution/references/dispatcher-fallback-manual-delegate.md` 加"禁止 marker-only 判 SIGKILL"硬规则
    - **不变量**：
      - 0 字节 .start marker = "run 已进入 marker_created 阶段"，不是 SIGKILL
      - 单独 0 字节 marker ≠ SIGKILL 充分证据
      - fallback 必须有 ≥1 个硬规则满足才能触发（不允许 marker-only）
    - **实战案例**：2026-06-20 05:00:05 dispatcher 启动 → fallback 误判 SIGKILL → 大象走 manual_single → 朱雀 30 min ROOT_CAUSE_FOUND → 修法 dispatch commit `31b3220c`
    - **完整方案 wiki**：`~/.hermes/skills/rainevo/memory/macwiki/ai/朱雀研究/2026-06-20-E3-dispatcher-sigkill.md`（15848 字节）
    - **与已有 Pitfall 对比**：
      - Pitfall 8b = "exit -9 分家族 A/B"（**SIGKILL 现象分类**层）
      - Pitfall 18 = "jettison vs bug 鉴别"（**根因排序**层）
      - Pitfall 21 = "Broken pipe 误判 LLM 后端"（**诊断方向**层）
      - **本 Pitfall 31 = "marker-only false-positive"**（**控制面证据不足**层）—— 与其他 SIGKILL 分类互补
    - **症状对(典型)**:
      - `last_status="error"`
      - `last_error="Script not found: /Users/loyuran/.hermes/scripts/scripts/rainevo_reading/finance_daily_brief.sh"`(路径中 `scripts/` 重复)
      - 脚本文件实际存在:`ls ~/.hermes/scripts/rainevo_reading/finance_daily_brief.sh` 正常
      - 同 family 兄弟 job(同 `rainevo-finance-change-push`)的 `script` 字段是 `rainevo_reading/finance_change_push.py`(无 `scripts/` 前缀,正常格式)
    - **根因机理**:
      - Hermes cron scheduler 把 `script` 字段当**相对路径**拼到 base `~/.hermes/scripts/` 之后
      - 创建 job 时(主公/大象误以为 `pwd` 视角需要写完整路径)多写了 `scripts/`
      - 结果: `~/.hermes/scripts/` + `scripts/rainevo_reading/finance_daily_brief.sh` = `~/.hermes/scripts/scripts/rainevo_reading/finance_daily_brief.sh`
      - **没人会**因为这个错误想到去查 `script` 字段;先 `ls` 文件存在 + 看 `last_error` 路径明显错(双重 `scripts/`)就锁定了
    - **3 步修法(大象直接做,不需要青龙/朱雀)**:
      1. **查同 family 兄弟 job 的 `script` 字段格式**(最有效的诊断 + 确认正确格式):
         ```bash
         cronjob(action='list') | grep -A1 "<同 family 前缀>"
         # 例: rainees-finance-* 两个 job 对比
         # rainees-finance-daily-brief:  scripts/rainevo_reading/finance_daily_brief.sh   ← 错(双重 scripts/)
         # rainees-finance-change-push: rainees_reading/finance_change_push.py             ← 对(单一相对路径)
         ```
      2. **`cronjob update` 修正**(用 `cronjob` 工具, **不**手改 jobs.json):
         ```bash
         cronjob(action='update', job_id='<id>', script='<相对路径,无 scripts/ 前缀>')
         ```
      3. **验证**(API 返回 success 即生效):
         ```bash
         cronjob(action='list') | grep -A1 "<job_name>"
         # 确认 script 字段已改
         # 顺便看 last_error 还在 → 下次自然触发后才会被覆盖
         ```
    - **不变量**:
      - `cronjob` `script` 字段 = 相对 `~/.hermes/scripts/` 的路径(去掉 `scripts/` 前缀)
      - **不**写完整路径(那是 `pwd` 视角的产物)
      - 修法永远用 `cronjob update` 或 `cronjob create` 重做,**不**直接编辑 `~/.hermes/cron/jobs.json`(那是 scheduler 内部 state,手改可能不被 reload 或下次创建时被覆盖)
      - `last_error` 里的 `scripts/scripts/` 是本 pitfall 的**唯一指纹**
      - `cron/jobs.json` 在 `.gitignore` 内(line 72: `/cron/jobs.json`),修复**不**需要 commit
    - **反例信号**(命中其一就是踩坑):
      - 看 `last_error` 路径猜"脚本可能没安装" → 错! `ls` 在就说明是路径配置错
      - 报"去青龙重装一下脚本" → 错! 修 cron 配置即可,不是脚本本身
      - 直接手改 `~/.hermes/cron/jobs.json` → 错! 走 `cronjob update` 工具更稳
      - 改完 `cronjob run` 补跑验证 → 可但**不必要**;`script` 字段对错从 jobs.json 一眼可见,等下次自然触发即可
      - 修完想 `cronjob create` 重建 job → 错! `update` 即可,**不**重置 last_run_at / created_at 等历史元数据
    - **实战案例**(2026-06-19 rainees-finance-daily-brief):
      - 失败: `Script not found: /Users/loyuran/.hermes/scripts/scripts/rainevo_reading/finance_daily_brief.sh`
      - 兄弟对比: `rainevo-finance-change-push` 的 `script` 字段是 `rainevo_reading/finance_change_push.py` ✓
      - 修法: `cronjob(action='update', job_id='0bea68e1a538', script='rainevo_reading/finance_daily_brief.sh')`
      - 验证: API 返回 `script: rainees_reading/finance_daily_brief.sh` ✓
      - 下次触发: 2026-06-22 周一 08:00(周五无需手动 run,避免重复推送)
    - **全仓同 fingerprint 排查命令**(大象发现 1 个 job 命中后,扫全仓其他是否同坑):
      ```bash
      # 方法 1: 从 jobs.json 直接 grep 双重 scripts/
      grep -nE '"script": "scripts/' ~/.hermes/cron/jobs.json
      # 方法 2: 通过 cronjob list (但 API 输出不直接含 path,可读 jobs.json)
      ```
    - **新建 cron job checklist(避免本坑再次出现)**:
      - [ ] `script` 字段 = 相对 `~/.hermes/scripts/` 的路径
      - [ ] **不**带 `scripts/` 前缀
      - [ ] 创建后立即 `cronjob(action='list')` 看 script 字段已写入
      - [ ] 对比同 family 兄弟 job 的 `script` 字段格式
    - **与已有 Pitfall 对比**：
      - Pitfall 9 = ...
      - Pitfall 20 = ...
      - **本 Pitfall 29 = "script 字段前缀陷阱 + 同 family 对比诊断"**(**配置层**)—— 3 个 pitfall 互补覆盖"升级阈值→元数据→配置"

    ### 31. **`cronjob` `script` 字段不要带 `scripts/` 前缀**（2026-06-19 rainees-finance-daily-brief 已记）—— 详见上方工作流 §30。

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
