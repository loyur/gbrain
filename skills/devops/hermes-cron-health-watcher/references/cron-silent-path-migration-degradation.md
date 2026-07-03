# Silent Path Migration Degradation — 硬编码旧路径导致候选数为零

## 模式特征

cron job 或管道脚本 `exit_code=0`，但**实际工作任务未完成**——所有 agent 报告 `skipped=true`，`candidates=0`，`raw_files=0`。
与 API 级「静默空输出」（queued=0, forwarded=0）不同——本模式是**文件系统级**硬编码路径过期。

## 诊断链

### 第 1 步：发现异常（上游检测方报警，但下游 exit 0）

检测方（如 `rainevo-provider-full-check`）报警：
```
【ERROR】最近写入停滞 (latest=2026-06-24)
```
但写入方脚本（`session_archive_weekly.py`）日志 exit 0，无 error：
```
candidates=0 agents=main,qinglong,... statuses=done,failed
[WIKI] no raw files written; skipping compile/lint/index
summary: candidates=0 parsed=0 raw_files=0 archived=0 failed=0
```

### 第 2 步：追溯管道链

通常涉及两段脚本链：

**检测方** → `scripts/cron/no_agent/rainevo-provider-full-check.sh`
- 使用 `gbrain list --type hermes-session --limit N` 检查最新条目
- 检测到停滞 → exit 1 报警

**写入方** → `compact_session.py` + `session_archive_weekly.py`
- 每个 agent 报告 `sessions dir not found: ~/.hermes/agents/{agent}/sessions`
- `[WARN] missing sessions index: .../sessions.json`

### 第 3 步：检查硬编码路径

定位两个关键常量定义：

```python
# compact_session.py (LINE 23-24)
AGENTS_ROOT = HOME / ".hermes" / "agents"

# session_archive_weekly.py (LINE 44-45)
AGENTS_ROOT = Path("/Users/loyuruan/.hermes/agents")
```

验证路径是否存在：
```bash
ls -la /Users/loyuruan/.hermes/agents
# 预期: No such file or directory
```

### 第 4 步：确认新存储路径

```bash
# 全局 session 索引（新路径）
ls -la ~/.hermes/sessions/sessions.json
wc -l ~/.hermes/sessions/sessions.json

# 各 profile 下的 request_dump 文件
ls ~/.hermes/profiles/
```

### 第 5 步：检查日志时间线确认退化起始

```bash
# 从 cron 日志提取首次 skipped 记录
grep -n 'sessions dir not found' ~/.hermes/logs/session_archive/session_archive_weekly_cron.log | head -5
# 确认退化是持续的还是偶发的
grep 'candidates=' ~/.hermes/logs/session_archive/session_archive_weekly_cron.log
```

## 根因分类

### 类型 A：agent 目录完全清理（典型）

- `~/.hermes/agents/` 目录整体被移除（`No such file or directory`）
- `sessions.json` 和 `.jsonl` session 文件已迁移到 `~/.hermes/sessions/` + `~/.hermes/profiles/<role>/sessions/`
- 脚本硬编码写死旧路径，且**退出码为 0**（静默跳过）

### 类型 B：目录存在但内容变化

- 目录存在但内容格式已变（如 JSONL → request_dump JSON）
- 脚本能读到文件但 parse 失败 → 静默跳过
- 需要适配新数据格式

### 类型 C：跨机器 / 跨用户路径漂移

- 路径含硬编码用户名（`/Users/loyuruan/`）
- 在另一台机器或另一用户下运行失败
- 需要改用 `Path.home()` 相对路径

## 诊断命令（可手动执行）

```bash
# 1. 确认旧路径状态
ls -la ~/.hermes/agents/ 2>&1
ls ~/.hermes/agents/*/sessions/ 2>&1

# 2. 确认新路径状态
wc -l ~/.hermes/sessions/sessions.json
ls ~/.hermes/profiles/*/sessions/ | head -10

# 3. 从脚本中提取硬编码路径
rg 'AGENTS_ROOT|agents.*sessions' ~/.hermes/scripts/session_archive_weekly.py
rg 'AGENTS_ROOT|agents.*sessions' ~/.hermes/scripts/compact_session.py

# 4. 查日志确认退化持续时间
grep 'candidates=0' ~/.hermes/logs/session_archive/session_archive_weekly_cron.log | head
grep 'sessions dir not found' ~/.hermes/logs/session_archive/session_archive_weekly_cron.log | wc -l

# 5. gbrain 确认最新写入停滞
gbrain list --type hermes-session --limit 5
```

## ⚠️ 关键纠正：`request_dump*.json` 不是 session 转录本

**朱雀初始研究（2026-07-03）推荐从 `~/.hermes/sessions/sessions.json` + `~/.hermes/profiles/{agent}/sessions/request_dump*.json` 读取数据。这是不准确的：**

- `sessions/sessions.json`（7512 行）：是 **gateway 路由索引**（`_README` 字段说明），只记录当前活跃 session 的 routing key 和平台信息，**不是 session 转录本**。字段如 `session_id`、`started_at`、`updated_at` 缺乏消息内容。
- `request_dump*.json`：是 **HTTP API request 日志**（请求/响应快照），**不是 session 转录本**。schema 与原有 JSONL 格式完全不同，无法直接 feed 给 `parse_transcript()`。

**实际 session 数据在 `~/.hermes/state.db`（SQLite, ~1.15GB）**，含 `sessions` 表（id, started_at, ended_at, message_count, input_tokens, output_tokens, title, end_reason, source 等 40+ 字段）和 `messages` 表（session_id, role, content, timestamp 等 19 字段）。

## 修复模式

### 修复 A（推荐）：新脚本从 state.db SQLite 直接读取

创建 `scripts/session_archive_v2.py`，核心思路：

1. 连接 `~/.hermes/state.db` SQLite
2. 查询 **completed sessions**（`ended_at IS NOT NULL AND archived = 0`）早于 4 天前
3. 导出 session metadata + 首条 user message + 末条 assistant message
4. 写入 `macraw/ai/raw/hermes-session/{date}/{slug}.md`，frontmatter 含 `type: hermes-session`
5. 记录 ledger（`state/session_archive/ledger.jsonl`）避免重复归档

**关键设计决策**：
- 不需要 `compact_session.py`（state.db 原生支持 session 压缩）
- `hermes-session` 页面写入 `macraw` 后，由 `Wiki 增量路由编译窗口` cron（02:00/06:00/13:20/22:20）自动编译到 `macwiki`，然后由 gbrain sync 索引
- 脚本仅使用 Python stdlib（sqlite3, json, datetime），**无需 venv 依赖**（可用系统 python3 运行）
- 注意：gbrain sync 只跟踪 macwiki git 仓库的 HEAD 变化。新页面写入 macraw 后，需要 wiki compile + macwiki git commit 才能使 gbrain 索引生效。也可独立 commit macwiki 后立即 sync，或让下一轮 wiki compile cron 自然处理。

**关键区别与旧脚本**：
- 旧 `session_archive_weekly.py`（951 行）有复杂的 transcript 解析/价值评分/去重逻辑，但其输入格式（per-agent JSONL 文件）已不存在
- 新 `session_archive_v2.py`（~300 行）更简单——只导出 session 元数据 + 首条用户消息 + 末条助理摘要
- 新脚本不复制旧脚本的 `score_digest()` / `redact()` / `week_label()` 等功能——这些是高阶特性，后续可按需增加

### 修复 B：检测方切换检查源（联动修改）

仅修复写入方（修复 A）还不够——**检测方 `rainevo-provider-full-check.sh` 也应更新**，原因是该 cron 脚本检查 `gbrain list --type hermes-session` 来判断写入时效性，但写入的原始页面路径 `ai/raw/hermes-session/...` 在 gbrain 中的最新日期可能因 sync 滞后而不准。更可靠的检查方式是直接查询 `state.db` 的 `sessions` 表：

```bash
# 在 full-check 脚本中替代原先的 gbrain query 检查
python3 -c "
import sqlite3, time
db = sqlite3.connect('$HOME/.hermes/state.db')
cur = db.execute('SELECT MAX(ended_at) FROM sessions WHERE ended_at IS NOT NULL')
ts = cur.fetchone()[0]
days_old = (time.time() - ts) / 86400 if ts else 999
print(f'sessions 最新完成: {days_old:.0f} 天前')
exit(0 if days_old <= 4 else 1)
"
```

**2026-07-03 实战 commit `bbaeb57b`**：同时修改了 3 个文件：
1. `scripts/session_archive_v2.py`（新文件）— 写入侧
2. `scripts/cron/no_agent/session-archive-weekly-wed-sat-0630.sh` — cron wrapper 替换为 v2
3. `scripts/cron/no_agent/rainevo-provider-full-check.sh` — 检测方改为 state.db session 检查

### 修复 C：旧路径软链桥接（不推荐）

```bash
# 不推荐——因为 session 格式已从 JSONL 变为 SQLite，软链无法解决格式差异
ln -s ~/.hermes/sessions ~/.hermes/agents/main/sessions
```

## 验证设计

### 写入侧验证

```bash
# 1. dry-run 确认发现 candidates
cd ~/.hermes && python3 scripts/session_archive_v2.py --older-than 4 --dry-run --limit 5
# 期望: 5+ sessions to archive（修复前是 0）

# 2. 实际运行（小批次验证）
python3 scripts/session_archive_v2.py --older-than 4 --limit 5
# 期望: [OK] 5/5 sessions archived

# 3. 检查 macraw 文件是否生成
ls -la skills/rainevo/memory/macraw/ai/raw/hermes-session/*/*.md | head -10

# 4. 全量运行（处理 backlog）
python3 scripts/session_archive_v2.py --older-than 4
# 期望: 数百条（取决于 backlog 总量）
```

### 检测侧验证

```bash
# 检查 state.db session 新鲜度
python3 -c "
import sqlite3, time
db = sqlite3.connect('$HOME/.hermes/state.db')
cur = db.execute('SELECT MAX(ended_at) FROM sessions WHERE ended_at IS NOT NULL')
ts = cur.fetchone()[0]
from datetime import datetime, timezone, timedelta
cst = timezone(timedelta(hours=8))
print(f'最新完成: {datetime.fromtimestamp(ts, tz=cst).strftime(\"%Y-%m-%d %H:%M\") if ts else \"N/A\"}')
"

# 检测方不报警
bash ~/.hermes/scripts/cron/no_agent/rainevo-provider-full-check.sh
# 期望: 静默 exit 0
```

## 预防

- 关键路径用 `Path.home()` 而非硬编码 `/Users/<user>/`（跨用户兼容）
- 脚本中核心数据路径定义在常量区集中管理，方便审计
- 迁移文档记录新旧路径映射表，便于批量更新引用
- cron 检测报警时不仅要检查终点，也要检查管道中间的每段链路
