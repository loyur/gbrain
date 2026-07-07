# Rainevo Cron-Driven Ingestion Pipeline Architecture

Reference for building new cron-driven pipelines that extract data → process → write to macraw/macwiki.
Distilled from 2026-07-07 conversation-sedimentation design research.

## Canonical Template: session_archive_v2.py

`scripts/session_archive_v2.py` is the proven reference implementation for **state.db-sourced, cron-scheduled, ledger-deduplicated** pipelines. Any new Rainevo pipeline that needs to process Hermes sessions should copy this pattern.

### Pipeline stages (reusable skeleton)

```
1. query_sessions(state.db, filter)  → List[SessionInfo]
   - SQL: SELECT FROM sessions WHERE ended_at IS NOT NULL AND ended_at < cutoff
     AND archived = 0 AND handoff_state NOT IN ('pending','active')
   - Fetch first_user_msg + assistant_summary from messages table (≤900/≤700 chars)
2. load_ledger()                      → Set[str] of already-processed session_ids
   - Ledger file: state/<pipeline_name>/ledger.jsonl (JSONL append-only)
3. For each unprocessed session:
   a. render_page(session) → markdown string with standard frontmatter
   b. write_page(content, session) → macraw/ai/<board>/<date>/<file>.md
   c. write_ledger(session_id) → append {session_id, ts} to ledger
4. Report counts (done/total/skipped)
```

### Key code patterns to copy

- `SessionInfo` dataclass: session_id, source, title, started_at, ended_at, message_count, input_tokens, output_tokens, end_reason, first_user_msg, assistant_summary
- `_derive_topic()`: picks human-readable topic from title → first_user_msg → assistant_summary (avoids UUID-ish names)
- `render_page()`: generates YAML frontmatter with `type`, `domain`, `category`, `provenance.workflow`, `provenance.source`, `provenance.session_id`
- `write_page()`: creates `page_dir = RAW_DIR / date_str`, handles filename collision with timestamp suffix
- `--dry-run` flag: print candidates without writing (essential for first-run validation)

## state.db Schema (stable core fields)

```sql
-- sessions table (filter target)
id TEXT PRIMARY KEY          -- session UUID
source TEXT                  -- "main", "xiangyu", cron job name, etc.
title TEXT                   -- human-readable or UUID-ish
started_at REAL              -- Unix timestamp
ended_at REAL                -- NULL = still running
end_reason TEXT
message_count INTEGER
input_tokens / output_tokens INTEGER
handoff_state TEXT           -- 'pending'/'active' = skip
archived INTEGER DEFAULT 0   -- set by session_archive after processing

-- messages table (content extraction)
session_id TEXT              -- FK to sessions.id
role TEXT                    -- 'user' / 'assistant' / 'tool'
content TEXT                 -- message body
timestamp REAL
active INTEGER DEFAULT 1     -- 0 = superseded by edit
```

**Safe query pattern** (copy from session_archive_v2.py:99-110):
```sql
SELECT id, source, title, started_at, ended_at, message_count,
       input_tokens, output_tokens, end_reason
FROM sessions
WHERE ended_at IS NOT NULL
  AND ended_at < ?  -- cutoff timestamp
  AND archived = 0
  AND (handoff_state IS NULL OR handoff_state NOT IN ('pending', 'active'))
ORDER BY ended_at DESC
```

## macraw/ai Frozen Directory Policy

`macraw/ai/index.md` is the **authoritative source** for allowed subdirectories. Do NOT create new directories.

### 11 board categories (compiled target, but raw classification follows same taxonomy)

| # | Board | Typical raw content |
|---|-------|---------------------|
| 1 | AI技术与模型 | AI model/tech research |
| 2 | Agent与自动化系统 | Agent automation |
| 3 | AI工程与工具链 | Engineering toolchain |
| 4 | 记忆系统 | Memory systems |
| 5 | AI产品与应用 | Products & apps |
| 6 | AI基础设施 | Infrastructure |
| 7 | 治理安全与评测 | Governance/security |
| 8 | Agent运行经验 | Operational experience |
| 9 | AI热点与信息 | Industry hotspots |
| 10 | 自动进化 | Auto-evolution |
| 11 | 工作流程 | Workflows |

### Additional raw directories (in index.md "额外目录" section)

| Directory | Content |
|-----------|---------|
| `raw/` (root) | Uncategorized, awaiting triage |
| `raw/hermes-session/` | Session archive metadata (session_archive_v2 output) |
| `raw/经验沉淀/` | Task conclusions (auto_crystallize output, `type: conclusion`) |
| `raw/learnings/` | Code/ops learnings (`type: conclusion`) |
| `hermes-session/` (non-raw) | Legacy session pages (2026-06-23 batch) |

**Rule**: new pipeline output must route to an existing directory. LLM content classification decides which of the 11 boards; preference/decision content → `经验沉淀/`; ops insight → `Agent运行经验/`; workflow decisions → `工作流程/`.

## Cron Wrapper + jobs.config.json Registration

### Shell wrapper pattern (scripts/cron/no_agent/<job-id>.sh)

```bash
#!/usr/bin/env bash
set -euo pipefail
JOB_ID='<job-id>'
JOB_NAME='<job-name>'
HERMES_HOME="${HERMES_HOME:-/Users/loyuruan/.hermes}"
export PATH="/opt/homebrew/bin:..."
LOG_DIR="$HERMES_HOME/logs/cron/no_agent"
mkdir -p "$LOG_DIR"
stamp="$(date +%Y%m%d_%H%M%S)"
run_log="$LOG_DIR/${JOB_ID}_${stamp}.log"

# cron_guard: shared hardening (memory precheck + SIGKILL diagnosis)
source "${HERMES_HOME}/scripts/cron/lib/cron_guard.sh"
cron_guard::early_stamp "$run_log" "$JOB_ID"
if ! _mem_lvl="$(cron_guard::mem_preflight "$run_log" "$JOB_ID)"; then
  exit 0  # critical memory pressure — skip this tick
fi

cat > "$cmd_file" <<'HERMES_CRON_COMMAND'
#!/usr/bin/env bash
set -euo pipefail
cd "$HERMES_HOME"
# actual pipeline invocation here
/Users/loyuruan/.hermes/venvs/no-agent-runtime/bin/python \
  /Users/loyuruan/.hermes/scripts/<pipeline>.py --older-than 4
echo HERMES_CRON_OK <job-name>
HERMES_CRON_COMMAND

/bin/bash "$cmd_file" >>"$run_log" 2>&1
rc=$?
# wrapper exit logic: 0=success(silent), non-0=push to feishu
```

### jobs.config.json entry pattern

```json
{
  "id": "<job-id-with-schedule>",
  "name": "<job-name>",
  "description": "【中文注释】<purpose>；执行角色 <agent>；调度 cron `<expr>`，时区 Asia/Shanghai",
  "enabled": true,
  "agentId": "baihu",
  "schedule": {
    "kind": "cron",
    "expr": "0 7,19,21,23 * * *",
    "tz": "Asia/Shanghai"
  },
  "sessionTarget": "isolated",
  "payload": {
    "kind": "noAgentScript",
    "message": "Runs <script> without LLM.",
    "timeoutSeconds": 600
  },
  "delivery": {
    "mode": "errors",
    "channel": "feishu",
    "bestEffort": true
  },
  "no_agent": true,
  "script": "cron/no_agent/<job-id>.sh"
}
```

**Schedule design rules** (user hard constraint):
- Avoid peak hours: 09:00-12:00 and 14:00-18:00 (workdays)
- Prefer precise intervals (every 2h, not every 30min)
- `delivery.mode: "errors"` = success silent, failure pushes to feishu

### Existing cron pipelines for reference

> 以 `cron/jobs.json`（engine 运行时）为准；`cron/jobs.config.json` 是废弃的老 config，已 stale。

| Job ID | Schedule | Script | Purpose |
|--------|----------|--------|---------|
| `session-archive-weekly-wed-sat-0630` | `30 6 * * 3,6` | session_archive_v2.py | Raw session metadata archival |
| `wiki-self-heal-morning` (`b401d9e448e6`) | `0 9 * * *` | no_agent/wiki-self-heal-morning.sh → wiki_self_heal.py | macwiki 自愈 full（目录/分类/文件名/daily_info 污染） |
| `wiki-self-heal-evening` (`c1d21faa467a`) | `0 21 * * *` | no_agent/wiki-self-heal-evening.sh → wiki_self_heal.py | macwiki 自愈 incremental（当前等同 full） |

**已停止/废弃**（v3 自愈取代）：
- ~~`wiki-health-patrol`（06:30, `wiki_health_patrol.py`）~~ — 脚本已删，由 `wiki-self-heal-{morning,evening}` 取代（v3 极简 4 步）。
- ~~`wiki-compile-all-tiers`（`wiki_compile_router.py`）~~ — 不在 engine 注册表内。

## Rainevo CLI Subcommand Registration

To add a new pipeline as a Rainevo CLI subcommand (preferred over standalone script):

1. **Main script**: `skills/rainevo/scripts/<pipeline_name>.py`
2. **CLI builder**: add `build_<name>_command()` in `cli.py` (follows `build_crystallize_command` pattern)
3. **Subparser**: add in `parse_args()` following `crystallize` or `index` pattern
4. **Invocation**: `python3 -m skills.rainevo.cli <name> [--since-hours 2] [--dry-run] [--limit 5]`

```python
# cli.py builder pattern
def build_sediment_command(args: argparse.Namespace) -> list[str]:
    cmd = [
        sys.executable,
        "skills/rainevo/scripts/conversation_sedimentation.py",
        "--since-hours", str(args.since_hours),
    ]
    if args.dry_run:
        cmd.append("--dry-run")
    if args.limit:
        cmd.extend(["--limit", str(args.limit)])
    return cmd
```

## Knowledge Capture Gap: Task vs Conversation

| Dimension | Task-type (✅ exists) | Conversation-type (❌ gap) |
|-----------|----------------------|---------------------------|
| Trigger | Agent task end → auto_crystallize / review_gate | None |
| Carrier | `raw/经验沉淀/` + `raw/learnings/` | No dedicated carrier |
| Content | `[infra] review_gate pass` / code learnings | Preferences, decisions, tech conclusions, insights |
| type field | `conclusion` | Needs new `conversation-insight` type |
| LLM involved | Template fill (crystallize) | None currently |

**Dedup boundary**: `type: conclusion` (task) vs `type: conversation-insight` (conversation) — frontmatter type field naturally separates them. No content-level dedup needed across these boundaries.

**session-archive vs conversation-sediment**: complementary, not competing.
- session-archive = raw metadata preservation (防腐, prevents state.db bloat loss)
- conversation-sediment = knowledge distillation (蒸馏, extracts reusable insights)
- Both read from state.db; independent ledgers; no conflict.
