# Tool-Gap Fallback — Worked Example (2026-06-13)

## Scenario

A cron-triggered auto-evolution session (June 13, odd = bugfix day) woke with only read/write/search tools available:
- Available: `patch`, `read_file`, `search_files`, `session_search`, `skill_manage`, `skill_view`, `skills_list`, `todo`, `web_extract`, `write_file`
- Missing: `delegate_task`, `terminal`/bash, `cronjob`, Kanban dispatcher

## Correct Behavior

1. **Identify target normally** — MCP rainevo service auth error from gateway.error.log
2. **Detect tool gap** — enumerate available tools, find no execution pathway
3. **Write Brief** — document evidence, root-cause hypothesis, and the repairs that would be needed (agent-artifacts path)
4. **Write wiki record** — outcome: `blocked`, with missing toolset explicitly listed
5. **Skip all execution** — no source edits, no git operations, no fake dispatch

## Root-Cause Hypothesis (MCP rainevo auth error)

- `gateway.error.log` repeats `Error parsing JSON response` from rainevo MCP server
- Server returns `{'code': 401, 'msg': '令令牌无效或已过期，请重新登录', 'success': False}` (custom HTTP 401, not valid JSON-RPC)
- MCP client expects `{jsonrpc, method/id/result/error}` — pydantic validation fails
- Likely cause: rainevo MCP server authentication token expired or revoked
- Repair would require: check rainevo MCP server config, renew auth token, restart MCP server

## Files Written

- `reports/agent_artifacts/2026-06-13/brief.md` — analysis + blocked dispatch reason
- `skills/rainevo/memory/MacClaw/ai/compiled/自动进化/2026-06-13.md` — AI wiki record
- `skills/rainevo/memory/MacClaw/ai/compiled/自动进化/index.md` — index update

## Lesson

The Activation Checklist and Daily Flow in the auto-evolution skill now include a tool-availability check before any execution attempt. When the check fails, the session defaults to write-only mode and records `blocked`. This prevents fabricated dispatches and stale wiki entries.
