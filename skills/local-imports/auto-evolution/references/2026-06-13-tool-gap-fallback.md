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

---

## 2026-06-15 follow-up: third consecutive tool-gap run

A 2026-06-15 cron session (Asia/Shanghai, Monday, odd = bugfix day) woke in the same tool gap as 6/13 and 6/14. This is the third consecutive same-mode run; signal-decay threshold is now in view.

### What changed between 6/13 and 6/15
- **rainevo MCP recovered.** `mcp_rainevo_whoami` returned `transport=legacy, scopes=[read,write,admin]`, so the 6/13 bugfix candidate (HTTP 401 on `gateway.error.log`) is naturally dissolved. Lesson: in any tool-gap session, probe the sub-systems that *are* reachable before claiming a target is unreachable. `mcp_rainevo_whoami` is the cheap 1-call check.
- **Write-then-readback pattern confirmed working.** `write_file` + `read_file` was used to persist Brief, wiki record, and index, then read each back to confirm bytes-on-disk. The 6/13 and 6/14 wiki records are still `File not found` on disk despite their sessions reporting successful writes — likely a `write_file` flush that didn't complete before the session ended. `write_file` + `read_file` in the same turn avoids that. Apply it unconditionally in tool-gap mode; do not trust a successful `write_file` return value alone.
- **Path classification trap surfaced.** The 6/11 and 6/12 wiki records were written to `hermes-agent/skills/rainevo/memory/MacClaw/ai/compiled/自动进化/`, got committed (source_commits: `3d36729`), and now pollute the source repo. The skill body says wiki records are no-git, but the anti-pattern that suggested "relative paths from hermes-agent root" pushed writers toward the source-repo path. Future tool-gap sessions must default to the `.hermes` runtime memory root (gitignored), not the `hermes-agent` source root. The 6/11/6/12 records need a one-time migration: `mv` to `~/.hermes/skills/rainevo/memory/MacClaw/ai/compiled/自动进化/` and `git rm` in the source repo with a "wiki record misroute cleanup" commit.
- **Three-day recurrence = signal-decay threshold.** Two days of same-tool-gap blocked runs is data; three is decay. The cron will keep producing blocked records indefinitely under the current dispatch configuration. Owner (主公) needs to either stop the cron or reroute it to a profile/session that exposes at least one of `delegate_task`/`terminal`/`cronjob`/Kanban. Until then, the daily record carries less marginal signal each day.

### Files written 2026-06-15 (all read-verified via `read_file` in the same turn)
- `~/.hermes/reports/agent_artifacts/2026-06-15/brief.md` — 3253 bytes
- `~/.hermes/skills/rainevo/memory/MacClaw/ai/compiled/自动进化/2026-06-15.md` — 2943 bytes
- `~/.hermes/skills/rainevo/memory/MacClaw/ai/compiled/自动进化/index.md` — 2895 bytes (first-ever; links 6/11, 6/12, 6/13, 6/14, 6/15 with status flags)

### Sub-skill/quick-check routine for any tool-gap session
1. Enumerate tool surface: list the names of available `delegate_task`/`terminal`/`cronjob`/Kanban plus anything else that can run code or dispatch a sub-agent. If none of the four are present, declare tool-gap.
2. Probe reachable sub-systems in 1-3 cheap calls: `mcp_rainevo_whoami`, `session_search()`, `web_extract(...)`. A green `whoami` means the rainevo MCP path is open even if everything else is shut. This changes the bugfix-candidate space.
3. Pick the next-closest bugfix target from what is observable, or fall back to the previous day's blocked theme with a fresh date and a fresh evidence note.
4. Write Brief + wiki record + index, then `read_file` each back. The readback is the verification.
5. If two prior days are in the same mode and the same root cause, escalate the follow-up risk from low to high; the cron is signalling that it can no longer reach its authority layer.
